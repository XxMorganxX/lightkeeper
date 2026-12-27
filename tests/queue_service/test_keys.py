from __future__ import annotations

import hashlib
import sqlite3
import unittest

from queue_service import keys as key_rules
from queue_service.errors import ServiceError
from queue_service.keys import HOST, Caller
from tests.queue_service.support import OTHER_REPO, REPO, START_TIME, ServiceFixture

PAGE = Caller("desk-page", "approver")
DAY = 86400


class KeyTestCase(unittest.TestCase):
    def setUp(self):
        self.fixture = ServiceFixture()
        self.addCleanup(self.fixture.cleanup)
        self.keys = self.fixture.keys

    def refused(self, code, call, *args, **fields):
        with self.assertRaises(ServiceError) as raised:
            call(*args, **fields)
        self.assertEqual(raised.exception.code, code, raised.exception.details)
        return raised.exception

    def source(self, name="home-tasks", **fields):
        return self.keys.create(name, "source", **dict({"source": "home-tasks"}, **fields))

    def last_event(self):
        return self.fixture.events()[-1]


class MakingKeysTests(KeyTestCase):
    def test_a_key_is_lk_and_32_random_bytes_in_hex(self):
        self.assertRegex(self.keys.create("cli", "sender"), r"\Alk_[0-9a-f]{64}\Z")

    def test_only_the_sha256_is_stored(self):
        key = self.keys.create("cli", "sender")
        with self.fixture.store.reading() as connection:
            stored = "\n".join(connection.iterdump())
        self.assertNotIn(key[3:], stored)
        self.assertIn(hashlib.sha256(key.encode()).hexdigest(), stored)

    def test_who_holds_a_key_comes_back_with_what_it_may_do(self):
        self.assertEqual(self.keys.authenticate(self.keys.create("desk-worker", "worker", machine="desk", repos=[REPO])),
                         Caller("desk-worker", "worker", "desk", repos=(REPO,)))
        self.assertEqual(self.keys.authenticate(self.source(can=["results", "tasks"], tasks_per_day=5)),
                         Caller("home-tasks", "source", source="home-tasks", can=("tasks", "results"), tasks_per_day=5))

    def test_a_source_key_gets_the_usual_rights_and_daily_cap(self):
        caller = self.keys.authenticate(self.source())
        self.assertEqual((caller.can, caller.tasks_per_day), (("tasks", "results"), 1000))

    def test_the_machine_of_another_role_is_a_label_and_owns_nothing(self):
        caller = self.keys.authenticate(self.keys.create("desk-page", "approver", machine="desk"))
        self.assertIsNone(caller.machine)
        self.assertEqual(self.keys.get("desk-page")["machine"], "desk")

    def test_a_reader_reads_everything_unless_it_is_held_to_results(self):
        self.assertEqual(self.keys.authenticate(self.keys.create("all", "reader")).can, ())
        self.assertEqual(self.keys.authenticate(self.keys.create("some", "reader", can=["results"])).can, ("results",))
        self.assertEqual(self.keys.get("some")["can"], ["results"])

    def test_a_name_is_never_used_twice(self):
        self.keys.create("cli", "sender")
        self.keys.revoke("cli")
        self.refused("key_name_taken", self.keys.create, "cli", "sender")

    def test_what_a_key_cannot_be_is_refused(self):
        for fields in (dict(role="worker"), dict(role="admin"), dict(role="source"), dict(role="source", source="Home"),
                       dict(role="source", source="task-lake"), dict(role="source", source="scouts"), dict(role="source", source="jb"),
                       dict(role="source", source="x1", can=[]), dict(role="source", source="x1", can=["approve"]),
                       dict(role="source", source="x1", can=["tasks", "tasks"]), dict(role="source", source="x1", can="tasks"),
                       dict(role="source", source="x1", tasks_per_day=0), dict(role="source", source="x1", tasks_per_day=True),
                       dict(role="sender", source="x1"), dict(role="sender", can=["tasks"]), dict(role="reader", repos=[REPO]),
                       dict(role="reader", can=["tasks"]), dict(role="reader", can=[]), dict(role="reader", source="x1"),
                       dict(role="sender", repos=[]), dict(role="sender", repos=["x"]), dict(role="sender", repos=[REPO, REPO.upper()]),
                       dict(role="sender", expires_at=START_TIME), dict(role="sender", expires_at="soon"),
                       dict(role="sender", note="a\nb"), dict(role="sender", note="x" * 201), dict(role="sender", machine="Desk!"),
                       dict(role="sender", color="blue")):
            with self.subTest(fields=fields):
                self.refused("invalid_field", self.keys.make, dict(fields, name="x"))
        for name in ("", "-x", "a b", "a/b", None, "x" * 65):
            with self.subTest(name=name):
                self.refused("invalid_field", self.keys.make, {"name": name, "role": "sender"})
        self.assertEqual(self.keys.list(), [])

    def test_only_so_many_keys_work_at_once(self):
        self.keys.settings["active_max"] = 2
        self.keys.create("a", "sender")
        self.keys.create("b", "sender")
        self.refused("too_many_keys", self.keys.create, "c", "sender")
        self.keys.revoke("a")
        self.keys.create("c", "sender")

    def test_the_database_itself_refuses_to_change_or_forget_a_key(self):
        self.keys.create("cli", "sender")
        self.keys.revoke("cli")
        for statement in ("UPDATE api_keys SET role = 'approver'", "UPDATE api_keys SET revoked_at = NULL", "DELETE FROM api_keys"):
            with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                with self.fixture.store.transaction() as connection:
                    connection.execute(statement)

    def test_two_keys_of_one_source_are_one_holder_and_no_other_name_is(self):
        first, second = (self.keys.authenticate(self.source(name)) for name in ("one", "two"))
        self.assertEqual(first.holder, second.holder)
        self.assertNotEqual(first.holder, Caller("home-tasks", "sender").holder)


class KeysThatAreOverTests(KeyTestCase):
    def over(self, key, code):
        self.assertEqual(self.refused(code, self.keys.authenticate, key).status, 401)

    def test_a_revoked_key_says_so(self):
        key = self.keys.create("cli", "sender")
        self.keys.revoke("cli")
        self.over(key, "key_revoked")
        self.refused("key_not_found", self.keys.revoke, "cli")
        self.refused("key_not_found", self.keys.revoke, "nobody")

    def test_a_key_ends_when_its_time_is_up(self):
        key = self.keys.create("cli", "sender", expires_at=START_TIME + 8 * DAY)
        self.assertEqual(self.keys.get("cli")["state"], "active")
        self.fixture.clock.advance(2 * DAY)
        self.assertEqual(self.keys.get("cli")["state"], "expiring")
        self.keys.authenticate(key)
        self.fixture.clock.advance(6 * DAY)
        self.over(key, "key_expired")
        self.assertEqual(self.keys.get("cli")["state"], "expired")

    def test_a_replaced_key_works_for_a_while_and_the_new_one_at_once(self):
        old = self.source()
        new = self.keys.rotate("home-tasks", 60)
        self.assertEqual(self.keys.authenticate(old), self.keys.authenticate(new))
        self.fixture.clock.advance(60)
        self.over(old, "key_replaced")
        self.keys.authenticate(new)
        shown = self.keys.get("home-tasks")
        self.assertEqual((shown["rotated_at"], shown["old_ends_at"]), (START_TIME, START_TIME + 60))

    def test_no_overlap_ends_every_older_key_too(self):
        first = self.keys.create("cli", "sender")
        second = self.keys.rotate("cli", 600)
        third = self.keys.rotate("cli", 0)
        self.over(first, "key_replaced")
        self.over(second, "key_replaced")
        self.keys.authenticate(third)

    def test_a_later_rotation_never_gives_an_old_key_more_time(self):
        first = self.keys.create("cli", "sender")
        self.keys.rotate("cli", 60)
        self.keys.rotate("cli", 600)
        self.fixture.clock.advance(60)
        self.over(first, "key_replaced")

    def test_a_key_that_is_over_is_not_replaced(self):
        self.keys.create("cli", "sender")
        self.keys.create("short", "sender", expires_at=START_TIME + 1)
        self.keys.revoke("cli")
        self.fixture.clock.advance(1)
        self.refused("key_over", self.keys.rotate, "cli")
        self.refused("key_over", self.keys.rotate, "short")
        self.refused("key_not_found", self.keys.rotate, "nobody")
        self.refused("invalid_field", self.keys.rotate, "cli", DAY + 1)

    def test_removing_a_source_ends_all_its_keys(self):
        keys = [self.source("one"), self.source("two")]
        other = self.source("three", source="other-app")
        with self.fixture.store.transaction() as connection:
            self.assertEqual(key_rules.revoke_of_source(self.keys, connection, "home-tasks", PAGE, START_TIME), ["one", "two"])
        for key in keys:
            self.over(key, "key_revoked")
        self.keys.authenticate(other)


    def test_a_machine_is_listed_until_the_last_of_its_worker_keys_is_taken_away(self):
        fixture = self.fixture
        fixture.heartbeat()
        machine = fixture.buildbox.machine
        self.keys.create("first", "worker", machine=machine)
        self.assertIn(machine, [one["machine"] for one in fixture.jobs.list_workers()])
        fixture.jobs.prefer_machine(fixture.approver, {"repo": "octo/demo", "machine": machine})
        self.keys.create("second", "worker", machine=machine)
        self.keys.revoke("first")
        self.assertIn(machine, [one["machine"] for one in fixture.jobs.list_workers()])
        self.keys.revoke("second")
        self.assertNotIn(machine, [one["machine"] for one in fixture.jobs.list_workers()])
        self.assertEqual(fixture.jobs.preferred_machines(), {})


class WhoMayMakeWhichTests(KeyTestCase):
    def test_from_the_page_no_key_that_decides_or_runs_work_is_made_or_replaced(self):
        for role in ("approver", "worker", "triager", "researcher"):
            fields = {"machine": "desk"} if role == "worker" else {}
            self.assertEqual(self.refused("key_made_on_host", self.keys.create, "new", role, actor=PAGE, **fields).status, 403)
            self.keys.create("a-" + role, role, **fields)
            self.refused("key_made_on_host", self.keys.rotate, "a-" + role, actor=PAGE)
        for role in ("sender", "reader", "source"):
            self.keys.create("p-" + role, role, actor=PAGE, **({"source": "x1"} if role == "source" else {}))
            self.keys.rotate("p-" + role, actor=PAGE)

    def test_the_page_cannot_cut_off_itself_or_the_last_key_that_decides(self):
        self.keys.create("desk-page", "approver")
        self.keys.create("couch-page", "approver")
        self.refused("key_in_use_here", self.keys.revoke, "desk-page", PAGE)
        self.keys.revoke("couch-page", PAGE)
        self.refused("last_approver_key", self.keys.revoke, "desk-page", Caller("couch-page", "approver"))
        self.keys.revoke("desk-page", HOST)

    def test_an_expired_key_that_decides_does_not_count_as_another(self):
        self.keys.create("desk-page", "approver")
        self.keys.create("short", "approver", expires_at=START_TIME + 1)
        self.fixture.clock.advance(1)
        self.refused("last_approver_key", self.keys.revoke, "desk-page", Caller("other", "approver"))


class TraceTests(KeyTestCase):
    def test_making_replacing_and_taking_away_are_traced_with_what_the_key_may_do(self):
        self.source(repos=[REPO])
        event = self.last_event()
        self.assertEqual((event["kind"], event["actor"], event["actor_role"]), ("key.created", "host", "admin"))
        self.assertEqual(event["detail"], {"key": "home-tasks", "role": "source", "machine": None, "source": "home-tasks",
                                           "can": ["tasks", "results"], "repos": [REPO], "tasks_per_day": None,
                                           "expires_at": None, "via": "host"})
        self.keys.rotate("home-tasks", 60, PAGE)
        event = self.last_event()
        self.assertEqual((event["kind"], event["actor"], event["detail"]["old_ends_at"], event["detail"]["via"]),
                         ("key.rotated", "desk-page", START_TIME + 60, "page"))
        self.keys.revoke("home-tasks", PAGE)
        self.assertEqual(self.last_event()["kind"], "key.revoked")

    def test_no_event_holds_a_key(self):
        keys = [self.source(), self.keys.rotate("home-tasks", 0), "lk_" + "9" * 64]
        for key in keys[::2]:
            with self.assertRaises(ServiceError):
                self.keys.authenticate(key)
        self.keys.watch.write_down(everything=True)
        for event in self.fixture.events():
            for key in keys:
                self.assertNotIn(key[3:11], repr(event))

    def test_an_old_key_that_is_still_used_is_traced_at_most_hourly_with_the_count(self):
        key = self.keys.create("cli", "sender")
        self.keys.revoke("cli")
        for _ in range(3):
            self.refused("key_revoked", self.keys.authenticate, key)
        self.fixture.clock.advance(3600)
        self.keys.watch.write_down()
        self.keys.watch.write_down()
        told = [event for event in self.fixture.events() if event["kind"] == "key.refused"]
        self.assertEqual([(event["actor"], event["actor_role"], event["detail"]) for event in told],
                         [("cli", "sender", {"key": "cli", "why": "revoked", "times": times}) for times in (1, 2)])

    def test_unknown_keys_are_counted_by_the_minute_and_limited_without_touching_a_good_one(self):
        good = self.keys.create("cli", "sender")
        codes = []
        for _ in range(32):
            with self.assertRaises(ServiceError) as raised:
                self.keys.authenticate("lk_" + "0" * 64)
            codes.append(raised.exception.code)
        self.assertEqual(codes, ["unauthorized"] * 30 + ["too_many_failed_keys"] * 2)
        self.keys.authenticate(good)
        self.keys.watch.write_down()
        self.assertNotIn("keys.unknown", self.fixture.event_kinds())
        self.fixture.clock.advance(60)
        self.keys.watch.write_down()
        self.keys.watch.write_down()
        told = [event for event in self.fixture.events() if event["kind"] == "keys.unknown"]
        self.assertEqual([(event["actor"], event["detail"]) for event in told], [("service", {"times": 32})])
        self.refused("unauthorized", self.keys.authenticate, "lk_" + "0" * 64)

    def test_anything_that_is_not_a_key_is_unknown(self):
        self.keys.create("cli", "sender")
        for value in ("nonsense", "", None, "lk_" + "g" * 64, "lk_" + "0" * 64 + "\n"):
            self.refused("unauthorized", self.keys.authenticate, value)


class ToldTests(KeyTestCase):
    """What the owner sees of it: the bell, and the list of what needs them."""

    def bell(self):
        return [(item["kind"], item["what"]) for item in self.fixture.jobs.notifications(None, 30)["items"]]

    def attention(self):
        return [(item["kind"], item["what"]) for item in self.fixture.jobs.attention()["items"]]

    def test_the_bell_tells_of_a_key_the_page_made_and_not_of_one_made_on_the_host(self):
        self.source("on-the-host")
        self.keys.create("from-the-page", "sender", actor=PAGE)
        self.assertEqual(self.bell(), [("key_made", "The page made an API key, from-the-page. If that was not you, take it away.")])

    def test_the_bell_tells_of_an_old_key_in_use(self):
        key = self.source()
        self.keys.revoke("home-tasks")
        self.refused("key_revoked", self.keys.authenticate, key)
        self.assertEqual(self.bell(), [("key_refused", "Something still uses the key home-tasks, which was revoked.")])

    def test_a_key_that_ends_soon_needs_attention_until_it_has_ended(self):
        self.source(expires_at=START_TIME + 8 * DAY)
        self.assertEqual(self.attention(), [])
        self.fixture.clock.advance(6 * DAY)
        self.assertEqual(self.attention(), [("key_ending", "The API key home-tasks ends in 2 days.")])
        self.fixture.clock.advance(2 * DAY)
        self.assertEqual(self.attention(), [])

    def test_a_machine_whose_key_has_ended_needs_attention_until_it_is_taken_away(self):
        self.keys.create("desk-worker", "worker", machine="desk", expires_at=START_TIME + 1)
        self.fixture.clock.advance(1)
        self.assertEqual(self.attention(), [("key_ended", "The key of desk has ended, so that machine does nothing.")])
        self.keys.revoke("desk-worker")
        self.assertEqual(self.attention(), [])


class UseTests(KeyTestCase):
    def test_the_last_use_is_written_at_most_once_a_minute(self):
        self.keys.create("cli", "sender")
        self.assertIsNone(self.keys.get("cli")["last_used_at"])
        for seconds, expected in ((0, START_TIME), (59, START_TIME), (1, START_TIME + 60)):
            self.fixture.clock.advance(seconds)
            self.keys.watch.used("cli")
            self.assertEqual(self.keys.get("cli")["last_used_at"], expected)

    def test_a_busy_database_never_fails_a_call_over_the_last_use(self):
        self.keys.create("cli", "sender")
        self.fixture.config["sqlite_busy_timeout_ms"] = 1
        with self.fixture.store.transaction():
            self.keys.watch.used("cli")
        self.assertIsNone(self.keys.get("cli")["last_used_at"])

    def test_a_source_that_calls_too_often_is_told_how_long_to_wait(self):
        self.keys.settings["source_requests_per_minute"] = 2
        self.assertEqual([self.keys.watch.wait_before_next("a") for _ in range(2)], [None, None])
        self.fixture.clock.advance(20)
        self.assertEqual(self.keys.watch.wait_before_next("a"), 40)
        self.assertIsNone(self.keys.watch.wait_before_next("b"))
        self.fixture.clock.advance(40)
        self.assertIsNone(self.keys.watch.wait_before_next("a"))


class LimitTests(KeyTestCase):
    BODY = {"title": "t", "prompt": "p"}

    def test_a_sender_limited_to_repos_adds_no_job_elsewhere(self):
        caller = Caller("ci", "sender", repos=(REPO,))
        self.fixture.jobs.add_job(caller, dict(self.BODY, repo=REPO.upper()))
        self.refused("key_repo_not_allowed", self.fixture.jobs.add_job, caller, dict(self.BODY, repo=OTHER_REPO))

    def test_a_worker_limited_to_repos_is_never_given_work_in_another(self):
        worker = Caller("desk-worker", "worker", "desk", repos=(REPO,))
        self.fixture.jobs.heartbeat(worker, {"state": "ready", "repos": [REPO, OTHER_REPO]})
        self.assertEqual(self.fixture.jobs.list_workers()[0]["repos"], [REPO])
        self.fixture.add_released_job(repo=OTHER_REPO)
        self.assertIsNone(self.fixture.jobs.claim(worker)["job"])


if __name__ == "__main__":
    unittest.main()
