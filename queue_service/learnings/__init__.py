"""Learnings (SPEC, Learnings): what agents propose to remember, in a queue the owner reads. No session is given
one. The owner may make a held job from one, which writes it into its repository's instruction file.
A pass with no tools may suggest which go together. This file is the module's face to the platform; the
rules are in service.py."""
from queue_service.learnings import schema
from queue_service.modules import Module


def _service():
    from queue_service.learnings.routes import LearningRoutes
    return LearningRoutes


# It runs nothing: a learning comes out of a session that ran for something else.
MODULE = Module(name="learnings", path="/v1/learnings", ref_prefix=schema.REF_PREFIX, schema=schema.SCHEMA,
                run_machines=lambda connection, now: [], run_subject=lambda connection, run_id, machine: None,
                describe=schema.describe, service=_service, decided_text=schema.decided_text)
