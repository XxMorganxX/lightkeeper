"""What a session learned (SPEC, Learnings): asked for beside its answer, taken out of it, and sent on.

Every session that answers in a form is asked the same way, whatever it is for. The field is taken out before
anything else sees the answer, so no check, report or pull request ever has it. The first look at a job is not
asked: its words are fixed. Nothing here can fail a run. A learning the service cannot take now waits in a
file; one it refuses is dropped, and the trace says so.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .claude_runner import TurnRequest, TurnResult
from .run_folder import RunFolder
from .service_client import ServiceClient, ServiceError, ServiceUnreachable

log = logging.getLogger("lightkeeper.worker")
FIELD = "learnings"


def _clean(value: Any, shape: Dict[str, Any]) -> Optional[str]:
    """The text as the service takes it, or None."""
    if not isinstance(value, str):
        return None
    if "enum" in shape:
        return value if value in shape["enum"] else None
    # A lone half of a character cannot be sent, and a control character is no part of a sentence.
    text = value.encode("utf-8", "replace").decode("utf-8")
    text = " ".join("".join(char if char.isprintable() else " " for char in text).split())
    return text[: shape["maxLength"]].strip() or None


class Learnings:
    def __init__(self, state_dir: Any, client: ServiceClient, settings: Dict[str, Any], record: Callable[..., None]):
        self.settings = settings
        self._folder = RunFolder(Path(state_dir) / "pending-learnings")
        self._client = client
        self._record = record
        self._sending = threading.Lock()

    def ask(self, request: TurnRequest) -> None:
        """Adds the field and its words to a turn that answers in a form. A form that has the field already is
        one whose own instructions ask for it: the look back at the end of a run."""
        if (not self.settings["collect"] or request.json_schema is None or request.system_prompt is not None
                or FIELD in (request.json_schema.get("properties") or {})):
            return
        form = copy.deepcopy(request.json_schema)
        form["properties"][FIELD] = self.settings["schema"]
        form["required"] = list(form.get("required") or []) + [FIELD]
        request.json_schema = form
        request.append_system_prompt = "\n\n".join(
            part for part in (request.append_system_prompt, self.settings["prompt"]) if part)

    def take(self, turn: TurnResult, run_id: str, session_id: str, round_number: int, step: str,
             repo: Optional[str] = None) -> List[Dict[str, str]]:
        """Takes the field out of the answer, and keeps what is in it until the service has it. Returns it."""
        answer = (turn.result or {}).get("structured_output")
        if not isinstance(answer, dict) or FIELD not in answer:
            return []
        learnings = self._usable(answer.pop(FIELD))
        if not learnings:
            return []
        # Made from the turn, so that a turn read again after a restart is not counted twice.
        name = "ls_" + hashlib.sha256(("%s\0%s\0%d" % (run_id, session_id, round_number)).encode("utf-8")).hexdigest()[:24]
        try:
            self._folder.create()
            self._folder.write_text(self._folder.path / (name + ".json"), json.dumps(
                {"id": name, "run_id": run_id, "session_id": session_id, "step": step, "repo": repo, "learnings": learnings}))
        except OSError as error:
            log.warning("what %s learned could not be kept: %s", run_id, error)
        return learnings

    def _usable(self, given: Any) -> List[Dict[str, str]]:
        shape = self.settings["schema"]
        fields = shape["items"]["properties"]
        usable = []
        for entry in given if isinstance(given, list) else []:
            cleaned = {name: _clean(entry.get(name), rule) for name, rule in fields.items()} if isinstance(entry, dict) else {}
            if cleaned and None not in cleaned.values():
                usable.append(cleaned)
        return usable[: shape["maxItems"]]

    def flush(self) -> None:
        """Sends what waits. Another thread at it already is as good."""
        if not self._sending.acquire(blocking=False):
            return
        try:
            for path in sorted(self._folder.path.glob("ls_*.json")):
                if not self._send(path):
                    return
        finally:
            self._sending.release()

    def _send(self, path: Path) -> bool:
        """False when the service does not answer, and the rest can wait too."""
        run_id = None
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            run_id = body["run_id"]
            self._client.post_learnings(body)
        except ServiceUnreachable:
            return False
        except ServiceError as error:
            if error.transient:
                return False
            self._record("worker.error", run_id, step="learnings", reason=error.message or error.code)
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("%s cannot be read: %s", path.name, error)
        path.unlink()
        return True
