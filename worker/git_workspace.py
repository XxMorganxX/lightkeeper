"""Every git command the worker runs.

The worker's git runs outside the sandbox, in directories a run could write to, so each
command is an argument list (no shell), names its git dir and work tree explicitly, turns
hooks and fsmonitor off, and never prompts. A worktree's real git dir is computed by the
worker when it creates the worktree, never read back from the worktree's `.git` file, and
the exact bytes of that file are recorded then so they can be checked before anything is
committed or pushed.

A run may write objects, refs and `info/` in the shared clone (SPEC, Isolation, and the proof), so the worker's git
never follows replace refs or grafts, and refuses to go on when the shared git dir holds any
(`shared_state_problem`), or an `info/attributes` or `info/exclude` that would steer what it
checks out or commits. Commands that touch a worktree's files (status, add, commit) also run
without the user's global and system config: a filter or process driver defined there would
otherwise run unsandboxed on a tree whose `.gitattributes` the agent wrote. Push keeps that
config, as it needs the credential helper, and touches no worktree file.

A nested repo is a way out too: `status` and `add` start a child git inside a populated
submodule, and that child reads the nested repo's own config, which the run wrote, and
runs any filter driver defined there. So every call ignores submodules and never recurses,
and before the worker touches a worktree's files it refuses one that holds a nested `.git`
anywhere or a gitlink in its index or HEAD (`worktree_problem`). The second check matters
because `add -A` reaches into a populated submodule whatever the config says.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from . import again, platforms
from .slugs import github_slug_from_url

JOB_BRANCH_PATTERN = re.compile(r"^lightkeeper/jb_[0-9a-f]{12}-[1-9][0-9]*$")
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
_SAFE_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")

PRIVATE_COPY_MARKER = "private/private-copy.json"   # tools/boundary.py knows a private copy by it
HARDENING = ["--no-replace-objects", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
             "-c", "core.useReplaceRefs=false",
             # Never start a child git inside a submodule (its config is the run's to write).
             "-c", "diff.ignoreSubmodules=all", "-c", "submodule.recurse=false",
             "-c", "status.submoduleSummary=false", "-c", "fetch.recurseSubmodules=false",
             "-c", "push.recurseSubmodules=no"]
GITLINK_MODE = "160000"
_VERSION_SECONDS = 30
_URL_CREDENTIALS = re.compile(r"^(https?://)[^/@]*@", re.IGNORECASE)
# What a run's own clone takes over from the clone it is made from. Everything else stays behind: a header
# with a token, a credential helper, an alias.
_KEPT_CONFIG = re.compile(r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase"
                          r"|precomposeunicode|symlinks|autocrlf|eol)|extensions\..*"
                          r"|remote\.origin\.(url|fetch)|url\..*\.(insteadof|pushinsteadof))$", re.IGNORECASE)
# What the worker's own clone of a repo takes over from the config of the person's folder: how files are written
# out there, and other names for addresses. How origin is reached is read in that folder each time.
_FOLDER_CONFIG = re.compile(r"^(core\.(filemode|ignorecase|precomposeunicode|symlinks|autocrlf|eol)"
                            r"|url\..*\.(insteadof|pushinsteadof))$", re.IGNORECASE)
# A clone that is being made, and one that is being thrown away.
UNFINISHED = ".new-"
# What decides how origin is reached.
_CONNECTION_PREFIXES = ("remote.origin.url", "remote.origin.pushurl", "url.", "credential.", "http.", "core.sshcommand",
                        "core.askpass", "ssh.", "protocol.")
# The URL forms a fork is pushed to (slugs.fork_url makes them).
_GITHUB_PUSH_PREFIXES = ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
# Every worker git call: no replace objects, no graft file (a run can write both).
HARDENING_ENVIRONMENT = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": "/dev/null"}
# Commands that read or write a worktree's files: none of the user's global or system config.
ISOLATED_ENVIRONMENT = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
ISOLATED_CONFIG = ["core.attributesFile=/dev/null"]
# The commit a plan check's runs are combined in. It is never pushed and no ref points at it.
COMBINED_COMMIT_MESSAGE = "Lightkeeper plan check: the plan's runs merged for testing. Never pushed."
COMBINED_COMMIT_IDENTITY = ("user.name=Lightkeeper", "user.email=lightkeeper@localhost")


class GitError(Exception):
    pass


class GitTooOld(GitError):
    """Lightkeeper needs a git that can merge without a worktree."""


class PushRejected(GitError):
    """The remote refused the push as not a fast-forward. Never retried with force."""


class GitTampered(GitError):
    """The shared git dir holds something a run planted that would steer the worker's git."""


def is_safe_branch_name(name: Any) -> bool:
    """A base branch from a job: plain characters, cannot be read as an option or a
    revision expression."""
    if not isinstance(name, str) or not _SAFE_BRANCH.match(name):
        return False
    if ".." in name or "//" in name or "@{" in name or name.endswith(("/", ".", ".lock")):
        return False
    return all(part and not part.startswith(".") for part in name.split("/"))


class WorktreeRecord:
    """What the worker knows about a worktree it made. Saved in the run folder."""

    def __init__(self, path: str, git_dir: str, clone: str, main_git_dir: str, branch: str,
                 pointer: str, commondir: str):
        self.path = path
        self.git_dir = git_dir
        self.clone = clone
        self.main_git_dir = main_git_dir
        self.branch = branch
        self.pointer = pointer
        self.commondir = commondir

    def to_dict(self) -> Dict[str, str]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, values: Dict[str, str]) -> "WorktreeRecord":
        return cls(**{key: values[key] for key in
                      ("path", "git_dir", "clone", "main_git_dir", "branch", "pointer", "commondir")})


def _read_text(path: str) -> str:
    with open(path, "rb") as handle:
        return handle.read().decode("utf-8", errors="surrogateescape")


def _write_config(path: str, entries: Sequence[Tuple[str, str]]) -> None:
    """A git config file, written at once: asking git costs a process for each line of it."""
    def quoted(text: str) -> str:
        return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as handle:
        for key, value in entries:
            section, _, rest = key.partition(".")
            address, _, name = rest.rpartition(".")
            handle.write("[%s%s]\n\t%s = %s\n" % (section, " " + quoted(address) if address else "", name, quoted(value)))


def _is_inside(path: str, directory: str) -> bool:
    path, directory = os.path.realpath(path), os.path.realpath(directory)
    return path.startswith(directory + os.sep)


def _without_credentials(url: str) -> str:
    """An https address with no name, password or token in it. `git@host:` is a name and no secret."""
    return _URL_CREDENTIALS.sub(r"\1", url)


class Git:
    def __init__(self, git_bin: str, environment: Dict[str, str], timeout_seconds: float):
        self._git_bin = git_bin
        self._environment = dict(environment, **HARDENING_ENVIRONMENT)
        self._isolated_environment = dict(self._environment, **ISOLATED_ENVIRONMENT)
        self._timeout = timeout_seconds
        # The waits before a fetch or a push that got no answer is tried again.
        self.retry_waits: Sequence[float] = ()
        # One command that changes a clone at a time: many runs start from one clone, and two
        # at once would fail one of them on git's locks, or copy it half fetched.
        self._changes: Dict[str, Any] = {}
        self._changes_lock = threading.Lock()
        # {a clone of the worker's: the person's folder it was made for}, kept by held_repos.py. It is asked there how
        # origin is reached, and a repo that is not on GitHub is followed there.
        self.made_for: Dict[str, str] = {}

    def require_version(self, minimum: Sequence[int]) -> None:
        """Said when the worker starts, not in the middle of a plan's check."""
        try:
            said = subprocess.run([self._git_bin, "version"], cwd="/", stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  env=self._environment, timeout=_VERSION_SECONDS).stdout.strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitError("could not run git: %s" % error)
        found = re.search(r"(\d+)\.(\d+)", said)
        if found is None or tuple(map(int, found.groups())) < tuple(minimum):
            raise GitTooOld("%s is too old. Lightkeeper needs git %s or later, to see whether changes fit together."
                            " Install a newer git, then start again." % (said or "This git", ".".join(map(str, minimum))))

    def changing(self, clone: str) -> Any:
        with self._changes_lock:
            return self._changes.setdefault(os.path.realpath(clone), threading.RLock())

    def run(self, git_dir: str, work_tree: str, args: Sequence[str], check: bool = True, extra_config: Sequence[str] = (),
            isolated: bool = False, connection: Optional[Dict[str, str]] = None,
            timeout: Optional[float] = None) -> subprocess.CompletedProcess:
        argv = [self._git_bin, "--git-dir=" + git_dir, "--work-tree=" + work_tree] + HARDENING
        for pair in list(ISOLATED_CONFIG if isolated else []) + list(extra_config):
            argv += ["-c", pair]
        argv += list(args)
        try:
            completed = subprocess.run(argv, cwd=work_tree if os.path.isdir(work_tree) else None,
                                       stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8",
                                       errors="surrogateescape", timeout=timeout or self._timeout,
                                       env=dict(self._isolated_environment if isolated else self._environment,
                                                **(connection or {})))
        except subprocess.TimeoutExpired:
            raise GitError("git %s timed out" % " ".join(args[:2]))
        except OSError as error:
            raise GitError("could not run git: %s" % error)
        if check and completed.returncode != 0:
            raise GitError("git %s failed (%d): %s" % (" ".join(args[:2]), completed.returncode,
                                                       (completed.stderr or completed.stdout).strip()[-500:]))
        return completed

    # --- the main clone ---------------------------------------------------------------

    @staticmethod
    def main_git_dir(clone: str) -> str:
        """The clone's own .git directory. It must be a real directory: a .git file or a
        symlink would let something else decide where the worker's git looks."""
        git_dir = os.path.join(clone, ".git")
        try:
            mode = os.lstat(git_dir).st_mode
        except OSError:
            raise GitError("%s is not a git clone" % clone)
        if not stat.S_ISDIR(mode):
            raise GitError("%s/.git is not a plain directory" % clone)
        return os.path.realpath(git_dir)

    def _main(self, clone: str, args: Sequence[str], check: bool = True) -> subprocess.CompletedProcess:
        return self.run(self.main_git_dir(clone), clone, args, check=check)

    def user_identity(self, clone: Optional[str] = None) -> Optional[Dict[str, str]]:
        """user.name and user.email as git has them in the person's own `clone`, so an address that counts
        for some folders only is the right one; without a clone, from the global git config. None if either is
        unset. Never ask it of a run's clone: that config is the run's to write."""
        where = ["-C", clone] if clone else []
        scope = [] if clone else ["--global"]
        identity = {}
        for key in ("name", "email"):
            try:
                completed = subprocess.run([self._git_bin] + where + ["config"] + scope + ["--get", "user." + key],
                                           cwd="/", stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                           env=self._environment, timeout=self._timeout)
            except (OSError, subprocess.TimeoutExpired):
                return None
            value = completed.stdout.strip()
            if completed.returncode != 0 or not value or "\n" in value:
                return None
            identity[key] = value
        return identity

    def origin_url(self, clone: str) -> Optional[str]:
        completed = self._main(clone, ["config", "--get", "remote.origin.url"], check=False)
        return completed.stdout.strip() if completed.returncode == 0 else None

    def builds_on_origin(self, clone: str) -> bool:
        """Work is built on what GitHub has, when that is where the repo is from. With any other origin, or none,
        it is built on the person's own branches and nothing on the network is asked."""
        return github_slug_from_url(self.origin_url(clone)) is not None

    def _person_of(self, clone: str) -> Optional[str]:
        """The person's folder a clone of the worker's was made for, None for any other repo."""
        return self.made_for.get(os.path.realpath(clone))

    def _asking_origin(self, clone: str) -> Dict[str, Any]:
        """For `run`: how the person's own folder reaches origin, when `clone` was made for one. A clone elsewhere
        does not see the config that is only for that folder."""
        person = self._person_of(clone)
        if person is None:
            return {}
        return {"isolated": True, "connection": self._connection(person, with_origin=False)}

    def fetch(self, clone: str) -> None:
        if self.builds_on_origin(clone):
            self._fetch(clone, ["--prune", "origin"], **self._asking_origin(clone))
            return
        person = self._person_of(clone)
        if person is not None:  # what the person has is what origin has for the others
            self._fetch(clone, ["--prune", "--", self.main_git_dir(person), "+refs/heads/*:refs/remotes/origin/*",
                                "+refs/tags/*:refs/tags/*"], isolated=True)

    def fetch_base(self, clone: str, source: str, branch: str) -> None:
        """What `source`, the machine's own clone, has of the base branch, for a run's clone. No network."""
        if not is_safe_branch_name(branch):
            raise ValueError("unsafe branch name")
        there = "refs/remotes/origin/" if self._person_of(source) or self.builds_on_origin(source) else "refs/heads/"
        self._fetch(clone, ["--no-tags", self.main_git_dir(source), "+%s%s:refs/remotes/origin/%s" % (there, branch, branch)])

    def fetch_branch(self, clone: str, remote: str, branch: str) -> None:
        """One job branch from another remote, by URL: a run that pushed to a fork. The
        commits land in the clone's objects; no ref of the clone moves."""
        if not JOB_BRANCH_PATTERN.match(branch):
            raise ValueError("not a job branch")
        self._fetch(clone, ["--no-tags", remote, "refs/heads/" + branch], **self._asking_origin(clone))

    def _fetch(self, clone: str, args: Sequence[str], **how: Any) -> None:
        def once() -> None:
            with self.changing(clone):  # not held between two tries
                # git may tidy the clone after a fetch. Not on its own time: it would move objects being copied.
                self.run(self.main_git_dir(clone), clone, ["fetch"] + list(args),
                         extra_config=["gc.autoDetach=false", "maintenance.autoDetach=false"], **how)
        again.trying(once, (GitError,), self.retry_waits)

    def has_commit(self, clone: str, sha: str) -> bool:
        if not SHA_PATTERN.match(sha):
            return False
        return self._main(clone, ["cat-file", "-e", sha + "^{commit}"], check=False).returncode == 0

    def merge_in_order(self, clone: str, base_sha: str, heads: Sequence[Tuple[int, str]]) -> Dict[str, Any]:
        """Merge each (block, commit) onto the ones before it, starting from `base_sha`, with
        git's object commands only: merge-tree and commit-tree touch no worktree and run
        no hook, so commits no one has reviewed are never checked out outside the sandbox.
        Returns the combined commit, the blocks in it, and for each block left out the files
        in conflict."""
        current, merged, conflicts = base_sha, [], []
        for block, sha in heads:
            if not SHA_PATTERN.match(sha):
                raise ValueError("not a commit")
            tried = self._main(clone, ["merge-tree", "--write-tree", "--name-only", "--no-messages", current, sha],
                               check=False)
            lines = tried.stdout.splitlines()
            if tried.returncode == 1 and lines:
                conflicts.append({"block": block, "files": sorted(set(line for line in lines[1:] if line))})
                continue
            if tried.returncode != 0 or not lines or not SHA_PATTERN.match(lines[0]):
                raise GitError("git merge-tree failed (%d): %s" % (tried.returncode, tried.stderr.strip()[-500:]))
            made = self.run(self.main_git_dir(clone), clone,
                            ["commit-tree", lines[0], "-p", current, "-p", sha, "-m", COMBINED_COMMIT_MESSAGE],
                            extra_config=COMBINED_COMMIT_IDENTITY).stdout.strip()
            if not SHA_PATTERN.match(made):
                raise GitError("git commit-tree gave no commit")
            current = made
            merged.append(block)
        return {"combined": current, "merged": merged, "conflicts": conflicts}

    def conflicts_in(self, git_dir: str, first: str, second: str) -> bool:
        """Whether two commits conflict, tried with objects alone in a git folder the worker made."""
        for sha in (first, second):
            if not SHA_PATTERN.match(sha):
                raise ValueError("not a commit")
        tried = self.run(git_dir, git_dir, ["merge-tree", "--write-tree", "--name-only", "--no-messages", first, second],
                         check=False, isolated=True)
        if tried.returncode not in (0, 1) or not tried.stdout.strip():
            raise GitError("git merge-tree failed (%d): %s" % (tried.returncode, tried.stderr.strip()[-500:]))
        return tried.returncode == 1

    def default_branch(self, clone: str) -> str:
        """Asked of the remote, not read from refs/remotes/origin/HEAD, which a run can move."""
        if not self.builds_on_origin(clone):
            return self.local_default_branch(self._person_of(clone) or clone)
        output = self.run(self.main_git_dir(clone), clone, ["ls-remote", "--symref", "origin", "HEAD"],
                          **self._asking_origin(clone)).stdout
        for line in output.splitlines():
            if line.startswith("ref: refs/heads/") and line.endswith("\tHEAD"):
                name = line[len("ref: refs/heads/"):-len("\tHEAD")]
                if is_safe_branch_name(name):
                    return name
        raise GitError("could not tell the remote's default branch")

    def default_head(self, folder: str) -> str:
        """The newest commit of the default branch of the person's repo in `folder`, asked with one call and with
        nothing fetched."""
        if not self.builds_on_origin(folder):
            sha = self.ref_sha(folder, "refs/heads/" + self.local_default_branch(folder))
        else:
            lines = [line.split("\t") for line in self._main(folder, ["ls-remote", "origin", "HEAD"]).stdout.splitlines()]
            sha = next((line[0] for line in lines if len(line) == 2 and line[1] == "HEAD"), None)
        if not SHA_PATTERN.match(str(sha)):
            raise GitError("could not tell where the default branch is")
        return str(sha)

    def local_default_branch(self, clone: str) -> str:
        """The one origin was last seen to have, else a usual name, else the branch that is checked out."""
        head = self._main(clone, ["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], check=False).stdout.strip()
        current = self._main(clone, ["symbolic-ref", "--quiet", "HEAD"], check=False).stdout.strip()
        for ref in ("refs/heads/" + head[len("refs/remotes/origin/"):], "refs/heads/main", "refs/heads/master", current):
            name = ref[len("refs/heads/"):]
            if is_safe_branch_name(name) and self.ref_sha(clone, ref):
                return name
        raise GitError("the repo has no commit yet on a branch with a plain name")

    def ref_sha(self, clone: str, ref: str) -> Optional[str]:
        sha = self._main(clone, ["rev-parse", "--verify", "--quiet", ref + "^{commit}"], check=False).stdout.strip()
        return sha if SHA_PATTERN.match(sha) else None

    def remote_branch_sha(self, clone: str, branch: str) -> str:
        """Asked of the remote, not read from refs/remotes, which a run at work in this clone can move: a setup
        command, outside the sandbox, starts from it. The commit is in the clone."""
        if not is_safe_branch_name(branch):
            raise ValueError("unsafe branch name")
        ref = "refs/heads/" + branch
        if not self.builds_on_origin(clone):
            person = self._person_of(clone)
            sha = self.ref_sha(person or clone, ref)
            if sha is None:
                raise GitError("the repo has no branch %s" % branch)
            if person is not None and not self.has_commit(clone, sha):
                self.fetch(clone)
            return sha
        asking = self._asking_origin(clone)
        for fetched_again in (False, True):
            lines = [line.split("\t") for line in self.run(self.main_git_dir(clone), clone, ["ls-remote", "origin", ref],
                                                           **asking).stdout.splitlines()]
            sha = next((line[0] for line in lines if len(line) == 2 and line[1] == ref), "")
            if not SHA_PATTERN.match(sha):
                raise GitError("origin has no branch %s" % branch)
            if self.has_commit(clone, sha):
                return sha
            if not fetched_again:
                self.fetch(clone)  # the branch moved since the caller's fetch
        raise GitError("the clone does not have origin's %s" % branch)

    # --- the worker's own clone of a repo in the person's folders -------------------------

    def make_clone(self, person: str, target: str, whole: bool, timeout: float) -> None:
        """A clone at `target` of the repo in the folder `person`, which is only read. Its refs/remotes/origin/ are
        GitHub's branches, or the person's own when the repo is not on GitHub.

        What GitHub gave the person already is taken from there, and nothing else is: commits they have not
        published, and what they stashed, would otherwise end up in the clones that runs work in. `whole` is false
        when the person's own has part of its history missing, so that all of it has to come from GitHub."""
        on_github, there = self.builds_on_origin(person), self.main_git_dir(person)
        parent = os.path.dirname(target)
        os.makedirs(parent, mode=0o700, exist_ok=True)
        folder = tempfile.mkdtemp(prefix=UNFINISHED, dir=parent)
        git_dir = os.path.join(folder, ".git")

        def fetch(args: Sequence[str], **how: Any) -> None:
            self.run(git_dir, folder, ["fetch", "--quiet", "--no-write-fetch-head", "--no-auto-gc"] + list(args), **how)
        try:
            # Made by hand: `git init` would copy the person's template, with its hooks.
            os.makedirs(os.path.join(git_dir, "objects"), mode=0o700)
            os.mkdir(os.path.join(git_dir, "refs"))
            with open(os.path.join(git_dir, "HEAD"), "w") as handle:
                handle.write("ref: refs/heads/main\n")
            self._write_clone_config(person, os.path.join(git_dir, "config"), on_github)
            if not on_github:
                fetch(["--", there, "+refs/heads/*:refs/remotes/origin/*", "+refs/tags/*:refs/tags/*"], isolated=True,
                      timeout=timeout)
                default = self.local_default_branch(person)
            else:
                if whole:
                    try:
                        fetch(["--no-tags", "--", there, "+refs/remotes/origin/*:refs/remotes/origin/*",
                               "^refs/remotes/origin/HEAD"], isolated=True, timeout=timeout)
                    except GitError:
                        pass  # odd, and no loss: GitHub has it all
                if not self.run(git_dir, folder, ["for-each-ref", "--count=1", "refs/remotes/origin/"]).stdout:
                    fetch(["origin"], isolated=True, connection=self._connection(person, with_origin=False), timeout=timeout)
                default = self._main(person, ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"],
                                     check=False).stdout.strip()[len("origin/"):]
            if is_safe_branch_name(default):  # for reading what is here when GitHub does not answer
                self.run(git_dir, folder, ["symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/" + default])
            os.rename(folder, target)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def refresh_clone_config(self, person: str, clone: str) -> None:
        """The person may have changed how their folder reaches origin since the clone was made."""
        config = os.path.join(self.main_git_dir(clone), "config")
        unfinished = config + UNFINISHED
        with self.changing(clone):
            try:
                self._write_clone_config(person, unfinished, self.builds_on_origin(person))
                os.replace(unfinished, config)
            finally:
                if os.path.lexists(unfinished):
                    os.unlink(unfinished)

    def _write_clone_config(self, person: str, target: str, on_github: bool) -> None:
        entries = [("core.repositoryformatversion", "0"), ("core.bare", "false"), ("core.logallrefupdates", "true"),
                   # A kept result is read together with the commit it was built on, however old that is and
                   # wherever the branch has gone since.
                   ("gc.pruneExpire", "never")]
        for entry in self._config_file(os.path.join(self.main_git_dir(person), "config"), ["--null", "--list"]).split("\0"):
            key, newline, value = entry.partition("\n")
            address = key.rpartition(".")[0]
            if _FOLDER_CONFIG.match(key) and _without_credentials(address[4:]) == address[4:]:
                entries.append((key, value if newline else "true"))
        if on_github:
            entries += [("remote.origin.url", _without_credentials(self.origin_url(person) or "")),
                        ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")]
        _write_config(target, entries)

    # --- reading a repo that is not the worker's (SPEC, Scouts): nothing here writes or fetches ---

    def own_config(self, folder: str) -> List[Tuple[str, str]]:
        """What this repo's own config file says, without the person's."""
        listed = self._config_file(os.path.join(self.main_git_dir(folder), "config"), ["--null", "--list"]).split("\0")
        return [entry.partition("\n")[::2] for entry in listed if entry]

    def holds_private_copy(self, folder: str) -> bool:
        """Whether any ref of this repo has the marker of a private copy (docs/public-and-private.md) in it."""
        listed = self._main(folder, ["log", "--all", "-1", "--format=%H", "--", PRIVATE_COPY_MARKER], check=False)
        return bool(listed.stdout.strip())

    def has_submodules(self, folder: str, sha: str) -> bool:
        return any(line.startswith(GITLINK_MODE + " ")
                   for line in self._main(folder, ["ls-tree", "-r", "--full-tree", sha]).stdout.splitlines())

    def config_values(self, clone: str, key: str) -> List[str]:
        """Every value of a key as this repo sees it, its own config and the user's."""
        completed = self._main(clone, ["config", "--get-all", key], check=False)
        return [line for line in completed.stdout.splitlines() if line] if completed.returncode == 0 else []

    def commits_since(self, clone: str, since: float) -> List[Tuple[int, str, str]]:
        """(author time, name, email) of each commit on a local or origin branch since then."""
        output = self._main(clone, ["log", "--branches", "--remotes=origin", "--since=@%d" % since,
                                    "--no-show-signature", "--format=%at%x09%an%x09%ae"]).stdout
        rows = [line.split("\t") for line in output.splitlines()]
        return [(int(row[0]), row[1], row[2]) for row in rows if len(row) == 3 and row[0].isdigit()]

    def local_default_sha(self, clone: str) -> str:
        """The default branch as this repo last saw it, without asking the remote; else HEAD."""
        for name in ("refs/remotes/origin/HEAD", "refs/remotes/origin/main", "refs/remotes/origin/master", "HEAD"):
            completed = self._main(clone, ["rev-parse", "--verify", "--quiet", name + "^{commit}"], check=False)
            if completed.returncode == 0 and SHA_PATTERN.match(completed.stdout.strip()):
                return completed.stdout.strip()
        raise GitError("the repo has no commit")

    def tree_files(self, clone: str, sha: str) -> List[Tuple[str, int, str]]:
        """(path, size, blob) of each plain file in a commit: no links, no submodules."""
        if not SHA_PATTERN.match(str(sha)):
            raise ValueError("not a commit")
        files = []
        for entry in self._main(clone, ["ls-tree", "-r", "-z", "-l", sha]).stdout.split("\0"):
            facts, tab, path = entry.partition("\t")
            fields = facts.split()
            if tab and len(fields) == 4 and fields[0] in ("100644", "100755") and fields[3].isdigit():
                files.append((path, int(fields[3]), fields[2]))
        return files

    def commits_touching(self, clone: str, old: str, new: str, paths: Sequence[str],
                         maximum: int) -> List[Dict[str, str]]:
        """The latest commits in `new` and not in `old` that changed these files, newest first.
        Paths are taken literally: none can be a pattern."""
        if not SHA_PATTERN.match(str(old)) or not SHA_PATTERN.match(str(new)):
            raise ValueError("not a commit")
        output = self._main(clone, ["log", "--no-show-signature", "--max-count=%d" % maximum,
                                    "--format=%h%x09%cs%x09%s", "%s..%s" % (old, new), "--"]
                            + [":(top,literal)" + path for path in paths]).stdout
        rows = [line.split("\t", 2) for line in output.splitlines()]
        return [{"commit": row[0], "date": row[1], "subject": row[2][:200]} for row in rows if len(row) == 3]

    def blobs(self, clone: str, names: Sequence[str]) -> Iterator[bytes]:
        """The bytes of each blob, in order, straight from the object store: no filter, attribute
        or hook runs, and a missing object is an error rather than a fetch."""
        if not names:
            return
        argv = [self._git_bin, "--git-dir=" + self.main_git_dir(clone)] + HARDENING + ["cat-file", "--batch"]
        with tempfile.TemporaryFile() as wanted:
            wanted.write("".join(name + "\n" for name in names).encode("ascii"))
            wanted.seek(0)
            process = subprocess.Popen(argv, stdin=wanted, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       env=dict(self._environment, GIT_NO_LAZY_FETCH="1"))
            try:
                for name in names:
                    header = process.stdout.readline().split()
                    if len(header) != 3 or header[1] != b"blob":
                        raise GitError("git cat-file has no blob %s" % name)
                    data = process.stdout.read(int(header[2]))
                    process.stdout.read(1)
                    yield data
            finally:
                process.stdout.close()
                process.kill()
                process.wait()

    def shared_state_problem(self, clone: str) -> Optional[str]:
        """None when the clone's shared git dir holds nothing a run could have planted to
        steer the worker's git: replace refs (loose or packed), a graft file, an
        info/attributes, or an info/exclude with any pattern in it. Git's own template
        exclude file holds only comments."""
        main_git_dir = self.main_git_dir(clone)
        replaced = self._main(clone, ["for-each-ref", "--format=%(refname)", "refs/replace/"]).stdout.split()
        if replaced:
            return "the clone holds replace refs (%s)" % ", ".join(replaced[:3])
        info = os.path.join(main_git_dir, "info")
        for name in ("grafts", "attributes"):
            if os.path.lexists(os.path.join(info, name)):
                return "the clone holds info/%s" % name
        exclude = os.path.join(info, "exclude")
        if os.path.lexists(exclude):
            if not stat.S_ISREG(os.lstat(exclude).st_mode):
                return "the clone's info/exclude is not a regular file"
            try:
                lines = _read_text(exclude).splitlines()
            except OSError as error:
                return "the clone's info/exclude cannot be read: %s" % error.strerror
            if any(line.strip() and not line.lstrip().startswith("#") for line in lines):
                return "the clone's info/exclude holds patterns"
        return None

    def check_shared_state(self, clone: str) -> None:
        problem = self.shared_state_problem(clone)
        if problem:
            raise GitTampered(problem)

    # --- a clone of a run's own -------------------------------------------

    def own_clone(self, clone: str, target: str, identity: Optional[Dict[str, str]] = None) -> str:
        """A clone at `target` with everything origin had at the last fetch, sharing no file with `clone`.
        A run may write this one. Objects are copied copy-on-write where the disk can. Its commits are by
        `identity`: a session sees no global git config, and git would make a name up from the account's and
        the computer's."""
        main_git_dir = self.main_git_dir(clone)
        git_dir = os.path.join(target, ".git")
        with self.changing(clone):
            self.check_shared_state(clone)
            objects, config = os.path.join(main_git_dir, "objects"), os.path.join(main_git_dir, "config")
            if os.path.lexists(os.path.join(objects, "info", "alternates")) or os.path.islink(objects) \
                    or not stat.S_ISREG(os.lstat(config).st_mode):
                raise GitError("%s keeps its objects or its config elsewhere, so it cannot be copied" % clone)
            if os.path.lexists(target):
                shutil.rmtree(target)  # what a worker that died while copying left
            os.makedirs(git_dir, mode=0o700)
            try:
                copied = os.path.join(git_dir, "objects")
                platforms.copy_tree(objects, copied)
                self._write_own_config(config, os.path.join(git_dir, "config"), identity)
                if os.path.isfile(os.path.join(main_git_dir, "shallow")):
                    shutil.copyfile(os.path.join(main_git_dir, "shallow"), os.path.join(git_dir, "shallow"))
                listed = self._main(clone, ["for-each-ref", "--format=%(objectname) %(refname) %(symref)",
                                            "refs/remotes/origin/", "refs/tags/"]).stdout.splitlines()
                # A symbolic ref (origin/HEAD) has a third word. The next fetch does not need it.
                refs = [line.split() for line in listed]
                with open(os.path.join(git_dir, "packed-refs"), "w", encoding="utf-8", errors="surrogateescape") as handle:
                    handle.writelines("%s %s\n" % (ref[0], ref[1]) for ref in refs if len(ref) == 2)
                os.mkdir(os.path.join(git_dir, "refs"))
                with open(os.path.join(git_dir, "HEAD"), "w") as handle:
                    handle.write("ref: refs/heads/main\n")
            except BaseException as error:
                shutil.rmtree(target, ignore_errors=True)
                if isinstance(error, (OSError, shutil.Error)):
                    raise GitError("could not copy %s: %s" % (clone, error))
                raise
        return target

    def _write_own_config(self, source: str, target: str, identity: Optional[Dict[str, str]]) -> None:
        """The config of a run's own clone, which the run can read: what git needs to work there, and nothing
        that could hold a secret."""
        entries = []
        for entry in self._config_file(source, ["--null", "--list"]).split("\0"):
            key, newline, value = entry.partition("\n")
            if key.lower().startswith("filter."):
                raise GitError("%s defines a git filter (%s), and a run cannot use one" % (source, key))
            if key and _KEPT_CONFIG.match(key):
                name = key.rpartition(".")[0]
                if name.lower().startswith("url.") and _without_credentials(name[4:]) != name[4:]:
                    continue
                entries.append((key, _without_credentials(value) if newline else "true"))
        entries += [("user." + key, value) for key, value in sorted((identity or {}).items())]
        entries.append(("user.useConfigOnly", "true"))
        _write_config(target, entries)

    def _config_file(self, path: str, args: Sequence[str]) -> str:
        try:
            done = subprocess.run([self._git_bin, "config", "--file", path] + list(args), cwd="/", text=True,
                                  stdin=subprocess.DEVNULL, capture_output=True, env=self._isolated_environment,
                                  timeout=self._timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitError("could not run git: %s" % error)
        if done.returncode != 0:
            raise GitError("git could not read or write %s: %s" % (path, done.stderr.strip()[-500:]))
        return done.stdout

    def create_worktree(self, clone: str, path: str, branch: str, start_sha: str) -> WorktreeRecord:
        if not JOB_BRANCH_PATTERN.match(branch) or not SHA_PATTERN.match(start_sha):
            raise ValueError("not a job branch or not a commit")
        if not os.path.isabs(path) or os.path.lexists(path):
            raise GitError("worktree path %s is not absolute or already exists" % path)
        main_git_dir = self.main_git_dir(clone)
        self.check_shared_state(clone)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with self.changing(clone):
            self._main(clone, ["worktree", "add", "-b", branch, path, start_sha])
        # git names a worktree's admin dir after the path's last component; any other name
        # (a collision) means this is not the worktree we think it is.
        git_dir = os.path.join(main_git_dir, "worktrees", os.path.basename(path))
        pointer_path = os.path.join(path, ".git")
        try:
            pointer = _read_text(pointer_path)
            commondir = _read_text(os.path.join(git_dir, "commondir"))
            back_link = _read_text(os.path.join(git_dir, "gitdir")).strip()
        except OSError as error:
            raise GitError("the new worktree is not laid out as expected: %s" % error)
        if not pointer.startswith("gitdir: ") or os.path.realpath(pointer[len("gitdir: "):].strip()) != git_dir:
            raise GitError("the new worktree points at another git dir")
        if os.path.realpath(back_link) != os.path.realpath(pointer_path):
            raise GitError("the worktree's git dir belongs to another path")
        return WorktreeRecord(path=path, git_dir=git_dir, clone=clone, main_git_dir=main_git_dir,
                              branch=branch, pointer=pointer, commondir=commondir)

    def check_filters(self, record: WorktreeRecord) -> None:
        # Isolated git ignores global/system filters. Local ones would still process untrusted
        # .gitattributes on checkout, add or status. Never run them for a graph candidate.
        found = self._in(record, ["config", "--name-only", "--get-regexp", "^filter[.]"], check=False)
        if found.returncode != 1:
            raise GitTampered("unsafe or unreadable repository filter configuration")

    def merge_base(self, git_dir: str, first: str, second: str) -> Optional[str]:
        sha = self.run(git_dir, git_dir, ["merge-base", first, second], check=False, isolated=True).stdout.strip()
        return sha if SHA_PATTERN.match(sha) else None

    def is_ancestor(self, git_dir: str, older: str, newer: str) -> bool:
        return self.run(git_dir, git_dir, ["merge-base", "--is-ancestor", older, newer], check=False,
                        isolated=True).returncode == 0

    def create_detached_worktree(self, clone: str, path: str, sha: str) -> WorktreeRecord:
        """A worktree at `sha` with no branch: another held repo, for a research run to read. Its git dir is
        found from the new pointer and checked both ways, as above."""
        if not SHA_PATTERN.match(sha):
            raise ValueError("not a commit")
        if not os.path.isabs(path) or os.path.lexists(path):
            raise GitError("worktree path %s is not absolute or already exists" % path)
        main_git_dir = self.main_git_dir(clone)
        self.check_shared_state(clone)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with self.changing(clone):
            self.run(main_git_dir, clone, ["worktree", "add", "--detach", path, sha], isolated=True)
        pointer_path = os.path.join(path, ".git")
        try:
            pointer = _read_text(pointer_path)
            if not pointer.startswith("gitdir: "):
                raise GitError("the new worktree has no git dir pointer")
            git_dir = os.path.realpath(pointer[len("gitdir: "):].strip())
            if not _is_inside(git_dir, os.path.join(main_git_dir, "worktrees")):
                raise GitError("the new worktree points at another git dir")
            commondir = _read_text(os.path.join(git_dir, "commondir"))
            back_link = _read_text(os.path.join(git_dir, "gitdir")).strip()
        except OSError as error:
            raise GitError("the new worktree is not laid out as expected: %s" % error)
        if os.path.realpath(back_link) != os.path.realpath(pointer_path):
            raise GitError("the worktree's git dir belongs to another path")
        return WorktreeRecord(path=path, git_dir=git_dir, clone=clone, main_git_dir=main_git_dir,
                              branch="", pointer=pointer, commondir=commondir)

    # --- inside a worktree --------------------------------------------------------------

    def checkout_detached(self, record: WorktreeRecord, sha: str) -> None:
        if not SHA_PATTERN.fullmatch(sha):
            raise ValueError("not a commit")
        self._in(record, ["checkout", "--quiet", "--detach", sha])

    def put_back(self, record: WorktreeRecord, sha: str) -> None:
        """The worktree and its branch at `sha`, with nothing else in it but ignored files."""
        if not SHA_PATTERN.fullmatch(sha):
            raise ValueError("not a commit")
        self._in(record, ["reset", "--quiet", "--hard", sha])
        if record.branch:  # the agent may have left it on another
            self._in(record, ["checkout", "--quiet", "--force", "-B", record.branch, sha])
        self._in(record, ["clean", "--quiet", "-ffd"])

    def unmerged_paths(self, record: WorktreeRecord) -> bool:
        return bool(self._in(record, ["ls-files", "--unmerged", "-z"]).stdout)

    def begin_merge(self, record: WorktreeRecord, sha: str) -> List[str]:
        """Start merging `sha` and leave it uncommitted. Returns the files in conflict, whose
        marks are left in the files for the session. `commit_all` ends the merge."""
        if not SHA_PATTERN.fullmatch(sha):
            raise ValueError("not a commit")
        tried = self._in(record, ["merge", "--quiet", "--no-commit", "--no-ff", sha], check=False,
                         extra_config=COMBINED_COMMIT_IDENTITY)
        output = self._in(record, ["diff", "--name-only", "--diff-filter=U", "-z"]).stdout
        conflicts = sorted(name for name in output.split("\x00") if name)
        if tried.returncode != 0 and not conflicts:
            raise GitError("git merge failed (%d): %s" % (tried.returncode, (tried.stderr or tried.stdout).strip()[-500:]))
        return conflicts

    def differing_paths(self, record: WorktreeRecord, first: str, second: str) -> List[str]:
        """Every path whose content differs between two commits."""
        if not SHA_PATTERN.fullmatch(first) or not SHA_PATTERN.fullmatch(second):
            raise ValueError("not a commit")
        output = self._in(record, ["diff", "--name-only", "--no-renames", "-z", first, second]).stdout
        return [path for path in output.split("\x00") if path]

    def pointer_problem(self, record: WorktreeRecord) -> Optional[str]:
        """None when the worktree's .git file and its git dir's commondir are exactly as
        recorded at creation; otherwise what is wrong."""
        pointer_path = os.path.join(record.path, ".git")
        try:
            mode = os.lstat(pointer_path).st_mode
        except OSError:
            return "the .git pointer is missing"
        if not stat.S_ISREG(mode):
            return "the .git pointer is not a regular file"
        try:
            if _read_text(pointer_path) != record.pointer:
                return "the .git pointer changed"
            git_dir_mode = os.lstat(record.git_dir).st_mode
            if not stat.S_ISDIR(git_dir_mode):
                return "the worktree's git dir is not a plain directory"
            if _read_text(os.path.join(record.git_dir, "commondir")) != record.commondir:
                return "the worktree's commondir changed"
        except OSError as error:
            return "the worktree's git files cannot be read: %s" % error.strerror
        return None

    def _in(self, record: WorktreeRecord, args: Sequence[str], check: bool = True,
            extra_config: Sequence[str] = (), isolated: bool = True) -> subprocess.CompletedProcess:
        return self.run(record.git_dir, record.path, args, check=check, extra_config=extra_config,
                        isolated=isolated)

    def worktree_problem(self, record: WorktreeRecord) -> Optional[str]:
        """None when nothing in the worktree could make the worker's git start a child git
        in a repo the run made: no `.git` entry below the top (any letter case, symlinks not
        followed) and no gitlink in the index or in HEAD. Call it before status, add or commit."""
        walk_errors = []
        for directory, directories, files in os.walk(record.path, followlinks=False, onerror=walk_errors.append):
            for name in directories + files:
                if name.lower() == ".git" and directory != record.path:
                    return "the worktree holds a nested git repository at %s" % os.path.relpath(
                        os.path.join(directory, name), record.path)
            if directory == record.path:
                directories[:] = [name for name in directories if name != ".git"]
        if walk_errors:
            return "part of the worktree cannot be read: %s" % walk_errors[0]
        for where, args in (("the index", ["ls-files", "--stage", "-z"]),
                            ("HEAD", ["ls-tree", "-r", "-z", "HEAD"])):
            for entry in self._in(record, args).stdout.split("\x00"):
                if entry.startswith(GITLINK_MODE + " "):
                    return "%s holds a submodule entry (gitlink) at %s" % (where, entry.split("\t", 1)[-1])
        return None

    def is_dirty(self, record: WorktreeRecord) -> bool:
        output = self._in(record, ["status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=all",
                                   "-z"]).stdout
        return bool(output.strip("\x00").strip())

    def has_tracked_changes(self, record: WorktreeRecord) -> bool:
        """Whether a file that git follows differs from HEAD. What a build left beside them does not count."""
        output = self._in(record, ["status", "--porcelain=v1", "--untracked-files=no", "--ignore-submodules=all", "-z"]).stdout
        return bool(output.strip("\x00").strip())

    def tracked_files(self, record: WorktreeRecord) -> List[str]:
        """Every path of the commit that is checked out."""
        output = self._in(record, ["ls-tree", "-r", "--name-only", "-z", "HEAD"]).stdout
        return [path for path in output.split("\x00") if path]

    # --- what is about to leave -------------------------------------------------

    def _objects(self, record: WorktreeRecord, names: Sequence[str]) -> Iterator[Tuple[str, bytes]]:
        """(type, content) of each object, in order. Raw contents: no filter or driver runs."""
        argv = [self._git_bin, "--git-dir=" + record.git_dir] + HARDENING + ["cat-file", "--batch"]
        try:
            done = subprocess.run(argv, input="".join(name + "\n" for name in names).encode(), capture_output=True,
                                  env=self._isolated_environment, timeout=self._timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitError("git cat-file could not run: %s" % type(error).__name__)
        if done.returncode != 0:
            raise GitError("git cat-file failed (%d)" % done.returncode)
        data, position = done.stdout, 0
        for name in names:
            end = data.index(b"\n", position)
            header = data[position:end].split()
            if len(header) != 3:
                raise GitError("git has no object %s" % name)
            size = int(header[2])
            yield header[1].decode(), data[end + 1:end + 1 + size]
            position = end + 1 + size + 1

    def outgoing_texts(self, record: WorktreeRecord, head_sha: str, known: Sequence[str]) -> Iterator[Tuple[str, str]]:
        """(where, text) of everything a push of `head_sha` would send that `known` commits do not
        have: each version of each file, its name, and each commit message. That includes what a
        later commit took out again."""
        if not all(SHA_PATTERN.match(sha) for sha in [head_sha] + list(known)):
            raise ValueError("not a commit")
        lines = self._in(record, ["rev-list", "--objects", head_sha, "--not"] + list(known)).stdout.splitlines()
        entries = [line.partition(" ")[::2] for line in lines]
        entries = [(sha, path) for sha, path in entries if SHA_PATTERN.match(sha)]
        for (sha, path), (kind, content) in zip(entries, self._objects(record, [sha for sha, _ in entries])):
            text = content.decode("utf-8", errors="replace")
            if kind == "commit":
                yield "a commit message", text.partition("\n\n")[2]
            elif kind == "blob":
                yield path, path + "\n" + text

    def texts_at(self, record: WorktreeRecord, sha: str) -> Iterator[str]:
        """Every file of a commit GitHub already has."""
        if not SHA_PATTERN.match(sha):
            raise ValueError("not a commit")
        entries = [entry.partition("\t")[0].split() for entry in
                   self._in(record, ["ls-tree", "-r", "-z", sha]).stdout.split("\x00") if entry]
        for _, content in self._objects(record, sorted({entry[2] for entry in entries if entry[1] == "blob"})):
            yield content.decode("utf-8", errors="replace")

    def commit_all(self, record: WorktreeRecord, message: str, author_name: str, author_email: str) -> str:
        self._in(record, ["add", "-A"])
        identity = ["user.name=" + author_name, "user.email=" + author_email, "commit.gpgsign=false"]
        self._in(record, ["commit", "--no-verify", "-m", message], extra_config=identity)
        return self.head_sha(record)

    def head_sha(self, record: WorktreeRecord) -> str:
        sha = self._in(record, ["rev-parse", "--verify", "HEAD^{commit}"]).stdout.strip()
        if not SHA_PATTERN.match(sha):
            raise GitError("HEAD is not a commit")
        return sha

    def first_bytes(self, git_dir: str, args: Sequence[str], maximum: int) -> Tuple[bytes, bool]:
        """(the first `maximum` bytes git prints, whether there was more), for output that need not be UTF-8."""
        argv = [self._git_bin, "--git-dir=" + git_dir] + HARDENING + ["-c", ISOLATED_CONFIG[0]] + list(args)
        with tempfile.TemporaryFile() as problem:
            try:
                process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=problem,
                                           env=self._isolated_environment)
            except OSError as error:
                raise GitError("could not run git: %s" % error)
            stuck = threading.Timer(self._timeout, process.kill)
            stuck.start()
            try:
                data = process.stdout.read(maximum + 1)
            finally:
                process.stdout.close()  # git ends by itself when nobody reads on
                code = process.wait()
                stuck.cancel()
            if len(data) <= maximum and code != 0:
                problem.seek(0)
                raise GitError("git %s failed (%d): %s" % (args[0], code, problem.read().decode("utf-8", "replace").strip()[-500:]))
        return data[:maximum], len(data) > maximum

    def push(self, copy: str, source_sha: str, branch: str, remote: str, clone: str) -> None:
        """One exact commit to refs/heads/<branch> on `remote`: origin, or the GitHub URL of a fork. Never
        forced: a non-fast-forward fails. Only worker/delivery.py calls this, for a result that was accepted, from a
        copy that no agent has touched and in the way the person's own clone reaches GitHub."""
        if not JOB_BRANCH_PATTERN.match(branch):
            raise ValueError("not a job branch")
        if not SHA_PATTERN.match(source_sha) or (remote != "origin" and not remote.startswith(_GITHUB_PUSH_PREFIXES)):
            raise ValueError("not a commit, or not origin or a GitHub URL")
        args = ["push", "--porcelain", "--no-verify", "--no-follow-tags", remote, source_sha + ":refs/heads/" + branch]
        connection = self._connection(clone)

        def once() -> None:
            completed = self.run(copy, copy, args, check=False, isolated=True, connection=connection)
            if completed.returncode == 0:
                return
            output = (completed.stdout + "\n" + completed.stderr).strip()
            if "[rejected]" in output or "non-fast-forward" in output or "fetch first" in output:
                raise PushRejected(output[-500:])
            raise GitError("git push failed (%d): %s" % (completed.returncode, output[-500:]))
        # The same commit to the same branch, so a push that landed without an answer is simply up to date.
        again.trying(once, (GitError,), self.retry_waits,
                     passing=lambda error: not isinstance(error, PushRejected) and again.is_passing(error))

    def _connection(self, clone: str, with_origin: bool = True) -> Dict[str, str]:
        """How the person's own clone reaches origin, with what their git config adds for that folder: addresses,
        credential helper, ssh. In the environment and not in arguments, which every account here can list.
        `with_origin` is false for a repo that has its own `origin`, which would get a second address."""
        listed = self._main(clone, ["config", "--null", "--list"]).stdout.split("\0")
        wanted = [entry.partition("\n")[::2] for entry in listed if entry.lower().startswith(_CONNECTION_PREFIXES)
                  and (with_origin or not entry.lower().startswith("remote.origin."))]
        environment = {"GIT_CONFIG_COUNT": str(len(wanted))}
        for number, (key, value) in enumerate(wanted):
            environment["GIT_CONFIG_KEY_%d" % number], environment["GIT_CONFIG_VALUE_%d" % number] = key, value
        return environment

    # --- cleanup ------------------------------------------------------------------------

    def remove_worktree(self, record: WorktreeRecord, worktrees_dir: str) -> None:
        """Remove the worktree, its admin dir and its local branch. Only ever inside
        `worktrees_dir`."""
        if not _is_inside(record.path, worktrees_dir):
            raise GitError("refusing to remove %s: it is not inside %s" % (record.path, worktrees_dir))
        with self.changing(record.clone):
            if os.path.lexists(record.path):
                removed = self._main(record.clone, ["worktree", "remove", "--force", "--force", record.path], check=False)
                if removed.returncode != 0 and os.path.lexists(record.path):
                    shutil.rmtree(record.path)
            self._main(record.clone, ["worktree", "prune"], check=False)
            if JOB_BRANCH_PATTERN.match(record.branch):
                self._main(record.clone, ["branch", "-D", record.branch], check=False)
