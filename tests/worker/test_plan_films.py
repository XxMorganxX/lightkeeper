"""The film of a consolidation (SPEC, Films): made after the plan is with the owner, from
the stored report, and never in the plan's way."""
from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

from tests.worker.test_loop import JOB
from tests.worker.test_research_loop import DECLINED, REPORT, ResearchLoopTestCase
from worker import films, storyboard
from worker.config import load_worker_config
from worker.service_client import ServiceError, ServiceUnreachable


def item(label):
    return {"label": label, "detail": "", "tone": "plain", "say": "It says so."}


def board():
    scene = {"layout": "statement", "heading": "One greeting", "say": "Two tasks are one change.", "quote": 0, "items": []}
    return {"title": "One greeting", "scenes": [scene, dict(scene, layout="list", items=[item("A"), item("B")]), scene, scene]}


class Codex:
    def __init__(self, ready=(True, "ready")):
        self.ready, self.asked = ready, []

    def available(self):
        return self.ready

    def ask(self, prompt, schema, *, job_id, purpose, stop=None):
        self.asked.append((job_id, prompt))
        return board()


def render(_, board_, brief, folder, stop):
    path = Path(folder) / "film.mp4"
    path.write_bytes(b"mp4")
    return str(path), 40.0


class PlanFilmTests(ResearchLoopTestCase):
    def film(self, codex, **job):
        self.worker.codex = codex
        self.queue_research(**job)
        with mock.patch.object(films.Renderer, "render", render):
            self.worker.run_once()
        return self.service.films

    def test_a_plan_is_reported_first_and_filmed_after(self):
        codex = Codex()
        (kind, subject, record), = self.film(codex)
        stored = self.service.research_reports[(JOB, 1)]
        self.assertEqual((kind, subject, record["outcome"], record["subject_sha256"]),
                         ("research_plan", JOB + "-1", "made", stored["sha256"]))
        self.assertEqual(self.service.film_videos, [("research_plan", JOB + "-1", b"mp4")])
        names = [call[0] for call in self.service.calls]
        self.assertLess(names.index("report"), names.index("put_film_video"))
        self.assertEqual(codex.asked[0][0], JOB)
        self.assertEqual([p for p in self.worktrees.iterdir() if "film" in p.name], [])

    def test_the_story_is_a_plans_and_holds_no_work_order(self):
        codex = Codex()
        self.film(codex)
        prompt = codex.asked[0][1]
        self.assertIn("approve or dismiss", prompt)
        self.assertIn(REPORT["blocks"][0]["explanation"], prompt)
        self.assertNotIn(json.dumps(REPORT["blocks"][0]["work_order"]), prompt)

    def test_without_codex_the_reason_is_kept_and_the_plan_stands(self):
        (_, _, record), = self.film(Codex((False, "Codex is signed out on this machine")))
        self.assertEqual((record["outcome"], record["note"]), ("skipped", "Codex is signed out on this machine"))
        self.assertEqual(self.service.jobs[JOB]["status"], "reported")

    def test_a_declined_set_gets_no_film(self):
        self.research_scenario(structured_output=DECLINED)
        codex = Codex()
        self.assertEqual(self.film(codex), [])
        self.assertEqual(codex.asked, [])

    def test_a_film_the_service_will_not_take_is_traced_and_nothing_else(self):
        for error in (ServiceError(409, "wrong_state", "no"), ServiceUnreachable("down"), ValueError("odd")):
            with mock.patch.object(self.service, "put_film_video", side_effect=error):
                self.config.values["report_retry_seconds"] = 0
                self.worker.codex = Codex()
                self.service.jobs[JOB] = {"id": JOB, "status": "reported", "attempt": 1, "repo": "octo/demo", "title": "T"}
                self.service.research_reports[(JOB, 1)] = {"attempt": 1, "sha256": "a" * 64, "report": REPORT}
                with mock.patch.object(films.Renderer, "render", render):
                    self.worker.plan_films.film(JOB, [])
        self.worker.flush()
        self.assertEqual([e["detail"]["step"] for e in self.service.events_of("worker.error")], ["film"] * 3)
        self.assertEqual(self.service.films, [])

    def test_the_storyteller_is_told_to_work_from_the_material_alone_and_check_itself(self):
        brief = {"evidence": [], "title": "A plan"}
        config = load_worker_config()
        asked = storyboard.prompt(brief, config)
        self.assertLess(asked.index(config["film_closing"]), asked.index("\n<material>\n"))
