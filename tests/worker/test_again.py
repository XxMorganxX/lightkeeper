"""Trying again what failed for a passing reason."""
import unittest

from worker.again import trying, why_it_ended


class Broken(Exception):
    pass


class TryingTests(unittest.TestCase):
    def call(self, *answers):
        left, slept = list(answers), []

        def once():
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        try:
            return trying(once, (Broken,), (2, 10), slept.append), slept
        except Broken as error:
            return error, slept

    def test_no_answer_is_tried_again_and_a_refusal_is_not(self):
        away = Broken("fatal: Could not resolve host: github.com")
        self.assertEqual(self.call(away, away, "ok"), ("ok", [2, 10]))
        for words in ("remote: Permission denied", "GraphQL: Could not resolve to a Repository with the name 'octo/app'."):
            refused = Broken(words)
            self.assertEqual(self.call(refused), (refused, []))

    def test_it_gives_up_with_the_last_reason(self):
        last = Broken("HTTP 502")
        self.assertEqual(self.call(Broken("timed out"), Broken("timed out"), last), (last, [2, 10]))


class EndingTests(unittest.TestCase):
    def test_known_endings_are_named_and_free_text_never_passes(self):
        limit = {"api_error_status": 429, "result": "secret words · resets 4pm (Etc/UTC)"}
        self.assertEqual(why_it_ended(limit), ("usage_limit", {"reset": " (it resets at 4pm (Etc/UTC))"}))
        self.assertEqual(why_it_ended({"api_error_status": 401, "result": "secret"}), ("login_failed", {}))
        self.assertEqual(why_it_ended({"api_error_status": 529}), ("claude_unavailable", {"status": 529}))
        self.assertEqual(why_it_ended(None, "rate_limit"), ("usage_limit", {"reset": ""}))
        self.assertEqual(why_it_ended({"result": "secret"}, "something else"), (None, {}))
        self.assertEqual(why_it_ended({"subtype": "error_max_structured_output_retries", "result": "secret"}),
                         ("no_structured_answer", {}))


if __name__ == "__main__":
    unittest.main()
