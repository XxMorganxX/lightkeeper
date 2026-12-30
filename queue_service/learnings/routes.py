"""The HTTP calls of the learnings (SPEC, Learnings): who may make each, and one thin answer each."""
from __future__ import annotations

from queue_service.keys import APPROVER, READER, RESEARCHER, WORKER
from queue_service.learnings.service import CONFIRMED, DECLINED, DISMISSED, KEPT, NEW, Learnings

# Fewer than read the trace: a session may have read the owner's notes, and these are its words.
READERS = (APPROVER, READER)
ROOT = r"/v1/learnings"
ITEM = ROOT + r"/(?P<item_n>[0-9]+)"
GROUP = ROOT + r"/groups/(?P<group_n>[0-9]+)"


class LearningRoutes(Learnings):
    ROUTES = [
        ("POST", ROOT, (WORKER,), "post_proposed"),
        ("GET", ROOT, READERS, "get_all"),
        ("POST", ITEM + r"/keep", (APPROVER,), "post_keep"),
        ("POST", ITEM + r"/dismiss", (APPROVER,), "post_dismiss"),
        ("POST", ITEM + r"/reopen", (APPROVER,), "post_reopen"),
        ("GET", ITEM + r"/task", (APPROVER,), "get_task"),
        ("POST", ITEM + r"/task", (APPROVER,), "post_task"),
        ("GET", ROOT + r"/grouping", (RESEARCHER,), "get_grouping"),
        ("POST", ROOT + r"/grouping", (RESEARCHER,), "post_grouping"),
        ("POST", GROUP + r"/confirm", (APPROVER,), "post_confirm"),
        ("POST", GROUP + r"/decline", (APPROVER,), "post_decline"),
    ]
    LARGE_BODIES = {}

    def post_proposed(self, request):
        return 200, self.propose(request.caller, request.json_body())

    def get_all(self, request):
        return 200, self.read()

    def post_keep(self, request):
        return 200, self.decide(request.caller, request.params["item_n"], KEPT, request.json_body())

    def post_dismiss(self, request):
        return 200, self.decide(request.caller, request.params["item_n"], DISMISSED)

    def post_reopen(self, request):
        return 200, self.decide(request.caller, request.params["item_n"], NEW)

    def get_task(self, request):
        return 200, self.task_draft(request.params["item_n"])

    def post_task(self, request):
        return 201, self.make_task(request.caller, request.params["item_n"], request.json_body())

    def get_grouping(self, request):
        return 200, self.grouping_input()

    def post_grouping(self, request):
        return 201, self.take_groups(request.caller, request.json_body())

    def post_confirm(self, request):
        return 200, self.judge_group(request.caller, request.params["group_n"], CONFIRMED)

    def post_decline(self, request):
        return 200, self.judge_group(request.caller, request.params["group_n"], DECLINED)
