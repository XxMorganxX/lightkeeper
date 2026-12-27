"""The local outbox: every worker and hook event is written here first and sent when the
service answers (SPEC, Machines).

Both the worker and the hook processes append, so every read-modify-write of the file
happens under one flock. The HTTP call itself happens outside the lock (a hook must never
wait on the network to append), so a flush removes events by id, keeping anything that was
appended meanwhile. An event leaves only once the service answered for it: accepted and
duplicate are done, rejected moves to the dead-letter file, and no answer leaves it here.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import json_lines

DONE_STATUSES = ("accepted", "duplicate")


def new_event(kind: str, job_id: Optional[str], summary: str = "", detail: Optional[Dict[str, Any]] = None,
              now: Optional[float] = None) -> Dict[str, Any]:
    """The id is made once, here, so a resend after a lost answer is a duplicate, not a copy."""
    return {
        "id": "ev_" + uuid.uuid4().hex,
        "ts": round(time.time() if now is None else now, 3),
        "job_id": job_id,
        "kind": kind,
        "summary": summary,
        "detail": detail or {},
    }


class FlushResult:
    def __init__(self):
        self.sent = 0
        self.accepted = 0
        self.duplicate = 0
        self.rejected = 0
        self.error: Optional[str] = None


def _open_private(path: Path, flags: int) -> int:
    return os.open(str(path), flags | os.O_CREAT, 0o600)


class Outbox:
    def __init__(self, path: Any):
        self.path = Path(path)
        self.dead_letter_path = self.path.with_name(self.path.stem + "-dead" + self.path.suffix)
        self._lock_path = self.path.with_name(self.path.name + ".lock")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = _open_private(self._lock_path, os.O_WRONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)  # closing releases the lock

    @staticmethod
    def _append_lines(path: Path, lines: List[str]) -> None:
        if not lines:
            return
        descriptor = _open_private(path, os.O_WRONLY | os.O_APPEND)
        try:
            os.write(descriptor, json_lines.to_bytes("".join(lines)))
        finally:
            os.close(descriptor)

    def append(self, event: Dict[str, Any]) -> None:
        line = json_lines.line(event)
        with self._locked():
            self._append_lines(self.path, [line])

    def record(self, kind: str, job_id: Optional[str], summary: str = "",
               detail: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        event = new_event(kind, job_id, summary, detail)
        self.append(event)
        return event

    def _read_lines(self) -> List[str]:
        try:
            with open(str(self.path), encoding="utf-8", errors="replace", newline="\n") as handle:
                return json_lines.lines(handle.read())
        except FileNotFoundError:
            return []

    @staticmethod
    def _parse(lines: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
        events, torn = [], []
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError:
                torn.append(line)
                continue
            if isinstance(event, dict) and isinstance(event.get("id"), str):
                events.append(event)
            else:
                torn.append(line)
        return events, torn

    def pending(self) -> List[Dict[str, Any]]:
        with self._locked():
            return self._parse(self._read_lines())[0]

    def _settle(self, done_ids: set, rejected: Dict[str, str], move_torn: bool) -> None:
        """Rewrite the outbox without the answered events, under the lock."""
        with self._locked():
            events, torn = self._parse(self._read_lines())
            keep, dead = [], []
            for event in events:
                if event["id"] in done_ids:
                    continue
                line = json_lines.line(event)
                if event["id"] in rejected:
                    dead.append(json.dumps({"event": event, "reason": rejected[event["id"]],
                                            "dead_at": round(time.time(), 3)}, ensure_ascii=False) + "\n")
                else:
                    keep.append(line)
            if move_torn:
                dead += [json.dumps({"line": line, "reason": "not a readable event"}, ensure_ascii=False) + "\n"
                         for line in torn]
            else:
                keep += [line + "\n" for line in torn]
            self._append_lines(self.dead_letter_path, dead)
            temporary = self.path.with_name(self.path.name + ".tmp")
            descriptor = _open_private(temporary, os.O_WRONLY | os.O_TRUNC)
            try:
                os.write(descriptor, json_lines.to_bytes("".join(keep)))
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.replace(str(temporary), str(self.path))

    def flush(self, client: Any, batch_size: int) -> FlushResult:
        """Send what is in the outbox now, in batches. Events appended during the flush wait
        for the next one, so a flush always ends."""
        result = FlushResult()
        with self._locked():
            snapshot, torn = self._parse(self._read_lines())
        if torn:
            self._settle(set(), {}, move_torn=True)
        for start in range(0, len(snapshot), batch_size):
            batch = snapshot[start:start + batch_size]
            try:
                answer = client.post_events(batch)
            except Exception as error:  # noqa: BLE001 - any failed call leaves the events
                result.error = str(error)
                return result
            result.sent += len(batch)
            sent_ids = {event["id"] for event in batch}
            done_ids, rejected = set(), {}
            for item in (answer or {}).get("results", []) if isinstance(answer, dict) else []:
                if not isinstance(item, dict) or item.get("id") not in sent_ids:
                    continue
                if item.get("status") in DONE_STATUSES:
                    done_ids.add(item["id"])
                    if item["status"] == "accepted":
                        result.accepted += 1
                    else:
                        result.duplicate += 1
                elif item.get("status") == "rejected":
                    rejected[item["id"]] = str(item.get("reason") or "rejected")
                    result.rejected += 1
            if done_ids or rejected:
                self._settle(done_ids, rejected, move_torn=False)
        return result
