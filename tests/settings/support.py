"""What the settings tests share: a folder of their own, and the config that is really shipped."""

import json
import os
import shutil
import tempfile
import unittest

from lightkeeper import settings

PACKAGE = os.path.dirname(settings.__file__)
ROOT = os.path.dirname(os.path.dirname(PACKAGE))
KEY = "lk_" + "0" * 64


def read_json(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return json.load(handle)


def cases(group):
    """The shared cases, with the two stand-ins filled in."""
    with open(os.path.join(PACKAGE, "cases.json"), encoding="utf-8") as handle:
        text = handle.read()
    path_rule = settings.schema.SCHEMA["types"]["path"]["must"]
    return json.loads(text.replace("<KEY>", KEY).replace("<PATH>", json.dumps(path_rule)[1:-1]))[group]


def shipped_isolation():
    """What keeps agents in, as shipped. Until `worker/isolation.json` is there its keys are in
    `worker/config.json`, and one of them has its old name."""
    if os.path.exists(os.path.join(ROOT, "worker", "isolation.json")):
        return dict(read_json("worker", "config.json"), **read_json("worker", "isolation.json"))
    config = read_json("worker", "config.json")
    config["work_tools"] = config.pop("tools")
    return config


class FolderTestCase(unittest.TestCase):
    """`self.home` is a LIGHTKEEPER_HOME of this test alone, and `self.environ` names it."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="lkw.", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root)
        self.home = os.path.join(self.root, "home")
        self.environ = {"LIGHTKEEPER_HOME": self.home}
        self.folder = os.path.join(self.home, "settings")

    def write(self, path, content):
        path = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def write_settings(self, value, folder="home/settings"):
        return self.write(folder + "/settings.json", value if isinstance(value, (str, bytes)) else json.dumps(value))

    def problems(self, call, *arguments, **named):
        with self.assertRaises(settings.SettingsError) as raised:
            call(*arguments, **named)
        return raised.exception.problems
