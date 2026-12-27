"""Research, second round: a report may decline, blocks say their blast
radius, every candidate the proposer looks at is recorded, and a watch's topic is optional."""
from __future__ import annotations

import json

from tests.queue_service.support import REPO, OTHER_REPO
from tests.queue_service.test_research import (CONTEXT, KEY, T1, T2, T3, ResearchTestCase, block, report)

REASON = "These three tasks touch different parts and are better done one by one."


def declined_report(**fields) -> dict:
    body = {"verdict": "decline", "reason": REASON, "summary": "They only look alike.", "blocks": [],
            "left_out": [{"ticket": T1, "why": "Its own change."}, {"ticket": T2, "why": "Its own change."},
                         {"ticket": T3, "why": "Waits on the owner."}], "todo": []}
    body.update(fields)
    return body


class RoundTwoTestCase(ResearchTestCase):
    def declined(self) -> dict:
        job = self.running_research()
        status, data = self.put_report(job["id"], declined_report())
        self.assertEqual(status, 200, data)
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox, {"outcome": "research"})
        self.assertEqual(status, 200, data)
        return data["job"]

    def approve_plan(self, job_id):
        status, data = self.request("GET", "/v1/jobs/{}/research_report".format(job_id), self.reader)
        sha = data["sha256"] if status == 200 else "0" * 64
        return self.request("POST", "/v1/jobs/{}/approve_plan".format(job_id), self.approver, {"sha256": sha})


class DeclineTests(RoundTwoTestCase):
    def test_a_declined_report_ends_the_job_declined_with_the_reason_in_the_trace(self):
        job = self.declined()
        self.assertEqual(job["status"], "declined")
        self.assertIsNone(job["lease_until"])
        event = [e for e in self.fixture.events(job["id"]) if e["kind"] == "run.declined"][0]
        self.assertEqual(event["detail"]["reason"], REASON)
        self.assertIn(REASON, event["summary"])
        self.assertNotIn("run.reported", self.kinds(job["id"]))
        stored = self.request("GET", "/v1/jobs/{}/research_report".format(job["id"]), self.reader)[1]
        self.assertEqual(stored["report"], declined_report())

    def test_nothing_can_be_approved_rejected_requeued_or_cancelled_from_a_decline(self):
        job = self.declined()
        self.assertEqual(self.approve_plan(job["id"])[0], 409)
        for action in ("reject", "requeue", "cancel"):
            with self.subTest(action=action):
                status, data = self.request("POST", "/v1/jobs/{}/{}".format(job["id"], action), self.approver, {})
                self.assertEqual((status, data["error"]["code"]), (409, "wrong_state"))
        self.assertEqual(self.request("GET", "/v1/jobs/{}".format(job["id"]), self.reader)[1]["job"]["status"],
                         "declined")
        self.assertEqual(len(self.fixture.jobs.list_jobs()), 1)

    def test_declined_jobs_can_be_listed_by_status(self):
        job = self.declined()
        status, data = self.request("GET", "/v1/jobs?status=declined", self.reader)
        self.assertEqual(status, 200, data)
        self.assertEqual([j["id"] for j in data["jobs"]], [job["id"]])

    def test_a_decline_has_a_reason_no_blocks_and_leaves_out_every_task(self):
        bad = {
            "no reason": declined_report(reason=""),
            "a reason on two lines is fine but none is not": declined_report(reason=None),
            "blocks": declined_report(blocks=[block(tickets=(T1,))]),
            "a to-do": declined_report(todo=["Run it"]),
            "a task not left out": declined_report(left_out=[{"ticket": T1, "why": "x"}, {"ticket": T2, "why": "x"}]),
            "only context left out": declined_report(left_out=[{"ticket": CONTEXT, "why": "x"}]),
        }
        job = self.running_research()
        for name, body in bad.items():
            with self.subTest(name):
                status, data = self.put_report(job["id"], body)
                self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        # Context may be left out too, as long as every plannable task is.
        body = declined_report(left_out=declined_report()["left_out"] + [{"ticket": CONTEXT, "why": "Context."}])
        self.assertEqual(self.put_report(job["id"], body)[0], 200)

    def test_the_verdict_and_reason_are_checked(self):
        job = self.running_research()
        bad = [report(verdict="maybe"), report(verdict=None), report(reason=7), report(reason="x" * 2001),
               {k: v for k, v in report().items() if k != "verdict"},
               {k: v for k, v in report().items() if k != "reason"},
               report(blocks=[])]
        for body in bad:
            with self.subTest(body=str(body)[:80]):
                self.assertEqual(self.put_report(job["id"], body)[0], 400)
        self.assertEqual(self.put_report(job["id"], report(reason="They share the importer."))[0], 200)


class BlastRadiusTests(RoundTwoTestCase):
    def test_a_sentence_that_breaks_the_line_is_not_refused(self):
        job = self.running_research()
        two_lines = block(blast_radius={"level": "narrow", "why": "two\nlines"})
        self.assertEqual(self.put_report(job["id"], report(blocks=[two_lines]))[0], 200)

    def test_each_block_says_its_blast_radius_in_a_level_and_a_sentence(self):
        job = self.running_research()
        bad = [block(blast_radius=None), block(blast_radius="narrow"), block(blast_radius={"level": "tiny", "why": "x"}),
               block(blast_radius={"level": "narrow", "why": ""}),
               block(blast_radius={"level": "narrow", "why": "x" * 501}),
               block(blast_radius={"level": "narrow", "why": "x", "files": []})]
        without = {k: v for k, v in block().items() if k != "blast_radius"}
        for item in bad + [without]:
            with self.subTest(block=str(item.get("blast_radius"))[:60]):
                status, data = self.put_report(job["id"], report(blocks=[dict(item, tickets=[T1])]))
                self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        for level in ("narrow", "moderate", "broad"):
            body = report(blocks=[block(tickets=(T1,), blast_radius={"level": level, "why": "One module."})])
            self.assertNotEqual(self.put_report(job["id"], body)[1].get("error", {}).get("field"), "blocks[0].blast_radius")

    def test_the_coding_job_gets_the_touches_and_the_blast_radius(self):
        research = self.reported()
        first = self.approve_plan(research["id"])[1]["jobs"][0]
        self.assertIn("importer/read.py", first["prompt"])
        self.assertIn("narrow", first["prompt"])
        self.assertIn("Only the importer's row reader changes.", first["prompt"])


class OldReportTests(RoundTwoTestCase):
    def test_a_report_stored_before_verdicts_reads_back_and_is_approved_as_a_plan(self):
        job = self.running_research()
        old = report()
        del old["verdict"], old["reason"]
        del old["todo"]
        for item in old["blocks"]:
            del item["blast_radius"], item["todo"]
        # Stored as the first round stored it: straight into the append-only table.
        from hashlib import sha256
        text = json.dumps(old, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        with self.fixture.store.transaction() as connection:
            connection.execute("INSERT INTO research_reports (job_id, attempt, body, sha256, stored_at)"
                               " VALUES (?, 1, ?, ?, 0)", (job["id"], text, sha256(text.encode()).hexdigest()))
        status, data = self.request("POST", "/v1/jobs/{}/report".format(job["id"]), self.buildbox, {"outcome": "research"})
        self.assertEqual((status, data["job"]["status"]), (200, "reported"))
        self.assertEqual(self.request("GET", "/v1/jobs/{}/research_report".format(job["id"]), self.reader)[1]["report"],
                         old)
        status, data = self.approve_plan(job["id"])
        self.assertEqual(status, 200, data)
        self.assertEqual(len(data["jobs"]), 2)
        self.assertIn("importer/read.py", data["jobs"][0]["prompt"])
        self.assertIn("Not stated: this plan was written before blocks gave a to-do", data["jobs"][0]["prompt"])


class ProposalTests(RoundTwoTestCase):
    def proposal(self, watch_id, **fields) -> dict:
        body = {"watch_id": watch_id, "repo": REPO, "ticket_refs": [T1, T2], "key": KEY,
                "reason": "Both ask for the importer to skip empty rows.", "outcome": "skipped",
                "skip_reason": "already_evaluated"}
        body.update(fields)
        return {k: v for k, v in body.items() if v is not None}

    def propose(self, body, token=None):
        return self.request("POST", "/v1/research_proposals", token or self.researcher, body)

    def test_a_skipped_candidate_is_recorded_with_why(self):
        watch = self.add_watch()[1]["watch"]
        status, data = self.propose(self.proposal(watch["id"]))
        self.assertEqual(status, 201, data)
        event = [e for e in self.fixture.events() if e["kind"] == "research.proposed"][-1]
        self.assertEqual(event["actor"], "buildbox-research")
        detail = event["detail"]
        self.assertEqual((detail["watch_id"], detail["repo"], detail["ticket_refs"], detail["key"], detail["outcome"],
                          detail["skip_reason"]), (watch["id"], REPO, [T1, T2], KEY, "skipped", "already_evaluated"))
        self.assertIn("Both ask for the importer", detail["reason"])
        self.assertIn("already", event["summary"])

    def test_an_added_candidate_names_its_research_job(self):
        watch = self.add_watch()[1]["watch"]
        job = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY, ticket_refs=[T1, T2])[1]["job"]
        status, data = self.propose(self.proposal(watch["id"], outcome="added", skip_reason=None, job_id=job["id"]))
        self.assertEqual(status, 201, data)
        event = [e for e in self.fixture.events() if e["kind"] == "research.proposed"][-1]
        self.assertEqual((event["job_id"], event["detail"]["job_id"], event["detail"]["outcome"]),
                         (job["id"], job["id"], "added"))

    def test_an_added_candidate_must_name_a_research_job_with_its_key_in_its_repo(self):
        watch = self.add_watch()[1]["watch"]
        coding = self.add_job()
        other_key = self.add_research(self.researcher, watch_id=watch["id"], input_key="ab" * 32)[1]["job"]
        for job_id in (None, "jb_000000000000", coding["id"], other_key["id"], "nonsense"):
            with self.subTest(job_id=job_id):
                status, _ = self.propose(self.proposal(watch["id"], outcome="added", skip_reason=None, job_id=job_id))
                self.assertIn(status, (400, 404, 409))
        self.assertEqual([e for e in self.fixture.events() if e["kind"] == "research.proposed"], [])
        refusal = [e for e in self.fixture.events() if e["kind"] == "access.refused"][-1]
        self.assertEqual(refusal["detail"]["reason_code"], "proposal_job_mismatch")

    def test_an_added_candidate_must_match_its_jobs_tasks_and_watch(self):
        watch = self.add_watch()[1]["watch"]
        second = self.add_watch(topic="Another look")[1]["watch"]
        job = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY, ticket_refs=[T1, T2])[1]["job"]
        for name, fields in (("other tasks", {"ticket_refs": [T1, T3]}), ("more tasks", {"ticket_refs": [T1, T2, T3]}),
                             ("other watch", {"watch_id": second["id"]})):
            with self.subTest(name):
                body = self.proposal(watch["id"], outcome="added", skip_reason=None, job_id=job["id"])
                body.update(fields)
                status, data = self.propose(body)
                self.assertEqual((status, data["error"]["code"]), (409, "proposal_job_mismatch"), data)
        self.assertEqual([e for e in self.fixture.events() if e["kind"] == "research.proposed"], [])
        refusal = [e for e in self.fixture.events() if e["kind"] == "access.refused"][-1]
        self.assertEqual(refusal["detail"]["reason_code"], "proposal_job_mismatch")
        # The same tasks in another order still match.
        body = self.proposal(watch["id"], outcome="added", skip_reason=None, job_id=job["id"], ticket_refs=[T2, T1])
        self.assertEqual(self.propose(body)[0], 201)

    def test_the_fields_are_checked(self):
        watch = self.add_watch()[1]["watch"]
        bad = [self.proposal(watch["id"], ticket_refs=[T1]), self.proposal(watch["id"], ticket_refs=[T1, T1]),
               self.proposal(watch["id"], key="xyz"), self.proposal(watch["id"], reason="two\nlines"),
               self.proposal(watch["id"], reason=""), self.proposal(watch["id"], outcome="maybe"),
               self.proposal(watch["id"], skip_reason=None), self.proposal(watch["id"], skip_reason="bored"),
               self.proposal(watch["id"], job_id="jb_000000000000"), self.proposal(watch["id"], repo="not a slug"),
               self.proposal(watch["id"], extra="field"), self.proposal("1")]
        for body in bad:
            with self.subTest(body=str(body)[:100]):
                self.assertEqual(self.propose(body)[0], 400)
        for reason in ("already_evaluated", "task_held", "cap_reached", "over_limit"):
            self.assertEqual(self.propose(self.proposal(watch["id"], skip_reason=reason))[0], 201)

    def test_only_a_researcher_records_a_proposal_and_others_are_refused_in_the_trace(self):
        watch = self.add_watch()[1]["watch"]
        for token, actor in ((self.sender, "cli-sender"), (self.approver, "ui-approver"), (self.buildbox, "worker-buildbox")):
            with self.subTest(actor=actor):
                self.assertRefused("POST", "/v1/research_proposals", token, actor, body=self.proposal(watch["id"]))

    def test_the_watch_must_be_kept_for_the_repo_and_a_refusal_is_traced(self):
        other = self.add_watch(repo=OTHER_REPO)[1]["watch"]
        for watch_id in (other["id"], 99):
            status, data = self.propose(self.proposal(watch_id))
            self.assertEqual((status, data["error"]["code"]), (409, "no_such_watch"))
        refusal = [e for e in self.fixture.events() if e["kind"] == "access.refused"][-1]
        self.assertEqual(refusal["detail"]["reason_code"], "no_such_watch")


class OptionalTopicTests(RoundTwoTestCase):
    def test_a_watch_may_have_no_topic(self):
        status, data = self.add_watch(topic="")
        self.assertEqual((status, data["watch"]["topic"]), (201, ""))
        status, data = self.request("POST", "/v1/research/watches", self.approver, {"repo": OTHER_REPO})
        self.assertEqual((status, data["watch"]["topic"]), (201, ""))
        self.assertEqual(self.add_watch(topic="two\nlines")[0], 400)
        self.assertTrue(all("None" not in e["summary"] for e in self.fixture.events()))


class ResearcherAddTests(RoundTwoTestCase):
    """What the watcher adds is checked by the service, not left to the proposer."""

    def test_a_researcher_job_needs_its_candidate_key(self):
        watch = self.add_watch()[1]["watch"]
        status, data = self.add_research(self.researcher, watch_id=watch["id"])
        self.assertEqual((status, data["error"]["code"]), (400, "missing_field"), data)
        self.assertEqual(self.fixture.jobs.list_jobs(), [])
        # The owner's own research needs no key.
        self.assertEqual(self.add_research()[0], 201)

    def test_a_researcher_job_needs_two_or_more_tasks(self):
        watch = self.add_watch()[1]["watch"]
        status, data = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY, ticket_refs=[T1])
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        self.assertEqual(self.add_research(ticket_refs=[T1])[0], 201)

    def test_a_candidate_is_researched_once_and_a_second_add_is_refused_in_the_trace(self):
        watch = self.add_watch()[1]["watch"]
        self.assertEqual(self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY)[0], 201)
        status, data = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY)
        self.assertEqual((status, data["error"]["code"]), (409, "candidate_already_researched"), data)
        refusal = [e for e in self.fixture.events() if e["kind"] == "access.refused"][-1]
        self.assertEqual(refusal["detail"]["reason_code"], "candidate_already_researched")
        self.assertEqual(len(self.fixture.jobs.list_jobs()), 1)


P1, P2 = "tracker:ITEM-20", "tracker:ITEM-21"


class PrerequisiteTests(RoundTwoTestCase):
    """A research job may carry tasks of the owner's own that no block may cite."""

    def proposal(self, watch_id, **fields) -> dict:
        body = {"watch_id": watch_id, "repo": REPO, "ticket_refs": [T1], "prerequisite_refs": [P1], "key": KEY,
                "reason": "Settle the rule, then fix the importer.", "outcome": "skipped",
                "skip_reason": "already_evaluated"}
        body.update(fields)
        return {k: v for k, v in body.items() if v is not None}

    def propose(self, body):
        return self.request("POST", "/v1/research_proposals", self.researcher, body)

    def test_a_research_job_keeps_its_prerequisites_and_the_trace_names_them(self):
        status, data = self.add_research(prerequisite_refs=[P1, P2])
        self.assertEqual(status, 201, data)
        self.assertEqual(data["job"]["prerequisite_refs"], [P1, P2])
        stored = self.request("GET", "/v1/jobs/{}".format(data["job"]["id"]), self.reader)[1]["job"]
        self.assertEqual(stored["prerequisite_refs"], [P1, P2])
        event = [e for e in self.fixture.events(data["job"]["id"]) if e["kind"] == "job.enqueued"][0]
        self.assertEqual(event["detail"]["prerequisite_refs"], [P1, P2])

    def test_a_job_without_prerequisites_has_an_empty_list(self):
        self.assertEqual(self.add_research()[1]["job"]["prerequisite_refs"], [])

    def test_a_ref_is_in_one_list_only_and_a_coding_job_takes_none(self):
        for fields in ({"prerequisite_refs": [T1]}, {"prerequisite_refs": [CONTEXT]}, {"prerequisite_refs": [P1, P1]},
                       {"prerequisite_refs": "ITEM-20"}, {"prerequisite_refs": ["two\nlines"]}):
            with self.subTest(fields=fields):
                status, data = self.add_research(**fields)
                self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        status, data = self.request("POST", "/v1/jobs", self.sender,
                                    {"title": "A fix", "prompt": "Fix it.", "repo": REPO, "prerequisite_refs": [P1]})
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)

    def test_a_block_may_not_cite_a_prerequisite_but_it_may_be_left_out(self):
        job = self.running_research(prerequisite_refs=[P1])
        status, data = self.put_report(job["id"], report(blocks=[block(tickets=(T1, T2, T3)), block(tickets=(P1,))]))
        self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        self.assertIn("blocks[1].tickets", json.dumps(data["error"]))
        left = [{"ticket": P1, "why": "the owner decides the rule first."}]
        self.assertEqual(self.put_report(job["id"], report(left_out=left))[0], 200)

    def test_approving_the_plan_queues_no_job_for_a_prerequisite(self):
        job = self.reported(prerequisite_refs=[P1])
        self.assertEqual(self.approve_plan(job["id"])[0], 200)
        made = [j for j in self.fixture.jobs.list_jobs() if j["parent_job"] == job["id"]]
        self.assertEqual(len(made), 2)
        for coding in made:
            self.assertNotIn(P1, coding["ticket_refs"])
            self.assertIsNone(coding["prerequisite_refs"])

    def test_a_researcher_may_add_one_task_with_a_prerequisite(self):
        watch = self.add_watch()[1]["watch"]
        status, data = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY, ticket_refs=[T1],
                                         prerequisite_refs=[P1])
        self.assertEqual(status, 201, data)
        self.assertEqual((data["job"]["ticket_refs"], data["job"]["prerequisite_refs"]), ([T1], [P1]))

    def test_a_researcher_may_not_add_one_task_alone_or_prerequisites_alone(self):
        watch = self.add_watch()[1]["watch"]
        for fields in ({"ticket_refs": [T1]}, {"ticket_refs": [], "prerequisite_refs": [P1, P2]}):
            with self.subTest(fields=fields):
                status, data = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY, **fields)
                self.assertEqual((status, data["error"]["code"]), (400, "invalid_field"), data)
        self.assertEqual(self.fixture.jobs.list_jobs(), [])

    def test_a_proposal_records_its_prerequisites(self):
        watch = self.add_watch()[1]["watch"]
        status, data = self.propose(self.proposal(watch["id"]))
        self.assertEqual(status, 201, data)
        event = [e for e in self.fixture.events() if e["kind"] == "research.proposed"][-1]
        self.assertEqual((event["detail"]["ticket_refs"], event["detail"]["prerequisite_refs"]), ([T1], [P1]))
        self.assertIn("2 tasks", event["summary"])
        # A proposal with none records an empty list.
        status, data = self.propose(self.proposal(watch["id"], ticket_refs=[T1, T2], prerequisite_refs=None))
        self.assertEqual((status, data["proposal"]["prerequisite_refs"]), (201, []))

    def test_a_proposals_lists_are_checked(self):
        watch = self.add_watch()[1]["watch"]
        bad = [self.proposal(watch["id"], prerequisite_refs=None), self.proposal(watch["id"], ticket_refs=[]),
               self.proposal(watch["id"], ticket_refs=[], prerequisite_refs=[P1, P2]),
               self.proposal(watch["id"], prerequisite_refs=[T1]), self.proposal(watch["id"], prerequisite_refs=[P1, P1]),
               self.proposal(watch["id"], prerequisite_refs="ITEM-20")]
        for body in bad:
            with self.subTest(body=str(body)[:120]):
                self.assertEqual(self.propose(body)[0], 400)

    def test_an_added_proposal_must_match_its_jobs_prerequisites(self):
        watch = self.add_watch()[1]["watch"]
        job = self.add_research(self.researcher, watch_id=watch["id"], input_key=KEY, ticket_refs=[T1],
                                prerequisite_refs=[P1])[1]["job"]
        for name, fields in (("none", {"ticket_refs": [T1, T2], "prerequisite_refs": None}),
                             ("another", {"prerequisite_refs": [P2]}), ("more", {"prerequisite_refs": [P1, P2]})):
            with self.subTest(name):
                body = self.proposal(watch["id"], outcome="added", skip_reason=None, job_id=job["id"], **fields)
                status, data = self.propose(body)
                self.assertEqual((status, data["error"]["code"]), (409, "proposal_job_mismatch"), data)
        body = self.proposal(watch["id"], outcome="added", skip_reason=None, job_id=job["id"])
        self.assertEqual(self.propose(body)[0], 201)

