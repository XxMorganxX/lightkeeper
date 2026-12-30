"""Task sources: other software sends tasks here, and reads what became of them. This file is the module's face to
the platform. The rules for the callers are in service.py, and what the rest of the service asks is in board.py."""
from queue_service.modules import Module, Tasks
from queue_service.task_sources import board, follow_ups, schema


def _service():
    from queue_service.task_sources.routes import TaskSourceRoutes
    return TaskSourceRoutes


# Its refs start with the id of a source, and sources are rows, so it has no fixed prefix. It runs nothing.
MODULE = Module(name="task_sources", path="/v1/sources", ref_prefix=None, schema=schema.SCHEMA,
                run_machines=lambda connection, now: [], run_subject=lambda connection, run_id, machine: None,
                describe=board.describe, service=_service, decided_text=board.decided_text, restore=board.restore,
                holds_job=board.waits_for_you, sent_by=board.sent_by,
                tasks=Tasks(owns=board.owns, revision=board.revision, check=board.check_take_up,
                            approved=board.mark_approved, lapse=board.lapse_changed, finished=board.mark_finished, order=board.order_of,
                            known=board.known, waiting=board.waiting, open_in=board.open_in),
                propose=follow_ups.propose)
