"""The three outcome rules, and how the worker turns them into
a round's success or failure (SPEC, The trace)."""

from __future__ import annotations

import unittest

from worker import outcome

ATTENTION = ["permission_prompt", "agent_needs_input", "elicitation_dialog", "elicitation_url_dialog"]


def record(event, ts, **detail):
    return {"ts": ts, "event": event, "session_id": "s", "summary": "", "detail": detail}


def records(sequence):
    """Event names, with "Pause" standing for a Stop that left a background task running."""
    return [
        record("Stop", ts, background_tasks=1) if event == "Pause" else record(event, ts)
        for ts, event in enumerate(sequence, start=1)
    ]


class OutcomeOfOneEventTests(unittest.TestCase):
    def outcome(self, event, **detail):
        return outcome.outcome(record(event, 1, **detail), ATTENTION)

    def test_stop_is_finished(self):
        self.assertEqual(self.outcome("Stop"), outcome.FINISHED)

    def test_stop_failure_is_failed(self):
        self.assertEqual(self.outcome("StopFailure", error="x"), outcome.FAILED)

    def test_stop_with_background_tasks_still_running_is_paused_not_finished(self):
        # Seen: the session backgrounded a long command and ended its turn with
        # "I'll reply once it finishes". Its process stayed alive and it carried on later.
        self.assertEqual(self.outcome("Stop", background_tasks=1, session_crons=0), outcome.PAUSED)

    def test_stop_with_a_scheduled_wakeup_is_paused(self):
        self.assertEqual(self.outcome("Stop", background_tasks=0, session_crons=1), outcome.PAUSED)

    def test_stop_with_nothing_pending_is_finished(self):
        self.assertEqual(self.outcome("Stop", background_tasks=0, session_crons=0), outcome.FINISHED)

    def test_session_end_is_ended(self):
        self.assertEqual(self.outcome("SessionEnd"), outcome.ENDED)

    def test_permission_prompt_needs_attention(self):
        self.assertEqual(self.outcome("Notification", notification_type="permission_prompt"), outcome.NEEDS_ATTENTION)

    def test_idle_prompt_is_not_a_request_for_attention(self):
        self.assertIsNone(self.outcome("Notification", notification_type="idle_prompt"))

    def test_session_start_has_no_outcome(self):
        self.assertIsNone(self.outcome("SessionStart"))


class RoundOutcomeTests(unittest.TestCase):
    """SPEC, The trace: a round succeeded when the process exited 0, its result is not an
    error, and the round's hook events contain a finished Stop."""

    GOOD_RESULT = {"is_error": False, "subtype": "success", "result": "done"}

    def decide(self, sequence, exit_code=0, result=None, timed_out=False, **more):
        return outcome.round_outcome(
            exit_code=exit_code,
            result=self.GOOD_RESULT if result is None else result,
            hook_records=sequence if isinstance(sequence, list) and sequence and isinstance(sequence[0], dict) else records(sequence),
            timed_out=timed_out,
            attention_types=ATTENTION, **more
        )

    def test_a_turn_that_may_have_left_something_running_fails(self):
        decided = self.decide(["SessionStart", "Stop"], sweep_error="no list")
        self.assertEqual((decided.succeeded, decided.reason_key, decided.values), (False, "sweep_failed", {"reason": "no list"}))

    def test_with_no_result_the_reason_is_what_the_program_said(self):
        self.assertEqual(self.decide([], exit_code=1, result={}, error_text="no sandbox").values["reason"], "no sandbox")

    def test_the_end_of_the_process_that_a_resumed_one_replaced_says_nothing(self):
        self.assertTrue(self.decide(["SessionEnd", "SessionStart", "Stop"]).succeeded)
        self.assertEqual(self.decide(["SessionEnd", "SessionStart"]).reason_key, "no_stop")

    def test_the_first_event_that_settles_the_turn_counts(self):
        self.assertTrue(self.decide(["Stop", "StopFailure"]).succeeded)

    def test_exit_zero_with_a_finished_stop_succeeds(self):
        self.assertEqual(self.decide(["SessionStart", "Stop", "SessionEnd"]).succeeded, True)

    def test_a_hook_refusal_record_changes_nothing_about_the_outcome(self):
        # The hook notes refusals in hook-events.jsonl so the worker traces each once.
        self.assertEqual(self.decide(["SessionStart", "PreToolUseDenied", "Stop", "SessionEnd"]).succeeded, True)
        self.assertEqual(self.decide(["SessionStart", "PreToolUseDenied", "SessionEnd"]).reason_key,
                         "ended_without_outcome")

    def test_a_timeout_fails_even_with_a_stop(self):
        decided = self.decide(["SessionStart", "Stop"], timed_out=True)
        self.assertEqual((decided.succeeded, decided.reason_key), (False, "timed_out"))

    def test_a_non_zero_exit_fails(self):
        decided = self.decide(["SessionStart", "Stop"], exit_code=1)
        self.assertEqual((decided.succeeded, decided.reason_key), (False, "exit_nonzero"))

    def test_a_result_marked_as_error_fails(self):
        decided = self.decide(["SessionStart", "Stop"], result={"is_error": True, "subtype": "error_max_turns"})
        self.assertEqual((decided.succeeded, decided.reason_key), (False, "result_error"))

    def test_a_missing_result_fails(self):
        decided = outcome.round_outcome(0, None, records(["Stop"]), False, ATTENTION)
        self.assertEqual((decided.succeeded, decided.reason_key), (False, "no_result"))

    def test_a_stop_failure_fails(self):
        self.assertEqual(self.decide(["SessionStart", "StopFailure"]).reason_key, "stop_failure")

    def test_a_pause_with_the_process_gone_fails(self):
        self.assertEqual(self.decide(["SessionStart", "Pause"]).reason_key, "paused")

    def test_a_pause_then_the_process_ending_is_reported_as_the_pause(self):
        self.assertEqual(self.decide(["SessionStart", "Pause", "SessionEnd"]).reason_key, "paused")

    def test_a_pause_that_later_finished_in_the_same_process_succeeds(self):
        self.assertTrue(self.decide(["SessionStart", "Pause", "Stop", "SessionEnd"]).succeeded)

    def test_a_session_end_with_no_outcome_fails(self):
        self.assertEqual(self.decide(["SessionStart", "SessionEnd"]).reason_key, "ended_without_outcome")

    def test_no_events_at_all_fails(self):
        decided = outcome.round_outcome(0, self.GOOD_RESULT, [], False, ATTENTION)
        self.assertEqual(decided.reason_key, "no_stop")

    def test_an_idle_prompt_before_the_stop_does_not_change_the_outcome(self):
        sequence = [record("SessionStart", 1), record("Notification", 2, notification_type="idle_prompt"),
                    record("Stop", 3)]
        self.assertTrue(self.decide(sequence).succeeded)

    def test_a_request_for_attention_fails_because_nobody_can_answer(self):
        sequence = [record("SessionStart", 1), record("Notification", 2, notification_type="permission_prompt")]
        self.assertEqual(self.decide(sequence).reason_key, "needs_attention")


if __name__ == "__main__":
    unittest.main()
