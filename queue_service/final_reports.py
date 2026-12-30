"""Private durable answers and sealed assessments. All writes use the job transaction."""
import base64
import binascii
import hashlib
import json

from .errors import ServiceError
from .research import canonical_json, sha256_of

SCHEMA = """
CREATE TABLE IF NOT EXISTS answer_chunks (
 job_id TEXT, attempt INTEGER, round INTEGER, seq INTEGER, offset INTEGER,
 session_id TEXT, sha256 TEXT, total INTEGER, data BLOB,
 PRIMARY KEY(job_id,attempt,round,seq,offset));
CREATE TABLE IF NOT EXISTS final_answers (
 job_id TEXT, attempt INTEGER, round INTEGER, seq INTEGER,
 session_id TEXT, sha256 TEXT, body BLOB,
 PRIMARY KEY(job_id,attempt,round,seq));
CREATE TABLE IF NOT EXISTS recovered_answers (
 job_id TEXT, attempt INTEGER, round INTEGER, seq INTEGER,
 session_id TEXT, sha256 TEXT, body BLOB, report_digest TEXT, recovered_at REAL,
 PRIMARY KEY(job_id,attempt,round,seq));
CREATE TABLE IF NOT EXISTS final_reports (
 job_id TEXT, attempt INTEGER, round INTEGER, recorded_at REAL,
 digest TEXT UNIQUE, body TEXT, request_digest TEXT,
 PRIMARY KEY(job_id,attempt,round));
"""
for table in ("final_answers", "final_reports", "recovered_answers"):
    for op in ("UPDATE", "DELETE"):
        SCHEMA += f"""CREATE TRIGGER IF NOT EXISTS {table}_no_{op}
        BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT, 'sealed record'); END;
        """

KEY = "job_id=? AND attempt=? AND round=?"


def identity(job):
    return job["id"], job["attempt"], job["round"]


def require_round(job, body):
    if any(type(body.get(k)) is not int or body[k] != job[k] for k in ("attempt", "round")):
        raise ServiceError(409, "stale_run")


def recover(db, caller, job_id, seq, body, limit, now):
    """A delayed upload can supplement the sealed record, never certify it."""
    key = (job_id, body.get("attempt"), body.get("round"))
    if any(type(k) is not int for k in key[1:]):
        raise ServiceError(409, "stale_run")
    row = db.execute("SELECT body,digest FROM final_reports WHERE " + KEY, key).fetchone()
    if not row:
        raise ServiceError(409, "stale_run")
    report = json.loads(row["body"])
    if report["machine"] != caller.machine:
        raise ServiceError(403, "not_job_owner")
    if seq == 0 and "steps" not in report:
        session = report.get("session_id")
    else:
        stream = db.execute("SELECT session_id FROM graph_streams WHERE " + KEY + " AND seq=?", (*key, seq)).fetchone()
        session = stream[0] if stream else None
    if not session or session != body.get("session_id"):
        raise ServiceError(409, "session_mismatch")
    if any(a["seq"] == seq and a["capture"] == "complete" for a in report["answers"]):
        raise ServiceError(409, "answer_conflict")
    return upload(db, dict(report, id=job_id), seq, body, limit, (row["digest"], now))


def upload(db, job, seq, b, limit, supplement=None):
    require_round(job, b)
    key = (*identity(job), seq)
    offset, total = b.get("offset"), b.get("total")
    try:
        data = base64.b64decode(b["data"], validate=True)
    except (KeyError, ValueError, TypeError, binascii.Error):
        raise ServiceError(400, "bad_chunk")
    if (not data or type(offset) is not int or type(total) is not int or offset < 0
            or offset + len(data) > total or total > limit or not isinstance(b.get("sha256"), str)):
        raise ServiceError(400, "bad_chunk")
    where = KEY + " AND seq=?"
    table = "recovered_answers" if supplement else "final_answers"
    prior = db.execute("SELECT * FROM " + table + " WHERE " + where, key).fetchone()
    meta = (b["session_id"], b["sha256"], total)
    if prior:
        raw = prior["body"]
        if (prior["session_id"], prior["sha256"], len(raw)) != meta or raw[offset:offset+len(data)] != data:
            raise ServiceError(409, "answer_conflict")
        return {"stored": True, "offset": len(raw)}
    last = db.execute("SELECT * FROM answer_chunks WHERE " + where + " ORDER BY offset DESC LIMIT 1", key).fetchone()
    position = last["offset"] + len(last["data"]) if last else 0
    if last and (last["session_id"], last["sha256"], last["total"]) != meta:
        raise ServiceError(409, "answer_conflict")
    if position != offset:
        old = db.execute("SELECT data FROM answer_chunks WHERE " + where + " AND offset=?", (*key, offset)).fetchone()
        if not old or old[0] != data:
            raise ServiceError(409, "answer_offset", {"offset": position})
        return {"stored": False, "offset": position}
    db.execute("INSERT INTO answer_chunks VALUES(?,?,?,?,?,?,?,?,?)", (*key, offset, *meta, data))
    position += len(data)
    if position == total:
        raw = b"".join(r[0] for r in db.execute("SELECT data FROM answer_chunks WHERE " + where + " ORDER BY offset", key))
        if hashlib.sha256(raw).hexdigest() != b["sha256"]:
            raise ServiceError(400, "answer_digest")
        try:
            answer = json.loads(raw.decode("utf-8"))
            if not isinstance(answer, dict):
                raise ValueError()
            canonical_json(answer).encode()
        except (ValueError, UnicodeError, RecursionError):
            raise ServiceError(400, "invalid_answer")
        if supplement:
            db.execute("INSERT INTO recovered_answers VALUES(?,?,?,?,?,?,?,?,?)", (*key, *meta[:2], raw, *supplement))
        else:
            db.execute("INSERT INTO final_answers VALUES(?,?,?,?,?,?,?)", (*key, *meta[:2], raw))
        db.execute("DELETE FROM answer_chunks WHERE " + where, key)
    return {"stored": position == total, "offset": position}


def seal(db, job, now, outcome, note=None, run=None, request=None, **extra):
    key = identity(job)
    answers = []
    capture = "missing"
    for r in db.execute("SELECT * FROM final_answers WHERE " + KEY + " ORDER BY seq", key):
        answer = json.loads(r["body"])
        state = ("complete" if answer.get("structured_output") or str(answer.get("result") or "").strip()
                 else "fallback" if answer.get("fallback") else "missing")
        if state == "complete" or capture == "missing":
            capture = state
        answers.append(dict(seq=r["seq"], session_id=r["session_id"], sha256=r["sha256"],
                            size=len(r["body"]), capture=state))
    run = run or {}
    if capture == "missing" and run.get("final_response"):
        capture = "fallback"
    health = outcome if outcome in ("cancelled", "interrupted", "failed") else "finished"
    if run.get("failure_mode") == "timed_out":
        health = "timed_out"
    if job["graph_version"] and "steps" not in extra:
        from . import execution_graph, finalize
        steps = execution_graph.history(db, job)
        extra.update(steps=steps, task_result="unknown", gaps=finalize.gaps_of(steps, execution_graph.GAP_CHARS))
    if job["preflight"]:
        from .preflight import state
        extra["preflight"] = state(job)
    report = dict(version=1, capture_error=(request or {}).get("capture_error"), job_id=key[0], attempt=key[1], round=key[2], recorded_at=now,
                  machine=job["machine"], session_id=job["session_id"], kind=job["kind"] or "code", outcome=outcome,
                  health=health, capture=capture, note=note, run=run, answers=answers,
                  pr_url=job["pr_url"], head_sha=job["head_sha"], **extra)
    digest = sha256_of(report)
    db.execute("INSERT INTO final_reports VALUES(?,?,?,?,?,?,?)",
               (*key, now, digest, canonical_json(report), sha256_of(request) if request else None))
    return digest


def evidence(db, job):
    """(row, body) of the sealed report that vouches for the job's commit: the newest round of this attempt that made
    it. A later round that failed or was stopped takes nothing away from it. Without one, this round's report, if any."""
    for row in db.execute("SELECT * FROM final_reports WHERE job_id=? AND attempt=? AND round<=? ORDER BY round DESC", identity(job)):
        body = json.loads(row["body"])
        if body["outcome"] == "ready" and body["head_sha"] == job["head_sha"]:
            return row, body
    row = db.execute("SELECT * FROM final_reports WHERE " + KEY, identity(job)).fetchone()
    return row, json.loads(row["body"]) if row else None


def read(db, job_id, attempt=None, round_number=None):
    if attempt is None:
        reports = []
        for r in db.execute("SELECT * FROM final_reports WHERE job_id=? ORDER BY attempt DESC, round DESC", (job_id,)):
            body = json.loads(r["body"])
            reports.append(dict(digest=r["digest"], **{k: body.get(k) for k in (
                "attempt", "round", "recorded_at", "capture", "health", "outcome", "task_result", "head_sha")}))
        return {"reports": reports}
    key = (job_id, attempt, round_number)
    row = db.execute("SELECT * FROM final_reports WHERE " + KEY, key).fetchone()
    if not row:
        raise ServiceError(404, "report_not_found")
    body = json.loads(row["body"])
    for answer in body["answers"]:
        raw = db.execute("SELECT body FROM final_answers WHERE " + KEY + " AND seq=?", (*key, answer["seq"])).fetchone()
        original = json.loads(raw[0])
        answer.update({k: original.get(k) for k in ("structured_output", "result", "fallback")})
    supplements = []
    for item in db.execute("SELECT * FROM recovered_answers WHERE " + KEY + " ORDER BY seq", key):
        original = json.loads(item["body"])
        supplements.append(dict(seq=item["seq"], report_digest=item["report_digest"], sha256=item["sha256"],
                                recovered_at=item["recovered_at"], answer=original))
    return {"report": body, "digest": row["digest"], "supplements": supplements}
