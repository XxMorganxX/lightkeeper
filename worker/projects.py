"""Finds the projects on this machine for the project list (SPEC, Scouts): the
repos and documented folders inside its code folders, and the repos this worker holds.

Plain code reads names, dates, the README and the dependency files, and works out what each project
is. No model is asked, and nothing is decided here: the service lists what it is told, and only
the owner says which projects a scout may look at.
"""

from __future__ import annotations

import fnmatch
import os
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .config import WorkerConfig
from .git_workspace import Git, GitError
from .repos import github_slug_from_url
from .snapshot import looks_secret

SECONDS_PER_DAY = 86400
README = re.compile(r"readme(\.(md|markdown|txt|rst))?\Z", re.IGNORECASE)


def _plain(text: str) -> str:
    """A line of Markdown as the words a reader sees."""
    text = re.sub(r"<[^>]*>|!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\](\([^)]*\)|\[[^\]]*\])", r"\1", text)
    text = re.sub(r"[*`]|(?<!\w)_+|_+(?!\w)", "", text)
    return " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())


def read_readme(text: str, name_max: int, about_max: int) -> Tuple[Optional[str], Optional[str]]:
    """(title, first sentences) as the README gives them, each None when it has none."""
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)
    text = re.sub(r"<!--.*?-->|^```.*?^```", "", text, flags=re.DOTALL | re.MULTILINE)
    title, about = None, None
    for block in re.split(r"\n\s*\n|\n(?=#)|(?<=\n)(?=#)", text):
        lines = [line.strip() for line in block.strip().splitlines()]
        if lines and lines[0].startswith("#"):
            heading = _plain(lines[0].lstrip("#"))
            if title is None and lines[0].startswith("# ") and 0 < len(heading):
                title = heading
            lines = lines[1:]
        if not lines or re.match(r"[-+*>|]\s|[|>]|\d+\.\s", lines[0]):
            continue
        words = _plain(" ".join(lines))
        if len(words.split()) >= 4:
            about = re.sub(r":\Z", ".", words)
            break
    if title is not None and len(title) > name_max:
        title = re.split(r"\s[-–—:|]\s|:\s", title)[0]
        title = title if len(title) <= name_max else None
    if about is not None and len(about) > about_max:
        cut = about[:about_max]
        ends = [match.end() for match in re.finditer(r"[.!?](?=\s)", cut)]
        about = cut[:ends[-1]] if ends else cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return title, about


def _is_agentic(paths: Sequence[str], about: str, readme: str, packages: str, config: WorkerConfig) -> bool:
    """A guess from what a project says and uses. The app can correct it."""
    signs = config["project_agent_signs"]
    return (any(fnmatch.fnmatchcase(path.lower(), pattern) for path in paths for pattern in signs["paths"])
            or re.search(signs["words"], about, re.IGNORECASE) is not None
            or len(re.findall(signs["readme_words"], readme, re.IGNORECASE)) >= signs["readme_times"]
            or re.search(signs["packages"], packages, re.IGNORECASE) is not None)


def _describe(entry: Dict[str, Any], paths: Sequence[str], read: Callable[[List[str]], List[str]],
              config: WorkerConfig) -> None:
    """Fill in the name, what it is for and its kind, from its own files."""
    limits = config["project_limits"]
    paths = [path for path in paths if not looks_secret(path, config)]
    readme = [path for path in paths if README.match(path)][:1]
    manifests = [path for path in paths if path.count("/") <= 2 and "node_modules/" not in path
                 and any(fnmatch.fnmatchcase(os.path.basename(path).lower(), pattern)
                         for pattern in config["project_manifests"])][: limits["manifests"]]
    texts = read(readme + manifests)
    title, about = read_readme(texts[0], limits["name"], limits["about"]) if readme else (None, None)
    entry["name"] = title or entry["folder"]
    entry["about"] = about
    entry["kind"] = "agentic" if _is_agentic(paths, "%s %s" % (title or "", about or ""), texts[0] if readme else "",
                                             "\n".join(texts[len(readme):]), config) else "software"


def _from_repo(path: str, folder: str, repo: Optional[str], git: Git, config: WorkerConfig) -> Dict[str, Any]:
    """Read from the last commit, never from files being worked on."""
    names, emails = git.config_values(path, "user.name"), git.config_values(path, "user.email")
    commits = git.commits_since(path, time.time() - config["project_days"] * SECONDS_PER_DAY)
    entry = {"folder": folder, "repo": repo, "last_commit": max((stamp for stamp, _, _ in commits), default=None),
             "days": len({stamp // SECONDS_PER_DAY for stamp, name, email in commits if name in names or email in emails})}
    maximum = config["project_limits"]["file_bytes"]
    files = {name: blob for name, size, blob in git.tree_files(path, git.local_default_sha(path)) if size <= maximum}

    def read(wanted: List[str]) -> List[str]:
        return [data.decode("utf-8", errors="replace") for data in git.blobs(path, [files[name] for name in wanted])]
    _describe(entry, list(files), read, config)
    return entry


def _from_folder(path: str, folder: str, config: WorkerConfig) -> Optional[Dict[str, Any]]:
    """A folder that is no repo is a project when it has a README."""
    maximum = config["project_limits"]["file_bytes"]
    names = sorted(entry.name for entry in os.scandir(path) if entry.is_file(follow_symlinks=False)
                   and entry.stat(follow_symlinks=False).st_size <= maximum)
    if not any(README.match(name) for name in names):
        return None

    def read(wanted: List[str]) -> List[str]:
        texts = []
        for name in wanted:
            descriptor = os.open(os.path.join(path, name), os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "rb") as handle:
                texts.append(handle.read(maximum).decode("utf-8", errors="replace"))
        return texts
    entry = {"folder": folder, "repo": None, "last_commit": None, "days": 0}
    _describe(entry, names, read, config)
    return entry


def find_projects(roots: Sequence[str], held: Mapping[str, str], git: Git, config: WorkerConfig) -> List[Dict[str, Any]]:
    """Every project in `roots`, up to `scout_survey_depth` folders down, then each repo held here
    that is not among them. `held` has their folders by name. One that cannot be read is left out, not the
    end of the look."""
    skip = {name.lower() for name in config["scout_skip_folders"]}
    found: List[Dict[str, Any]] = []
    names = {path: slug for slug, path in held.items()}

    def take(make: Callable[[], Optional[Dict[str, Any]]]) -> None:
        try:
            entry = make()
        except (GitError, OSError, ValueError):
            return
        if entry is not None:
            found.append(entry)

    def look(directory: str, depth: int) -> None:
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            if entry.name.startswith(".") or entry.name.lower() in skip or not entry.is_dir(follow_symlinks=False):
                continue
            git_path = os.path.join(entry.path, ".git")
            if os.path.lexists(git_path):
                # A `.git` file is an extra worktree or a submodule: another project's.
                if os.path.isdir(git_path) and not os.path.islink(git_path):
                    take(lambda path=entry.path, name=entry.name: _from_repo(
                        path, name, names.get(path) or github_slug_from_url(git.origin_url(path)), git, config))
                continue
            take(lambda path=entry.path, name=entry.name: _from_folder(path, name, config))
            if depth > 1:
                look(entry.path, depth - 1)

    for root in roots:
        if not os.path.lexists(os.path.join(root, ".git")):  # a code folder that is a repo is among the held
            look(root, config["scout_survey_depth"])
    here = {(entry["repo"] or "").lower() for entry in found}
    for repo, folder in held.items():
        if repo.lower() not in here:
            take(lambda path=folder, slug=repo: _from_repo(path, slug.split("/")[-1], slug, git, config))
    return sorted(found, key=lambda entry: -(entry["last_commit"] or 0))[: config["scout_survey_max"]]
