"""A second look at isolation: is what a worker is about to use at least as strict as what was shipped?

It shares nothing with the code that lays settings on: not `schema.json`, not the merge rules, not the
checks. A mistake in any of those, or a wrong line in the schema, then still cannot loosen a run. The
worker calls it last, with the config it ships and the config it will use, and takes no work when it
raises. Keep it short enough to read at once, and never import the rest of this package here.
"""

from __future__ import annotations

from typing import Any, List, Mapping

# Lists that may only grow.
MAY_GROW = ("denied_read_paths", "source_secret_names", "ci_protected_paths")
# Lists that may only shrink, and what must stay in them.
MAY_SHRINK = {"allowed_domains": (), "work_tools": ("Read",)}
BLOCKLIST = "bash_blocklist"
# Everything else that keeps an agent in has no safe order: a wrong option list makes the check of a
# command skip a word. Those keys must be exactly what was shipped.
UNCHANGED = ("read_tools", "answer_tool", "protected_names")
UNCHANGED_STARTS = ("bash_", "child_environment", "file_tools_", "git_forbidden", "git_global", "hook_event",
                    "hook_timeout", "hook_deadline", "session_", "claude_version")


class Looser(Exception):
    """These settings would let an agent do more than the app allows. No work may start with them."""

    def __init__(self, problems: List[str]):
        super().__init__("Isolation would be looser than the app ships it: " + "; ".join(problems))
        self.problems = problems


def check_not_looser(shipped: Mapping[str, Any], effective: Mapping[str, Any]) -> None:
    problems = looser(shipped, effective)
    if problems:
        raise Looser(problems)


def looser(shipped: Mapping[str, Any], effective: Mapping[str, Any]) -> List[str]:
    """Every way in which `effective` allows more, or cannot be compared. Both are the worker's whole
    config, with its isolation. A key that is gone counts as looser: after a renaming, this must fail
    and not fall silent."""
    problems = []
    for key in MAY_GROW:
        before, now = _strings(shipped, key), _strings(effective, key)
        if before is None or now is None:
            problems.append("%s is not a list of names" % key)
        else:
            problems += ["%s lost %s" % (key, name) for name in before if name not in now]
    for key, must_stay in MAY_SHRINK.items():
        before, now = _strings(shipped, key), _strings(effective, key)
        if before is None or now is None:
            problems.append("%s is not a list of names" % key)
        else:
            problems += ["%s gained %s" % (key, name) for name in now if name not in before]
            problems += ["%s lost %s" % (key, name) for name in must_stay if name not in now]
    problems += _blocklist(shipped.get(BLOCKLIST), effective.get(BLOCKLIST))
    for key in sorted(set(shipped) | set(effective)):
        if key != BLOCKLIST and (key in UNCHANGED or key.startswith(UNCHANGED_STARTS)):
            if key not in shipped or key not in effective or shipped[key] != effective[key]:
                problems.append("%s was changed" % key)
    return problems


def _blocklist(before: Any, now: Any) -> List[str]:
    if not isinstance(before, Mapping) or not isinstance(now, Mapping) or set(before) != set(now):
        return ["%s is not in the form that was shipped" % BLOCKLIST]
    commands, commands_now = _strings(before, "commands"), _strings(now, "commands")
    under, under_now = before.get("subcommands"), now.get("subcommands")
    if commands is None or commands_now is None or not isinstance(under, Mapping) or not isinstance(under_now, Mapping):
        return ["%s is not in the form that was shipped" % BLOCKLIST]
    problems = ["%s lost %s" % (BLOCKLIST, name) for name in commands if name not in commands_now]
    for command in under:
        words, words_now = _strings(under, command), _strings(under_now, command)
        if words is None or words_now is None:
            problems.append("%s lost what %s may not do" % (BLOCKLIST, command))
        else:
            problems += ["%s lost %s %s" % (BLOCKLIST, command, word) for word in words if word not in words_now]
    return problems


def _strings(config: Mapping[str, Any], key: str) -> Any:
    """The list under that key, or None when it is not one. A text is not a list: `"a" in "abc"` is true."""
    value = config.get(key)
    return value if isinstance(value, list) and all(isinstance(item, str) for item in value) else None
