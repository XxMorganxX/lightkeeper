"""What a research run may read besides its own worktree (SPEC, Research, plans and checks).

Notes: the job names paths; each is resolved inside `notes_root` from machine.json (only the owner
writes it), symlinks followed, and is taken only when it is a Markdown file under the size cap.
A taken note is copied into the reading folder, never linked, so the run reads a fixed copy and
nothing that leads back into the notes. Job values are untrusted: a path that resolves anywhere
else is refused with the reason, and the caller traces it.
"""

from __future__ import annotations

import os
import stat
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .config import WorkerConfig


def _inside(directory: str, path: str) -> bool:
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def resolve_note(notes_root: Optional[str], path: Any, config: WorkerConfig) -> Tuple[Optional[str], Optional[str]]:
    """(real path, None) for a note that may be copied, or (None, refusal key)."""
    if not notes_root:
        return None, "no_notes_root"
    if not isinstance(path, str) or not path or "\x00" in path:
        return None, "not_a_path"
    root = os.path.realpath(notes_root)
    resolved = os.path.realpath(os.path.join(root, path))
    if not _inside(root, resolved) or resolved == root:
        return None, "outside_root"
    try:
        status = os.stat(resolved)
    except OSError:
        return None, "not_found"
    if not stat.S_ISREG(status.st_mode):
        return None, "not_found"
    suffixes = [suffix.lower() for suffix in config["research_note_suffixes"]]
    if not any(resolved.lower().endswith(suffix) for suffix in suffixes):
        return None, "not_markdown"
    if status.st_size > config["research_note_max_bytes"]:
        return None, "too_large"
    return resolved, None


def copy_notes(notes_root: Optional[str], paths: Sequence[Any], notes_dir: str,
               config: WorkerConfig) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Copy each allowed note to `notes_dir/<n>-<file name>`, n counting from 1 in the job's
    order. Returns (copied, refused): copied entries name the file and the job's path, refused
    entries the job's path and the refusal key."""
    copied: List[Dict[str, Any]] = []
    refused: List[Dict[str, Any]] = []
    limit = config["research_note_max_bytes"]
    for number, path in enumerate(paths, start=1):
        real, reason = resolve_note(notes_root, path, config)
        shown = path if isinstance(path, str) else repr(path)
        if real is None:
            refused.append({"path": shown, "reason": reason})
            continue
        try:
            # O_NOFOLLOW: the file read is the one resolved above, not a link swapped in since.
            descriptor = os.open(real, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(descriptor, "rb") as handle:
                data = handle.read(limit + 1)
        except OSError:
            refused.append({"path": shown, "reason": "unreadable"})
            continue
        if len(data) > limit:
            refused.append({"path": shown, "reason": "too_large"})
            continue
        os.makedirs(notes_dir, mode=0o700, exist_ok=True)
        name = "%d-%s" % (number, os.path.basename(real))
        target = os.path.join(notes_dir, name)
        descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        copied.append({"file": name, "path": shown, "bytes": len(data)})
    return copied, refused


def reading_folder_name(job_id: str, attempt: int) -> str:
    return "%s-%d-reading" % (job_id, attempt)


def repo_folder_name(slug: str) -> str:
    owner, name = slug.split("/", 1)
    return "%s--%s" % (owner, name)
