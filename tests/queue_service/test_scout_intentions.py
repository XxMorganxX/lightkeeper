"""Scouts with intentions (SPEC, Scouts): the turns intentions take, what a
scout and a chooser may store, what wakes an agent, and what is known elsewhere. For films, see SPEC, Films."""
from __future__ import annotations

import hashlib
import sqlite3

from tests.queue_service.support import OTHER_REPO, REPO
from tests.queue_service.test_scouts import HOUR, SHA, ScoutTestCase, project, session, task

KEYS = ["fault_tolerance", "error_handling", "security", "optimization", "efficiency", "user_flow", "aesthetic"]
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"film" * 20
SHA_2, SHA_3 = "b" * 40, "c" * 40


def finding(**fields):
    body = {"finding": "The write is not atomic.", "who_when": "The owner, when the power goes.",
            "consequence": "The file is empty.", "evidence": []}
    body.update(fields)
    return body


def scout(intention="fault_tolerance", findings=None, **fields):
    return session([], role="scout", intention=intention,
                   findings=[finding()] if findings is None else findings, **fields)


class IntentionsTestCase(ScoutTestCase):
    def path(self, run, suffix):
        return "/v1/scout_runs/%s%s" % (run["id"], suffix)

    def finish(self, run, outcome="done"):
        self.call("POST", self.path(run, "/finish"), self.desk, {"outcome": outcome, "note": None})

    def look(self, projects=None, **heads):
        """One whole run: claimed, surveyed, finished."""
        run = self.claim()
        self.assertIsNotNone(run)
        self.call("PUT", self.path(run, "/survey"), self.desk, {"projects": projects or [project()]})
        self.finish(run)
        return run

    def heads(self, sha, repo=REPO):
        return self.call("POST", "/v1/scout_claims", self.desk, {"heads": {repo: sha}})["run"]


class IntentionTurnTests(IntentionsTestCase):
    def keys(self, run):
        return [entry["key"] for entry in run["intentions"]]

    def test_each_run_takes_the_intentions_used_longest_ago(self):
        self.add(intentions=list(reversed(KEYS)), scouts_max=3)
        seen = []
        for _ in range(3):
            run = self.claim()
            seen.append(self.keys(run))
            self.finish(run)
            self.fixture.clock.advance(25 * HOUR)
        turns = KEYS * 2
        self.assertEqual(seen, [turns[:3], turns[3:6], turns[6:9]])

    def test_an_agent_without_intentions_works_as_before(self):
        self.add()
        run = self.claim()
        self.assertEqual((run["intentions"], run["trigger"]), ([], None))
        self.assertEqual(run["definition"]["scouts_max"], 3)

    def test_the_worker_is_told_what_each_intention_looks_for(self):
        self.add(intentions=["security"])
        self.assertIn("web page", self.claim()["intentions"][0]["looks_for"])

    def test_bad_intentions_and_events_are_refused(self):
        for fields in (dict(intentions=["speed"]), dict(intentions="security"), dict(scouts_max=0), dict(scouts_max=9),
                       dict(events=["full moon"]), dict(film="yes")):
            with self.subTest(fields=fields):
                self.add(expect=400, **fields)

    def test_the_page_is_told_the_choices(self):
        limits = self.call("GET", "/v1/scouts", self.reader)["limits"]
        self.assertEqual([entry["key"] for entry in limits["intentions"]], KEYS)
        self.assertEqual(limits["events"], ["commit", "failed_run", "signal"])


class ScoutAndChooserTests(IntentionsTestCase):
    def setUp(self):
        super().setUp()
        self.run_ = self.surveyed_run(intentions=KEYS, scouts_max=2)

    def store(self, n, body, expect=200):
        return self.call("PUT", self.path(self.run_, "/sessions/%d" % n), self.desk, body, expect)

    def test_a_scout_leaves_findings_and_no_task(self):
        self.store(1, scout())
        self.store(2, scout("security"), 400)  # not this run's
        self.store(2, dict(scout(), tasks=[task()]), 400)
        self.assertEqual(self.tasks(), [])
        shown = self.call("GET", "/v1/scout_runs", self.reader)["runs"][0]["sessions"][0]
        self.assertEqual((shown["role"], shown["intention"], len(shown["findings"])), ("scout", "fault_tolerance", 1))
        self.assertEqual(len(self.events("scout_run.scout_done")), 1)

    def test_a_chooser_makes_tasks_with_their_importance(self):
        self.store(1, session([task(importance="critical", critical_why="Data is lost.", intention="fault_tolerance"),
                               task(title="Second")], role="chooser"))
        by_title = {entry["title"]: entry for entry in self.tasks()}
        self.assertEqual(by_title["Test the lease timer"]["importance"], "critical")
        self.assertEqual(by_title["Second"]["importance"], "normal")
        self.assertIsNone(by_title["Second"]["film"])

    def test_critical_must_say_why(self):
        self.store(1, session([task(importance="critical")], role="chooser"), 400)

    def test_a_task_with_no_quote_is_taken(self):
        self.store(1, session([task(evidence=[])], role="chooser"))
        self.assertEqual(self.tasks()[0]["evidence"], [])


class EventTests(IntentionsTestCase):
    """The gap is six hours and the clock is every seven days, so only an event can start a run."""

    def agent(self, *events, **fields):
        self.add(events=list(events), every_hours=168, **fields)
        self.look()
        self.fixture.clock.advance(7 * HOUR)

    def fail_a_job(self, repo=REPO):
        with sqlite3.connect(self.fixture.store.database_path) as connection:
            job = self.fixture.add_job(repo=repo)
            connection.execute("UPDATE jobs SET status = 'failed', note = 'the suite failed', updated_at = ? WHERE id = ?",
                               (self.fixture.clock(), job["id"]))

    def signal(self, token=None, expect=201, **fields):
        body = dict({"repo": REPO, "kind": "incident", "note": "It went down."}, **fields)
        return self.call("POST", "/v1/scout_signals", token or self.sender, body, expect)

    def test_a_new_commit_starts_a_look_at_that_repo_once_it_has_settled(self):
        self.agent("commit")
        self.assertIsNone(self.heads(SHA_2))  # first sight is not a change
        self.assertIsNone(self.heads(SHA_3))  # changed, but only just
        self.fixture.clock.advance(31 * 60)
        run = self.heads(SHA_3)
        self.assertEqual((run["trigger"]["kind"], run["trigger"]["repo"]), ("commit", REPO))
        self.finish(run)
        self.fixture.clock.advance(7 * HOUR)
        self.assertIsNone(self.heads(SHA_3))  # looked into already

    def test_a_machine_is_told_which_repos_a_scout_waits_for_commits_in(self):
        self.assertEqual(self.call("POST", "/v1/scout_claims", self.desk, {})["heads_for"], [])
        self.agent("commit")
        self.assertEqual(self.call("POST", "/v1/scout_claims", self.desk, {})["heads_for"], [REPO])

    def test_a_commit_the_agent_already_read_is_no_event(self):
        self.agent("commit")
        self.heads(SHA_2)
        self.heads(SHA)  # what the survey pinned
        self.fixture.clock.advance(HOUR)
        self.assertIsNone(self.claim())

    def test_a_failed_run_starts_a_look_that_is_told_what_failed(self):
        self.agent("failed_run")
        self.fail_a_job()
        self.assertIn("the suite failed", self.claim()["trigger"]["note"])

    def test_a_signal_starts_a_look_only_for_an_agent_that_watches_the_repo(self):
        self.agent("signal")
        self.assertEqual(self.signal(repo=OTHER_REPO)["signal"]["watchers"], [])
        self.assertIsNone(self.claim())
        self.assertEqual(self.signal()["signal"]["watchers"], ["Codebase health"])
        self.assertEqual(self.claim()["trigger"]["note"], "incident: It went down.")

    def test_only_a_sender_or_the_owner_may_signal(self):
        for token in (self.desk, self.triager, self.reader):
            self.signal(token, expect=403)
        self.signal(note="two\nlines", expect=400)

    def test_an_agent_that_did_not_ask_for_an_event_sleeps_through_it(self):
        self.agent("commit")
        self.signal()
        self.fail_a_job()
        self.assertIsNone(self.claim())

    def test_events_wait_for_the_gap_and_stop_at_the_daily_cap(self):
        self.fixture.config["scouts"]["event_runs_daily_max"] = 2
        self.agent("signal")
        for _ in range(2):
            self.signal()
            self.finish(self.claim())
            self.fixture.clock.advance(60)
            self.signal()
            self.assertIsNone(self.claim())  # within the gap
            self.fixture.clock.advance(7 * HOUR)
        self.assertIsNone(self.claim())
        self.fixture.clock.advance(24 * HOUR)
        self.assertIsNotNone(self.claim())

    def test_an_event_does_not_get_past_too_many_waiting_tasks(self):
        self.agent("signal")
        self.fixture.config["scouts"]["open_tasks_max"] = 0
        self.signal()
        self.assertIsNone(self.claim())

    def test_a_repo_no_machine_holds_is_not_watched(self):
        self.add(events=["signal"], every_hours=168)
        self.look([project(repo=OTHER_REPO)])
        self.fixture.clock.advance(7 * HOUR)
        self.signal(repo=OTHER_REPO)
        self.assertIsNone(self.claim())


class KnownElsewhereTests(IntentionsTestCase):
    def test_a_session_is_told_what_a_source_has_open_and_may_not_repeat_it(self):
        self.fixture.offer("ITEM-1", title="Test the lease timer")
        self.add()
        run = self.claim()
        self.assertIn({"repo": REPO, "title": "Test the lease timer", "state": "open"}, run["known"])
        self.call("PUT", self.path(run, "/survey"), self.desk, {"projects": [project()]})
        result = self.call("PUT", self.path(run, "/sessions/1"), self.desk, session())
        self.assertEqual(result["accepted"], [])
        self.assertIn("another list", result["refused"][0]["reason"])

    def test_a_task_that_was_taken_back_is_not_known(self):
        self.fixture.offer("ITEM-1", title="Test the lease timer")
        self.fixture.sources.withdraw(self.fixture.source_key(), "tracker", "ITEM-1")
        self.add()
        self.assertEqual(self.claim()["known"], [])


class FilmTests(IntentionsTestCase):
    def setUp(self):
        super().setUp()
        self.run_ = self.surveyed_run()
        self.call("PUT", self.path(self.run_, "/sessions/1"), self.desk, session())

    def record(self, expect=200, token=None, ref="SC-1", **fields):
        body = dict({"outcome": "made", "note": None, "subject_sha256": hashlib.sha256(b"x").hexdigest(),
                     "storyboard": {"title": "T", "scenes": []}, "seconds": 41.5, "model": "gpt-6.3-astra"}, **fields)
        return self.call("PUT", "/v1/films/scout_task/" + ref, token or self.desk, body, expect)

    def video(self, data=MP4, token=None):
        return self.request("PUT", "/v1/films/scout_task/SC-1/video", token or self.desk, data)[0]

    def test_a_film_is_kept_and_served_as_a_video(self):
        self.record(expect=409)  # no video yet
        self.assertEqual(self.video(), 200)
        self.record()
        self.assertEqual(self.tasks()[0]["film"]["outcome"], "made")
        self.assertEqual(self.request("GET", "/v1/films/scout_task/SC-1/video", self.reader, raw=True), (200, MP4))
        self.assertEqual(self.call("GET", "/v1/films/scout_task/SC-1", self.reader)["film"]["storyboard"]["title"], "T")
        self.assertEqual(len(self.events("film.made")), 1)

    def test_a_skipped_film_keeps_its_reason(self):
        self.record(expect=400, outcome="skipped", storyboard=None)
        self.record(outcome="skipped", storyboard=None, seconds=None, note="Codex is signed out.")
        self.assertEqual(self.tasks()[0]["film"]["note"], "Codex is signed out.")

    def test_a_film_never_changes(self):
        self.video()
        self.assertEqual(self.video(MP4 + b"x"), 409)
        self.record()
        self.record()
        self.record(expect=409, seconds=2)

    def test_only_the_worker_of_the_live_run_writes_one(self):
        self.record(expect=403, token=self.buildbox)
        self.record(expect=403, token=self.approver)
        self.record(expect=404, ref="SC-99")
        self.record(expect=404, ref="..%2F1")
        self.assertEqual(self.video(b"not a film at all"), 400)
        self.finish(self.run_)
        self.assertEqual(self.video(), 409)
