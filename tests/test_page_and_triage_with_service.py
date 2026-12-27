"""The queue service, a worker, triage and the page server together, over HTTP, with a stand-in for Claude
Code and no model for triage. Each part's own tests use a stand-in for the others; here the calls they share
are made for real (SPEC, The API)."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from queue_service.server import build_server
from tests.queue_service.support import START_TIME
from tests.queue_service.test_api import ServerTestCase
from tests.queue_service.test_today_view import SummaryTests
from tests.worker.test_loop import LoopTestCase as _LoopTestCase
from worker.service_client import HttpServiceClient

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

# One triage pass with triage's own key, and a page server that is asked as the page asks it.
DRIVER = r"""
import fs from 'node:fs';
import http from 'node:http';
const [root, asked] = [process.env.ROOT, JSON.parse(process.env.ASKED)];
const from = (path) => import(new URL(path, 'file://' + root + '/'));
const config = JSON.parse(fs.readFileSync(root + '/ui/config.json', 'utf8'));
const out = {};

if (asked.triage) {
  const { createServiceClient, createKeyFiles } = await from('ui/server/service_client.js');
  const { createLedger } = await from('ui/triage/ledger.js');
  const { runPass } = await from('ui/triage/pass.js');
  const settings = JSON.parse(fs.readFileSync(root + '/ui/triage/config.json', 'utf8'));
  const keys = createKeyFiles({ triagerFile: asked.triager });
  const client = createServiceClient({ service: asked.service, timeoutMs: 10000, keys });
  const me = await client.requestJson({ path: '/v1/whoami', role: 'triager' });
  const ledger = createLedger({ client, actor: me.payload.name, pageLimit: 100 });
  out.classified = 0;
  out.troubles = [];
  const classifier = { model: 'stand-in', classify: async () => {
    out.classified += 1;
    return { ok: true, cost_usd: 0, verdict: { decision: 'ask', confidence: 0.9, size: 'small', outside_effects: false, reason: 'You decide.' } };
  } };
  await runPass({ client, classifier, ledger, settings, failures: new Map(), now: () => asked.now,
    log: () => {}, trouble: (text) => out.troubles.push(text) });
}

if (asked.calls) {
  const { start } = await from('ui/server.js');
  const folder = fs.mkdtempSync(asked.folder + '/page-');
  const ui = await start({ log: () => {}, config: { ...config, service: asked.service, ui_port: 0,
    approver_key_file: asked.approver, sender_key_file: asked.sender, refusal_log_file: folder + '/refusals.jsonl',
    issued_keys: folder + '/keys', visual_reports_folder: folder + '/visuals' } });
  const request = (method, path, headers, body) => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: ui.port, method, path, headers: { host: `127.0.0.1:${ui.port}`, ...headers } }, (res) => {
      let data = '';
      res.on('data', (c) => { data += c; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
    });
    req.on('error', reject);
    req.end(body);
  });
  const entry = new URL(ui.entryUrl);
  const entered = await request('GET', entry.pathname + entry.search, {});
  const headers = { cookie: entered.headers['set-cookie'][0].split(';')[0],
    'x-lightkeeper-session': new URLSearchParams(entry.hash.slice(1)).get('s'), origin: `http://127.0.0.1:${ui.port}`,
    'content-type': 'application/json' };
  out.answers = [];
  for (const [method, path, body] of asked.calls) {
    const res = await request(method, path, headers, body ? JSON.stringify(body) : undefined);
    out.answers.push({ status: res.status, body: JSON.parse(res.body) });
  }
  await ui.close();
}

if (asked.read) {
  const { boardJob } = await from('ui/web/lib/board_job.js');
  const { shownDone, checkWords } = await from('ui/web/lib/finished_work.js');
  if (asked.read.job) out.board = boardJob(asked.read.job);
  if (asked.read.task) {
    out.shownDone = shownDone(asked.read.task, null);
    out.words = checkWords(asked.read.task.check, asked.now)?.text ?? null;
  }
}
process.stdout.write(JSON.stringify(out));
process.exit(0);
"""


def key_file(folder, name, token):
    path = os.path.join(folder, name + ".env")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w") as handle:
        handle.write("LIGHTKEEPER_KEY=%s\n" % token)
    return path


class Node:
    """The page's own programs, run against the service that listens on `port`."""

    def __init__(self, test, port, approver, sender, triager):
        self.test = test
        self.folder = tempfile.mkdtemp(prefix="lk-joined-")
        test.addCleanup(shutil.rmtree, self.folder, True)
        self.always = {"service": "http://127.0.0.1:%d" % port, "folder": self.folder, "now": int(START_TIME),
                       "approver": key_file(self.folder, "approver", approver),
                       "sender": key_file(self.folder, "sender", sender),
                       "triager": key_file(self.folder, "triage", triager)}
        self.driver = os.path.join(self.folder, "driver.mjs")
        with open(self.driver, "w") as handle:
            handle.write(DRIVER)

    def __call__(self, **asked):
        done = subprocess.run([NODE, self.driver], text=True, capture_output=True, timeout=60,
                              env=dict(os.environ, ROOT=str(ROOT), ASKED=json.dumps(dict(self.always, **asked)),
                                       LIGHTKEEPER_HOME=os.path.join(self.folder, "home")))
        self.test.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)


@unittest.skipUnless(NODE, "needs node")
class CheckedTaskTests(_LoopTestCase):
    def setUp(self):
        super().setUp()
        self.api = ServerTestCase("request")
        self.api.config_overrides = {"preflight_mode": "enforce"}
        self.api.setUp()
        self.addCleanup(self.api.tearDown)
        keys = self.api.fixture.keys
        triager = keys.create("buildbox-triage", "triager")
        self.source = keys.create("tracker-key", "source", source="tracker")
        self.service = HttpServiceClient("http://127.0.0.1:%d" % self.api.port, self.api.buildbox, 10)
        self.build()
        self.node = Node(self, self.api.port, self.api.approver, self.api.sender, triager)

    def ask(self, method, path, body=None, token=None, expect=200):
        status, data = self.api.request(method, path, token or self.api.approver, body)
        self.assertEqual(status, expect, (path, data))
        return data

    def the_task(self):
        [task] = self.ask("GET", "/v1/sources/tasks?orders=1")["tasks"]
        return task

    def test_triage_has_a_task_checked_and_the_page_closes_it_as_already_done(self):
        self.ask("POST", "/v1/sources/tracker/sync", {"tasks": [{
            "ref": "DEMO-1", "title": "Add a guard", "repo": "octo/demo", "outcome": "It is guarded.",
            "done_when": ["A test shows the guard"]}]}, token=self.source)
        self.ask("POST", "/v1/sources/tracker/settings", {"triage": "may_start"})

        # With triage off, nothing is checked and no session starts.
        self.assertEqual(self.node(triage=True)["classified"], 0)
        self.assertFalse(self.worker.run_once())

        self.ask("POST", "/v1/triage/mode", {"mode": "shadow"})
        first = self.node(triage=True)
        self.assertEqual((first["classified"], first["troubles"]), (1, []))
        self.scenario(by_node={"preflight": {"structured_output": {"verdicts": [dict(
            id="JOB_ID", verdict="reject", already_done=True, would_stop_agent=True, problem_exists="no",
            false_claims=[], finishable_offline="yes", needs_forbidden="none", done_when_checkable="all",
            size_realistic=True, duplicate_of="", counter_evidence=["README.md:1: demo exists"],
            what_i_checked="README.md", note="done")]}}})
        self.assertTrue(self.worker.run_once())

        task = self.the_task()
        self.assertEqual((task["check"]["decision"], task["check"]["current"]), ("already_done", True), task["check"])
        kinds = [event["kind"] for event in self.api.fixture.events()]
        self.assertIn("task.checked", kinds)
        self.assertNotIn("access.refused", kinds)
        self.assertEqual(self.api.fixture.jobs.list_jobs(), [])

        second = self.node(triage=True)
        self.assertEqual((second["classified"], second["troubles"]), (0, []))
        read = self.node(read={"task": task})
        self.assertTrue(read["shownDone"])
        self.assertIn("already done", read["words"])

        answers = self.node(calls=[
            ["GET", "/api/v1/sources/tasks"],
            ["POST", "/api/v1/sources/tracker/tasks/DEMO-1/close_done", {"revision": task["revision"]}],
            ["POST", "/api/v1/jobs", {"repo": "octo/demo", "title": "Later", "prompt": "Later.", "manual_release": True}],
        ])["answers"]
        self.assertEqual([one["status"] for one in answers], [200, 200, 201], answers)
        self.assertEqual(answers[1]["body"]["task"]["state"], "finished")
        self.assertEqual((answers[2]["body"]["job"]["status"], answers[2]["body"]["job"]["manual_release"]), ("held", True))
        news = self.ask("GET", "/v1/sources/tracker/news?after=0&limit=50", token=self.source)["news"]
        self.assertEqual([item["note"] for item in news if item["what"] == "finished"], [task["check"]["reason"]])


@unittest.skipUnless(NODE, "needs node")
class BoardTests(SummaryTests):
    """The page's one read of the board, and what it makes of the answer."""

    def test_the_board_takes_the_summary_as_the_job_s_packet(self):
        job_id = self.verified_job()
        server = build_server(self.f.config, self.jobs, self.f.keys, io.StringIO(), port=0)
        thread = self.serve(server)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.stop)
        keys = self.f.keys
        node = Node(self, server.server_address[1], keys.create("ui-approver", "approver"),
                    keys.create("ui-sender", "sender"), keys.create("buildbox-triage", "triager"))
        listed, concerns = node(calls=[["GET", "/api/v1/jobs?view=today"],
                                       ["GET", "/api/v1/jobs/%s/merge_concerns" % job_id]])["answers"]
        self.assertEqual((listed["status"], concerns["status"]), (200, 200), (listed, concerns))
        self.assertEqual(concerns["body"]["concerns"], [])
        [job] = [job for job in listed["body"]["jobs"] if job["id"] == job_id]
        board = node(read={"job": job})["board"]
        self.assertEqual(board["packet"]["packet_digest"], job["review_summary"]["packet_digest"])

    @staticmethod
    def serve(server):
        import threading
        thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
        thread.start()
        return thread


# The tests that are inherited are run where they are written.
for _name in [name for name in dir(SummaryTests) if name.startswith("test_")]:
    setattr(BoardTests, _name, None)
del SummaryTests
