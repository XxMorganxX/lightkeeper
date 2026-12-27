"""The merge rules, and what travels from the host to a joined machine."""

import unittest

from lightkeeper import settings
from lightkeeper.settings import applying
from tests.settings.support import FolderTestCase


def given(value):
    return settings.Settings(settings.check(value))


class Rules(unittest.TestCase):
    def rule(self, name, shipped, now, value, **spec):
        return applying.RULES[name](shipped, now, value, spec)

    def test_least_and_most_never_pass_the_apps_own_limit(self):
        self.assertEqual(self.rule("least", 50, 50, 20), 20)
        self.assertEqual(self.rule("least", 50, 10, 20), 10)
        self.assertEqual(self.rule("most", 0.8, 0.8, 0.9), 0.9)
        self.assertEqual(self.rule("most", 0.8, 0.95, 0.9), 0.95)
        for name, value in (("least", 51), ("most", 49)):
            with self.subTest(name), self.assertRaises(applying._Looser):
                self.rule(name, 50, 50, value)

    def test_add_keeps_the_order_and_drops_what_is_there_already(self):
        self.assertEqual(self.rule("add", None, ["b", "a"], ["c", "a", "c"]), ["b", "a", "c"])

    def test_nothing_to_append_leaves_the_text_as_it_is(self):
        self.assertEqual(self.rule("append", "x\n", "x\n", ""), "x\n")
        self.assertEqual(self.rule("append", ["x"], ["x"], []), ["x"])


class Applying(FolderTestCase):
    def test_text_for_a_template_comes_out_as_it_was_written(self):
        shipped = {"work_order_template": "Do {prompt}\n", "feedback_template": "{feedback}", "fix_work_order_template": "{targets}"}
        result = settings.apply("worker", shipped, given({"prompts": {"coding": {"append": "Use {braces} and {0}."}}}))
        self.assertEqual(result["work_order_template"].format(prompt="it"),
                         "Do it\n\n## The owner's own rules\n\nThey never widen what you may do.\n\nUse {braces} and {0}.")
        self.assertIn("{braces}", result["feedback_template"].format(feedback="x"))

    def test_minutes_become_seconds_everywhere_they_count(self):
        shipped = {"turn_timeout_seconds": 1, "fix_turn_timeout_seconds": 1, "check_turn_timeout_seconds": 1}
        self.assertEqual(set(settings.apply("worker", shipped, given({"limits": {"turn_minutes": 90}})).values()), {5400})

    def test_a_joined_machine_may_lower_what_a_run_may_cost_and_never_raise_it(self):
        shipped = {"graph_cost_limit_usd": 10}

        def limit(own, host=None):
            return settings.apply("worker", shipped, given({"limits": {"run_dollars": own}} if own else {}),
                                  given({"limits": {"run_dollars": host}} if host else {}))["graph_cost_limit_usd"]
        self.assertEqual([limit(4), limit(40), limit(None), limit(None, 40), limit(5, 40), limit(50, 40)],
                         [4, 10, 10, 40, 5, 40])
        # On the one machine there is, its file is the host's: it may say more than is shipped.
        self.assertEqual(settings.apply("worker", shipped, given({"limits": {"run_dollars": 40}})),
                         {"graph_cost_limit_usd": 40})

    def test_what_a_person_says_of_projects_lands_in_the_services_own_lists(self):
        shipped = {"forks": {}, "scouts": {"project_starts": {}}}
        result = settings.apply("service", shipped, given({"projects": {
            "Octo/Demo": {"fork": "forker/demo", "scouts": {"level": "weekly", "intentions": ["security"]}},
            "notes": {"fork": None, "scouts": {"level": "off"}}}}))
        self.assertEqual(result, {"forks": {"Octo/Demo": "forker/demo"}, "scouts": {"project_starts": {
            "octo/demo": {"level": "weekly", "intentions": ["security"]}, "notes": {"level": "off"}}}})

    def test_a_target_the_config_lacks_is_the_apps_mistake(self):
        with self.assertRaisesRegex(LookupError, "port"):
            settings.apply("service", {}, given({"service": {"port": 8750}}))
        with self.assertRaises(ValueError):
            settings.apply("page", {}, settings.Settings())


EVERYTHING = {
    "service": {"port": 8750}, "page": {"port": 8751}, "models": {"coding": "opus", "triage": "sonnet"},
    "machines": {"buildbox": {"setup_commands": {"octo/demo": "npm ci"}}}, "owner": {"direction": "Reliable first."},
    "isolation": {"deny_read": ["~/finance"]}, "triage": {"rules": ["Ask."]}}


class ToAJoinedMachine(FolderTestCase):
    def test_only_what_a_worker_needs_and_names_no_program_is_sent(self):
        sent = settings.for_worker(given(EVERYTHING))
        self.assertEqual(sent["settings"], {"models": {"coding": "opus"}, "owner": {"direction": "Reliable first."},
                                            "isolation": {"deny_read": ["~/finance"]}})
        self.assertEqual(sent["version"], 1)

    def test_the_digest_is_of_what_was_sent(self):
        sent = settings.for_worker(given(EVERYTHING))
        self.assertEqual(settings.from_host(sent).digest, sent["digest"])
        self.assertEqual(settings.for_worker(given(dict(EVERYTHING, page={"port": 9000})))["digest"], sent["digest"])
        self.assertNotEqual(settings.for_worker(given(dict(EVERYTHING, isolation={})))["digest"], sent["digest"])

    def test_the_host_cannot_set_what_runs_outside_the_sandbox_or_belongs_to_the_machine(self):
        for value in ({"machines": {"buildbox": {"setup_commands": {"octo/demo": "x"}}}}, {"page": {"port": 8751}}, {"service": {"port": 8751}}):
            with self.subTest(value):
                self.assertRegex(self.problems(settings.from_host, self.answer(value))[0], "^The host may not set ")

    def answer(self, value, **more):
        return dict({"digest": "0" * 64, "version": 1, "settings": value}, **more)

    def test_the_host_is_held_to_the_same_checks(self):
        self.assertEqual(self.problems(settings.from_host, self.answer({"limits": {"turn_minutes": 100000}})),
                         ["settings.json: limits.turn_minutes must be a whole number from 5 to 480."])
        self.assertRegex(self.problems(settings.from_host, self.answer({"owner": {"about": {"file": "prompts/about.md"}}}))[0], "no settings folder here")
        host = settings.from_host(self.answer({"isolation": {"allow_domains": ["example.com"]}}))
        self.assertRegex(self.problems(settings.apply, "isolation", {"allowed_domains": ["pypi.org"]}, settings.Settings(), host)[0], "example.com")

    def test_a_limit_this_machine_does_not_know_stops_it_and_other_news_does_not(self):
        with self.assertRaisesRegex(settings.TooOld, r"older than the host's settings: it does not know isolation\.no_sound"):
            settings.from_host(self.answer({"isolation": {"no_sound": True}}))
        with self.assertRaises(settings.TooOld):
            settings.from_host(self.answer({}, version=2))
        host = settings.from_host(self.answer({"models": {"coding": "opus", "singing": "opus"}, "songs": {"on": True}}))
        self.assertEqual((host.values, host.ignored, host.digest), ({"models": {"coding": "opus"}}, ["models.singing", "songs"], "0" * 64))

    def test_an_answer_in_another_form_is_refused(self):
        for answer in (None, [], {}, self.answer([]), self.answer({}, digest="x"), self.answer({}, digest=None)):
            with self.subTest(answer):
                self.assertEqual(self.problems(settings.from_host, answer), ["The host sent settings that are not in the right form."])

    def test_on_a_joined_machine_its_own_file_counts_for_isolation_only(self):
        shipped = {"model": "sonnet", "fix_model": "sonnet"}
        host = settings.from_host(self.answer({"models": {"coding": "opus"}}))
        own = given({"models": {"coding": "haiku", "fix": "haiku"}})
        self.assertEqual(settings.apply("worker", shipped, own, host), {"model": "opus", "fix_model": "sonnet"})


if __name__ == "__main__":
    unittest.main()
