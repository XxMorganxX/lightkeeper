"""The HTTP calls of the task sources: who may make each, and one thin answer each."""
from __future__ import annotations

from queue_service.task_sources.service import TaskSources
from queue_service.keys import APPROVER, READER, READS_ALL, READS_RESULTS, RESEARCHER, TRIAGER

# A connector's own calls. The service also checks that the key is this very source's.
SENDS = ("source:tasks",)
HEARS = ("source:tasks", "source:results")
READERS = READS_ALL + (TRIAGER, RESEARCHER)
OWNER = (APPROVER,)
ROOT = r"/v1/sources"
ONE = ROOT + r"/(?P<source>[^/]+)"
TASK = ONE + r"/tasks/(?P<ref>[^/]+)"


class TaskSourceRoutes(TaskSources):
    ROUTES = [
        ("POST", ONE + r"/sync", SENDS, "post_sync"),
        ("POST", TASK + r"/withdraw", SENDS, "post_withdraw"),
        ("GET", ONE + r"/tasks", HEARS, "get_own_tasks"),
        ("GET", ONE + r"/news", HEARS, "get_news"),
        ("POST", ONE + r"/status", HEARS, "post_status"),
        ("GET", ROOT, READERS, "get_sources"),
        ("GET", ROOT + r"/tasks", READERS, "get_tasks"),
        ("GET", TASK, READERS, "get_task"),
        ("GET", TASK + r"/order", (APPROVER, TRIAGER), "get_order"),
        ("GET", ONE + r"/results", (APPROVER, READER, READS_RESULTS), "get_results"),
        ("POST", ROOT, OWNER, "post_source"),
        ("POST", ONE + r"/settings", OWNER, "post_settings"),
        ("POST", ONE + r"/remove", OWNER, "post_remove"),
        # From triage this only makes a job that waits: `POST /v1/jobs/{id}/release` stays the gate.
        ("POST", TASK + r"/approve", (APPROVER, TRIAGER), "post_approve"),
        ("POST", TASK + r"/decline", OWNER, "post_decline"),
        ("POST", TASK + r"/finish", OWNER, "post_finish"),
        ("POST", TASK + r"/close_done", OWNER, "post_close_done"),
    ]
    LARGE_BODIES = {"post_sync": "source_sync_max_body_bytes"}

    def post_sync(self, request):
        return 200, self.sync(request.caller, request.params["source"], request.json_body())

    def post_withdraw(self, request):
        return 200, self.withdraw(request.caller, request.params["source"], request.params["ref"])

    def get_own_tasks(self, request):
        return 200, self.own_tasks(request.caller, request.params["source"])

    def get_news(self, request):
        return 200, self.news(request.caller, request.params["source"], request.query_int("after") or 0,
                              request.query_int("limit"))

    def post_status(self, request):
        return 200, self.status(request.caller, request.params["source"], request.json_body())

    def get_sources(self, request):
        return 200, self.sources()

    def get_tasks(self, request):
        return 200, self.tasks(request.query_value("closed") == "1", request.query_value("orders") == "1")

    def get_task(self, request):
        return 200, self.task(request.params["source"], request.params["ref"])

    def get_order(self, request):
        return 200, self.order(request.params["source"], request.params["ref"])

    def get_results(self, request):
        return 200, self.results(request.params["source"])

    def post_source(self, request):
        return 201, self.add(request.caller, request.json_body())

    def post_settings(self, request):
        return 200, self.change_settings(request.caller, request.params["source"], request.json_body())

    def post_remove(self, request):
        request.json_body()
        return 200, self.remove(request.caller, request.params["source"])

    def post_approve(self, request):
        answer = self.approve(request.caller, request.params["source"], request.params["ref"], request.json_body())
        return 201, answer

    def post_decline(self, request):
        return 200, self.decline(request.caller, request.params["source"], request.params["ref"], request.json_body())

    def post_close_done(self, request):
        return 200, self.close_done(request.caller, request.params["source"], request.params["ref"], request.json_body())

    def post_finish(self, request):
        return 200, self.finish(request.caller, request.params["source"], request.params["ref"], request.json_body())
