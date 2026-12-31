
from queue_service.errors import ServiceError
from tests.queue_service.test_execution_graph import BASE
from tests.queue_service.test_execution_graph import GraphCase, SESSION_A, HEAD
from tests.queue_service.test_research import T1, T2, T3, CONTEXT
from tests.queue_service.test_plan_check import plan, answer


class PlanTests(GraphCase):
    def claim(self, job):
        self.id = job["id"]
        keys = dict(kinds=["research", "check", "code"], graph_versions=[1, 2, 3])
        claimed = self.jobs.claim(self.f.buildbox, keys)["job"]
        self.assertEqual(self.id, claimed["id"])
        self.jobs.start(self.f.buildbox, self.id, {"session_id": SESSION_A, "branch": claimed["branch"]})
        self.step = self.jobs.assignment(self.f.buildbox, self.id)

    def start_plan(self, prerequisites=(), **changes):
        self.f.heartbeat()
        keys = self.f.offer(*(ref.split(":")[1] for ref in (T1, T2, T3)))
        self.claim(self.f.add_released_job(kind="research", ticket_refs=list(keys),
                                           context_refs=[CONTEXT], note_paths=[],
                                           prerequisite_refs=list(prerequisites)))
        body = dict(plan(), **changes, shared_checks=["import and export"], ticket_findings=[
            dict(ref=t, verdict="confirmed", evidence="ticket gap") for t in keys])
        self.assertEqual(self.advance(body), "plan_challenge")
        with self.assertRaises(ServiceError):
            self.jobs.store_research_report(self.f.buildbox, self.id, body)
        self.advance(dict(verdict="sound", evidence="independent blocks"))
        receipt = self.jobs.store_research_report(self.f.buildbox, self.id, body)
        self.report("research")
        return receipt

    def test_a_prerequisite_may_be_left_out_of_a_graph_plan_and_gets_no_job(self):
        rule = "tracker:ITEM-20"
        receipt = self.start_plan([rule], left_out=[{"ticket": rule, "why": "the owner decides the rule first."}])
        children = self.jobs.approve_plan(self.f.approver, self.id, receipt)["jobs"]
        self.assertTrue(children)
        for child in children:
            self.assertNotIn(rule, child["ticket_refs"])

    def test_a_graph_plan_may_not_leave_out_a_task_it_was_never_given(self):
        with self.assertRaises(ServiceError):
            self.start_plan(left_out=[{"ticket": "tracker:ITEM-20", "why": "Unknown to this job."}])

    def test_stale_plan(self):
        receipt = self.start_plan()
        self.f.offer("ITEM-1", outcome="Something else.")
        with self.assertRaises(ServiceError) as refused:
            self.jobs.approve_plan(self.f.approver, self.id, receipt)
        self.assertEqual((refused.exception.code, refused.exception.details), ("plan_task_changed", {"ref": T1}))
        self.assertEqual([job["kind"] for job in self.jobs.list_jobs()], ["research"])

    def test_the_press_on_a_plan_approves_each_task_it_carries(self):
        receipt = self.start_plan()
        first, second = self.jobs.approve_plan(self.f.approver, self.id, receipt)["jobs"]
        key = self.f.source_key()
        news = self.f.sources.news(key, "tracker", 0, None)["news"]
        self.assertEqual([(item["what"], item["ref"], item["job"]) for item in news], [
            ("approved", "ITEM-1", first["id"]), ("approved", "ITEM-2", first["id"]), ("approved", "ITEM-3", second["id"])])
        # One of the two tasks of the first job is taken back before anyone began: that job goes, the other stays.
        self.f.sources.withdraw(key, "tracker", "ITEM-1")
        self.assertEqual([self.jobs.get_job(job["id"])["status"] for job in (first, second)], ["cancelled", "queued"])
        lapsed = [item for item in self.f.sources.news(key, "tracker", 0, None)["news"] if item["what"] == "lapsed"]
        self.assertEqual([(item["ref"], item["reason"][:28]) for item in lapsed],
                         [("ITEM-1", "tracker took the task back b"), ("ITEM-2", "It was to be done together w")])

    def test_a_plan_is_not_started_when_one_of_its_tasks_may_not_start(self):
        receipt = self.start_plan()
        self.f.offer("ITEM-2", blocked="Wait for the release.")
        with self.assertRaises(ServiceError) as refused:
            self.jobs.approve_plan(self.f.approver, self.id, dict(receipt, check_only=True))
        self.assertEqual((refused.exception.code, refused.exception.details),
                         ("plan_task_cannot_start", {"ref": T2, "why": "Wait for the release."}))

    def two_deliveries(self):
        receipt = self.start_plan()
        parent = self.id
        children = self.jobs.approve_plan(self.f.approver, parent, receipt)["jobs"]
        for i, child in enumerate(children):
            self.claim(child)
            checks = [dict(id=str(n), ref=child["ticket_refs"][n], expected=text, method="test")
                      for n, text in enumerate(child["required_checks"])]
            self.advance(dict(verdict="confirmed", problem="import", approach="fix", scope="small", risks=[],
                              ready=True, evidence="source", criteria=checks))
            self.advance(dict(verdict="confirmed", evidence="file", order_holds=True))
            self.advance(dict(status="done", tests=["unit"], explanation="fixed"), HEAD)
            self.advance(dict(summary="ok", high_alert=False, criteria=[
                dict(id=c["id"], result="met", evidence="tests") for c in checks]), HEAD)
            self.advance(dict(ci=[], ci_files_without_checks=[dict(file="README.md", why="It has no tests.")], gaps=[], follow_ups=[], related=[], summary="ok"), HEAD)
            self.ready()
        check = next(j for j in self.jobs.list_jobs() if j["kind"] == "check")
        self.claim(check)
        return parent, children

    def test_combined_check_unknown_is_incomplete(self):
        parent, children = self.two_deliveries()
        body = answer(shared_results=[dict(criterion=1, result="unverified", evidence="no database")])
        self.advance(body)
        self.assertEqual(self.jobs.store_check_report(self.f.buildbox, self.id, body)["verdict"], "incomplete")
        self.report("check")
        self.assertTrue(self.jobs.review_packet(children[0]["id"])["merge_blockers"])
        self.assertEqual(len(self.jobs.plan_assessment(parent)["tickets"]), 3)


    def checked(self, parent, body):
        self.advance(body)
        self.jobs.store_check_report(self.f.buildbox, self.id, body)
        self.report("check")
        return self.jobs.plan_assessment(parent)

    def proof(self, job):
        return dict(packet_digest=self.jobs.review_packet(job["id"])["packet_digest"])

    def test_accepting_one_run_leaves_the_check_of_the_others_as_it_is(self):
        parent, children = self.two_deliveries()
        before = self.checked(parent, answer(shared_results=[dict(criterion=1, result="met", evidence="integration test")]))
        self.assertEqual(before["state"], "pass")
        for number, how in enumerate(("pull_request", "branch")):
            self.f.accept(children[number]["id"], how, **self.proof(children[number]))
            self.assertEqual(self.jobs.plan_assessment(parent)["digest"], before["digest"])
            self.f.deliver(self.f.buildbox, children[number]["id"])
            self.assertEqual(self.jobs.plan_assessment(parent)["digest"], before["digest"])
        self.assertEqual([j["status"] for j in self.jobs.list_jobs() if j["kind"] == "check"], ["checked"])

    def test_first_merge_voids_the_check_of_the_second_and_schedules_a_new_one(self):
        parent, children = self.two_deliveries()
        body = answer(shared_results=[dict(criterion=1, result="met", evidence="integration test")])
        original = self.checked(parent, body)
        self.assertEqual(original["state"], "pass")
        user = self.f.approver
        self.f.host.branch_heads["main"] = BASE
        for number, child in enumerate(children):
            self.f.accept_and_deliver(self.f.buildbox, child["id"], pr_number=number + 1, **self.proof(child))
        proofs = [self.proof(child) for child in children]
        self.assertEqual(self.f.press_merge(user, children[0]["id"], proofs[0])["status"], "merged")
        with self.assertRaises(ServiceError):
            self.f.press_merge(user, children[1]["id"], proofs[1])
        self.assertEqual(len(self.f.host.calls_named("merge")), 1)
        check, = [j for j in self.jobs.list_jobs() if j["kind"] == "check" and j["status"] == "queued"]
        self.claim(check)
        body["runs"] = body["runs"][1:]
        self.checked(parent, body)
        refreshed = self.jobs.review_packet(children[1]["id"])
        self.assertFalse(refreshed["merge_blockers"])
        self.assertNotEqual(original["digest"], refreshed["parent_evidence_digest"])
        with self.f.store.reading() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM plan_assessments WHERE parent=?", (parent,)).fetchone()[0], 2)
        # The owner's approval was for the task's text, and a connector cannot take that back for good.
        self.f.offer("ITEM-3", outcome="Rewritten while it waited.")
        changed = self.jobs.review_packet(children[1]["id"])
        proof = dict(head_sha=HEAD, packet_digest=changed["packet_digest"])
        with self.assertRaises(ServiceError) as refused:
            self.f.press_merge(user, children[1]["id"], proof)
        self.assertEqual(refused.exception.code, "changed_tasks_not_seen")
        # The page tells it from a blocker that no answer lifts.
        self.assertEqual(changed["lifted_by_reading"], changed["merge_blockers"])
        proof["changed_tasks_seen"] = changed["changed_tasks"]
        self.assertEqual(self.f.press_merge(user, children[1]["id"], proof)["status"], "merged")
        approved = [event for event in self.f.events(children[1]["id"]) if event["kind"] == "job.approved"][-1]
        self.assertEqual(approved["detail"]["changed_tasks_seen"], changed["changed_tasks"])
        self.assertEqual(list(changed["changed_tasks"]), [T3])
