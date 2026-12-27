#!/usr/bin/env python3
"""Writes docs/settings.md from lightkeeper/settings/schema.json.

  python3 tools/settings_doc.py            write it
  python3 tools/settings_doc.py --check    say whether it is current; ends with 1 when it is not
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lightkeeper.settings.checking import must_be  # noqa: E402
from lightkeeper.settings.schema import KEYS, SCHEMA  # noqa: E402

DOCUMENT = ROOT / "docs" / "settings.md"
STANDS_FOR = {"machines": ("buildbox", "NAME"), "projects": ("octo/demo", "PROJECT")}
RULES = {"replace": "", "add": "Adds to the app's own list.", "keep": "Takes away from the app's own list.",
         "least": "Can only be lowered.", "most": "Can only be raised.", "append": "Comes after the app's own text."}
WHO = {"own": "each machine", "host": "the host", "both": "the host and each machine", "here": "the host"}

START = """# Settings

<!-- Made by tools/settings_doc.py from lightkeeper/settings/schema.json. Change that, not this. -->

You need no settings file. Without one, everything here has its default. `lightkeeper init` writes a first one, with your
code folder in it.

Your settings are one file, `settings.json`, in a folder of yours. You may keep that folder in a private git repository, or use `private/` of [a private copy](public-and-private.md#a-private-copy-of-this-repository).
It holds no keys: those stay in Lightkeeper's state folder.

What people change first:

```json
{
  "version": 1,
  "machines": {"desk": {"folders": ["~/code"], "skip": ["old-stuff"], "sessions_at_once": 1}},
  "models": {"coding": "opus"},
  "isolation": {"deny_read": ["~/finance"]}
}
```

`desk` is what `lightkeeper status` calls your machine. Then run `lightkeeper check`: it reads the file and says what is
wrong with it.

On this page: [where the folder is](#where-the-folder-is) · [how the file is read](#how-the-file-is-read) · [when a change
counts](#when-a-change-counts) · [what a value does](#what-a-value-does-to-the-apps-own) · [more than one
machine](#more-than-one-machine) · [every setting](#every-setting) · [all in one file](#a-file-with-everything-in-it)

## Where the folder is

The first of these that names one:

1. the folder after `--settings` on the command line;
2. the folder in the variable `LIGHTKEEPER_SETTINGS`;
3. the folder that `state/settings-folder` in Lightkeeper's own folder names;
4. `settings/` in Lightkeeper's own folder, which is `~/.lightkeeper` unless `LIGHTKEEPER_HOME` says otherwise.
   Agents work only when that lies inside your home folder, or on a disk under `/Volumes`, `/mnt` or `/media`: `lightkeeper check` says so.

When you name a folder (1 to 3) and there is no `settings.json` in it, nothing starts. Going on without it would drop the
limits you put on agents without a word.

## How the file is read

- `lightkeeper check` reads the whole file, says everything that is wrong with it at once, and starts nothing.
- A name that is not on this page is refused, and so is a value of the wrong kind. Nothing is guessed.
- JSON has no comments, so a name `"//"` is left out wherever it stands. Write your reasons there.
- A longer text may be in a file of its own in the same folder: `{"file": "prompts/direction.md"}`. Only `.md` and `.txt`
  files inside the folder are read, at most 64 KB each, and no links that lead out of it.
- The file must be yours, and nobody else may be able to change it: it can name commands that Lightkeeper runs.
- Anything that looks like a key is refused, also in a comment.
- A path is written whole, such as `/srv/code` or `~/code`. It is never `/` or `~` itself, and it holds none of
  `* ? [ ] { } ( ) ! \\`, because agents could not be kept out of such a path.

## When a change counts

Save the file while Lightkeeper runs, and what the change concerns starts again with it: the service, the page or a pass
at once, and a worker once it has finished what it is doing. It takes nothing new until then. The other machines follow
the host by themselves. A file with a mistake in it changes nothing: everything goes on with the settings from before, and
the page says so until the file is right.

The trace keeps which settings were set at each start, by name. It never keeps a value.

A whole folder to start from is in [examples/settings](../examples/settings/settings.example.json).

## What a value does to the app's own

| | |
|---|---|
| Most settings | Your value takes the place of the default. |
| **Adds** | Your entries are added to the app's own list, which stays whole. |
| **Takes away** | Write the entries to keep. Each must be one that the app allows. Anything else is refused. |
| **Can only be raised**, **lowered** | A value on the other side of the app's own is refused. |
| **Comes after** | Your text goes after the app's own, under the heading "The owner's own rules". |

**Settings can only make isolation stricter.** There is no setting that opens a file, a host, a command or a tool to agents. A
second check, which does not read your file or this list, compares the result with what the app ships before any work starts.

## More than one machine

A machine that joined another gets what is marked *the host* from there. What is marked *each machine* comes from its own
settings only, because it names folders and programs: the host can never send a command to run. For isolation both count, and
the strictest wins.
"""


# Said once above, under "How the file is read", and not in every row.
ONCE = ((SCHEMA["types"]["path"]["must"], "a whole path, such as ~/code"),
        (SCHEMA["types"]["program"]["must"], "the whole path of a program"),
        (', or {"file": "prompts/name.md"}', ", here or in a file"))


def in_short(text: str) -> str:
    for whole, short in ONCE:
        text = text.replace(whole, short)
    return text


def cell(text: str) -> str:
    return text.replace("|", "\\|")


def code(value: Any) -> str:
    return "`%s`" % cell(json.dumps(value, ensure_ascii=False))


def shown_name(key: str) -> str:
    section = key.split(".")[0]
    return key.replace("*", STANDS_FOR[section][1]) if "*" in key else key


def default_text(spec: Dict[str, Any]) -> str:
    if spec["default"] is None:
        return "`null`" if spec.get("null") == "none" else "the app's own"
    return code(spec["default"])


def allowed(spec: Dict[str, Any]) -> str:
    text = must_be(spec)
    if spec["type"] == "list" and "fields" not in spec["items"]:
        text += ", each " + must_be(spec["items"])
    if spec["type"] == "map":
        text += ", from %s to %s" % (SCHEMA["types"][spec["names"]]["must"], allowed(spec["values"]))
    return text


def section_text(section: str, about: str) -> List[str]:
    specs = {key: spec for key, spec in KEYS.items() if key.split(".")[0] == section}
    who = sorted({WHO["host" if "joined" in spec else spec["from"]] for spec in specs.values()})
    lines = ["", "### %s" % section, "", "%s Set by %s." % (about, " or ".join(who)), "",
             "| Setting | What it does | Allowed | Default | Example |", "|---|---|---|---|---|"]
    fields = []
    for key, spec in specs.items():
        what = " ".join(filter(None, [spec["help"], RULES[spec.get("rule", "replace")]]))
        lines.append("| `%s` | %s | %s | %s | %s |" % (shown_name(key), cell(what), cell(sentence(in_short(allowed(spec)))),
                                                      default_text(spec), code(spec["example"])))
        inside = spec.get("fields") or (spec.get("items") or {}).get("fields")
        if inside:
            fields += ["", "Inside `%s`:" % shown_name(key), ""]
            fields += inside_text(inside)
    return lines + fields


def inside_text(inside: Dict[str, Any]) -> List[str]:
    """One line for each rule, with all the names that follow it."""
    by_rule: Dict[str, List[str]] = {}
    for name, field in inside.items():
        rule = in_short(allowed(field)) + ("." if field.get("required") else ". May be left out.")
        by_rule.setdefault(rule, []).append("`%s`" % name)
    return ["- %s: %s" % (", ".join(names), rule) for rule, names in by_rule.items()]


def sentence(text: str) -> str:
    return text[0].upper() + text[1:]


def whole_file(which: str) -> Dict[str, Any]:
    """A settings file with every key in it: which is `example` or `default`."""
    whole: Dict[str, Any] = {"version": SCHEMA["version"]}
    for key, spec in KEYS.items():
        section, at = key.split(".")[0], whole
        steps = [STANDS_FOR[section][0] if step == "*" else step for step in key.split(".")]
        for step in steps[:-1]:
            at = at.setdefault(step, {})
        at[steps[-1]] = spec[which]
    return whole


def written(value: Any, room: int, indent: int = 0) -> str:
    """JSON with short objects on one line, as a person would write it."""
    short = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or len(short) + indent <= room:
        return short
    inner = " " * (indent + 2)
    if isinstance(value, list):
        parts = [inner + written(item, room, indent + 2) for item in value]
        return "[\n%s\n%s]" % (",\n".join(parts), " " * indent)
    parts = ["%s%s: %s" % (inner, json.dumps(name, ensure_ascii=False), written(below, room - len(name) - 4, indent + 2))
             for name, below in value.items()]
    return "{\n%s\n%s}" % (",\n".join(parts), " " * indent)


def document() -> str:
    lines = [START.rstrip("\n"), "", "## Every setting", "",
             "`NAME` stands for a machine's name, `PROJECT` for a project. All examples are invented.", "",
             " · ".join("[%s](#%s)" % (section, section) for section in SCHEMA["sections"])]
    for section, about in SCHEMA["sections"].items():
        lines += section_text(section, about)
    lines += ["", "## A file with everything in it", "",
              "Nobody needs all of this. Take the lines you want.", "", "```json", written(whole_file("example"), 116), "```", ""]
    return "\n".join(lines)


def main(arguments: List[str]) -> int:
    if arguments not in ([], ["--check"]):
        print(__doc__, file=sys.stderr)
        return 2
    text = document()
    if arguments:
        if DOCUMENT.is_file() and DOCUMENT.read_text(encoding="utf-8") == text:
            return 0
        print("docs/settings.md is not current. Run: python3 tools/settings_doc.py", file=sys.stderr)
        return 1
    DOCUMENT.parent.mkdir(exist_ok=True)
    DOCUMENT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
