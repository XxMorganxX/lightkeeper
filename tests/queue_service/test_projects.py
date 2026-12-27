"""The project list and the project scout (SPEC, Scouts): what the workers find,
where the owner places it, and which project is looked at next. All over HTTP, as each role."""
from __future__ import annotations

from tests.queue_service.support import OTHER_REPO, REPO
from tests.queue_service.test_scouts import HOUR, ScoutTestCase, definition, project, session, task

DAY = 24 * HOUR
KEY, OTHER_KEY = REPO.lower(), OTHER_REPO.lower()


def found(folder="scratch", repo=REPO, **fields):
    body = {"folder": folder, "repo": repo, "name": folder.title(), "about": "It keeps things.", "kind": "software",
            "days": 5, "last_commit": 1_799_000_000}
    body.update(fields)
    return body


class ProjectTestCase(ScoutTestCase):
    def report(self, *projects, token=None, expect=200, **fields):
        body = {"folder": "~/code", "problem": None, "projects": list(projects)}
        return self.call("POST", "/v1/scout_claims", token or self.desk, {"found": dict(body, **fields)}, expect)

    def list(self):
        return self.call("GET", "/v1/projects", self.reader)

    def project(self, key=KEY):
        return next((entry for entry in self.list()["projects"] if entry["key"] == key), None)

    def change(self, key=KEY, expect=200, token=None, **fields):
        return self.call("POST", "/v1/projects/change", token or self.approver, {"changes": [dict(fields, key=key)]}, expect)

    def scout(self, expect=201, **fields):
        body = {key: value for key, value in definition(**dict({"name": "Project scout", "by_project": True}, **fields)).items()
                if key not in ("machine", "path", "every_hours", "exclude")}
        return self.call("POST", "/v1/scouts", self.approver, body, expect)

    def finish(self, run, token=None):
        self.call("POST", "/v1/scout_runs/%s/finish" % run["id"], token or self.desk, {"outcome": "done", "note": None})

    def hold(self, *repos, token=None):
        self.request("POST", "/v1/workers/heartbeat", token or self.desk, {"state": "ready", "repos": list(repos)})


class ListTests(ProjectTestCase):
    def test_the_list_fills_itself_from_what_the_workers_find(self):
        self.report(found(about="A lease queue.", kind="agentic"))
        entry = self.project()
        self.assertEqual((entry["name"], entry["about"], entry["kind"], entry["listed"], entry["level"]),
                         ("Scratch", "A lease queue.", "agentic", True, None))

    def test_two_machines_with_one_repo_are_one_project_described_as_worked_on_last(self):
        self.report(found(days=1, last_commit=10, name="Old"))
        self.report(found("copy", days=7, last_commit=5), token=self.buildbox)
        entry, = self.list()["projects"]
        self.assertEqual((entry["name"], entry["days"], entry["found_on"]), ("Old", 7, ["buildbox", "desk"]))

    def test_two_projects_with_one_title_are_told_apart_by_folder(self):
        self.report(found("notes", "acme/notes", name="Lamp"), found("lamp", "acme/lamp", name="Lamp"))
        self.change("acme/notes", level="off")  # what is kept of a project is its own name, or it would grow
        self.change("acme/notes", level="off")
        self.assertEqual({entry["name"] for entry in self.list()["projects"]}, {"Lamp (notes)", "Lamp"})
        self.report(found("lamp", "acme/lamp", name="Lamp"))
        self.assertEqual({entry["name"] for entry in self.list()["projects"]}, {"Lamp (notes)", "Lamp"})

    def test_a_likely_one_off_is_apart_until_it_is_listed_and_a_listed_one_can_be_taken_off(self):
        self.report(found("try", "acme/try", days=1), found("mine", "acme/mine"))
        self.assertEqual((self.project("acme/try")["listed"], self.project("acme/mine")["listed"]), (False, True))
        self.change("acme/try", listed=True)
        self.change("acme/mine", listed=False)
        self.assertEqual((self.project("acme/try")["listed"], self.project("acme/mine")["listed"]), (True, False))

    def test_a_machine_is_asked_only_after_the_commits_that_a_scout_waits_for_there(self):
        def asked(token=None):
            return self.call("POST", "/v1/scout_claims", token or self.desk, {})["heads_for"]
        self.hold(REPO, OTHER_REPO, "local.desk/notes")
        self.report(found(), found("other", OTHER_REPO), found("notes", "local.desk/notes"))
        self.scout()
        self.assertEqual(asked(), [])
        for key, project in ((KEY, REPO), ("local.desk/notes", "local.desk/notes")):
            level = next(level["key"] for level in self.list()["levels"] if "commit" in level["events"])
            self.change(key, level=level)
        self.assertEqual(asked(), ["local.desk/notes", REPO])
        self.hold(OTHER_REPO, token=self.buildbox)
        self.assertEqual(asked(self.buildbox), [])

    def test_a_repo_a_worker_holds_is_no_one_off(self):
        self.report(found(days=0))
        self.assertTrue(self.project()["listed"])

    def test_a_corrected_kind_outlives_the_next_report(self):
        self.report(found())
        self.change(kind="agentic")
        self.report(found())
        self.assertEqual(self.project()["kind"], "agentic")

    def test_a_placed_project_stays_when_nothing_finds_it_any_more(self):
        self.report(found())
        self.change(level="weekly")
        self.report()
        self.assertEqual((self.project()["name"], self.project()["level"], self.project()["found_on"]),
                         ("Scratch", "weekly", []))

    def test_a_bad_report_is_refused_whole(self):
        for bad in (found(repo="nope"), found(kind="magic"), found(name="two\nlines"), found(days=-1)):
            self.report(found("good", "acme/good"), bad, expect=400)
        self.assertEqual(self.list()["projects"], [])

    def test_a_suggested_start_places_nothing(self):
        self.fixture.config["scouts"]["project_starts"]["octo/shop"] = {"level": "weekly", "intentions": ["security"]}
        self.report(found("shop", "Octo/Shop"))
        entry = self.project("octo/shop")
        self.assertEqual((entry["start"]["level"], entry["level"]), ("weekly", None))


class FoundTests(ProjectTestCase):
    def test_a_machine_with_no_folder_reports_what_it_holds(self):
        self.report(found(), folder=None)
        self.assertIsNone(self.list()["reports"][0]["folder"])

    def test_a_machine_that_may_not_look_there_says_so(self):
        self.report(problem="~/projects is outside the folders")
        self.assertEqual(self.list()["reports"][0]["problem"], "~/projects is outside the folders")


class PlaceTests(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.report(found(), found("other", OTHER_REPO), found("local", None))

    def test_only_an_approver_places_and_each_place_is_traced_with_what_it_was(self):
        self.change(level="weekly", token=self.sender, expect=403)
        self.change(level="weekly", token=self.desk, expect=403)
        self.change(level="weekly", intentions=["security"])
        self.change(level="monthly")
        event = self.events("scout_project.placed")[-1]
        self.assertEqual((event["detail"]["level"], event["detail"]["was"]["level"], event["detail"]["intentions"]),
                         ("monthly", "weekly", ["security"]))

    def test_a_project_with_no_repo_can_only_be_off(self):
        self.change("local", level="weekly", expect=409)
        self.change("local", level="off")

    def test_all_changes_or_none(self):
        self.call("POST", "/v1/projects/change", self.approver,
                  {"changes": [{"key": KEY, "level": "weekly"}, {"key": "acme/none", "level": "weekly"}]}, 404)
        self.assertIsNone(self.project()["level"])

    def test_bad_places_are_refused(self):
        for fields in (dict(level="hourly"), dict(level="weekly", intentions=[]), dict(intentions=["speed"]),
                       dict(kind="x"), dict(listed="yes"), dict(when="now")):
            with self.subTest(fields=fields):
                self.change(expect=400, **fields)


class ScoutTests(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.hold(REPO, OTHER_REPO)
        self.report(found(), found("other", OTHER_REPO))

    def look(self, token=None):
        run = self.claim(token)
        if run:
            self.finish(run, token)
        return run and run["repo"]

    def test_nothing_is_looked_at_before_a_place_and_a_scout(self):
        self.change(level="weekly")
        self.assertIsNone(self.claim())
        self.scout()
        self.change(level="off")
        self.assertIsNone(self.claim())

    def test_there_is_one_project_scout(self):
        self.scout()
        self.scout(expect=409, name="Second")

    def test_the_list_says_since_when_a_project_is_looked_at(self):
        number = self.scout()["agent"]["id"]
        self.change(level="weekly")
        self.call("POST", "/v1/scouts/%d/run" % number, self.approver, {"project": KEY}, 201)
        self.assertIsNone(self.project()["last_look"]["started_at"])
        self.fixture.clock.advance(60)
        self.claim()
        last = self.project()["last_look"]
        self.assertEqual((last["status"], last["started_at"] - last["requested_at"]), ("running", 60))

    def test_a_failed_look_is_the_last_outcome_until_another_finishes(self):
        number = self.scout()["agent"]["id"]
        self.change(level="weekly")
        run = self.claim()
        self.call("POST", "/v1/scout_runs/%s/finish" % run["id"], self.desk, {"outcome": "failed", "note": "It stopped."})
        outcome = lambda: (self.project()["last_outcome"]["status"], self.project()["last_outcome"]["note"])
        self.assertEqual(outcome(), ("failed", "It stopped."))
        self.call("POST", "/v1/scouts/%d/run" % number, self.approver, {"project": KEY}, 201)
        self.assertEqual((self.project()["last_look"]["status"],) + outcome(), ("queued", "failed", "It stopped."))
        agent, = self.call("GET", "/v1/scouts", self.reader)["agents"]
        self.assertEqual(agent["last_outcome"]["status"], "failed")
        self.finish(self.claim())
        self.assertEqual(outcome(), ("done", None))

    def test_each_project_has_its_own_clock(self):
        self.scout()
        self.change(level="weekly")
        self.change(OTHER_KEY, level="monthly")
        self.assertEqual([self.look(), self.look(), self.look()], [REPO, OTHER_REPO, None])
        self.fixture.clock.advance(8 * DAY)
        self.assertEqual([self.look(), self.look()], [REPO, None])
        self.fixture.clock.advance(23 * DAY)
        self.assertEqual({self.look(), self.look()}, {REPO, OTHER_REPO})

    def test_each_project_has_its_own_intentions_in_turn(self):
        self.scout(scouts_max=1)
        self.change(level="weekly", intentions=["security", "user_flow"])
        self.change(OTHER_KEY, level="weekly", intentions=["efficiency"])
        seen = []
        for _ in range(2):
            for _ in range(2):
                run = self.claim()
                seen.append((run["repo"], run["intentions"][0]["key"]))
                self.finish(run)
            self.fixture.clock.advance(8 * DAY)
        self.assertEqual(sorted(seen), sorted([(REPO, "security"), (OTHER_REPO, "efficiency"),
                                               (REPO, "user_flow"), (OTHER_REPO, "efficiency")]))

    def test_only_a_machine_that_holds_the_repo_is_given_it(self):
        self.scout()
        self.hold(OTHER_REPO, token=self.buildbox)
        self.hold(token=self.desk)
        self.change(level="weekly")
        self.assertIsNone(self.claim(self.buildbox))
        self.assertIsNone(self.project()["next_look_at"])
        self.change(OTHER_KEY, level="weekly")
        self.assertEqual(self.look(self.buildbox), OTHER_REPO)

    def test_an_event_wakes_only_the_levels_that_listen_for_it(self):
        self.scout()
        self.change(level="weekly")
        self.change(OTHER_KEY, level="monthly")
        self.look()
        self.look()
        self.fixture.clock.advance(7 * HOUR)
        for repo in (REPO, OTHER_REPO):
            answer = self.call("POST", "/v1/scout_signals", self.sender, {"repo": repo, "kind": "down", "note": "It is down."}, 201)
            self.assertEqual(answer["signal"]["watchers"], ["Project scout"] if repo == REPO else [])
        run = self.claim()
        self.assertEqual((run["repo"], run["trigger"]["kind"]), (REPO, "signal"))
        self.finish(run)
        self.fixture.clock.advance(7 * HOUR)
        self.assertIsNone(self.claim())  # looked into once, though that run left no survey

    def test_turning_a_project_off_cancels_its_run_and_no_other(self):
        self.scout()
        self.change(level="weekly")
        run = self.claim()
        self.change(OTHER_KEY, level="weekly")
        self.change(OTHER_KEY, level="off")
        self.assertEqual(self.call("GET", "/v1/scout_runs", self.reader)["runs"][0]["status"], "running")
        self.change(listed=False)
        self.assertEqual(self.call("GET", "/v1/scout_runs/" + run["id"], self.reader)["run"]["status"], "cancelled")

    def test_too_many_open_tasks_hold_back_that_project_alone(self):
        self.fixture.config["scouts"]["open_tasks_project_max"] = 1
        self.scout()
        self.change(level="weekly")
        run = self.claim()
        path = "/v1/scout_runs/%s" % run["id"]
        self.call("PUT", path + "/survey", self.desk, {"projects": [project()]})
        self.call("PUT", path + "/sessions/1", self.desk, session([task()]))
        self.finish(run)
        self.fixture.clock.advance(8 * DAY)
        self.change(OTHER_KEY, level="weekly")
        self.assertEqual([self.look(), self.look()], [OTHER_REPO, None])
        self.assertTrue(self.project()["held_back"])

    def test_a_press_looks_at_the_project_it_names(self):
        number = self.scout()["agent"]["id"]
        path = "/v1/scouts/%d/run" % number
        self.call("POST", path, self.approver, {}, 404)
        self.call("POST", path, self.approver, {"project": OTHER_KEY}, 201)
        self.call("POST", path, self.approver, {"project": OTHER_KEY}, 409)
        self.assertEqual(self.claim()["repo"], OTHER_REPO)

    def test_a_press_on_what_no_machine_holds_is_refused(self):
        self.hold()
        number = self.scout()["agent"]["id"]
        self.call("POST", "/v1/scouts/%d/run" % number, self.approver, {"project": KEY}, 409)

    def test_the_runs_of_a_page_are_those_of_the_projects_placed_there_now(self):
        self.scout()
        self.change(level="weekly")
        self.change(OTHER_KEY, level="monthly")
        self.look()
        self.look()
        self.add()
        self.look()

        def runs(place):
            return [run["project"] for run in self.call("GET", "/v1/scout_runs?place=" + place, self.reader)["runs"]]
        self.assertEqual([runs("weekly"), runs("monthly"), runs("off"), runs("folder")], [[REPO], [OTHER_REPO], [], [None]])
        self.change(OTHER_KEY, listed=False)
        self.assertEqual([runs("monthly"), runs("unplaced")], [[], [OTHER_REPO]])
        self.assertEqual(len(self.call("GET", "/v1/scout_runs", self.reader)["runs"]), 3)
        self.call("GET", "/v1/scout_runs?place=daily", self.reader, expect=400)

    def test_an_agent_with_a_folder_works_as_before(self):
        self.add()
        run = self.claim()
        self.assertEqual((run["repo"], run["definition"]["path"], run["definition"]["by_project"]), (None, "~/code", False))
