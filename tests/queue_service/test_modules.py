"""The platform (SPEC, The trace): what keeps a module inside its own name, links, and event subjects."""
from __future__ import annotations

import sqlite3
import unittest

from queue_service import links, modules
from queue_service.task_lake import MODULE
from queue_service.store import Store
from queue_service.keys import route_roles
from tests.queue_service.support import ServiceFixture


def other(**fields):
    class Service:
        ROUTES = fields.pop("routes", [("GET", "/v1/other/list", ("reader",), "read")])
        LARGE_BODIES = {}

        def read(self, request):
            return 200, {}

    values = dict(name="other", path="/v1/other", ref_prefix="other", schema="CREATE TABLE IF NOT EXISTS other_things (n INTEGER);",
                  run_machines=lambda c, now: [], run_subject=lambda c, r, m: None, describe=lambda c, r: None,
                  service=lambda: Service)
    values.update(fields)
    return modules.Module(**values)


class ModuleCheckTests(unittest.TestCase):
    def refused(self, *listed):
        with self.assertRaises(modules.ModuleError):
            modules.check(listed, route_roles(), ["/v1/jobs"])

    def test_a_module_inside_its_own_name_passes(self):
        modules.check([MODULE, other()], route_roles(), ["/v1/jobs"])

    def test_a_table_index_or_trigger_outside_its_name_is_refused(self):
        self.refused(other(schema="CREATE TABLE jobs_extra (n INTEGER);"))
        self.refused(other(schema="CREATE TABLE other_a (n INTEGER); CREATE INDEX events_fast ON other_a (n);"))

    def test_a_route_outside_its_path_or_open_to_no_known_role_is_refused(self):
        for route in (("GET", "/v1/jobs/x", ("reader",), "read"), ("GET", "/v1/otherwise", ("reader",), "read"),
                      ("GET", "/v1/other/list", (), "read"), ("GET", "/v1/other/list", ("anyone",), "read"),
                      ("GET", "/v1/other/list", ("reader",), "missing")):
            with self.subTest(route=route):
                self.refused(other(routes=[route]))

    def test_modules_that_overlap_are_refused(self):
        self.refused(other(), other())
        self.refused(MODULE, other(path="/v1/task_lake/more"))
        self.refused(other(path="/v1/jobs"))


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ServiceFixture()
        self.addCleanup(self.fixture.cleanup)

    def rows(self):
        with self.fixture.store.reading() as connection:
            return [(row["from_ref"], row["relation"], row["to_ref"]) for row in
                    connection.execute("SELECT * FROM trace_links ORDER BY n")]

    def test_a_job_is_linked_to_its_task_and_free_text_is_not_a_ref(self):
        first = self.fixture.add_job(task_ref="tracker:ITEM-55")["id"]
        self.fixture.add_job(task_ref="something I thought of")
        self.assertEqual(self.rows(), [("tracker:ITEM-55", "became", first)])

    def test_links_and_events_cannot_be_changed(self):
        self.fixture.add_job(task_ref="tracker:ITEM-55")
        with self.fixture.store.transaction() as connection:
            for statement in ("UPDATE trace_links SET relation = 'x'", "DELETE FROM trace_links"):
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(statement)

    def test_a_job_event_is_about_its_job(self):
        job = self.fixture.add_job()["id"]
        self.assertEqual({event["subject"] for event in self.fixture.events(job)}, {job})

    def test_a_database_from_before_gets_its_links_once_and_keeps_its_events(self):
        job = self.fixture.add_job(task_ref="tracker:ITEM-55")["id"]
        with self.fixture.store.transaction() as connection:
            connection.executescript("DROP TABLE trace_links; DROP INDEX events_by_subject;"
                                     "ALTER TABLE jobs DROP COLUMN origin;" if sqlite3.sqlite_version_info >= (3, 35)
                                     else "DROP TABLE trace_links; DROP INDEX events_by_subject;")
            connection.execute("BEGIN IMMEDIATE")
        before = len(self.fixture.events())
        Store(self.fixture.state_dir, self.fixture.config)
        Store(self.fixture.state_dir, self.fixture.config)
        self.assertEqual(self.rows(), [("tracker:ITEM-55", "became", job)])
        self.assertEqual(len(self.fixture.events()), before)

    def test_a_walk_stops_at_its_limit_and_says_so(self):
        with self.fixture.store.transaction() as connection:
            for n in range(6):
                links.add(connection, 1.0, "x:A-1", "x:B-%d" % n, "held")
            answer = links.trajectory(connection, "x:A-1", (), 4, 10)
        self.assertEqual((len(answer["nodes"]), answer["cut"]), (4, True))
