"""Settings may only tighten isolation. Two pieces of code see to it, and each is tried alone here."""

import copy
import random
import unittest

from lightkeeper import settings
from lightkeeper.settings import applying, schema
from tests.settings.support import FolderTestCase, shipped_isolation

SHIPPED = shipped_isolation()


def given(**isolation):
    return settings.Settings(settings.check({"isolation": isolation}))


def lay(own, host=None):
    """Both parts of a worker's config, as the worker lays them on."""
    result = settings.apply("isolation", SHIPPED, own, host)
    return settings.apply("worker", result, settings.Settings({"isolation": own.values.get("isolation", {})}), host)


class OnlyTighter(FolderTestCase):
    def test_lists_of_what_is_closed_grow(self):
        result = lay(given(deny_read=["~/finance"], block_commands=["terraform", "gh"], secret_names=["*.vault"], ci_paths=["deploy/"],
                           block_subcommands={"git": ["bundle"], "terraform": ["apply"]}))
        self.assertEqual(result["denied_read_paths"], SHIPPED["denied_read_paths"] + ["~/finance"])
        self.assertEqual(result["bash_blocklist"]["commands"], SHIPPED["bash_blocklist"]["commands"] + ["terraform"])
        self.assertEqual(result["source_secret_names"][-1], "*.vault")
        self.assertEqual(result["ci_protected_paths"][-1], "deploy/")
        subcommands = result["bash_blocklist"]["subcommands"]
        self.assertEqual(subcommands["git"], SHIPPED["bash_blocklist"]["subcommands"]["git"] + ["bundle"])
        self.assertEqual(subcommands["terraform"], ["apply"])
        self.assertEqual(subcommands["npm"], SHIPPED["bash_blocklist"]["subcommands"]["npm"])

    def test_lists_of_what_is_open_shrink(self):
        result = lay(given(allow_domains=["pypi.org"], sandbox_tools=["Glob", "Read"]))
        self.assertEqual((result["allowed_domains"], result["work_tools"]), (["pypi.org"], ["Read", "Glob"]))
        self.assertEqual(lay(given(allow_domains=[]))["allowed_domains"], [])
        self.assertEqual(lay(given(allow_domains=None, sandbox_tools=None)), SHIPPED)

    def test_anything_the_app_does_not_allow_is_refused_and_not_dropped(self):
        self.assertEqual(self.problems(lay, given(allow_domains=["pypi.org", "example.com"], sandbox_tools=["Read", "WebFetch"])), [
            "settings.json: isolation.allow_domains names example.com, which the app does not allow. Settings can only take hosts away.",
            "settings.json: isolation.sandbox_tools names WebFetch, which the app does not allow. Settings can only take tools away."])
        self.assertEqual(self.problems(lay, given(sandbox_tools=["Bash"])), ["settings.json: isolation.sandbox_tools must keep Read."])

    def test_the_strictest_of_app_host_and_machine_wins(self):
        host = given(allow_domains=["pypi.org", "github.com"], deny_read=["~/finance"], block_subcommands={"git": ["bundle"]})
        own = given(allow_domains=["github.com", "registry.npmjs.org"], deny_read=["~/finance", "~/diary"], block_subcommands={"git": ["archive"]})
        result = lay(own, host)
        self.assertEqual(result["allowed_domains"], ["github.com"])
        self.assertEqual(result["denied_read_paths"][-2:], ["~/finance", "~/diary"])
        self.assertEqual(result["bash_blocklist"]["subcommands"]["git"][-2:], ["bundle", "archive"])
        self.assertEqual(lay(host, own)["allowed_domains"], ["github.com"])

    def test_no_setting_at_random_ever_loosens_anything(self):
        chance = random.Random(8747)
        some = lambda options: chance.sample(options, chance.randint(0, len(options)))  # noqa: E731
        for _ in range(300):
            layers = [given(deny_read=some(["~/finance", "~/.ssh", "/srv/x"]), block_commands=some(["terraform", "gh", "make"]),
                            allow_domains=chance.choice([None, some(SHIPPED["allowed_domains"])]), secret_names=some(["*.vault", ".env"]),
                            block_subcommands={name: some(["push", "run x"]) for name in some(["git", "npm", "make"])},
                            ci_paths=some(["deploy/", ".github/"]), sandbox_tools=chance.choice([None, ["Read"] + some(["Bash", "Edit", "Glob"])]))
                      for _ in range(2)]
            result = lay(*layers)
            settings.check_not_looser(SHIPPED, result)
            for name in ("allowed_domains", "denied_read_paths", "work_tools"):
                self.assertEqual(len(result[name]), len(set(result[name])))


class TheSecondLook(unittest.TestCase):
    """`check_not_looser` with configs that no settings could make, as after a mistake in the schema."""

    def refused(self, change, pattern):
        config = copy.deepcopy(SHIPPED)
        change(config)
        with self.assertRaisesRegex(settings.Looser, pattern):
            settings.check_not_looser(SHIPPED, config)

    def test_what_is_shipped_passes(self):
        settings.check_not_looser(SHIPPED, copy.deepcopy(SHIPPED))

    def test_what_has_nothing_to_do_with_isolation_may_change(self):
        settings.check_not_looser(SHIPPED, dict(SHIPPED, model="opus", turn_timeout_seconds=1))

    def test_a_closed_thing_that_opens_is_refused(self):
        self.refused(lambda config: config["denied_read_paths"].remove("~/.ssh"), "denied_read_paths lost ~/.ssh")
        self.refused(lambda config: config["source_secret_names"].remove(".env"), "source_secret_names lost .env")
        self.refused(lambda config: config["ci_protected_paths"].clear(), "ci_protected_paths lost .github/")
        self.refused(lambda config: config["bash_blocklist"]["commands"].remove("gh"), "bash_blocklist lost gh")
        self.refused(lambda config: config["bash_blocklist"]["subcommands"]["git"].remove("push"), "bash_blocklist lost git push")
        self.refused(lambda config: config["bash_blocklist"]["subcommands"].pop("npm"), "bash_blocklist lost what npm may not do")

    def test_an_open_list_that_grows_is_refused(self):
        self.refused(lambda config: config["allowed_domains"].append("example.com"), "allowed_domains gained example.com")
        self.refused(lambda config: config["work_tools"].append("WebFetch"), "work_tools gained WebFetch")
        self.refused(lambda config: config["work_tools"].remove("Read"), "work_tools lost Read")

    def test_the_rules_without_an_order_may_not_change_at_all(self):
        fixed = [key for key in SHIPPED if key != "bash_blocklist" and key.startswith(("bash_", "child_environment", "file_tools_"))]
        self.assertGreater(len(fixed), 8)
        for key in fixed:
            self.refused(lambda config: config.update({key: None}), "%s was changed" % key)
            self.refused(lambda config: config.pop(key), "%s was changed" % key)
        self.refused(lambda config: config.update(bash_something_new=[]), "bash_something_new was changed")

    def test_a_key_that_is_gone_or_has_another_form_is_refused(self):
        for key in ("denied_read_paths", "allowed_domains", "work_tools", "bash_blocklist"):
            self.refused(lambda config: config.pop(key), key)
            self.refused(lambda config: config.update({key: "~/.ssh pypi.org Read"}), key)
        without = {key: value for key, value in SHIPPED.items() if key != "allowed_domains"}
        with self.assertRaises(settings.Looser):
            settings.check_not_looser(without, dict(SHIPPED))

    def test_it_catches_a_schema_that_would_loosen(self):
        # As if someone changed these rules in schema.json: every other check is satisfied with it.
        spec = schema.KEYS["isolation.allow_domains"]
        entry = [("isolation.allow_domains", ("isolation", "allow_domains"), ["example.com"])]
        broken = dict(SHIPPED)
        applying._lay_on(broken, SHIPPED, "allowed_domains", False, entry[0][0], dict(spec, rule="replace"), entry[0][1], entry[0][2])
        with self.assertRaisesRegex(settings.Looser, "example.com"):
            settings.check_not_looser(SHIPPED, broken)

    def test_it_shares_no_code_with_what_it_checks(self):
        with open(settings.strictness.__file__, encoding="utf-8") as handle:
            imports = [line for line in handle if line.startswith(("import ", "from "))]
        self.assertEqual(imports, ["from __future__ import annotations\n", "from typing import Any, List, Mapping\n"])


if __name__ == "__main__":
    unittest.main()
