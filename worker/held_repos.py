"""The repos this machine can work in (SPEC, The worker): what discovery finds in the code folders, by name, and the
worker's own clone of each.

The person's folder is read and never changed. All work starts from a clone of the worker's own, made the first
time a repo is needed and thrown away when it has not been needed for a while. Only `delivery.py` writes into the
person's folder, and only the branch of a result that they accepted.

Looking takes a git call or two for each repo that changed and none for the others, in a thread of its own, so that
many repos cost a poll nothing.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

from . import discovery
from .config import MachineConfig, WorkerConfig
from .discovery import Found
from .git_workspace import UNFINISHED, Git, GitError
from .slugs import github_slug_from_url, is_local, local_slug, same_slug

log = logging.getLogger("lightkeeper.worker")
_THROWN_AWAY = ".old-"
SECONDS_PER_DAY = 86400


class Held(NamedTuple):
    slug: str
    path: str  # the person's folder
    whole: bool


class Needed(NamedTuple):
    """What the runs that are not over yet stand on."""
    repos: Set[str]   # their names, in lower case
    clones: Set[str]


class HeldRepos:
    def __init__(self, config: WorkerConfig, machine: MachineConfig, machine_name: str, state_dir: str, git: Git,
                 record: Callable[..., None] = lambda kind, job_id, **detail: None):
        self._limits = config["discovery"]
        self._words = config["repo_problems"]
        self._machine = machine
        self._roots = config["folders"] if machine.folders is None else machine.folders
        self._machine_name = machine_name
        self._state_dir = state_dir
        self._git = git
        self._record = record
        self._folder = os.path.realpath(machine.repos_dir)
        self._names_file = os.path.join(state_dir, "repo-names.json")
        self._looking = threading.RLock()
        self._looked = False
        self._seen: Dict[str, Tuple[Any, Found]] = {}
        self._configured: Dict[str, Any] = {}  # clone: the config it was given last, by its stamp
        # Both replaced whole, so that whoever reads one sees one look.
        self._held: Dict[str, Held] = {}
        self._facts: List[Dict[str, Any]] = []

    # --- what is here ---------------------------------------------------------------------

    def slugs(self) -> List[str]:
        """The repos that work can be done in, for the service. It refuses a machine that names more than the most."""
        self._look_first()
        return sorted(held.slug for held in self._held.values())[: self._limits["repos_max"]]

    def facts(self) -> List[Dict[str, Any]]:
        """Every repo found, with why no job runs in it when none can: nothing is left out without a word."""
        self._look_first()
        return [dict(fact) for fact in self._facts]

    def spelled(self, slug: Any) -> Optional[str]:
        """The name as it is written here, for one in any case. None when this machine does not hold it."""
        held = self._find(slug)
        return held.slug if held else None

    def slug_at(self, path: str) -> Optional[str]:
        self._look_first()
        path = os.path.realpath(path)
        return next((held.slug for held in self._held.values() if held.path == path), None)

    def folder(self, slug: Any) -> str:
        """The person's own folder of a repo. To be read only, but for the branch of an accepted result."""
        held = self._find(slug)
        if held is None:
            raise GitError(self._words["not_held"].format(repo=slug))
        return held.path

    def folders(self) -> Dict[str, str]:
        self._look_first()
        return {held.slug: held.path for held in self._held.values()}

    def is_still_there(self, slug: Any) -> bool:
        """Asked before something is done with a repo: its folder may have been moved, or given another origin,
        since the last look. If so this looks again, and finds it where it is now."""
        for looked_again in (False, True):
            held = self._find(slug)
            if held is not None and self._is(held):
                return True
            if not looked_again:
                self.look()
        return False

    def _is(self, held: Held) -> bool:
        try:
            origin = github_slug_from_url(self._git.origin_url(held.path))
        except GitError:
            return False
        return is_local(held.slug) or same_slug(origin, held.slug)

    def _find(self, slug: Any) -> Optional[Held]:
        self._look_first()
        return self._held.get(slug.lower()) if isinstance(slug, str) else None

    # --- looking --------------------------------------------------------------------------

    def start(self, stopping: threading.Event) -> None:
        threading.Thread(target=self._keep_looking, args=(stopping,), daemon=True, name="repos").start()

    def _keep_looking(self, stopping: threading.Event) -> None:
        while not stopping.is_set():
            try:
                self.look()
                self.throw_away_unused()
            except Exception:  # noqa: BLE001 - one odd folder must not end the thread
                log.exception("could not look through the code folders")
            stopping.wait(self._limits["look_seconds"])

    def _look_first(self) -> None:
        if not self._looked:
            with self._looking:
                if not self._looked:
                    self.look()

    def look(self) -> None:
        """Go through the code folders again."""
        with self._looking:
            if not self._looked:
                self._drop_leftovers()
            held: Dict[str, Held] = {}
            facts = []
            seen: Dict[str, Tuple[Any, Found]] = {}
            names = self._read_names()
            for path in discovery.repo_folders(self._roots, self._machine.skip, self._limits):
                seen[path] = self._described(path)
                found = seen[path][1]
                slug = found.github or self._name_of(path, names)
                problem = found.problem
                if self._holds_settings(path):
                    problem = self._words["settings"]
                elif problem is None and slug.lower() in held:
                    problem = self._words["same_repo"].format(path=held[slug.lower()].path)
                elif problem is None and len(held) >= self._limits["repos_max"]:
                    problem = self._words["too_many"].format(count=self._limits["repos_max"])
                if problem is None:
                    held[slug.lower()] = Held(slug, path, found.whole)
                facts.append({"repo": slug, "path": path, "problem": problem})
            self._keep_old_names(held, names)
            self._write_names(names)
            self._git.made_for = {self._place(slug): one.path for slug, one in held.items()}
            self._held, self._facts, self._seen, self._looked = held, facts[: self._limits["repos_max"]], seen, True

    def _described(self, path: str) -> Tuple[Any, Found]:
        now, before = discovery.stamp(path), self._seen.get(path)
        if before is not None and before[0] == now:
            return before
        return now, discovery.describe(path, self._git, self._words)

    def _holds_settings(self, path: str) -> bool:
        """The settings may hold commands that run outside the sandbox. No agent gets to propose changes to them."""
        settings = self._machine.settings_folder
        return settings is not None and os.path.commonpath([path, os.path.realpath(settings)]) == path

    # --- names of repos that are not on GitHub ---------------------------------------------

    def _read_names(self) -> Dict[str, str]:
        """{folder: name}. A name is given once and kept, because jobs carry it."""
        try:
            with open(self._names_file, encoding="utf-8") as handle:
                names = json.load(handle)
        except (OSError, ValueError):
            return {}
        return {path: name for path, name in names.items() if is_local(name)} if isinstance(names, dict) else {}

    def _name_of(self, path: str, names: Dict[str, str]) -> str:
        if path not in names:
            folder = os.path.basename(path)
            # A folder that was moved keeps its name. The old place is then empty.
            moved = next((old for old in names if os.path.basename(old) == folder and not os.path.lexists(old)), None)
            names[path] = names.pop(moved) if moved else local_slug(self._machine_name, folder, names.values())
        return names[path]

    def _write_names(self, names: Dict[str, str]) -> None:
        if names == self._read_names():
            return
        unfinished = self._names_file + ".tmp"
        with open(unfinished, "w", encoding="utf-8") as handle:
            json.dump(names, handle, indent=2, sort_keys=True)
        os.replace(unfinished, self._names_file)

    def _keep_old_names(self, held: Dict[str, Held], names: Dict[str, str]) -> None:
        """A repo that was given a GitHub origin goes by its name there. Under the old one it stays reachable for as
        long as a job that began under it is not over: its result could not be accepted otherwise."""
        now_on_github = [one for one in list(held.values()) if not is_local(one.slug) and one.path in names]
        needed = self.needed() if now_on_github else None
        for one in now_on_github:
            old = names[one.path]
            if needed is None or old.lower() in needed.repos:
                held[old.lower()] = Held(old, one.path, one.whole)
            else:
                del names[one.path]

    def renamed(self) -> Dict[str, str]:
        """{old name: the name on GitHub} of those."""
        by_path = {one.path: one.slug for one in self._held.values() if not is_local(one.slug)}
        return {one.slug: by_path[one.path] for one in self._held.values() if is_local(one.slug) and one.path in by_path}

    # --- the worker's own clones ----------------------------------------------------------

    def _place(self, slug: str) -> str:
        return os.path.join(self._folder, *slug.lower().split("/"))

    def is_cloned(self, slug: str) -> bool:
        return discovery.is_repo(self._place(slug))

    def last_used(self, slug: str) -> float:
        try:
            return os.stat(self._place(slug)).st_mtime
        except OSError:
            return 0.0

    def clone(self, slug: Any) -> str:
        """The worker's own clone, made now if there is none. What is in it is as old as its last fetch."""
        held = self._find(slug)
        if held is None:
            raise GitError(self._words["not_held"].format(repo=slug))
        place = self._place(held.slug)
        with self._git.changing(place):
            configured = (held.path, discovery.stamp(held.path)[0])
            if not discovery.is_repo(place):
                self._git.make_clone(held.path, place, held.whole, self._limits["clone_timeout_seconds"])
                self._record("worker.clone_made", None, repo=held.slug, clone=place, made_from=held.path)
            elif self._configured.get(place) != configured:
                self._git.refresh_clone_config(held.path, place)
            self._configured[place] = configured
            os.utime(place)
        return place

    def _clones(self) -> Iterator[Tuple[str, str]]:
        """(its repo's name in lower case, its place)"""
        for owner in _names_in(self._folder):
            for name in _names_in(os.path.join(self._folder, owner)):
                if not name.startswith((UNFINISHED, _THROWN_AWAY)):
                    yield "%s/%s" % (owner, name), os.path.join(self._folder, owner, name)

    def needed(self) -> Optional[Needed]:
        """What the runs here still stand on. A result that nobody has accepted yet is only here, and is read
        together with the commits in the clone. None when a run cannot say: then nothing may go."""
        repos, clones = set(), set()
        runs = os.path.join(self._state_dir, "runs")
        for name in _names_in(runs):
            try:
                with open(os.path.join(runs, name, "run.json"), encoding="utf-8") as handle:
                    meta = json.load(handle)
                if meta.get("cleaned_at") or not (meta.get("worktree_record") or meta.get("results")):
                    continue  # over, or a session that only read a copy
                repos.add(str(meta.get("repo")).lower())
                for record in [meta.get("worktree_record")] + (meta.get("reading_records") or []):
                    if record:
                        clones.add(os.path.realpath(record["clone"]))
            except FileNotFoundError:
                continue  # it never came to a session
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                log.warning("no clone is thrown away, because the run %s cannot be read: %s", name, error)
                return None
        return Needed(repos, clones)

    def throw_away_unused(self) -> List[str]:
        """Clones that nothing has used for `clone_unused_days`. The next job in such a repo makes a new one."""
        before = time.time() - self._limits["clone_unused_days"] * SECONDS_PER_DAY
        old = [(slug, place) for slug, place in self._clones() if self.last_used(slug) < before]
        needed = self.needed() if old else None
        gone = []
        for slug, place in old if needed else []:
            if slug in needed.repos or place in needed.clones:
                continue
            with self._git.changing(place):
                # Somebody may have taken it up since, and a worktree in it is somebody's work whatever is written.
                if self.last_used(slug) >= before or self._has_worktrees(place):
                    continue
                aside = tempfile.mkdtemp(prefix=_THROWN_AWAY, dir=os.path.dirname(place))
                os.rename(place, os.path.join(aside, "clone"))
                self._configured.pop(place, None)
            shutil.rmtree(aside, ignore_errors=True)
            self._record("worker.clone_removed", None, repo=slug, clone=place, days=self._limits["clone_unused_days"])
            gone.append(slug)
        return gone

    def _has_worktrees(self, place: str) -> bool:
        if not discovery.is_repo(place):
            return False
        git_dir = os.path.join(place, ".git")
        self._git.run(git_dir, place, ["worktree", "prune"], check=False)
        return bool(_names_in(os.path.join(git_dir, "worktrees")))

    def _drop_leftovers(self) -> None:
        """What a worker that was killed left half made or half thrown away. There is one worker for each folder."""
        for owner in _names_in(self._folder):
            for name in _names_in(os.path.join(self._folder, owner)):
                if name.startswith((UNFINISHED, _THROWN_AWAY)):
                    shutil.rmtree(os.path.join(self._folder, owner, name), ignore_errors=True)


def _names_in(folder: str) -> List[str]:
    try:
        return sorted(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return []


def named_in(text: str, slugs: List[str]) -> List[str]:
    """The repos a text names, as whole words."""
    return [slug for slug in slugs if re.search(r"(?<![\w./-])%s(?![\w/-])" % re.escape(slug), text, re.IGNORECASE)]
