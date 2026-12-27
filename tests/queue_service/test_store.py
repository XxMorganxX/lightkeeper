from __future__ import annotations

import os
import sqlite3
import stat
import unittest

from queue_service.store import Store
from tests.queue_service.support import ServiceFixture


class StoreFileTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ServiceFixture()

    def tearDown(self):
        self.fixture.cleanup()

    def test_state_dir_is_private_to_the_owner(self):
        mode = stat.S_IMODE(os.stat(self.fixture.state_dir).st_mode)
        self.assertEqual(mode, 0o700)

    def test_database_file_is_private_to_the_owner(self):
        mode = stat.S_IMODE(os.stat(self.fixture.store.database_path).st_mode)
        self.assertEqual(mode, 0o600)

    def test_a_stored_result_can_be_neither_changed_nor_removed(self):
        self.fixture.jobs.heartbeat(self.fixture.buildbox, {"state": "ready", "repos": ["octo/demo"]})
        self.fixture.run_to_review(self.fixture.buildbox, self.fixture.add_released_job()["id"])
        for statement in ("UPDATE results SET body = '{}'", "DELETE FROM results"):
            connection = self.fixture.store.connect()
            try:
                with self.assertRaises(sqlite3.DatabaseError) as raised:
                    connection.execute(statement)
                self.assertIn("append-only", str(raised.exception))
            finally:
                connection.close()

    def test_a_database_has_an_id_that_it_keeps_and_no_other_has(self):
        store, other = self.fixture.store, ServiceFixture()
        self.addCleanup(other.cleanup)
        self.assertRegex(store.installation, r"\Ain_[0-9a-f]{16}\Z")
        self.assertEqual(Store(store.state_dir, self.fixture.config).installation, store.installation)
        self.assertNotEqual(other.store.installation, store.installation)

    def test_database_uses_write_ahead_logging(self):
        connection = self.fixture.store.connect()
        try:
            mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(mode, "wal")


class EventsAppendOnlyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ServiceFixture()
        self.fixture.add_job()

    def tearDown(self):
        self.fixture.cleanup()

    def _raw_connection(self):
        return sqlite3.connect(self.fixture.store.database_path)

    def test_update_of_an_event_is_refused_by_sqlite(self):
        connection = self._raw_connection()
        try:
            with self.assertRaises(sqlite3.DatabaseError) as raised:
                connection.execute("UPDATE events SET summary = 'rewritten'")
            self.assertIn("append-only", str(raised.exception))
        finally:
            connection.close()

    def test_delete_of_an_event_is_refused_by_sqlite(self):
        connection = self._raw_connection()
        try:
            with self.assertRaises(sqlite3.DatabaseError) as raised:
                connection.execute("DELETE FROM events")
            self.assertIn("append-only", str(raised.exception))
        finally:
            connection.close()

    def test_events_survive_the_refused_writes(self):
        connection = self._raw_connection()
        try:
            for statement in ("UPDATE events SET kind = 'x'", "DELETE FROM events"):
                try:
                    connection.execute(statement)
                except sqlite3.DatabaseError:
                    pass
        finally:
            connection.close()
        self.assertEqual(self.fixture.event_kinds(), ["job.enqueued"])

    def test_a_state_change_and_its_event_roll_back_together(self):
        job = self.fixture.add_job()
        store = self.fixture.store
        try:
            with store.transaction() as connection:
                connection.execute("UPDATE jobs SET status = 'queued' WHERE id = ?", (job["id"],))
                raise RuntimeError("crash between the change and its event")
        except RuntimeError:
            pass
        self.assertEqual(self.fixture.jobs.get_job(job["id"])["status"], "held")


if __name__ == "__main__":
    unittest.main()
