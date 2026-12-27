"""Task Lake (SPEC, Task Lake): the brain dumps, which are what the owner said or typed in one go, the ideas in
it, and what each
came to. This file is the module's face to the platform; the rules are in service.py."""
from queue_service.task_lake import schema
from queue_service.modules import Module


def _service():
    from queue_service.task_lake.routes import TaskLakeRoutes
    return TaskLakeRoutes


MODULE = Module(name="task_lake", path="/v1/task_lake", ref_prefix=schema.REF_PREFIX, schema=schema.SCHEMA,
                run_machines=schema.run_machines, run_subject=schema.run_subject, describe=schema.describe,
                service=_service, decided_text=schema.decided_text, restore=schema.restore,
                failures=schema.failures, sent_by=schema.sent_by)
