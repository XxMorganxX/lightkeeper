"""`schema.json` itself, and that it still fits the config that the parts ship."""

import os
import re
import unittest

from lightkeeper import settings
from lightkeeper.settings import applying, schema
from tests.settings.support import PACKAGE, ROOT, read_json, shipped_isolation
from tools import settings_doc

def shipped_configs():
    service = read_json("queue_service", "config.json")
    for module in ("discussions", "task_lake", "learnings"):
        service[module] = read_json("queue_service", module, "config.json")["settings"]
    worker = read_json("worker", "config.json")
    for module in ("discussions", "task_lake", "learnings"):
        worker[module] = read_json("worker", module + ".json")
    return {"service": service, "worker": worker, "isolation": shipped_isolation(),
            "ui": read_json("ui", "config.json"), "triage": read_json("ui", "triage", "config.json"),
            "research": read_json("ui", "research", "config.json")}


class SchemaFitsTheApp(unittest.TestCase):
    def setUp(self):
        self.configs = shipped_configs()
        self.targets = [(key, spec, target) for key, spec in schema.KEYS.items()
                        for target in spec.get("to", []) + spec.get("to_templates", [])]

    def shipped(self, target):
        """(the shipped value, whether it is there)"""
        part, _, place = target.partition(":")
        try:
            at, last = applying._place(self.configs[part], place)
        except LookupError:
            return None, False
        return at[last], True

    def test_every_place_a_setting_goes_to_is_in_the_config_of_its_part(self):
        missing = {target for _, _, target in self.targets if not self.shipped(target)[1]}
        self.assertEqual(missing, set())

    def test_the_default_in_the_schema_is_the_one_that_is_shipped(self):
        other = set()
        for key, spec, target in self.targets:
            value, there = self.shipped(target)
            if not there or spec.get("null") == "as shipped" or spec.get("rule") in ("add", "append"):
                continue
            expected = {} if "*" in key else applying._replace(None, None, spec["default"], spec)
            if value != expected:
                other.add(target)
        self.assertEqual(other, set())

    def test_what_a_scout_can_be_told_to_look_for_is_what_the_service_offers(self):
        asked = schema.KEYS["projects.*.scouts"]["fields"]["intentions"]
        offered = [intention["key"] for intention in self.configs["service"]["scouts"]["intentions"]]
        self.assertEqual(asked["items"]["options"], offered)
        self.assertEqual(asked["max_items"], len(offered))

    def test_a_setting_that_adds_starts_from_nothing(self):
        for key, spec in schema.KEYS.items():
            if spec.get("rule") in ("add", "append"):
                self.assertIn(spec["default"], ("", [], {}), key)

    def test_text_for_a_template_goes_only_where_str_format_is_used(self):
        for key, spec in schema.KEYS.items():
            for target in spec.get("to_templates", []):
                part, _, place = target.partition(":")
                with open(os.path.join(ROOT, part, "config.json"), encoding="utf-8") as handle:
                    self.assertIn('"%s"' % place, handle.read(), key)


class SchemaIsWellFormed(unittest.TestCase):
    def test_every_example_and_every_default_is_allowed(self):
        for name in ("example", "default"):
            with self.subTest(name):
                values = settings.check(settings_doc.whole_file(name), lambda file, path: ("Reliable first.", None))
                self.assertEqual({key for key, _, _ in schema.entries(values)}, set(schema.KEYS))

    def test_the_example_can_be_laid_over_what_is_shipped(self):
        found = settings.Settings(settings.check(settings_doc.whole_file("example"), lambda file, path: ("Reliable {first}.", None)))
        for part, config in shipped_configs().items():
            settings.apply(part, config, found)

    def test_every_key_says_who_may_set_it_and_what_it_does(self):
        for key, spec in schema.KEYS.items():
            with self.subTest(key):
                self.assertIn(spec["from"], ("own", "host", "both", "here"))
                self.assertIn(spec.get("rule", "replace"), applying.RULES)
                if "joined" in spec:  # outside isolation, a machine that joined may only take less
                    self.assertEqual((spec["from"], spec["joined"], spec.get("rule")), ("both", "least", None))
                self.assertIn(spec.get("null", "none"), ("none", "as shipped"))
                self.assertRegex(spec["help"], r"^\S.*[.\]]$")
                self.assertTrue(set(target.split(":")[0] for target in spec.get("to", [])) <= set(applying.PARTS))
                self.assertIn(key.split(".")[0], schema.SCHEMA["sections"])

    def test_isolation_can_be_set_by_rules_that_tighten_only(self):
        for key, spec in schema.KEYS.items():
            if key.startswith("isolation.") or any(target.startswith("isolation:") for target in spec.get("to", [])):
                self.assertIn(spec.get("rule"), ("add", "keep"), key)
                self.assertEqual(spec["from"], "both", key)

    def test_what_runs_a_program_can_only_come_from_the_machine_itself(self):
        for key, spec in schema.KEYS.items():
            if key.startswith("machines."):
                self.assertEqual(spec["from"], "own", key)
                self.assertNotIn("to", spec, key)

    def test_every_pattern_means_the_same_in_both_languages(self):
        """The few signs that Python and JavaScript read in two ways are not used."""
        patterns = [rule["pattern"] for rule in schema.SCHEMA["types"].values()] + schema.SCHEMA["looks_like_a_key"]
        for pattern in patterns:
            re.compile(pattern)
            self.assertIsNone(re.search(r"\\[wWdDbBAZz]|\(\?P", pattern), pattern)

    def test_every_message_that_is_used_exists_and_every_one_is_used(self):
        used = ""
        for name in ("checking.py", "reading.py", "applying.py", "loaded.py", "schema.py", "schema.json"):
            with open(os.path.join(PACKAGE, name), encoding="utf-8") as handle:
                used += handle.read()
        for name in schema.MESSAGES:
            if name not in ("//", "types", "named_by") and not name.startswith(("file_", "settings_")):
                self.assertIn('"%s"' % name, used)


if __name__ == "__main__":
    unittest.main()
