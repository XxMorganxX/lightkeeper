"""A run's folder under the worker's state dir: `runs/<job id>-<attempt>/`.

It holds what the worker and the hook share about one attempt: `run.json` (the job, the
worktree record, the current round), the generated settings, `policy.json` (the rules in force,
which the hook decides by), each round's prompt, result, stderr and exit code (`turn-<round>.*`),
and `hook-events.jsonl`, which the hook appends to and the worker reads to decide a round's
outcome. Runs are denied any access to the state dir, so nothing here can be forged by the agent.
"""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import json_lines


# What the hook needs of run.json. Without one of them it refuses every call.
HOOK_META_KEYS = ("job_id", "round", "kind", "worktree", "read_roots", "notes", "outbox_path")


def run_folder_name(job_id: str, attempt: int) -> str:
    return "%s-%d" % (job_id, attempt)


def _write_private(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(str(temporary), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(str(temporary), str(path))


class RunFolder:
    NOTES_FILE = "notes.jsonl"

    def __init__(self, path: Any):
        self.path = Path(path)

    @classmethod
    def for_job(cls, state_dir: Any, job_id: str, attempt: int) -> "RunFolder":
        return cls(Path(state_dir) / "runs" / run_folder_name(job_id, attempt))

    @property
    def meta_path(self) -> Path:
        return self.path / "run.json"

    @property
    def settings_path(self) -> Path:
        return self.path / "settings.json"

    @property
    def policy_path(self) -> Path:
        return self.path / "policy.json"

    @property
    def hook_events_path(self) -> Path:
        return self.path / "hook-events.jsonl"

    @property
    def hook_errors_path(self) -> Path:
        return self.path / "hook-errors.log"

    def turn_path(self, round_number: int, suffix: str) -> Path:
        return self.path / ("turn-%d.%s" % (round_number, suffix))

    def create(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True, mode=0o700)

    def exists(self) -> bool:
        return self.meta_path.is_file()

    def read_meta(self) -> Dict[str, Any]:
        with open(str(self.meta_path)) as handle:
            meta = json.load(handle)
        if not isinstance(meta, dict):
            raise ValueError("run.json is not an object")
        return meta

    def write_meta(self, meta: Dict[str, Any]) -> None:
        _write_private(self.meta_path, (json.dumps(meta, indent=2) + "\n").encode("utf-8"))

    def update_meta(self, **changes: Any) -> Dict[str, Any]:
        meta = self.read_meta()
        meta.update(changes)
        self.write_meta(meta)
        return meta

    def write_json(self, path: Path, value: Any) -> None:
        self.write_text(path, json.dumps(value, indent=2) + "\n")

    def read_policy(self) -> Dict[str, Any]:
        with open(str(self.policy_path), encoding="utf-8") as handle:
            policy = json.load(handle)
        if not isinstance(policy, dict):
            raise ValueError("policy.json is not an object")
        return policy

    def write_text(self, path: Path, text: str) -> None:
        _write_private(path, json_lines.to_bytes(text))

    def append_hook_record(self, record: Dict[str, Any]) -> None:
        self._append(self.hook_events_path, record)

    def append_notes_record(self, record: Dict[str, Any]) -> None:
        self._append(self.path / self.NOTES_FILE, record)

    def _append(self, path: Path, record: Dict[str, Any]) -> None:
        line = json_lines.to_bytes(json_lines.line(record))
        lock = os.open(str(self.path / "hook-events.lock"), os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            descriptor = os.open(str(path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
            try:
                while line:  # a whole note can take more than one write
                    line = line[os.write(descriptor, line):]
            finally:
                os.close(descriptor)
        finally:
            os.close(lock)

    def hook_records(self, round_number: Optional[int] = None) -> List[Dict[str, Any]]:
        """Records in the order they were written, optionally of one round only."""
        return self._records(self.hook_events_path, round_number)

    def notes_records(self) -> List[Dict[str, Any]]:
        return self._records(self.path / self.NOTES_FILE)

    @staticmethod
    def _records(path: Path, round_number: Optional[int] = None) -> List[Dict[str, Any]]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return []
        records = []
        for line in json_lines.lines(text):
            try:
                record = json.loads(line)
            except ValueError:
                continue  # a torn line must not hide the records around it
            if not isinstance(record, dict):
                continue
            if round_number is None or record.get("round") == round_number:
                records.append(record)
        return records

    def log_hook_error(self, message: str) -> None:
        try:
            descriptor = os.open(str(self.hook_errors_path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
            try:
                os.write(descriptor, (message.rstrip() + "\n").encode("utf-8", errors="replace"))
            finally:
                os.close(descriptor)
        except OSError:
            pass
