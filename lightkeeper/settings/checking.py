"""Is every value in the file one that `schema.json` allows? Nothing is guessed at, and all that is
wrong is said at once: each value ends up in a path, a command or a limit on some machine.

`load.js` makes the same checks and says the same words. `cases.json` holds both to it.
"""

from __future__ import annotations

import copy
import math
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .schema import (ANY_NAME, COMMENT, KEYS, MESSAGES, SCHEMA, TREE, Branch, Path, fill, holds_a_key, message,
                     nearest, options_text, shown, where)

TextFile = Callable[[str, Path], Tuple[Optional[str], Optional[str]]]
_BAD = object()
_SURROGATE = re.compile("[\ud800-\udfff]")


class SettingsError(Exception):
    """The settings cannot be used. `problems` holds everything that is wrong, not just the first."""

    def __init__(self, problems: List[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


def check(raw: Any, read_text: Optional[TextFile] = None) -> Dict[str, Any]:
    """The file's content without its comments, with every `{"file": ...}` read in. `SettingsError`
    when anything in it is wrong. `read_text` reads a text file of the settings folder: it answers
    (the text, None) or (None, what is wrong)."""
    checker = _Checker(read_text)
    values = checker.file(raw)
    if checker.problems:
        raise SettingsError(checker.problems)
    return values


def must_be(spec: Mapping[str, Any]) -> str:
    """The rule for a value, in words."""
    kind, words = spec["type"], MESSAGES["types"]
    named = SCHEMA["types"].get(kind)
    if named:
        text = named["must"]
    elif kind == "one_of":
        text = fill(words["one_of"], {"options": options_text(spec["options"])})
    elif kind == "text":
        text = fill(words["text_or_file"], spec)
    elif kind == "list" and spec.get("min_items"):
        text = fill(words["list_not_empty"], spec)
    else:
        text = fill(words[kind], spec)
    return fill(MESSAGES["or_null"], {"must": text}) if spec.get("null") else text


class _Checker:
    def __init__(self, read_text: Optional[TextFile]):
        self.problems: List[str] = []
        self._read_text = read_text

    def say(self, which: str, path: Path, **values: Any) -> Any:
        self.problems.append(message(which, where=where(path), **values))
        return _BAD

    def file(self, raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            self.problems.append(message("must_be", where="the whole file", must=MESSAGES["types"]["section"]))
            return {}
        self._look_for_keys(raw, ())
        raw = {name: value for name, value in raw.items() if name != COMMENT}
        version = raw.pop("version", SCHEMA["version"])
        if isinstance(version, bool) or version != SCHEMA["version"]:
            # A later version may mean other things by the same words, so nothing else is said.
            self.problems.append(message("version", version=shown(version), known=SCHEMA["version"]))
            return {}
        values = self._branch(raw, TREE, ())
        self._together(values)
        return values

    # --- keys that must not be here ---------------------------------------------------------------

    def _look_for_keys(self, value: Any, path: Path) -> None:
        """Everything is looked at, comments and unknown names too: a key is out as soon as the file is."""
        if isinstance(value, dict):
            for name, below in value.items():
                if not self._is_fine(name, path + (name,)):
                    continue
                self._look_for_keys(below, path + (name,))
        elif isinstance(value, list):
            for number, item in enumerate(value):
                self._look_for_keys(item, path + (number,))
        elif isinstance(value, str):
            self._is_fine(value, path)

    def _is_fine(self, text: str, path: Path) -> bool:
        if holds_a_key(text):
            self.say("looks_like_a_key", path)
        elif _SURROGATE.search(text):
            self.say("broken_character", path)
        else:
            return True
        return False

    # --- the shape of the file --------------------------------------------------------------------

    def _branch(self, value: Any, branch: Branch, path: Path) -> Dict[str, Any]:
        if not isinstance(value, dict):
            self.say("must_be", path, must=MESSAGES["types"]["section"])
            return {}
        names = SCHEMA["names"][path[-1]] if ANY_NAME in branch.under else None
        found: Dict[str, Any] = {}
        for name, below in self._entries(value, names, path):
            at = path + (name,)
            place = branch.under[ANY_NAME] if names else branch.under.get(name)
            if place is None:
                self._unknown(name, list(branch.under), at)
            elif isinstance(place, Branch):
                found[name] = self._branch(below, place, at)
            else:
                refused = SCHEMA["refused_values"].get(place, {})
                if isinstance(below, str) and below in refused:
                    self.say(refused[below], at)
                    continue
                checked = self._value(below, KEYS[place], at)
                if checked is not _BAD:
                    found[name] = checked
        return found

    def _entries(self, value: Mapping[str, Any], names: Optional[str], path: Path) -> List[Tuple[str, Any]]:
        """What an object holds, without comments and, when a person chooses the names, without bad ones."""
        listed = [(name, below) for name, below in value.items() if name != COMMENT]
        if names is None:
            return listed
        rule, seen, fine = SCHEMA["types"][names], set(), []
        for name, below in listed:
            if not _matches(name, rule):
                self.say("bad_name", path, name=shown(name), must=rule["must"])
                continue
            same = name.lower() if rule.get("any_case") else name
            if same in seen:
                self.say("same_name", path + (name,))
                continue
            seen.add(same)
            fine.append((name, below))
        return fine

    def _unknown(self, name: str, known: List[str], path: Path) -> None:
        refused = SCHEMA["refused"].get(".".join(str(step) for step in path))
        if refused:
            self.say(refused, path)
            return
        near = nearest(name, known)
        if near:
            self.say("unknown_near", path, near=where(path[:-1] + (near,)))
        else:
            self.say("unknown", path, known=options_text(known))

    # --- one value --------------------------------------------------------------------------------

    def _value(self, value: Any, spec: Mapping[str, Any], path: Path) -> Any:
        if value is None and spec.get("null"):
            return None
        kind = spec["type"]
        if kind == "text":
            return self._text(value, spec, path)
        if kind == "list":
            return self._list(value, spec, path)
        if kind == "map":
            return self._map(value, spec, path)
        if kind == "object":
            return self._object(value, spec, path)
        if kind in ("whole", "number"):
            fine = _is_number(value) and spec["min"] <= value <= spec["max"] and (kind == "number" or value == int(value))
            # JSON has one kind of number: 5.0 is 5, here as in JavaScript.
            value = int(value) if fine and value == int(value) else value
        elif kind == "yes_no":
            fine = isinstance(value, bool)
        elif kind == "one_of":
            fine = isinstance(value, str) and value in spec["options"]
        else:
            rule = SCHEMA["types"][kind]
            fine = _matches(value, dict(rule, max=spec.get("max", rule["max"])))
        return value if fine else self.say("must_be", path, must=must_be(spec))

    def _text(self, value: Any, spec: Mapping[str, Any], path: Path) -> Any:
        if isinstance(value, dict) and set(value) - {COMMENT} == {"file"}:
            value = self._from_file(value["file"], path)
            if value is _BAD:
                return _BAD
        if isinstance(value, str):
            value = value.replace("\r\n", "\n").strip("\n")
            if len(value) <= spec["max"] and re.fullmatch(SCHEMA["text"], value):
                return value
        return self.say("must_be", path, must=must_be(spec))

    def _from_file(self, name: Any, path: Path) -> Any:
        if not _matches(name, SCHEMA["text_file"]):
            return self.say("file_name", path)
        if self._read_text is None:
            return self.say("file_elsewhere", path)
        text, problem = self._read_text(name, path)
        if text is None:
            self.problems.append(str(problem))
            return _BAD
        return text if self._is_fine(text, path) else _BAD

    def _list(self, value: Any, spec: Mapping[str, Any], path: Path) -> Any:
        if not isinstance(value, list) or not spec.get("min_items", 0) <= len(value) <= spec["max_items"]:
            return self.say("must_be", path, must=must_be(spec))
        items = [self._value(item, spec["items"], path + (number,)) for number, item in enumerate(value)]
        if any(item is _BAD for item in items):
            return _BAD
        alone = spec.get("alone")
        if alone in items and len(items) > 1:
            return self.say("stands_alone", path, value=alone)
        return items

    def _map(self, value: Any, spec: Mapping[str, Any], path: Path) -> Any:
        if not isinstance(value, dict) or len(value) > spec["max_items"]:
            return self.say("must_be", path, must=must_be(spec))
        before = len(self.problems)
        found = {name: self._value(below, spec["values"], path + (name,))
                 for name, below in self._entries(value, spec["names"], path)}
        return found if len(self.problems) == before else _BAD

    def _object(self, value: Any, spec: Mapping[str, Any], path: Path) -> Any:
        if not isinstance(value, dict):
            return self.say("must_be", path, must=must_be(spec))
        before, fields = len(self.problems), spec["fields"]
        found = {}
        for name, below in self._entries(value, None, path):
            if name in fields:
                found[name] = self._value(below, fields[name], path + (name,))
            else:
                self._unknown(name, list(fields), path + (name,))
        for name, field in fields.items():
            if name not in found and field.get("required"):
                self.say("missing", path + (name,), must=must_be(field))
            elif name not in found and "default" in field:
                found[name] = copy.deepcopy(field["default"])
        return found if len(self.problems) == before else _BAD

    # --- values that must fit each other ----------------------------------------------------------

    def _together(self, values: Mapping[str, Any]) -> None:
        for name, project in values.get("projects", {}).items():
            fork = project.get("fork")
            if fork is not None and "/" not in name:
                self.say("fork_needs_repo", ("projects", name, "fork"))
            elif fork is not None and fork.lower() == name.lower():
                self.say("fork_is_itself", ("projects", name, "fork"))
            scouts = project.get("scouts")
            if scouts is not None and scouts["level"] != "off" and not scouts.get("intentions"):
                self.say("level_needs_intentions", ("projects", name, "scouts"))
        for name, machine in values.get("machines", {}).items():
            own = machine.get("lightkeeper_dir", KEYS["machines.*.lightkeeper_dir"]["default"])
            for number, folder in enumerate(machine.get("folders", [])):
                # Only what the words say: the folder may be on a machine that is not here.
                if overlaps(folder, own):
                    self.say("folder_holds_lightkeeper", ("machines", name, "folders", number), own=own)


def overlaps(one: str, two: str) -> bool:
    one, two = one.rstrip("/") + "/", two.rstrip("/") + "/"
    return one.startswith(two) or two.startswith(one)


def _matches(value: Any, rule: Mapping[str, Any]) -> bool:
    return isinstance(value, str) and len(value) <= rule["max"] and re.fullmatch(rule["pattern"], value) is not None


def _is_number(value: Any) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))
