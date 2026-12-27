"""What became of each task, for the source it came from. The private report is never serialized here."""
import json

from . import review_gate, run_outcomes
from .execution_graph import refs
from .states import LANDED


def projection(db, now, config):
    settings = config["run_outcomes"]
    tasks = []
    query = """SELECT j.*, f.digest AS report_id, f.body AS report_body FROM jobs j
               JOIN final_reports f ON j.id=f.job_id AND j.attempt=f.attempt AND j.round=f.round
               WHERE j.graph_version IS NOT NULL AND j.kind='code'
               ORDER BY j.updated_at DESC, j.rowid DESC LIMIT ?"""
    for row in db.execute(query, (settings["read_max"],)):
        report = json.loads(row["report_body"])
        summary = report["run"].get("final_response") if report["run"].get("final_response_source") == "answer" else ""
        active = [a for a in review_gate.actions(db, row)[1] if a["state"] in ("open", "acknowledged")]
        finished = review_gate.chosen_refs(db, row) if row["status"] in LANDED else ()
        for ref in refs(row):
            tasks.append(dict(ref=ref, repo=row["repo"], job_id=row["id"], attempt=row["attempt"], round=row["round"],
                              revision=report.get("source_keys", {}).get(ref), report_id=row["report_id"],
                              task_result=report.get("task_result", "unknown"), delivery=row["status"],
                              capture=report["capture"], closure="closed" if ref in finished else "open",
                              summary=(summary or "")[:settings["export_final_response_max"]],
                              open_actions=sum(a.get("ref") in (None, "", ref, row["id"]) for a in active)))
    return dict(contract="lk-task-results/1", generated_at=now,
                tasks=run_outcomes._redacted(tasks[:settings["read_max"]], settings["redacted"]))
