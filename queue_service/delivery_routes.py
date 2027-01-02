"""The HTTP calls about results and what is done with them (SPEC, Results and delivery): the role table and one
thin handler each.
api.py joins these to its own table, so the order of checks there holds for them too.

`accept`, `withdraw` and `merge` are the owner's alone. No other role may ever be added to those three lines: they
are what stands between an agent's work and the world."""
from __future__ import annotations

from queue_service import deliveries, refresh, results
from queue_service.keys import APPROVER, READER, WORKER

JOB = r"/v1/jobs/(?P<job_id>[^/]+)"
RESULT_HANDLER = "put_result"  # its body holds a diff

DELIVERY_ROUTES = [
    ("PUT", JOB + r"/result", (WORKER,), RESULT_HANDLER),
    ("GET", JOB + r"/result", (APPROVER, READER), "get_result"),
    ("POST", JOB + r"/accept", (APPROVER,), "accept"),
    ("POST", JOB + r"/withdraw", (APPROVER,), "withdraw"),
    ("POST", JOB + r"/merge", (APPROVER,), "merge"),
    ("POST", r"/v1/deliveries", (WORKER,), "claim_delivery"),
    ("POST", r"/v1/base_looks", (WORKER,), "base_looks"),
    ("POST", JOB + r"/base_conflicts", (WORKER,), "base_conflicts"),
    ("POST", JOB + r"/delivery/renew", (WORKER,), "renew_delivery"),
    ("POST", JOB + r"/delivery/report", (WORKER,), "report_delivery"),
]


class DeliveryHandlers:
    """Mixed into QueueApp, which holds `jobs`."""

    def h_put_result(self, request):
        return 200, {"stored": results.put(self.jobs, request.caller, request.params["job_id"], request.json_body())}

    def h_get_result(self, request):
        return 200, deliveries.read_result(self.jobs, request.params["job_id"], request.query_value("head_sha"))

    def h_accept(self, request):
        return self._after_decision({"job": deliveries.accept(self.jobs, request.caller, request.params["job_id"], request.json_body())})

    def h_withdraw(self, request):
        return self._after_decision({"job": deliveries.withdraw(self.jobs, request.caller, request.params["job_id"], request.json_body())})

    def h_merge(self, request):
        return self._after_decision({"job": deliveries.merge(self.jobs, request.caller, request.params["job_id"], request.json_body())})

    def h_claim_delivery(self, request):
        request.json_body()
        return 200, deliveries.claim(self.jobs, request.caller)

    def h_base_looks(self, request):
        request.json_body()
        return 200, refresh.to_look_at(self.jobs, request.caller)

    def h_base_conflicts(self, request):
        return 200, refresh.conflicts(self.jobs, request.caller, request.params["job_id"], request.json_body())

    def h_renew_delivery(self, request):
        return 200, deliveries.renew(self.jobs, request.caller, request.params["job_id"], request.json_body())

    def h_report_delivery(self, request):
        return self._after_decision({"job": deliveries.report(self.jobs, request.caller, request.params["job_id"], request.json_body())})
