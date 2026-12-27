"""The Claude Code logins on this machine and whether each one works.

A login is a Claude config folder: `~/.claude`, which runs use, and any `~/.claude-<name>` that
Claude Code has been used with. `claude auth status` is not enough to know its health: it still
says "logged in" for a login that has ended (observed). So each one
makes one very small real call, which also answers how much of the plan's limits is used. A login that worked
is asked again only after `ready_for_seconds`, and none is asked while this machine may take no work.

Named fields are copied out of Claude Code's answers; nothing else leaves the machine. This never
reads the keychain or a credentials file itself.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import json_lines

log = logging.getLogger("lightkeeper.worker")

DEFAULT_ID = "default"
OTHER_HOME_PATTERN = re.compile(r"\.claude-([a-z0-9][a-z0-9_-]{0,39})\Z")
# A folder Claude Code has run with holds this file. One without it is something else's.
USED_MARK = ".claude.json"
TEXT_MAX = 200
WINDOWS_MAX = 10


def other_homes(home: str) -> List[Tuple[str, str]]:
    """(name, folder) of every login folder beside `~/.claude`."""
    try:
        names = sorted(os.listdir(home))
    except OSError:
        return []
    found = []
    for name in names:
        match = OTHER_HOME_PATTERN.match(name)
        folder = os.path.join(home, name)
        if match and match.group(1) != DEFAULT_ID and os.path.isfile(os.path.join(folder, USED_MARK)):
            found.append((match.group(1), folder))
    return found


def one_line(value: Any) -> Optional[str]:
    """One printable line, or None: an odd value must not get the whole report refused."""
    if not isinstance(value, str):
        return None
    line = "".join(character for character in value if character.isprintable()).strip()
    return line[:TEXT_MAX] or None


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1e12:
        return None
    return value


def _unix_time(value: Any) -> Optional[float]:
    if not isinstance(value, str):
        return None
    try:
        return max(0.0, datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except (ValueError, OverflowError):
        return None


def _object(text: Optional[str]) -> Optional[Dict[str, Any]]:
    try:
        value = json.loads(text or "")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def windows_from(limits: Mapping[str, Any]) -> List[Dict[str, Any]]:
    windows = limits.get("unifiedWindows")
    found = []
    for name, window in sorted(windows.items()) if isinstance(windows, dict) else []:
        used = _number(window.get("utilization")) if isinstance(window, dict) else None
        if one_line(name) and used is not None:
            found.append({"name": one_line(name), "used": used, "resets_at": _number(window.get("resetsAt")),
                          "status": one_line(window.get("status"))})
    return found[:WINDOWS_MAX]


def health_from(output: Optional[str]) -> Dict[str, Any]:
    """The state and the plan's windows in a call's stream-json output."""
    if output is None:
        return {"state": "unknown", "windows": []}
    error = result = None
    limits: Dict[str, Any] = {}
    for line in json_lines.lines(output):
        event = _object(line) or {}
        if event.get("type") == "rate_limit_event" and isinstance(event.get("rate_limit_info"), dict):
            limits = event["rate_limit_info"]
        elif event.get("type") == "assistant":
            error = event.get("error") or error
        elif event.get("type") == "result":
            result = event
    if limits.get("status") == "rejected" or error == "rate_limit":
        state = "limited"
    elif result is not None and result.get("is_error") is False:
        state = "ready"
    elif error == "authentication_failed":
        state = "expired"  # asked only of a login that says it is signed in
    else:
        state = "error"
    return {"state": state, "windows": windows_from(limits)}


class ClaudeLogins:
    def __init__(self, claude_bin: str, environment: Mapping[str, str], cwd: str, settings: Mapping[str, Any]):
        self._claude_bin = claude_bin
        # What a run gets: no API key in it, so a call is the login's own.
        self._environment = dict(environment)
        self._home = self._environment.get("HOME") or os.path.expanduser("~")
        self._cwd = cwd
        self._settings = settings
        self._kept: Dict[str, Dict[str, Any]] = {}  # each login as the last call found it

    def _claude(self, arguments: List[str], folder: Optional[str], timeout: float, given: str = "") -> Optional[str]:
        """Its stdout, whatever it exited with: signed out is exit 1 with a full answer."""
        environment = dict(self._environment)
        environment.pop("CLAUDE_CONFIG_DIR", None)
        if folder:
            environment["CLAUDE_CONFIG_DIR"] = folder
        try:
            return subprocess.run([self._claude_bin] + arguments, input=given, capture_output=True, text=True,
                                  errors="replace", env=environment, cwd=self._cwd, timeout=timeout).stdout
        except (OSError, subprocess.TimeoutExpired) as error:
            # The type only: a timeout's text carries what the command printed.
            log.warning("could not ask claude about this machine: %s", type(error).__name__)
            return None

    def version(self) -> Optional[str]:
        words = (self._claude(["--version"], None, self._settings["status_timeout_seconds"]) or "").split()
        return one_line(words[0]) if words else None

    def read(self, may_call: bool = True, doubted_at: float = 0.0) -> List[Dict[str, Any]]:
        """`may_call`: whether the call may be made at all. Without it a login is as the last call found it, or
        unknown. `doubted_at`: when a session was last refused, so a reading from before then says nothing."""
        homes = [(DEFAULT_ID, None)] + other_homes(self._home)  # type: List[Tuple[str, Optional[str]]]
        with ThreadPoolExecutor(max_workers=self._settings["at_once"]) as pool:
            return list(pool.map(lambda home: self._login(*home, may_call, doubted_at), homes[:self._settings["logins_max"]]))

    def _login(self, name: str, folder: Optional[str], may_call: bool, doubted_at: float) -> Dict[str, Any]:
        login: Dict[str, Any] = {"id": name, "runs": name == DEFAULT_ID, "windows": []}
        status = _object(self._claude(["auth", "status", "--json"], folder, self._settings["status_timeout_seconds"]))
        if status is None or not isinstance(status.get("loggedIn"), bool):
            login["state"] = "unknown"
        elif not status["loggedIn"]:
            login["state"] = "signed_out"
        else:
            login.update(
                email=one_line(status.get("email")), organization=one_line(status.get("orgName")),
                plan=one_line(status.get("planTier")) or one_line(status.get("subscriptionType")),
                method=one_line(status.get("authMethod")), expires_at=_unix_time(status.get("loginExpiresAt")))
            kept = self._kept.get(name)
            if kept and kept.get("email") != login["email"]:
                kept = None  # somebody else signed in
            if not may_call:
                kept = kept or {"state": "unknown", "windows": [], "checked_at": time.time()}
            elif kept and not (kept["state"] == "ready" and kept["checked_at"] > doubted_at
                               and time.time() - kept["checked_at"] < self._settings["ready_for_seconds"]):
                kept = None
            if kept:
                return dict(login, state=kept["state"], windows=kept["windows"], checked_at=kept["checked_at"])
            login.update(health_from(self._claude(
                ["-p", "--model", self._settings["model"], "--output-format", "stream-json", "--verbose",
                 "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
                 "--no-session-persistence", "--system-prompt", self._settings["system_prompt"]],
                folder, self._settings["call_timeout_seconds"], self._settings["prompt"])))
            login["checked_at"] = time.time()
            self._kept[name] = login
            return login
        login["checked_at"] = time.time()
        return login
