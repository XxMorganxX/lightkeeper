"""The HTTP calls of the discussions (SPEC, Discussions): who may make each, and one thin answer each."""
from __future__ import annotations

from queue_service.discussions.service import Discussions
from queue_service.keys import APPROVER, READER, WORKER

# Fewer than read the trace: the words of a discussion are for the owner.
READERS = (APPROVER, READER)
ROOT = r"/v1/discussions"
TALK = ROOT + r"/(?P<talk_n>[0-9]+)"
DETAIL = ROOT + r"/details/(?P<detail_n>[0-9]+)"
TURN = ROOT + r"/turns/(?P<turn_id>[^/]+)"


class DiscussionRoutes(Discussions):
    ROUTES = [
        ("POST", ROOT, (APPROVER,), "post_open"),
        ("GET", ROOT, READERS, "get_all"),
        ("GET", TALK, READERS, "get_one"),
        ("POST", TALK + r"/ask", (APPROVER,), "post_ask"),
        ("POST", TALK + r"/stop", (APPROVER,), "post_stop"),
        ("POST", TALK + r"/close", (APPROVER,), "post_close"),
        ("POST", TALK + r"/details", (APPROVER,), "post_detail"),
        ("POST", DETAIL + r"/keep", (APPROVER,), "post_keep"),
        ("POST", DETAIL + r"/drop", (APPROVER,), "post_drop"),
        ("POST", ROOT + r"/claims", (WORKER,), "post_claim"),
        ("POST", TURN + r"/renew", (WORKER,), "post_renew"),
        ("POST", TURN + r"/finish", (WORKER,), "post_finish"),
        ("PUT", TURN + r"/transcript", (WORKER,), "put_transcript"),
        ("GET", TURN + r"/transcript", READERS, "get_transcript"),
    ]
    LARGE_BODIES = {"put_transcript": "transcript_max_bytes"}

    def post_open(self, request):
        answer = self.open(request.caller, request.json_body())
        return (201 if answer.pop("new") else 200), answer

    def get_all(self, request):
        return 200, self.latest()

    def get_one(self, request):
        return 200, self.read(request.params["talk_n"])

    def post_ask(self, request):
        return 200, self.ask(request.caller, request.params["talk_n"], request.json_body())

    def post_stop(self, request):
        return 200, self.stop(request.caller, request.params["talk_n"])

    def post_close(self, request):
        return 200, self.close(request.caller, request.params["talk_n"])

    def post_detail(self, request):
        return 200, self.add_detail(request.caller, request.params["talk_n"], request.json_body())

    def post_keep(self, request):
        return 200, self.pick(request.caller, request.params["detail_n"], True)

    def post_drop(self, request):
        return 200, self.pick(request.caller, request.params["detail_n"], False)

    def post_claim(self, request):
        return 200, self.claim(request.caller)

    def post_renew(self, request):
        return 200, self.renew(request.caller, request.params["turn_id"], request.json_body())

    def post_finish(self, request):
        return 200, self.finish(request.caller, request.params["turn_id"], request.json_body())

    def put_transcript(self, request):
        return 200, self.store_transcript(request.caller, request.params["turn_id"], request.body)

    def get_transcript(self, request):
        return 200, self.read_transcript(request.params["turn_id"])
