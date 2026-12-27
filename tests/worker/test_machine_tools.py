from __future__ import annotations

import json

from tests.worker.helpers import TempDirTestCase, test_config
from worker.config import ConfigError
from worker.machine_tools import use_tools


class MachineToolsTests(TempDirTestCase):
    def config_with(self, **machine):
        config = test_config(self.root)
        (self.root / "machine.json").write_text(json.dumps(machine))
        use_tools(config, self.root)
        return config

    def test_the_programs_that_were_found_replace_the_shipped_ones(self):
        config = self.config_with(tools={"claude": "/opt/x/claude", "python": "/usr/bin/python3.12", "gh": None},
                                  path=["/opt/x", "/usr/bin"])
        self.assertEqual(config["claude_bin"], "/opt/x/claude")
        self.assertEqual(config["hook_python"], "/usr/bin/python3.12")
        self.assertEqual(config["child_path"], ["/opt/x", "/usr/bin"])
        self.assertEqual(config["gh_bin"], test_config(self.root)["gh_bin"])

    def test_without_them_the_config_stays_as_it_is(self):
        self.assertEqual(self.config_with().values, test_config(self.root).values)

    def test_a_program_that_would_have_to_be_looked_for_is_refused(self):
        for machine in ({"tools": {"claude": "claude"}}, {"tools": {"git": "~/bin/git"}}, {"tools": []}, {"path": ["bin"]},
                        {"path": []}, {"path": ["/a:/b"]}):
            with self.subTest(machine=machine), self.assertRaises(ConfigError):
                self.config_with(**machine)
