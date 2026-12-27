"""Scouts, the chooser, event runs and films on the worker (SPEC, Scouts; Films)."""
from __future__ import annotations

import shutil
import threading
from pathlib import Path

from tests.worker.fake_claude import calls, set_scenario
from tests.worker.helpers import git
from tests.worker.test_scouts import ScoutTestCase, definition, found
from worker import films
from worker.config import child_environment, load_worker_config

SECURITY = {"key": "security", "name": "Security", "looks_for": "Ways to get in."}
FLOW = {"key": "user_flow", "name": "User flow", "looks_for": "Dead ends."}
QUOTE = {"path": "app.py", "quote": "def timer():", "shows": "It."}


def finding(text="The timer never stops.", evidence=(QUOTE,)):
    return {"finding": text, "who_when": "The owner, at night.", "consequence": "It runs on.", "evidence": list(evidence)}


def looked(*findings):
    return {"summary": "Looked.", "findings": list(findings)}


class IntentionTestCase(ScoutTestCase):
    def setUp(self):
        super().setUp()
        self.repo("app")

    def go(self, security=None, flow=None, tasks=(), intentions=(SECURITY, FLOW), trigger=None, seconds=0, **fields):
        set_scenario(self.bin, dict(self.scenario, answers=[
            {"when": "**Security.**", "structured_output": security or looked(), "seconds": seconds},
            {"when": "**User flow.**", "structured_output": flow or looked(), "seconds": seconds},
            {"when": "scout", "structured_output": {"summary": "Chose.", "tasks": list(tasks)}}]))
        fields.setdefault("path", str(self.dev))
        fields.setdefault("film", True)
        self.service.run = {"id": "sr_0123456789ab", "agent_id": 1, "definition": definition(**fields),
                            "known": [], "repos": [], "intentions": list(intentions), "trigger": trigger}
        self.worker.run_once()
        return self.service.sessions


class ScoutTests(IntentionTestCase):
    def test_scouts_look_and_one_chooser_writes_the_tasks_from_what_they_found(self):
        task = found(intention="security", importance="high", critical_why="")
        sessions = self.go(looked(finding()), looked(finding("No way back.", [])), [task])
        self.assertEqual(sorted((s["role"], s["intention"]) for s in sessions[:2]),
                         [("scout", "security"), ("scout", "user_flow")])
        self.assertEqual((sessions[2]["role"], sessions[2]["tasks"][0]["importance"]), ("chooser", "high"))
        order = calls(self.bin)[-1]["stdin"]
        self.assertIn("The timer never stops.", order)
        self.assertIn("No way back.", order)
        self.assertIn("security, user_flow", order)

    def test_scouts_run_at_the_same_time_each_in_a_copy_of_its_own(self):
        together, most, lock, turn = [0], [0], threading.Lock(), self.worker.runner.run_turn

        def counted(request, stop):
            with lock:
                together[0] += 1
                most[0] = max(most[0], together[0])
            try:
                return turn(request, stop)
            finally:
                with lock:
                    together[0] -= 1
        self.worker.runner.run_turn = counted
        self.go(looked(finding()), looked(finding()), seconds=0.5)
        self.assertEqual(most[0], 2)
        folders = {call["cwd"] for call in calls(self.bin)}
        self.assertEqual(len(folders), 3)
        self.assertTrue(all(not Path(folder).exists() for folder in folders))

    def test_no_finding_means_no_chooser(self):
        self.assertEqual(len(self.go()), 2)
        self.assertEqual(self.service.finished, [("done", None)])

    def test_a_scouts_false_quote_takes_its_finding_with_it(self):
        false = [dict(QUOTE, quote="def nothing_of_the_kind():")]
        sessions = self.go(looked(finding(evidence=false), finding("Kept.")))
        scout = next(s for s in sessions if s["intention"] == "security")
        self.assertEqual([entry["finding"] for entry in scout["findings"]], ["Kept."])

    def test_a_task_with_no_quote_is_kept_and_one_with_only_false_quotes_is_not(self):
        false = [dict(QUOTE, quote="def nothing_of_the_kind():")]
        sessions = self.go(looked(finding()), tasks=[found(evidence=[]), found(title="Made up", evidence=false)])
        self.assertEqual([task["title"] for task in sessions[-1]["tasks"]], ["Test the timer"])
        self.assertEqual(sessions[-1]["refused"][0]["title"], "Made up")

    def test_critical_without_a_why_does_not_interrupt(self):
        sessions = self.go(looked(finding()), tasks=[found(importance="critical", critical_why=" ")])
        self.assertEqual(sessions[-1]["tasks"][0]["importance"], "high")


class EventRunTests(IntentionTestCase):
    def test_an_event_run_looks_at_that_repo_alone_and_says_why(self):
        self.repo("busy", commits=9, days_ago=(1, 2, 3))
        self.repo("quiet", days_ago=(80,))
        self.go(looked(finding()), trigger={"kind": "failed_run", "repo": "octo/QUIET", "at": 1, "note": "It broke."})
        self.assertEqual({session["project"] for session in self.service.sessions}, {"quiet"})
        self.assertTrue(all("It broke." in call["stdin"] for call in calls(self.bin)))

    def test_a_repo_that_is_gone_fails_the_run_and_says_so(self):
        self.go(trigger={"kind": "commit", "repo": "octo/gone", "at": 1, "note": "x"})
        self.assertEqual(self.service.finished[0][0], "failed")
        self.assertIn("octo/gone", self.service.finished[0][1])

    def test_the_service_is_told_where_the_default_branches_are_that_it_asked_for_and_no_other(self):
        self.repo("other")
        self.worker.run_once()
        self.service.heads_for = ["octo/app"]
        self.worker.run_once()
        self.worker.run_once()
        head = git(["rev-parse", "HEAD"], cwd=self.dev / "app")
        git(["commit", "-qm", "more", "--allow-empty"], cwd=self.dev / "app")
        self.worker.run_once()  # read again only when due
        self.assertEqual(self.service.heads, [{}, {}, {"octo/app": head}, {"octo/app": head}])
        self.assertFalse(self.worker.repos.is_cloned("octo/app"), "asking where a branch is needs no clone")


class Astra:
    """Stands in for worker/codex.py's Codex."""

    def __init__(self, *boards, ready=(True, "ready")):
        self.boards, self.ready, self.prompts = list(boards), ready, []

    def available(self):
        return self.ready

    def ask(self, prompt, schema, *, job_id, purpose, stop=None):
        self.prompts.append(prompt)
        return self.boards.pop(0)


def board(**fields):
    def item(label, say="It goes on."):
        return {"label": label, "detail": "Why", "tone": "bad", "say": say}
    scenes = [{"layout": "statement", "heading": "The timer never stops", "say": "The timer never stops.", "quote": 0, "items": []},
              {"layout": "flow", "heading": "How", "say": "Here is how.", "quote": 0, "items": [item("One"), item("Two")]},
              {"layout": "code", "heading": "Where", "say": "This line.", "quote": 1, "items": []},
              {"layout": "compare", "heading": "Fix", "say": "The fix.", "quote": 0, "items": [item("Today"), item("After")]}]
    return dict({"title": "The timer", "scenes": scenes}, **fields)


class FilmTests(IntentionTestCase):
    def film(self, astra, task=None, on=True, **fields):
        self.worker.codex = astra
        self.config.values["films_on"] = on
        self.service.answers = [{}, {}, {"accepted": ["SC-7"], "refused": []}]
        critical = task or found(importance="critical", critical_why="Work is lost.", intention="security")
        self.go(looked(finding()), tasks=[critical], **fields)
        return self.service.films[0][1] if self.service.films else None

    def fake_render(self):
        def render(_, board_, brief, folder, stop):
            path = Path(folder) / "film.mp4"
            path.write_bytes(b"mp4")
            return str(path), 40.0
        original, films.Renderer.render = films.Renderer.render, render
        self.addCleanup(setattr, films.Renderer, "render", original)

    def test_a_critical_task_gets_a_film(self):
        self.fake_render()
        astra = Astra(board())
        self.assertEqual(self.film(astra)["outcome"], "made")
        self.assertEqual(self.service.film_videos, [("SC-7", b"mp4")])
        self.assertIn("Work is lost.", astra.prompts[0])

    def test_only_critical_tasks_are_filmed_and_only_when_the_agent_wants_films(self):
        self.assertIsNone(self.film(Astra(), found(importance="high", critical_why="")))
        self.assertIsNone(self.film(Astra(), film=False))

    def test_films_ship_off_and_then_nothing_is_asked_or_recorded(self):
        self.assertIs(load_worker_config()["films_on"], False)
        astra = Astra(board())
        self.assertIsNone(self.film(astra, on=False))
        self.assertEqual(astra.prompts, [])

    def test_without_codex_the_film_is_skipped_with_the_reason_and_the_run_is_fine(self):
        record = self.film(Astra(ready=(False, "Codex is signed out on this machine")))
        self.assertEqual((record["outcome"], record["note"]), ("skipped", "Codex is signed out on this machine"))
        self.assertEqual(self.service.finished, [("done", None)])

    def test_a_storyboard_that_breaks_the_rules_gets_one_more_try(self):
        self.fake_render()
        bad = board()
        bad["scenes"][2]["quote"] = 9
        astra = Astra(bad, board())
        self.assertEqual(self.film(astra)["outcome"], "made")
        self.assertIn("names no quote", astra.prompts[1])

    def test_two_bad_storyboards_mean_no_film(self):
        record = self.film(Astra(board(title=""), board(scenes=[])))
        self.assertEqual(record["outcome"], "skipped")

    def test_a_film_that_would_talk_too_long_is_not_made(self):
        long = board()
        for scene in long["scenes"]:
            scene["say"] = "word " * 48
        self.assertIn("words", self.film(Astra(long, long))["note"])

    def test_a_film_with_too_many_slides_is_not_made(self):
        busy = board()
        busy["scenes"][1]["items"] *= 2
        busy["scenes"].append(dict(busy["scenes"][0]))
        self.assertIn("11 slides", self.film(Astra(busy, busy))["note"])

    def test_company_code_is_never_sent(self):
        astra = Astra(board())
        self.config.values["film_skip_owners"] = ["OCTO"]
        self.assertIn("octo", self.film(astra)["note"])
        self.assertEqual(astra.prompts, [])


class RendererTests(ScoutTestCase):
    """The real sips, say and ffmpeg, on a short storyboard."""

    def test_a_storyboard_becomes_an_mp4_and_its_words_cannot_be_markup(self):
        environment = child_environment(self.config)
        for tool in ("film_sips_bin", "film_ffmpeg_bin"):
            if not shutil.which(self.config[tool], path=environment["PATH"]):
                self.skipTest("%s is not on this machine" % self.config[tool])
        self.config.values["film_say_bin"] = "/nonexistent/say"  # a machine with no voice still gets a film
        short = board()
        short["scenes"] = short["scenes"][2:3]
        short["scenes"][0]["heading"] = "</text><image href='x'/> & <b>"
        folder = films.make_folder(str(self.root / "film"))
        brief = {"label": "app", "evidence": [{"path": "a.py", "line": 3, "quote": "if a < b & c:\n    pass", "shows": "x"}]}
        path, seconds = films.Renderer(self.config, environment).render(short, brief, folder, threading.Event())
        self.assertEqual(Path(path).read_bytes()[4:8], b"ftyp")
        self.assertGreater(seconds, 1)
        svg = (Path(folder) / "s00.svg").read_text()
        self.assertNotIn("<image", svg)
        self.assertIn("a &lt; b &amp; c", svg)
