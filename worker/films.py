"""Makes a film of one subject (SPEC, Films): ask the storyteller for a storyboard, check it,
draw the slides, speak the words, and join both into an mp4.

The storyteller is whatever `available()` and `ask()` say it is: Codex Astra in production, a fake
in the tests. When it cannot be had the film is skipped with the reason. Nothing else takes its
place, and no failure here may hurt the run the film belongs to.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from . import film_slides, storyboard
from .config import WorkerConfig

MADE, SKIPPED = "made", "skipped"


class Film(NamedTuple):
    outcome: str
    note: Optional[str] = None
    storyboard: Optional[Dict[str, Any]] = None
    seconds: Optional[float] = None
    model: Optional[str] = None
    path: Optional[str] = None


class RenderError(Exception):
    """A tool of this machine could not draw, speak or join the film."""


class Renderer:
    def __init__(self, config: WorkerConfig, environment: Dict[str, str]):
        self._config = config
        self._environment = environment

    def _run(self, arguments: List[str], stop: threading.Event, stdin: Optional[str] = None) -> None:
        name = os.path.basename(arguments[0])
        try:
            process = subprocess.Popen(arguments, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=self._environment, text=True)
        except OSError as error:
            raise RenderError("%s could not start: %s" % (name, error.strerror))
        deadline = self._config["film_tool_timeout_seconds"]
        waited, fed = 0.0, stdin
        while True:
            try:
                _, errors = process.communicate(fed, timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                fed, waited = None, waited + 0.5
                if stop.is_set() or waited >= deadline:
                    process.kill()
                    process.communicate()
                    raise RenderError("%s was stopped" % name if stop.is_set() else "%s took too long" % name)
        if process.returncode != 0:
            raise RenderError(("%s failed: %s" % (name, " ".join((errors or "").split())[-200:])).strip())

    def _draw(self, svg: str, folder: str, index: int, stop: threading.Event) -> None:
        source, picture = os.path.join(folder, "s%02d.svg" % index), os.path.join(folder, "s%02d.png" % index)
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(svg)
        self._run([self._config["film_sips_bin"], "-s", "format", "png", source, "--out", picture], stop)
        if not os.path.isfile(picture):
            raise RenderError("sips drew nothing")

    def _speak(self, words: str, path: str, stop: threading.Event) -> Optional[Tuple[bytes, float]]:
        """The words as raw sound and their length, or None when this machine has no voice."""
        rate = self._config["film_sound_rate"]
        voice = self._config["film_voice"]
        try:
            self._run([self._config["film_say_bin"], "-o", path, "--file-format=WAVE", "--data-format=LEI16@%d" % rate,
                       "-r", str(self._config["film_words_per_minute"])] + (["-v", voice] if voice else []) + ["-f", "-"],
                      stop, words)
            with wave.open(path, "rb") as sound:
                if (sound.getframerate(), sound.getnchannels(), sound.getsampwidth()) != (rate, 1, 2):
                    return None
                data = sound.readframes(sound.getnframes())
        except (RenderError, OSError, wave.Error, EOFError):
            if stop.is_set():
                raise RenderError("stopped")
            return None
        return (data, len(data) / 2 / rate) if data else None

    def render(self, board: Dict[str, Any], brief: Dict[str, Any], folder: str, stop: threading.Event) -> Tuple[str, float]:
        """(path of the mp4, its length)."""
        config, slides = self._config, film_slides.slides(board, brief)
        rate, fade, pause = config["film_sound_rate"], config["film_fade_seconds"], config["film_pause_seconds"]
        with ThreadPoolExecutor(config["film_parallel"]) as pool:
            list(pool.map(lambda pair: self._draw(pair[1].svg, folder, pair[0], stop), enumerate(slides)))
            spoken = list(pool.map(lambda pair: self._speak(pair[1].say, os.path.join(folder, "s%02d.wav" % pair[0]), stop),
                                   enumerate(slides)))
        voiced = all(spoken)  # one voice for all of it, or none
        lengths, sound = [], bytearray()
        for slide, voice in zip(slides, spoken):
            length = voice[1] if voiced else len(slide.say.split()) * 60.0 / config["film_words_per_minute"]
            length = max(config["film_slide_min_seconds"], length + pause)
            lengths.append(length)
            if voiced:
                samples = int(length * rate) * 2
                sound += (bytes(int(fade * rate) * 2) + voice[0])[:samples].ljust(samples, b"\0")
        track = os.path.join(folder, "voice.wav")
        with wave.open(track, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(bytes(sound))
        # Each picture stays up a fade longer than its share, so the fades cost no time and the
        # voice stays with its slide.
        arguments = [config["film_ffmpeg_bin"], "-y", "-loglevel", "error"]
        for index, length in enumerate(lengths):
            arguments += ["-loop", "1", "-framerate", str(config["film_frame_rate"]), "-t", "%.3f" % (length + fade),
                          "-i", os.path.join(folder, "s%02d.png" % index)]
        steps, last, offset = [], "0:v", 0.0
        for index in range(1, len(lengths)):
            offset += lengths[index - 1]
            steps.append("[%s][%d:v]xfade=transition=fade:duration=%.3f:offset=%.3f[v%d]" % (last, index, fade, offset, index))
            last = "v%d" % index
        steps.append("[%s]format=yuv420p[out]" % last)
        out = os.path.join(folder, "film.mp4")
        self._run(arguments + (["-i", track] if voiced else []) + ["-filter_complex", ";".join(steps), "-map", "[out]"]
                  + (["-map", "%d:a" % len(lengths), "-c:a", "aac", "-b:a", "96k"] if voiced else [])
                  + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-movflags", "+faststart",
                     "-t", "%.3f" % sum(lengths), out], stop)
        return out, sum(lengths)


class FilmMaker:
    def __init__(self, config: WorkerConfig, storyteller: Any, renderer: Renderer):
        self._config = config
        self._storyteller = storyteller
        self._renderer = renderer

    def why_not(self, repo: Optional[str]) -> Optional[str]:
        """Why no film can be made for this repo here and now, before any work is done."""
        owner = (repo or "").split("/")[0].lower()
        if owner in [name.lower() for name in self._config["film_skip_owners"]]:
            return self._config["film_problems"]["owner"].format(owner=owner)
        if self._storyteller is None:
            return self._config["film_problems"]["no_storyteller"]
        ready, reason = self._storyteller.available()
        return None if ready else reason or self._config["film_problems"]["no_storyteller"]

    def make(self, brief: Dict[str, Any], repo: Optional[str], folder: str, stop: threading.Event,
             job_id: str) -> Film:
        """Always an answer: the film, or why there is none. `folder` is new and the caller's to delete."""
        reason = self.why_not(repo)
        if reason:
            return Film(SKIPPED, reason)
        model, board, problems = self._config.values.get("codex", {}).get("model"), None, ""
        try:
            for _ in range(self._config["film_storyboard_tries"]):
                answer = self._storyteller.ask(storyboard.prompt(brief, self._config, problems), storyboard.SCHEMA,
                                               job_id=job_id, purpose="film", stop=stop)
                try:
                    board = storyboard.check(answer, brief, self._config)
                    break
                except storyboard.StoryboardError as error:
                    problems = str(error)
            if board is None:
                return Film(SKIPPED, self._config["film_problems"]["storyboard"].format(problems=problems)[:500], model=model)
            path, seconds = self._renderer.render(board, brief, folder, stop)
            return Film(MADE, None, board, round(seconds, 1), model, path)
        except Exception as error:  # noqa: BLE001 - a film is an extra; the task stands without it
            return Film(SKIPPED, (" ".join(str(error).split()) or type(error).__name__)[:500], board, model=model)


def make_folder(path: str) -> str:
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, mode=0o700)
    return path
