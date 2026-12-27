"""Nothing a run copied from the owner's notes goes to GitHub.

The worker pushes before anyone reviews, so it compares what is about to leave with what the job's
sessions read there. This catches copied words. It does not catch a note put in other words.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, NamedTuple, Sequence, Set, Tuple

from .notes_server import texts
from .run_folder import RunFolder

_WORD = re.compile(r"\w+")
Texts = Sequence[Tuple[str, str]]


class Leak(NamedTuple):
    places: List[Tuple[str, str]]  # (what would have left, the note its words are from)
    unrecorded: int  # lookups with no recorded answer: what they gave cannot be compared


def _runs(text: str, length: int) -> Iterator[Tuple[str, ...]]:
    words = [word.lower() for word in _WORD.findall(text)]
    return (tuple(words[start:start + length]) for start in range(len(words) - length + 1))


def copied_from(notes: Texts, outgoing: Texts, already_there: Iterable[str], length: int) -> List[Tuple[str, str]]:
    """(place, note) for each outgoing text that has `length` words in a row from a note, leaving
    out words that were already there. `already_there` is only read when something matched."""
    sources: Dict[Tuple[str, ...], str] = {}
    for note, text in notes:
        for run in _runs(text, length):
            sources.setdefault(run, note)
    matched: List[Tuple[str, Set[Tuple[str, ...]]]] = []
    for place, text in outgoing:
        runs = {run for run in _runs(text, length) if run in sources}
        if runs:
            matched.append((place, runs))
    suspects = set().union(*(runs for _, runs in matched)) if matched else set()
    if suspects:
        for text in already_there:
            suspects.difference_update(_runs(text, length))
            if not suspects:
                break
    return sorted({(place, sources[run]) for place, runs in matched for run in runs & suspects})


def what_the_job_read(folder: RunFolder) -> Tuple[List[Tuple[str, str]], int]:
    """Every text any session of this job got from the notes server, in any round. Each step of a
    graph has a folder inside the job's."""
    notes: List[Tuple[str, str]] = []
    unrecorded = 0
    for path in sorted(Path(folder.path).rglob(RunFolder.NOTES_FILE)):
        asked, answered = set(), set()
        for record in RunFolder(path.parent).notes_records():
            key = (record.get("session_id"), record.get("tool_use_id"))
            if record.get("event") == "answered":
                answered.add(key)
                notes += texts(record.get("response"), str(record.get("tool_name")))
            else:
                asked.add(key)
        unrecorded += len(asked - answered)
    return notes, unrecorded


def find(git: Any, folder: RunFolder, record: Any, head_sha: str, known: Sequence[str], said: Texts,
         job_words: Sequence[str], length: int) -> Leak:
    """`known` are commits GitHub already has. `said` is what the worker will post for the run."""
    notes, unrecorded = what_the_job_read(folder)
    if not notes:
        return Leak([], unrecorded)

    def already_there() -> Iterator[str]:
        yield from job_words
        for sha in known:
            yield from git.texts_at(record, sha)

    return Leak(copied_from(notes, list(git.outgoing_texts(record, head_sha, known)) + list(said),
                            already_there(), length), unrecorded)
