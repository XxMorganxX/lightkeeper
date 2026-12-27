"""tools/ci.py knows every step of the workflows, and does not call a run clean that was not."""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from tools import ci

WORKFLOW = """name: Tests
on:
  push:
jobs:
  quick:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@abc # v1
        with:
          persist-credentials: false
      - name: Page tests
        working-directory: ui
        run: |
%s
"""


class TheWorkflows(unittest.TestCase):
    def test_every_step_is_one_the_command_knows(self):
        folder = os.path.join(ci.REPO_ROOT, ".github", "workflows")
        self.assertEqual(sorted(os.listdir(folder)), sorted(ci.KNOWN))
        for name in ci.KNOWN:
            jobs = ci.read_workflow(os.path.join(folder, name))
            found = {job: [step["label"] for step in jobs[job]["steps"]] for job in jobs}
            self.assertEqual(found, ci.KNOWN[name], name)

    def test_a_new_step_in_either_workflow_is_not_known(self):
        for name in ci.KNOWN:
            with open(os.path.join(ci.REPO_ROOT, ".github", "workflows", name)) as file:
                text = file.read()
            for added in ("      - name: Something new\n        run: true\n", "      - uses: actions/cache@abc\n"):
                with tempfile.NamedTemporaryFile("w", suffix=".yml") as copy:
                    copy.write(text.rstrip("\n") + "\n" + added)
                    copy.flush()
                    jobs = ci.read_workflow(copy.name)
                self.assertNotEqual({job: [step["label"] for step in jobs[job]["steps"]] for job in jobs},
                                    ci.KNOWN[name])


class TheCommand(unittest.TestCase):
    def run_with(self, script, extra="", options=(), known=None, workflow=None):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        os.makedirs(os.path.join(root, ".github", "workflows"))
        os.makedirs(os.path.join(root, "ui"))
        with open(os.path.join(root, ".github", "workflows", "ci.yml"), "w") as file:
            text = WORKFLOW % "\n".join("          " + line for line in script.split("\n")) + extra
            file.write(workflow(text) if workflow else text)
        said = io.StringIO()
        known = known or {"quick": ["actions/checkout", "Page tests"]}
        with contextlib.redirect_stdout(said), mock.patch.dict(ci.KNOWN, {"ci.yml": known}):
            code = ci.main(["--python", sys.executable] + list(options), root=root)
        return code, said.getvalue(), root

    def test_a_step_runs_in_its_folder_with_a_clean_home_and_no_terminal(self):
        code, said, root = self.run_with('test "$CI" = true\ntest "$(basename "$PWD")" = ui\ntest ! -t 0\n'
                                         'test "$HOME" != "%s"\ntest -z "$(ls -A "$HOME")"' % os.path.expanduser("~"))
        self.assertEqual(code, 0, said)
        self.assertIn("passed", said)

    def test_a_failing_line_fails_the_command(self):
        code, said, _ = self.run_with("false\ntrue")
        self.assertEqual(code, 1, said)
        self.assertIn("FAILED", said)

    def test_jobs_limits_how_many_tests_run_at_once(self):
        # The wanted text is written in pieces, so that the command does not add to it as well.
        code, said, _ = self.run_with('test "$(echo tests/run_shard.py)" = "tests/run""_shard.py --jobs 2"\n'
                                      'test "$(echo node --test)" = "node ""--test --test-concurrency=2"',
                                      options=["--jobs", "2"])
        self.assertEqual(code, 0, said)

    def test_a_step_it_does_not_know_is_not_run_and_fails(self):
        code, said, root = self.run_with("true", "      - name: Something new\n        run: touch ran\n")
        self.assertEqual(code, 1, said)
        self.assertIn("Something new", said)
        self.assertFalse(os.path.exists(os.path.join(root, "ran")))

    def test_a_known_step_that_is_not_read_fails(self):
        # Steps written with the dash under "steps:" are valid on GitHub, and this command does not read them.
        code, said, _ = self.run_with("false", workflow=lambda text: text.replace("\n      ", "\n    "))
        self.assertEqual(code, 1, said)
        self.assertIn("quick: Page tests", said)

    def test_a_known_job_that_is_not_there_fails(self):
        code, said, _ = self.run_with("true", known={"quick": ["actions/checkout", "Page tests"], "worker": ["x"]})
        self.assertEqual(code, 1, said)
        self.assertIn("worker", said)

    def test_a_job_without_steps_fails(self):
        code, said, _ = self.run_with("true", "  other:\n    uses: octo/demo/.github/workflows/x.yml@main\n")
        self.assertEqual(code, 1, said)
        self.assertIn("other", said)

    def test_a_command_that_goes_on_in_a_second_line_is_not_run_in_part(self):
        code, said, _ = self.run_with("true", "      - name: Long\n        run: true\n          && false\n",
                                      known={"quick": ["actions/checkout", "Page tests", "Long"]})
        self.assertEqual(code, 1, said)


if __name__ == "__main__":
    unittest.main()
