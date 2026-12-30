"""Task Lake (SPEC, Task Lake): who may save and read what, what a run may leave behind, and what
the owner's press does. All over HTTP, as each role."""
from __future__ import annotations

import sqlite3

from tests.queue_service.support import OTHER_REPO, REPO, SESSION_A
from tests.queue_service.test_api import ServerTestCase

SHA = "a" * 40
ROOT = "/v1/task_lake"
TEXT = ("So the list app, it should show how old each task is, right in the list. And bigger picture, "
        "maybe one login for both apps. Also remember that the demo went well.")
GENERATOR = {"model": "sonnet", "prompt_sha256": "b" * 64, "commit": SHA}


def sorted_idea(**fields) -> dict:
    body = {"title": "Show each task's age in the list", "kind": "change", "repo": REPO, "related": [],
            "ask": "Show how old each task is.", "said": ["it should show how old each task is"]}
    body.update(fields)
    return body


def researched(**fields) -> dict:
    body = {"verdict": "ready", "reason": "Nothing shows age today.", "sha": SHA, "outcome": "Each row says its age.",
            "why": "Old tasks look the same as new ones.", "approach": "Use created_at.", "risk": "Crowded rows.",
            "size": "small", "done_when": ["A test covers the age label"],
            "evidence": [{"path": "list.py", "line": 4, "quote": "def row(task):", "shows": "The row has no age."}]}
    body.update(fields)
    return body


def surveyed(**fields) -> dict:
    body = {"recommendation": "pursue", "summary": "One login is doable.", "today": "Each project has its own.",
            "options": [{"name": "Gateway", "what": "Use a shared sign-in service.", "gains": "Nothing to build.", "costs": "Tied to it."}],
            "choice": "Gateway, because it is the least to build.", "size": "large", "risks": ["Lockout."], "questions": ["Guests?"],
            "steps": [{"title": "Read the sign-in header", "repo": REPO, "ask": "Accept the signed header."}],
            "evidence": [], "read": [{"repo": REPO, "sha": SHA}]}
    body.update(fields)
    return body


class TaskLakeTestCase(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.notes_app = self.fixture.keys.create("notes-app", "source", source="notes-app", can=["dumps"])
        self.triager = self.fixture.keys.create("buildbox-triage", "triager")
        self.researcher = self.fixture.keys.create("buildbox-research", "researcher")
        self.call("POST", "/v1/workers/heartbeat", self.desk, {"state": "ready", "repos": [REPO]})

    def call(self, method, path, token, body=None, expect=200):
        status, data = self.request(method, path, token, body)
        self.assertEqual(status, expect, data)
        return data

    def save(self, text=TEXT, token=None, expect=201, title="Morning walk"):
        return self.call("POST", ROOT, token or self.notes_app, {"title": title, "text": text}, expect)

    def claim(self, token=None):
        return self.call("POST", ROOT + "/claims", token or self.desk, {})["run"]

    def finish(self, run, result=None, expect=200, **fields):
        body = {"outcome": "done", "note": None, "result": result, "generator": dict(GENERATOR, model=run["model"]),
                "session_id": SESSION_A, "cost_usd": 0.5, "duration_ms": 1000}
        body.update(fields)
        return self.call("POST", ROOT + "/runs/%s/finish" % run["id"], self.desk, body, expect)

    def sort(self, *ideas, text=TEXT):
        self.save(text)
        return self.finish(self.claim(), {"summary": "Two ideas.", "ideas": list(ideas) or [sorted_idea()]})

    def ideas(self):
        return {idea["ref"]: idea for idea in self.call("GET", ROOT, self.reader)["ideas"]}

    def ready_change(self, **fields):
        self.sort()
        self.finish(self.claim(), researched(**fields))
        return self.ideas()["VI-1"]

    def press(self, verb, n=1, body=None, expect=200, token=None):
        """Approve names the result that the page shows, which here is the newest."""
        if verb == "approve":
            body = dict({"result_run": self.ideas()["VI-%d" % n]["result_run"] or "br_none"}, **(body or {}))
        return self.call("POST", ROOT + "/ideas/%d/%s" % (n, verb), token or self.approver, body or {}, expect)

    def kinds(self):
        return [event["kind"] for event in self.fixture.events()]


class SavingTests(TaskLakeTestCase):
    def test_a_source_key_for_dumps_reads_nothing_of_the_rest(self):
        for path in ("/v1/jobs", "/v1/events", "/v1/workers", ROOT, ROOT + "/decisions",
                     "/v1/trajectory?ref=task-lake:BD-1", "/v1/events/stream"):
            self.call("GET", path, self.notes_app, expect=403)

    def test_it_reads_back_only_its_own_dumps_without_their_text(self):
        self.save("Something typed at the desk entirely.", self.sender)
        self.sort()
        dumps = self.call("GET", ROOT + "/mine", self.notes_app)["dumps"]
        self.assertEqual([dump["title"] for dump in dumps], ["Morning walk"])
        self.assertNotIn("text", dumps[0])

    def test_two_keys_of_one_source_share_its_dumps(self):
        self.save()
        other = self.fixture.keys.create("notes-app-2", "source", source="notes-app", can=["dumps"])
        self.assertTrue(self.save(token=other, expect=200)["duplicate"])
        self.assertEqual(len(self.call("GET", ROOT + "/mine", other)["dumps"]), 1)

    def test_a_dump_is_typed_unless_whoever_sends_it_says_it_was_spoken(self):
        self.call("POST", ROOT, self.notes_app, {"title": "Meeting", "text": "Spoken aloud.", "channel": "voice"}, 201)
        self.save("Something typed at the desk entirely.", self.sender)
        self.assertEqual([dump["channel"] for dump in self.call("GET", ROOT, self.reader)["dumps"]], ["typed", "voice"])
        self.call("POST", ROOT, self.sender, {"title": "t", "text": "x", "channel": "radio"}, 400)

    def test_the_same_words_again_are_the_same_dump(self):
        first = self.save()["dump"]["ref"]
        again = self.save(expect=200)
        self.assertEqual((again["duplicate"], again["dump"]["ref"]), (True, first))
        self.assertEqual(self.kinds().count("task_lake.saved"), 1)

    def test_a_day_has_a_limit(self):
        self.fixture.config["task_lake"]["dumps_daily_max"] = 2
        self.save("one one one")
        self.save("two two two")
        self.save("three three three", expect=409)
        self.fixture.clock.advance(24 * 3600 + 1)
        self.save("three three three")

    def test_a_dump_cannot_be_changed_or_deleted(self):
        self.save()
        with self.fixture.store.transaction() as connection:
            for statement in ("UPDATE task_lake_dumps SET text = 'x'", "DELETE FROM task_lake_dumps"):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(statement)


class ContinuingTests(TaskLakeTestCase):
    """One conversation is one dump, however often it was saved."""
    MORE = "And that age should be in days, not hours, when it is shown."

    def more(self, text=MORE, continues="BD-1", token=None, expect=201):
        return self.call("POST", ROOT, token or self.notes_app,
                         {"title": "More of it", "text": text, "channel": "voice", "continues": continues}, expect)

    def test_more_words_join_the_dump_and_all_of_it_is_sorted_again(self):
        self.sort()
        answer = self.more()
        self.assertEqual((answer["dump"]["ref"], answer["dump"]["title"], answer["dump"]["state"], answer["dump"]["ideas"]),
                         ("BD-1", "Morning walk", "saved", []))
        run = self.claim()
        self.assertEqual((run["stage"], run["dump"]["text"]), ("sort", TEXT + "\n\n" + self.MORE))
        made = self.finish(run, {"summary": "One.", "ideas": [sorted_idea(said=["age should be in days, not hours"])]})["made"]
        self.assertEqual((made, list(self.ideas())), (["VI-2"], ["VI-2"]))
        [dump] = self.call("GET", ROOT, self.reader)["dumps"]
        self.assertEqual(dump["text"], TEXT + "\n\n" + self.MORE)
        self.assertEqual(self.kinds().count("task_lake.continued"), 1)

    def test_it_says_when_something_was_last_added(self):
        first = self.save()["dump"]
        self.fixture.clock.advance(60)
        more = self.more()["dump"]
        self.assertEqual((first["last_saved_at"], more["saved_at"], more["last_saved_at"]),
                         (first["saved_at"], first["saved_at"], first["saved_at"] + 60))

    def test_a_replaced_idea_can_no_longer_be_decided_on(self):
        run = self.ready_change()["result_run"]
        self.more()
        self.call("POST", ROOT + "/ideas/1/approve", self.approver, {"result_run": run}, 409)
        self.press("reject", body={"reason": "not_now"}, expect=409)

    def test_what_was_decided_stays_and_the_sorter_is_told(self):
        self.ready_change()
        job = self.press("approve")["job"]
        self.more()
        self.assertEqual(self.ideas()["VI-1"]["job_id"], job["id"])
        run = self.claim()
        self.assertEqual([(one["title"], one["state"]) for one in run["dump"]["decided"]], [(sorted_idea()["title"], "approved")])
        answer = self.finish(run, {"summary": "Same.", "ideas": [sorted_idea()]})
        self.assertEqual((answer["made"], len(answer["refused"])), ([], 1))

    def test_the_first_steps_of_an_approved_proposal_go_on(self):
        self.sort(sorted_idea(title="One login", kind="proposal", repo=None, said=["maybe one login for both apps"]))
        self.finish(self.claim(), surveyed())
        self.press("approve")
        step = self.claim()
        self.more()
        self.finish(step, researched())
        self.assertEqual(self.ideas()["VI-2"]["state"], "ready")

    def test_a_run_on_the_shorter_text_is_stopped(self):
        self.save()
        early = self.claim()
        self.more()
        self.finish(early, {"summary": "Late.", "ideas": [sorted_idea()]}, expect=409)
        again = self.claim()
        self.assertIn(self.MORE, again["dump"]["text"])
        self.finish(again, {"summary": "One.", "ideas": [sorted_idea()]})
        look = self.claim()
        self.more("One more thing about that list of tasks.")
        self.finish(look, researched(), expect=409)
        self.assertNotIn("task_lake.run_failed", self.kinds())

    def test_the_same_words_again_change_nothing(self):
        self.sort()
        self.assertTrue(self.more(TEXT, expect=200)["duplicate"])
        self.more()
        self.assertTrue(self.more(expect=200)["duplicate"])
        self.assertTrue(self.save(self.MORE, expect=200)["duplicate"])
        self.assertEqual(self.kinds().count("task_lake.continued"), 1)

    def test_only_a_dump_of_ones_own_that_is_there_can_go_on(self):
        self.save()
        self.more(token=self.sender, expect=404)
        self.more(continues="BD-9", expect=404)
        for bad in ("7", "VI-1", 1, ""):
            self.more(continues=bad, expect=400)
        self.call("POST", ROOT + "/1/delete", self.approver, {})
        self.more(expect=409)

    def test_a_key_for_some_repos_adds_no_words_to_a_dump_for_any(self):
        self.save()
        limited = self.fixture.keys.create("notes-app-2", "source", source="notes-app", can=["dumps"], repos=[REPO])
        self.more(token=limited, expect=409)

    def test_the_whole_has_the_same_limits_as_one(self):
        self.fixture.config["task_lake"]["limits"]["text_max"] = len(TEXT) + 10
        self.save()
        self.more(expect=409)
        self.fixture.config["task_lake"]["dumps_daily_max"] = 2
        self.more("Short.")
        self.more("Again.", expect=409)

    def test_added_words_are_kept_as_they_came(self):
        self.save()
        self.more()
        with self.fixture.store.transaction() as connection:
            for statement in ("UPDATE task_lake_additions SET text = 'x'", "DELETE FROM task_lake_additions"):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(statement)


class DeletingTests(TaskLakeTestCase):
    def delete(self, n=1, token=None, expect=200):
        return self.call("POST", ROOT + "/%d/delete" % n, token or self.approver, {}, expect)

    def restore(self, n=1, token=None, expect=200):
        return self.call("POST", ROOT + "/%d/restore" % n, token or self.approver, {}, expect)

    def test_a_deleted_dump_leaves_every_list_with_its_undecided_ideas_and_comes_back_whole(self):
        self.ready_change()
        before = self.call("GET", ROOT, self.reader)
        self.assertEqual(self.delete(), {"deleted": {"ref": "BD-1", "title": "Morning walk"}})
        after = self.call("GET", ROOT, self.reader)
        self.assertEqual((after["dumps"], after["ideas"]), ([], []))
        self.assertEqual([(one["ref"], one["text"]) for one in after["deleted"]], [("BD-1", TEXT)])
        self.assertEqual(self.call("GET", ROOT + "/mine", self.notes_app)["dumps"], [])
        self.restore()
        self.assertEqual(self.call("GET", ROOT, self.reader), before)

    def test_deleting_and_restoring_twice_are_each_one_event(self):
        self.save()
        self.assertEqual(self.delete(), self.delete())
        self.assertEqual(self.restore(), self.restore())
        self.assertEqual([self.kinds().count("task_lake." + kind) for kind in ("deleted", "restored")], [1, 1])

    def test_a_program_deletes_only_what_it_saved_and_restores_nothing(self):
        self.save()
        self.save("Something typed at the desk entirely.", self.sender)
        self.delete(2, self.notes_app, 404)
        self.delete(1, self.sender, 404)
        self.delete(9, self.notes_app, 404)
        for token in (self.reader, self.desk, self.triager):
            self.delete(1, token, 403)
        self.delete(1, self.notes_app)
        self.restore(1, self.notes_app, 403)
        self.assertEqual([one["ref"] for one in self.call("GET", ROOT, self.reader)["dumps"]], ["BD-2"])

    def test_no_work_goes_into_a_deleted_dump_or_its_ideas(self):
        self.sort()
        self.save("Another thought for later on.")
        self.delete(1)
        self.delete(2)
        self.assertIsNone(self.claim())
        for verb, body in (("reject", {"reason": "not_now"}), ("redirect", {"kind": "note", "repo": None}), ("retry", {})):
            self.press(verb, body=body, expect=409)
        self.call("POST", ROOT + "/1/retry", self.approver, {}, 409)
        self.restore(2)
        self.assertEqual(self.claim()["dump"]["ref"], "BD-2")

    def test_a_ready_idea_of_a_deleted_dump_cannot_be_approved(self):
        run = self.ready_change()["result_run"]
        self.delete()
        self.call("POST", ROOT + "/ideas/1/approve", self.approver, {"result_run": run}, 409)
        self.assertEqual(self.call("GET", "/v1/jobs", self.reader)["jobs"], [])

    def test_a_run_under_way_is_stopped_and_costs_no_try(self):
        self.save()
        for expected_stage in ("sort", "research"):
            run = self.claim()
            self.assertEqual(run["stage"], expected_stage)
            self.delete()
            self.finish(run, {"summary": "Late.", "ideas": [sorted_idea()]}, expect=409)
            self.call("POST", ROOT + "/runs/%s/renew" % run["id"], self.desk, {}, 409)
            self.restore()
            again = self.claim()
            self.assertEqual(again["stage"], expected_stage)
            with self.fixture.store.reading() as connection:
                table = "task_lake_dumps" if expected_stage == "sort" else "task_lake_ideas"
                self.assertEqual(connection.execute("SELECT tries FROM " + table).fetchone()[0], 1)
            self.finish(again, {"summary": "One.", "ideas": [sorted_idea()]} if expected_stage == "sort" else researched())
        self.assertNotIn("task_lake.run_failed", self.kinds())

    def test_what_failed_in_it_no_longer_needs_attention(self):
        self.save()
        for _ in range(2):
            self.finish(self.claim(), outcome="failed", note="No answer.")
        count = lambda: self.call("GET", "/v1/attention", self.reader)["count"]
        self.assertEqual(count(), 1)
        self.delete()
        self.assertEqual(count(), 0)

    def test_an_approved_idea_and_its_job_stay(self):
        self.ready_change()
        job = self.press("approve")["job"]
        self.delete()
        self.assertEqual(self.ideas()["VI-1"]["state"], "approved")
        self.assertEqual(self.call("GET", "/v1/jobs/" + job["id"], self.reader)["job"]["status"], "queued")

    def test_the_same_words_after_a_delete_are_a_new_dump(self):
        self.save()
        self.delete()
        self.assertEqual(self.save()["dump"]["ref"], "BD-2")

    def test_an_idea_in_the_trash_waits_for_its_dump(self):
        self.ready_change()
        self.press("reject", body={"reason": "not_now"})
        self.delete()
        self.call("POST", "/v1/trash/1/restore", self.approver, {}, 409)
        self.restore()
        self.call("POST", "/v1/trash/1/restore", self.approver, {})
        self.assertEqual(self.ideas()["VI-1"]["state"], "ready")


class SortingTests(TaskLakeTestCase):
    def test_a_dump_is_sorted_by_whichever_machine_asks_first(self):
        self.save()
        run = self.claim()
        self.assertEqual((run["stage"], run["dump"]["text"], run["repos"]), ("sort", TEXT, [REPO]))
        self.assertIsNone(self.claim(self.buildbox))

    def test_ideas_go_where_their_kind_says(self):
        self.sort(sorted_idea(),
                  sorted_idea(title="One login", kind="proposal", repo=None, said=["maybe one login for both apps"]),
                  sorted_idea(title="The demo went well", kind="note", repo=None, said=["the demo went well"]),
                  sorted_idea(title="Age somewhere else", repo="octo/nowhere"))
        states = {ref: (idea["kind"], idea["state"], idea["repo"]) for ref, idea in self.ideas().items()}
        self.assertEqual(states, {"VI-1": ("change", "waiting", REPO), "VI-2": ("proposal", "waiting", None),
                                  "VI-3": ("note", "kept", None), "VI-4": ("change", "needs_repo", None)})

    def test_an_idea_the_owner_did_not_say_is_refused_and_recorded(self):
        answer = self.sort(sorted_idea(), sorted_idea(title="Add billing", said=["we should add billing soon"]),
                           sorted_idea(title="No quote", said=[]), sorted_idea(title="Too short", said=["the list"]))
        self.assertEqual(answer["made"], ["VI-1"])
        self.assertEqual([entry["title"] for entry in answer["refused"]], ["Add billing", "No quote", "Too short"])
        self.assertEqual(self.call("GET", ROOT, self.reader)["runs"][0]["refused"], answer["refused"])

    def test_a_quote_may_differ_in_case_and_punctuation_only(self):
        self.assertEqual(self.sort(sorted_idea(said=["It should show: how old each task is!"]))["made"], ["VI-1"])

    def test_part_of_a_word_is_not_a_quote(self):
        self.assertEqual(self.sort(sorted_idea(said=["hould show how old each tas"]))["made"], [])

    def test_a_failed_sort_is_tried_again_and_then_waits_for_a_press(self):
        self.save()
        for _ in range(2):
            self.finish(self.claim(), outcome="failed", note="The session timed out.")
        self.assertIsNone(self.claim())
        self.assertEqual(self.call("GET", ROOT, self.reader)["dumps"][0]["state"], "failed")
        self.call("POST", ROOT + "/1/retry", self.approver, {})
        self.assertEqual(self.claim()["stage"], "sort")

    def test_a_malformed_answer_changes_nothing(self):
        self.save()
        run = self.claim()
        for bad in (None, {}, {"summary": "x", "ideas": [sorted_idea(kind="task")]},
                    {"summary": "x", "ideas": [sorted_idea(extra=1)]}, {"summary": "x", "ideas": [sorted_idea(repo="nope")]}):
            self.finish(run, bad, expect=400)
        self.assertEqual(self.ideas(), {})
        self.finish(run, {"summary": "x", "ideas": []})


class RunTests(TaskLakeTestCase):
    def test_a_machine_does_one_thing_at_a_time(self):
        self.save()
        self.fixture.add_released_job()
        self.claim()
        self.assertIsNone(self.call("POST", "/v1/claims", self.desk, {})["job"])
        self.assertIsNone(self.call("POST", "/v1/scout_claims", self.desk, {})["run"])
        self.fixture.clock.advance(181)  # its lease is over, so it holds the machine no longer
        self.assertIsNotNone(self.call("POST", "/v1/claims", self.desk, {})["job"])
        self.assertIsNone(self.claim())

    def test_a_lost_machine_gives_the_work_back(self):
        self.call("POST", "/v1/workers/heartbeat", self.buildbox, {"state": "ready", "repos": []})
        self.save()
        run = self.claim()
        self.fixture.clock.advance(100)
        self.call("POST", ROOT + "/runs/%s/renew" % run["id"], self.desk, {})
        self.fixture.clock.advance(181)
        self.call("POST", ROOT + "/runs/%s/renew" % run["id"], self.desk, {}, 409)
        self.assertNotEqual(self.claim(self.buildbox)["id"], run["id"])
        self.finish(run, {"summary": "late", "ideas": []}, expect=409)

    def test_the_ideas_of_a_key_for_some_repos_are_placed_in_no_other(self):
        token = self.fixture.keys.create("notes-demo", "source", source="notes-demo", can=["dumps"], repos=[OTHER_REPO])
        self.save(token=token)
        run = self.claim()
        self.assertEqual(run["repos"], [])  # this machine holds only the repo that the key may not use
        self.finish(run, {"summary": "Two ideas.", "ideas": [sorted_idea()]})
        self.assertEqual((self.ideas()["VI-1"]["repo"], self.ideas()["VI-1"]["state"]), (None, "needs_repo"))
        self.press("redirect", body={"kind": "change", "repo": REPO})  # you may still place it yourself
        self.assertEqual(self.ideas()["VI-1"]["repo"], REPO)

    def test_only_a_machine_that_holds_the_repo_looks_at_a_change(self):
        self.sort()
        self.assertIsNone(self.claim(self.buildbox))
        run = self.claim()
        self.assertEqual((run["stage"], run["idea"]["repo"]), ("research", REPO))
        self.assertNotIn("text", run["dump"])
        self.call("POST", ROOT + "/runs/%s/finish" % run["id"], self.buildbox, {"outcome": "failed", "note": "x"}, 403)

    def test_a_day_of_runs_has_a_limit(self):
        self.fixture.config["task_lake"]["runs_daily_max"] = 1
        self.sort()
        self.assertIsNone(self.claim())
        self.assertEqual(self.ideas()["VI-1"]["state"], "waiting")

    def test_a_run_keeps_its_transcript_and_events_even_when_it_is_over(self):
        self.save()
        run = self.claim()
        self.finish(run, {"summary": "x", "ideas": []})
        path = ROOT + "/runs/%s/transcript" % run["id"]
        for data, expect in ((b'{"a":1}\n', 200), (b'{"a":1}\n', 200), (b'{"b":1}\n', 409)):
            status, _ = self.request("PUT", path, self.desk, data)
            self.assertEqual(status, expect)
        event = {"id": "e1", "ts": 1.0, "job_id": run["id"], "kind": "session.Stop", "summary": "s", "detail": {}}
        for token, status in ((self.buildbox, "rejected"), (self.desk, "accepted")):
            self.assertEqual(self.call("POST", "/v1/events", token, {"events": [event]})["results"][0]["status"], status)
        kept = self.call("GET", "/v1/events?subject=task-lake:BD-1", self.reader)["events"]
        self.assertIn("session.Stop", [entry["kind"] for entry in kept])

    def test_only_the_model_it_was_given_counts(self):
        self.save()
        self.finish(self.claim(), {"summary": "x", "ideas": []}, 400, generator=dict(GENERATOR, model="haiku"))


class LookTests(TaskLakeTestCase):
    def test_research_brings_a_change_to_the_owner(self):
        idea = self.ready_change()
        self.assertEqual((idea["state"], idea["result"]["why"]), ("ready", "Old tasks look the same as new ones."))
        self.assertEqual(self.fixture.jobs.list_jobs(), [])

    def test_a_change_that_is_really_a_proposal_moves_once(self):
        self.sort()
        self.finish(self.claim(), {"verdict": "proposal", "reason": "Needs a new store.", "sha": SHA})
        run = self.claim()
        self.assertEqual((run["stage"], run["model"]), ("survey", "opus"))
        self.finish(run, surveyed())
        self.assertEqual(self.ideas()["VI-1"]["state"], "ready")
        self.press("redirect", body={"kind": "change", "repo": REPO})
        self.finish(self.claim(), {"verdict": "proposal", "reason": "Still large.", "sha": SHA})
        self.assertEqual(self.ideas()["VI-1"]["state"], "set_aside")

    def test_a_change_set_aside_says_why_and_can_be_sent_back(self):
        self.sort()
        self.finish(self.claim(), {"verdict": "set_aside", "reason": "It already shows the age.", "sha": SHA})
        self.assertEqual((self.ideas()["VI-1"]["state"], self.ideas()["VI-1"]["note"]), ("set_aside", "It already shows the age."))
        self.press("approve", expect=409)
        self.press("retry")
        self.assertEqual(self.claim()["stage"], "research")

    def test_a_ready_change_must_be_whole(self):
        self.sort()
        run = self.claim()
        for bad in (researched(done_when=[]), researched(why=""), researched(sha="x"), researched(size="huge"), surveyed()):
            self.finish(run, bad, expect=400)


class DecisionTests(TaskLakeTestCase):
    def test_approving_a_change_makes_one_marked_job(self):
        self.ready_change()
        job = self.press("approve", body={"note": "Keep it subtle."})["job"]
        self.assertEqual(job["origin"], {"channel": "typed", "dump": "BD-1", "idea": "VI-1"})
        self.assertEqual((job["status"], job["task_ref"], job["repo"]), ("queued", "task-lake:VI-1", REPO))
        self.assertEqual(job["premise"]["checked_sha"], SHA)
        self.assertIn("Keep it subtle.", job["prompt"])
        self.assertNotIn("it should show how old each task is", job["prompt"])  # the dump's own words stay here
        self.press("approve", expect=409)
        self.assertEqual(self.ideas()["VI-1"]["job_id"], job["id"])

    def test_the_longest_work_order_still_fits_a_job(self):
        self.sort()
        limits = self.fixture.config["task_lake"]["limits"]
        prose, quote = "p" * limits["prose_max"], ("q\n" * limits["quote_max"])[: limits["quote_max"]]
        self.finish(self.claim(), researched(
            outcome=prose, why=prose, approach=prose, risk="r" * limits["short_max"],
            done_when=["d" * limits["done_when_item_max"]] * limits["done_when_max"],
            evidence=[{"path": "a" * limits["path_max"], "line": 1, "quote": quote, "shows": "s" * limits["shows_max"]}]
            * limits["evidence_max"]))
        job = self.press("approve", body={"note": "n" * limits["note_max"]})["job"]
        self.assertLessEqual(len(job["prompt"]), self.fixture.config["limits"]["prompt_max"])

    def test_a_result_that_was_replaced_since_the_page_was_read_is_not_approved(self):
        read = self.ready_change()
        self.press("redirect", body={"kind": "proposal", "repo": REPO})
        self.finish(self.claim(), surveyed())
        refused = self.press("approve", body={"result_run": read["result_run"]}, expect=409)
        self.assertEqual(refused["error"]["code"], "idea_looked_again")
        self.assertEqual((self.ideas()["VI-1"]["state"], "task_lake.approved" in self.kinds()), ("ready", False))
        self.press("approve")

    def test_an_approval_that_names_no_result_is_refused(self):
        self.ready_change()
        self.call("POST", ROOT + "/ideas/1/approve", self.approver, {}, 400)
        self.assertEqual(self.ideas()["VI-1"]["state"], "ready")

    def test_nobody_but_an_approver_decides(self):
        self.ready_change()
        for token in (self.notes_app, self.sender, self.triager, self.researcher, self.desk, self.reader):
            for verb in ("approve", "reject", "redirect", "retry"):
                self.press(verb, token=token, expect=403)

    def test_triage_can_never_start_a_voice_job_even_one_held_for_its_text(self):
        self.ready_change(approach="Rotate the API key and deploy to production.")
        job = self.press("approve")["job"]
        self.assertEqual(job["status"], "held")
        self.call("POST", "/v1/triage/mode", self.approver, {"mode": "act"})
        self.call("POST", "/v1/triage_reports", self.triager, {
            "decision": "run", "key": "c" * 64, "reason": "fine", "confidence": 1, "size": "small", "outside_effects": False,
            "model": "m", "job_id": job["id"]})
        body = {"preflight_digest": job["preflight"]["digest"]}
        status, data = self.request("POST", "/v1/jobs/%s/release" % job["id"], self.triager, body)
        self.assertGreaterEqual(status, 400, data)
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "held")

    def test_a_triager_is_told_why(self):
        self.ready_change()
        job = self.press("approve")["job"]
        with self.fixture.store.transaction() as connection:
            connection.execute("UPDATE jobs SET status = 'held' WHERE id = ?", (job["id"],))
        answer = self.call("POST", "/v1/jobs/%s/release" % job["id"], self.triager, {}, 409)
        self.assertEqual(answer["error"]["code"], "origin_needs_owner")

    def test_a_sender_cannot_pass_a_job_off_as_a_brain_dump(self):
        body = {"title": "t", "prompt": "p", "repo": REPO}
        self.call("POST", "/v1/jobs", self.sender, dict(body, task_ref="task-lake:VI-1"), 400)
        self.call("POST", "/v1/jobs", self.sender, dict(body, task_ref=" Task-Lake:VI-1"), 400)
        job = self.call("POST", "/v1/jobs", self.sender, dict(body, origin={"channel": "voice"}), 201)["job"]
        self.assertIsNone(job["origin"])

    def test_approving_a_proposal_starts_research_and_no_code(self):
        self.sort(sorted_idea(title="One login", kind="proposal", said=["maybe one login for both apps"]))
        self.finish(self.claim(), surveyed())
        self.assertEqual(self.press("approve", body={"note": "No guests."})["ideas"], ["VI-2"])
        self.assertEqual(self.fixture.jobs.list_jobs(), [])
        step = self.ideas()["VI-2"]
        self.assertEqual((step["kind"], step["state"], step["parent"]), ("change", "waiting", "VI-1"))
        self.assertIn("No guests.", step["ask"])

    def test_a_proposal_without_steps_cannot_be_started(self):
        self.sort(sorted_idea(kind="proposal"))
        self.finish(self.claim(), surveyed(recommendation="drop", steps=[]))
        self.press("approve", expect=409)
        self.press("reject", body={"reason": "not_worth_it"})

    def test_the_decision_record_keeps_the_words_and_the_answer_the_owner_decided_on(self):
        self.ready_change()
        self.press("reject", body={"reason": "not_worth_it", "note": "Later."})
        [row] = self.fixture.jobs.read_decisions(0, 0, 9)["decisions"]
        thing = row["about"]["thing"]
        self.assertEqual((row["gate"], row["choice"], row["note"], row["subject"]), ("start", "no", "Later.", "task-lake:VI-1"))
        self.assertTrue(thing["text"]["said"] and thing["text"]["result"] and thing["title"])

    def test_rejecting_needs_a_reason_from_the_list(self):
        self.ready_change()
        self.press("reject", expect=400)
        self.press("reject", body={"reason": "because"}, expect=400)
        idea = self.press("reject", body={"reason": "weak_case", "note": "Who asked?"})["idea"]
        self.assertEqual((idea["state"], idea["reason"], idea["decision_note"]), ("rejected", "weak_case", "Who asked?"))
        self.press("approve", expect=409)

    def test_an_idea_with_no_repo_waits_for_the_owner_to_place_it(self):
        self.sort(sorted_idea(repo=None))
        self.press("redirect", body={"kind": "change", "repo": None}, expect=400)
        self.press("redirect", body={"kind": "change", "repo": OTHER_REPO}, expect=400)
        self.press("redirect", body={"kind": "change", "repo": REPO.lower()})
        self.assertEqual(self.claim()["idea"]["repo"], REPO)

    def test_nothing_is_decided_while_it_is_being_looked_at(self):
        self.sort()
        self.claim()
        self.press("reject", body={"reason": "other"}, expect=409)
        self.press("redirect", body={"kind": "note", "repo": None}, expect=409)

    def test_decisions_carry_what_made_the_idea_and_what_it_came_to(self):
        self.sort(sorted_idea(), sorted_idea(title="Second", said=["right in the list"]))
        self.finish(self.claim(), researched())
        self.finish(self.claim(), researched())
        self.press("approve")
        self.press("redirect", 2, {"kind": "note", "repo": None})
        self.press("reject", 2, {"reason": "misheard"})
        answer = self.call("GET", ROOT + "/decisions", self.reader)
        self.assertEqual(answer["counts"], {"approved": 1, "rejected": 1, "merged": 0, "delivered": 0, "moved": 1, "reasons": {"misheard": 1}})
        first = next(one for one in answer["decisions"] if one["idea"] == "VI-1")
        self.assertEqual((first["sorted_by"]["prompt_sha256"], first["looked_at_by"]["commit"], first["job_status"]),
                         ("b" * 64, SHA, "queued"))
        second = next(one for one in answer["decisions"] if one["idea"] == "VI-2")
        self.assertEqual((second["first_kind"], second["kind"]), ("change", "note"))


class TrajectoryTests(TaskLakeTestCase):
    def trajectory(self, ref, expect=200):
        return self.call("GET", "/v1/trajectory?ref=" + ref, self.reader, expect=expect)

    def test_one_call_follows_an_idea_from_the_dump_to_the_job(self):
        self.ready_change()
        job = self.press("approve")["job"]["id"]
        for ref in ("task-lake:BD-1", "task-lake:VI-1", job):
            answer = self.trajectory(ref)
            self.assertEqual([node["ref"] for node in answer["nodes"]], ["task-lake:BD-1", "task-lake:VI-1", job])
            self.assertEqual([link["relation"] for link in answer["links"]], ["held", "became"])
        kinds = [event["kind"] for event in answer["events"]]
        for kind in ("task_lake.saved", "task_lake.sorted", "task_lake.idea_ready", "task_lake.approved", "job.enqueued"):
            self.assertIn(kind, kinds)
        self.assertEqual([node["cost_usd"] for node in answer["nodes"]], [0.5, 0.5, None])

    def test_two_ideas_of_one_dump_are_not_each_others_trajectory(self):
        self.sort(sorted_idea(), sorted_idea(title="Second", said=["right in the list"]))
        self.assertEqual([node["ref"] for node in self.trajectory("task-lake:VI-2")["nodes"]],
                         ["task-lake:BD-1", "task-lake:VI-2"])

    def test_an_unknown_or_malformed_ref_is_not_found(self):
        for ref in ("task-lake:VI-9", "jb_000000000000", "x", "a:b%27;--"):
            self.trajectory(ref, 404)
