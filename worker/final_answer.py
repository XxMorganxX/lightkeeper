"""Private, restart-safe answer uploads. Never copy this data into trace events."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Optional

from .run_folder import RunFolder
from .service_client import ServiceError, ServiceUnreachable


def original(result: Optional[dict], fallback: Optional[str]) -> Optional[dict]:
    result = result or {}
    structured = result.get("structured_output")
    structured = structured if isinstance(structured, dict) else None
    text = result.get("result")
    text = text if isinstance(text, str) else None
    if structured or (text and text.strip()):
        fallback = None
    elif not fallback:
        return None
    return dict(structured_output=structured, result=text, fallback=fallback)


class AnswerSpool:
    def __init__(self, state_dir, client, chunk_bytes, record):
        self.folder = RunFolder(Path(state_dir) / "pending-answers")
        self.client = client
        self.chunk_bytes = chunk_bytes
        self.record = record

    def _path(self, job, seq):
        return self.folder.path / ("%s-%d-%d-%d.json" % (job["id"], job["attempt"], job["round"], seq))

    def retry(self, job, seq):
        path = self._path(job, seq)
        return self._send(path, json.loads(path.read_text(encoding="utf-8")))

    def capture(self, job: dict, seq: int, session_id: str, answer: Optional[dict]) -> str:
        if not answer:
            return "missing"
        self.folder.create()
        path = self._path(job, seq)
        item = dict(job_id=job["id"], attempt=job["attempt"], round=job["round"], seq=seq, session_id=session_id,
                    content=json.dumps(answer, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
        self.folder.write_text(path, json.dumps(item, ensure_ascii=False))
        return self._send(path, item)

    def pending(self, job_id="*"):
        return sorted(self.folder.path.glob(job_id + "-*.json"))

    def mark_refusal(self, job_id, body):
        pattern = "%s-%s-%s-*.refused" % (job_id, body.get("attempt"), body.get("round"))
        if any(self.folder.path.glob(pattern)):
            body["capture_error"] = "Private answer upload refused. Original retained on worker."

    def flush(self, at_work=()) -> bool:
        """`at_work`: jobs a lane has in hand, which sends their answers itself."""
        for path in self.pending():
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue  # its lane sent it since the list was made
            if item["job_id"] in at_work:
                continue
            try:
                self.client.renew(item["job_id"])
            except ServiceUnreachable:
                return False
            except ServiceError as error:
                if error.transient:
                    return False
                # Cancellation or reassignment may already have sealed a missing-answer report.
                item["recovery"] = True
            if self._send(path, item) == "pending":
                return False
        return True

    def _send(self, path: Path, item: Dict[str, Any]) -> str:
        raw = item["content"].encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        offset = 0
        while offset < len(raw):
            chunk = raw[offset:offset + self.chunk_bytes]
            body = dict(attempt=item["attempt"], round=item["round"], session_id=item["session_id"],
                        offset=offset, total=len(raw), sha256=digest, data=base64.b64encode(chunk).decode("ascii"))
            if item.get("recovery"):
                body["recovery"] = True
            try:
                receipt = self.client.put_answer(item["job_id"], item["seq"], body)
            except ServiceUnreachable:
                return "pending"
            except ServiceError as error:
                if error.transient:
                    return "pending"
                self.record("worker.error", item["job_id"], step="answer", seq=item["seq"], status=error.status,
                            attempt=item["attempt"], round=item["round"], reason="Private answer upload refused")
                path.rename(path.with_suffix(".refused"))
                return "refused"
            # A replay can acknowledge more bytes than this request contained.
            cursor = receipt.get("offset")
            if type(cursor) is not int or not offset < cursor <= len(raw):
                return "pending"
            if cursor == len(raw) and not receipt.get("stored"):
                return "pending"
            offset = cursor
        path.unlink()
        return "stored"
