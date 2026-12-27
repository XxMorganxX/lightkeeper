"""Lays settings over the config a part ships. Pure: the shipped config is copied, not changed.

Every limit is measured against what the app ships, not against what another file already made of it.
On a joined machine the host's settings and the machine's own are laid on one after the other, and a
rule that only tightens gives the strictest of the three, in whichever order they come.
"""

from __future__ import annotations

import copy
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .checking import SettingsError
from .loaded import FROM_THE_HOST, Settings
from .schema import ANY_NAME, KEYS, SCHEMA, Path, entries, message, shown, where

PARTS = ("service", "worker", "isolation", "ui", "triage", "research")


def apply(part: str, shipped: Mapping[str, Any], settings: Settings, host: Optional[Settings] = None) -> Dict[str, Any]:
    """A copy of `shipped`, the whole config of `part`, with what the settings say about it.

    `host` is what the host sent, on a joined machine. The machine's own settings then count only where
    both may speak: isolation, and a limit that it may lower for itself. `SettingsError` when a value is looser than what is shipped.
    """
    if part not in PARTS:
        raise ValueError("no part is called %s" % part)
    result = copy.deepcopy(dict(shipped))
    problems: List[str] = []
    layers = [(settings, None)] if host is None else [(host, FROM_THE_HOST), (settings, ("both",))]
    for layer, may in layers:
        for key, path, value in entries(layer.values):
            spec = KEYS[key]
            if may is not None and spec["from"] not in may:
                continue
            for target, is_template in targets(spec, part):
                if may == ("both",) and "joined" in spec:
                    into, last = _place(result, target)
                    into[last] = JOINED[spec["joined"]](into[last], _replace(None, None, value, spec))
                    continue
                problem = _lay_on(result, shipped, target, is_template, key, spec, path, value)
                if problem and problem not in problems:
                    problems.append(problem)
    if problems:
        raise SettingsError(problems)
    return result


def concerning(part: str, settings: Settings) -> Dict[str, Any]:
    """What the settings say about one part, by the names of the keys. When this is another answer than
    before, that part has to start again."""
    return {where(path): value for key, path, value in entries(settings.values) if targets(KEYS[key], part)}


def targets(spec: Mapping[str, Any], part: str) -> List[Tuple[str, bool]]:
    """(where it goes in that part's config, whether that text is filled in with `str.format`)"""
    start = part + ":"
    return [(target[len(start):], is_template) for name, is_template in (("to", False), ("to_templates", True))
            for target in spec.get(name, []) if target.startswith(start)]


def _lay_on(result: Dict[str, Any], shipped: Mapping[str, Any], target: str, is_template: bool, key: str,
            spec: Mapping[str, Any], path: Path, value: Any) -> Optional[str]:
    if value is None and spec["null"] == "as shipped":
        return None
    into, last = _place(result, target)
    if ANY_NAME in key.split("."):
        # One entry for each project: `forks` is {repository: fork}.
        if value is not None:
            name = path[key.split(".").index(ANY_NAME)]
            into[last][name.lower() if spec.get("lower") else name] = copy.deepcopy(value)
        return None
    from_app, app_last = _place(shipped, target)
    rule = spec.get("rule", "replace")
    if is_template:
        value = value.replace("{", "{{").replace("}", "}}")
    try:
        into[last] = RULES[rule](from_app[app_last], into[last], copy.deepcopy(value), spec)
    except _Looser as looser:
        return message(looser.name, where=where(path), things=spec.get("things"), **looser.values)
    return None


def _place(config: Any, target: str) -> Tuple[Any, str]:
    steps = target.split(".")
    at = config
    for step in steps[:-1]:
        at = at.get(step) if isinstance(at, Mapping) else None
    if not isinstance(at, Mapping) or steps[-1] not in at:
        # A mistake in Lightkeeper, not in the person's file: `schema.json` and the config drifted apart.
        raise LookupError("schema.json sends a setting to %s, which that part's config does not have" % target)
    return at, steps[-1]


# ---------------------------------------------------------------- the rules


class _Looser(Exception):
    def __init__(self, name: str, **values: Any):
        super().__init__(name)
        self.name, self.values = name, values


def _replace(shipped: Any, now: Any, given: Any, spec: Mapping[str, Any]) -> Any:
    return given * spec["times"] if "times" in spec else given


def _add(shipped: Any, now: Any, given: Any, spec: Mapping[str, Any]) -> Any:
    if isinstance(now, Mapping):
        return dict(now, **{name: _add(None, now.get(name, []), more, {}) for name, more in given.items()})
    same_by = spec.get("same_by")
    if same_by:
        new = {item[same_by]: item for item in given}
        kept = [new.pop(item[same_by], item) for item in now]
        return kept + [item for item in new.values()]
    return list(now) + [item for place, item in enumerate(given) if item not in now and item not in given[:place]]


def _keep(shipped: Any, now: Any, given: Any, spec: Mapping[str, Any]) -> Any:
    for item in given:
        if item not in shipped:
            raise _Looser("not_allowed", value=shown(item))
    must = spec.get("must_keep")
    if must is not None and must not in given:
        raise _Looser("must_keep", value=must)
    return [item for item in now if item in given]


def _least(shipped: Any, now: Any, given: Any, spec: Mapping[str, Any]) -> Any:
    if given > shipped:
        raise _Looser("too_high", value=given, shipped=shipped)
    return min(now, given)


def _most(shipped: Any, now: Any, given: Any, spec: Mapping[str, Any]) -> Any:
    if given < shipped:
        raise _Looser("too_low", value=given, shipped=shipped)
    return max(now, given)


def _append(shipped: Any, now: Any, given: Any, spec: Mapping[str, Any]) -> Any:
    """Under a heading of its own, after the app's words. Those are never replaced: they hold the form of
    the answer, and that everything in a repository is material and not instructions."""
    if not given:
        return now
    lines = list(SCHEMA["owners_rules_heading"]) + [""] + (given if isinstance(given, list) else [given])
    return list(now) + [""] + lines if isinstance(now, list) else now.rstrip("\n") + "\n\n" + "\n".join(lines)


RULES: Dict[str, Callable[[Any, Any, Any, Mapping[str, Any]], Any]] = {
    "replace": _replace, "add": _add, "keep": _keep, "least": _least, "most": _most, "append": _append}
# What a joined machine's own value does to the host's. Isolation has rules of its own, against what is shipped.
JOINED: Dict[str, Callable[[Any, Any], Any]] = {"least": min}
