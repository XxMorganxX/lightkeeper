"""The HTTP calls about scouts (SPEC, Scouts) and films (SPEC, Films): the role table and one thin handler each.
api.py joins these to its own table, so the order of checks there holds for them too."""
from __future__ import annotations

from queue_service.keys import APPROVER, READER, READS_ALL, SENDER, WORKER

AGENT = r"/v1/scouts/(?P<agent_n>[^/]+)"
RUN = r"/v1/scout_runs/(?P<run_id>[^/]+)"
SESSION = RUN + r"/sessions/(?P<session_n>[^/]+)"
TASK = r"/v1/scout_tasks/(?P<task_n>[^/]+)"
FILM = r"/v1/films/(?P<film_kind>[^/]+)/(?P<film_id>[^/]+)"
FILM_HANDLER = "put_film_video"
TRANSCRIPT_HANDLER = "put_scout_transcript"  # its body may be as large as any transcript

SCOUT_ROUTES = [
    ("GET", r"/v1/scouts", READS_ALL, "list_scouts"),
    # A registered scout is standing permission to read a folder and to spend: the owner's press only.
    ("POST", r"/v1/scouts", (APPROVER,), "add_scout"),
    ("POST", AGENT + r"/update", (APPROVER,), "update_scout"),
    ("POST", AGENT + r"/pause", (APPROVER,), "pause_scout"),
    ("POST", AGENT + r"/resume", (APPROVER,), "resume_scout"),
    ("POST", AGENT + r"/remove", (APPROVER,), "remove_scout"),
    ("POST", AGENT + r"/run", (APPROVER,), "run_scout"),
    # Where a project stands is standing permission too.
    ("GET", r"/v1/projects", READS_ALL, "list_projects"),
    ("POST", r"/v1/projects/change", (APPROVER,), "change_projects"),
    ("GET", r"/v1/scout_runs", READS_ALL, "list_scout_runs"),
    ("GET", RUN, READS_ALL, "get_scout_run"),
    ("GET", RUN + r"/transcript", READS_ALL, "get_scout_transcript"),
    ("POST", RUN + r"/cancel", (APPROVER,), "cancel_scout_run"),
    ("GET", r"/v1/scout_tasks", READS_ALL, "list_scout_tasks"),
    ("GET", TASK + r"/order", (APPROVER, READER), "scout_task_order"),
    ("POST", TASK + r"/approve", (APPROVER,), "approve_scout_task"),
    ("POST", TASK + r"/dismiss", (APPROVER,), "dismiss_scout_task"),
    ("POST", r"/v1/scout_signals", (SENDER, APPROVER, "source:signals"), "post_scout_signal"),
    ("GET", FILM, READS_ALL, "get_film"),
    ("GET", FILM + r"/video", READS_ALL, "get_film_video"),
    ("PUT", FILM, (WORKER,), "put_film"),
    ("PUT", FILM + r"/video", (WORKER,), FILM_HANDLER),
    ("POST", r"/v1/scout_claims", (WORKER,), "claim_scout_run"),
    ("POST", RUN + r"/renew", (WORKER,), "renew_scout_run"),
    ("PUT", RUN + r"/survey", (WORKER,), "put_scout_survey"),
    ("PUT", SESSION, (WORKER,), "put_scout_session"),
    ("PUT", SESSION + r"/transcript", (WORKER,), TRANSCRIPT_HANDLER),
    ("POST", RUN + r"/finish", (WORKER,), "finish_scout_run"),
]


class ScoutHandlers:
    """Mixed into QueueApp, which holds `scouts` and `films`."""

    def h_list_scouts(self, request):
        return 200, self.scouts.list_agents()

    def h_add_scout(self, request):
        return 201, self.scouts.add(request.caller, request.json_body())

    def h_update_scout(self, request):
        return 200, self.scouts.update(request.caller, request.params["agent_n"], request.json_body())

    def h_pause_scout(self, request):
        return 200, self.scouts.set_enabled(request.caller, request.params["agent_n"], False)

    def h_resume_scout(self, request):
        return 200, self.scouts.set_enabled(request.caller, request.params["agent_n"], True)

    def h_remove_scout(self, request):
        return 200, self.scouts.remove(request.caller, request.params["agent_n"])

    def h_run_scout(self, request):
        return 201, self.scouts.run_now(request.caller, request.params["agent_n"], request.json_body())

    def h_list_projects(self, request):
        return 200, self.scouts.projects.list()

    def h_change_projects(self, request):
        return 200, self.scouts.projects.change(request.caller, request.json_body())

    def h_list_scout_runs(self, request):
        return 200, self.scouts.list_runs(request.query_int("agent"), request.query_value("place"),
                                          request.query_value("project"))

    def h_get_scout_run(self, request):
        return 200, self.scouts.read_run(request.params["run_id"])

    def h_get_scout_transcript(self, request):
        return 200, self.scouts.read_transcript(request.params["run_id"], request.query_value("session"))

    def h_cancel_scout_run(self, request):
        return 200, self.scouts.cancel_run(request.caller, request.params["run_id"])

    def h_list_scout_tasks(self, request):
        return 200, self.scouts.list_tasks()

    def h_approve_scout_task(self, request):
        return 200, self.scouts.approve_task(request.caller, request.params["task_n"], request.json_body())

    def h_scout_task_order(self, request):
        return 200, self.scouts.task_order(request.params["task_n"])

    def h_dismiss_scout_task(self, request):
        return 200, self.scouts.dismiss_task(request.caller, request.params["task_n"])

    def h_claim_scout_run(self, request):
        return 200, self.scouts.claim(request.caller, request.json_body())

    def h_renew_scout_run(self, request):
        return 200, self.scouts.renew(request.caller, request.params["run_id"])

    def h_put_scout_survey(self, request):
        return 200, self.scouts.store_survey(request.caller, request.params["run_id"], request.json_body())

    def h_put_scout_session(self, request):
        return 200, self.scouts.store_session(request.caller, request.params["run_id"],
                                              request.params["session_n"], request.json_body())

    def h_put_scout_transcript(self, request):
        return 200, self.scouts.store_transcript(request.caller, request.params["run_id"],
                                                 request.params["session_n"], request.body)

    def h_finish_scout_run(self, request):
        return 200, self.scouts.finish(request.caller, request.params["run_id"], request.json_body())

    def h_post_scout_signal(self, request):
        return 201, self.scouts.events.signal(request.caller, request.json_body())

    def h_get_film(self, request):
        return 200, self.films.read(request.params["film_kind"], request.params["film_id"])

    def h_get_film_video(self, request):
        return 200, self.films.read_video(request.params["film_kind"], request.params["film_id"])

    def h_put_film(self, request):
        return 200, self.films.store_record(request.caller, request.params["film_kind"], request.params["film_id"],
                                            request.json_body())

    def h_put_film_video(self, request):
        return 200, self.films.store_video(request.caller, request.params["film_kind"], request.params["film_id"],
                                           request.body)
