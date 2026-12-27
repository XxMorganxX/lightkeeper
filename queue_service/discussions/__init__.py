"""Discussions (SPEC, Discussions): the owner talks a task, a job or a project through with a read-only
Claude session, and picks which details the coding agent is given. This file is the module's face to the
platform; the rules are in service.py."""
from queue_service.discussions import order, schema
from queue_service.modules import Module


def _service():
    from queue_service.discussions.routes import DiscussionRoutes
    return DiscussionRoutes


# No machine is ever busy with a turn: it runs beside whatever else the machine does.
MODULE = Module(name="discussions", path="/v1/discussions", ref_prefix=schema.REF_PREFIX, schema=schema.SCHEMA,
                run_machines=lambda connection, now: [], run_subject=schema.run_subject, describe=schema.describe,
                service=_service, order_field="details", order_part=order.take, holds_job=order.being_discussed)
