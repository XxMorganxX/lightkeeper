"""The HTTP calls of Task Lake (SPEC, Task Lake): who may make each, and one thin answer each."""
from __future__ import annotations

from queue_service.task_lake.service import TaskLake
from queue_service.keys import APPROVER, READS_ALL, SENDER, WORKER

ROOT = r"/v1/task_lake"
IDEA = ROOT + r"/ideas/(?P<idea_n>[^/]+)"
RUN = ROOT + r"/runs/(?P<run_id>[^/]+)"


class TaskLakeRoutes(TaskLake):
    ROUTES = [
        # All that a source key with `dumps` may call.
        ("POST", ROOT, (SENDER, "source:dumps"), "post_dump"),
        ("GET", ROOT + r"/mine", (SENDER, "source:dumps"), "get_mine"),
        ("POST", ROOT + r"/(?P<dump_n>[0-9]+)/delete", (APPROVER, SENDER, "source:dumps"), "post_dump_delete"),
        ("GET", ROOT, READS_ALL, "get_all"),
        ("GET", ROOT + r"/decisions", READS_ALL, "get_decisions"),
        ("GET", RUN + r"/transcript", READS_ALL, "get_transcript"),
        ("POST", IDEA + r"/approve", (APPROVER,), "post_approve"),
        ("POST", IDEA + r"/reject", (APPROVER,), "post_reject"),
        ("POST", IDEA + r"/redirect", (APPROVER,), "post_redirect"),
        ("POST", IDEA + r"/retry", (APPROVER,), "post_idea_retry"),
        ("POST", ROOT + r"/(?P<dump_n>[0-9]+)/retry", (APPROVER,), "post_dump_retry"),
        ("POST", ROOT + r"/(?P<dump_n>[0-9]+)/restore", (APPROVER,), "post_dump_restore"),
        ("POST", ROOT + r"/claims", (WORKER,), "post_claim"),
        ("POST", RUN + r"/renew", (WORKER,), "post_renew"),
        ("POST", RUN + r"/finish", (WORKER,), "post_finish"),
        ("PUT", RUN + r"/transcript", (WORKER,), "put_transcript"),
    ]
    LARGE_BODIES = {"put_transcript": "transcript_max_bytes", "post_dump": "max_body_bytes"}

    def post_dump(self, request):
        answer = self.save(request.caller, request.json_body())
        return (200 if answer["duplicate"] else 201), answer

    def get_mine(self, request):
        return 200, self.mine(request.caller)

    def get_all(self, request):
        return 200, self.overview()

    def get_decisions(self, request):
        return 200, self.decisions(request.query_unix_time("since"))

    def get_transcript(self, request):
        return 200, self.read_transcript(request.params["run_id"])

    def post_approve(self, request):
        return 200, self.approve(request.caller, request.params["idea_n"], request.json_body())

    def post_reject(self, request):
        return 200, self.reject(request.caller, request.params["idea_n"], request.json_body())

    def post_redirect(self, request):
        return 200, self.redirect(request.caller, request.params["idea_n"], request.json_body())

    def post_idea_retry(self, request):
        return 200, self.retry_idea(request.caller, request.params["idea_n"])

    def post_dump_retry(self, request):
        return 200, self.retry_dump(request.caller, request.params["dump_n"])

    def post_dump_delete(self, request):
        return 200, self.delete(request.caller, request.params["dump_n"])

    def post_dump_restore(self, request):
        return 200, self.restore(request.caller, request.params["dump_n"])

    def post_claim(self, request):
        return 200, self.claim(request.caller)

    def post_renew(self, request):
        return 200, self.renew(request.caller, request.params["run_id"])

    def post_finish(self, request):
        return 200, self.finish(request.caller, request.params["run_id"], request.json_body())

    def put_transcript(self, request):
        return 200, self.store_transcript(request.caller, request.params["run_id"], request.body)
