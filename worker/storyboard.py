"""What a film's storyboard may be (SPEC, Films): the schema the storyteller answers in,
the words it is asked with, and the check of what came back.

A storyboard is data. It names layouts and gives words. It cannot carry markup, a file name or a
line of code: a slide that shows code names one of the subject's checked quotes by number.
"""

from __future__ import annotations

import json
import unicodedata
from typing import Any, Dict, List

from .config import WorkerConfig

LAYOUTS = ("statement", "flow", "code", "compare", "list")
TONES = ("plain", "bad", "good")


class StoryboardError(Exception):
    """The storyboard cannot be filmed, with every reason, for one more try."""


def _object(**properties: Any) -> Dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


# Lengths are checked here and not in the schema: not every schema dialect takes them.
SCHEMA = _object(
    title={"type": "string"},
    scenes={"type": "array", "items": _object(
        layout={"type": "string", "enum": list(LAYOUTS)},
        heading={"type": "string"},
        say={"type": "string"},
        quote={"type": "integer"},
        items={"type": "array", "items": _object(
            label={"type": "string"}, detail={"type": "string"},
            tone={"type": "string", "enum": list(TONES)}, say={"type": "string"})})})


def prompt(brief: Dict[str, Any], config: WorkerConfig, problems: str = "") -> str:
    """The brief goes in as JSON, so no line of it can pass for one of the instructions."""
    limits = config["film_limits"]
    asked = config["film_prompt"].format(**limits)
    if problems:
        asked += "\n\n" + config["film_retry"].format(problems=problems)
    asked += "\n\n" + config["film_closing"]
    quotes = [{"number": number, "path": entry["path"], "line": entry["line"], "quote": entry["quote"],
               "shows": entry["shows"]} for number, entry in enumerate(brief["evidence"], start=1)]
    return asked + "\n\n<material>\n" + json.dumps(dict(brief, evidence=quotes), ensure_ascii=False, indent=1) \
        .replace("</material>", "") + "\n</material>\n"


def check(board: Any, brief: Dict[str, Any], config: WorkerConfig) -> Dict[str, Any]:
    """The storyboard with its spaces tidied, or StoryboardError with everything wrong with it."""
    limits = config["film_limits"]
    wrong: List[str] = []

    def words(value: Any, where: str, maximum: int, empty: bool = False) -> str:
        text = " ".join(value.split()) if isinstance(value, str) else None
        if text is None or (not text and not empty):
            wrong.append("%s is missing" % where)
        elif len(text) > maximum:
            wrong.append("%s has %d characters, the most is %d" % (where, len(text), maximum))
        elif any(unicodedata.category(letter) in ("Cc", "Cf", "Co", "Cn", "Cs") for letter in text):
            wrong.append("%s has characters that cannot be drawn" % where)
        return text or ""

    if not isinstance(board, dict) or not isinstance(board.get("scenes"), list):
        raise StoryboardError("it is not a storyboard")
    checked: Dict[str, Any] = {"title": words(board.get("title"), "title", limits["title"]), "scenes": []}
    if not limits["scenes_min"] <= len(board["scenes"]) <= limits["scenes_max"]:
        wrong.append("it has %d scenes, not %d to %d" % (len(board["scenes"]), limits["scenes_min"], limits["scenes_max"]))
    for number, scene in enumerate(board["scenes"][: limits["scenes_max"]], start=1):
        where = "scene %d" % number
        if not isinstance(scene, dict) or scene.get("layout") not in LAYOUTS or not isinstance(scene.get("items"), list):
            wrong.append("%s has no layout the renderer knows" % where)
            continue
        layout, items = scene["layout"], []
        for index, item in enumerate(scene["items"], start=1):
            spot = "%s item %d" % (where, index)
            if not isinstance(item, dict) or item.get("tone") not in TONES:
                wrong.append("%s is not an item" % spot)
                continue
            items.append({"label": words(item.get("label"), spot + " label", limits["label"]),
                          "detail": words(item.get("detail"), spot + " detail", limits["detail"], empty=True),
                          "tone": item["tone"], "say": words(item.get("say"), spot + " say", limits["say"])})
        least, most = {"statement": (0, 0), "flow": (2, 4), "code": (0, 1), "compare": (2, 2), "list": (2, 4)}[layout]
        if not least <= len(scene["items"]) <= most:
            wrong.append("%s is a %s, which takes %d to %d items, not %d" % (where, layout, least, most, len(scene["items"])))
        quote = scene.get("quote")
        if layout == "code" and (type(quote) is not int or not 1 <= quote <= len(brief["evidence"])):
            wrong.append("%s shows code but names no quote from the material" % where)
        checked["scenes"].append({"layout": layout, "heading": words(scene.get("heading"), where + " heading", limits["heading"]),
                                  "say": words(scene.get("say"), where + " say", limits["say"]),
                                  "quote": quote if layout == "code" else 0, "items": items})
    spoken = sum(len(entry["say"].split()) for scene in checked["scenes"] for entry in [scene] + scene["items"])
    if spoken > limits["spoken_words"]:
        wrong.append("the narration has %d words, the most is %d" % (spoken, limits["spoken_words"]))
    slides = sum(1 + len(scene["items"]) for scene in checked["scenes"])
    if slides > limits["slides_max"]:
        wrong.append("it has %d slides, counting each heading and each item, the most is %d" % (slides, limits["slides_max"]))
    if wrong:
        raise StoryboardError("; ".join(wrong))
    return checked
