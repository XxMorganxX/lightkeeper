"""The notes server a person may let sessions search (SPEC, Sources and connectors). None is set as shipped.

It is one optional MCP connection. Nothing waits for it and nothing fails without it: a session that cannot
have it goes on without, and the trace says so. The person names the server and the only tools of it a
session may call. Its address and sign-in stay in Claude Code's own user config, where the person added it:
this reads them for each session and copies them nowhere else.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

from .config import ConfigError
from .policy import notes_prefix

NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
TOOL_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
KEYS = {"server", "tools", "hide_tools", "guidance"}
TOOLS_MAX = 20
HIDE_TOOLS_MAX = 100
GUIDANCE_MAX_CHARS = 2000
CONNECTED = "connected"
THIS_MACHINE = ("127.0.0.1", "localhost", "::1")
# A server may frame other people's text in tags with a random id.
_FRAME = re.compile(r"</?untrusted-[^>\s]*>")


def check_setting(values: Any) -> None:
    """`notes` of the settings: null, or the server and what a session may do there."""
    if values is None:
        return
    if not isinstance(values, dict) or not {"server", "tools"} <= set(values) <= KEYS:
        raise ConfigError("notes must be null, or have server, tools and if you like hide_tools and guidance")
    if not isinstance(values["server"], str) or not NAME_PATTERN.match(values["server"]):
        raise ConfigError("notes.server must be the name you gave the server in Claude Code: small letters, digits and -")
    if not values["tools"]:
        raise ConfigError("notes.tools must name at least one tool")
    for key, most in (("tools", TOOLS_MAX), ("hide_tools", HIDE_TOOLS_MAX)):
        tools = values.get(key, [])
        # No pattern and no "all of them": which tools only read is for the person to say, one by one.
        if not isinstance(tools, list) or len(tools) > most or not all(
                isinstance(tool, str) and TOOL_PATTERN.match(tool) for tool in tools):
            raise ConfigError("notes.%s must be a list of at most %d tool names" % (key, most))
    guidance = values.get("guidance", "")
    if not isinstance(guidance, str) or len(guidance) > GUIDANCE_MAX_CHARS:
        raise ConfigError("notes.guidance must be text of at most %d characters" % GUIDANCE_MAX_CHARS)


# --- its tools --------------------------------------------------------------------------------


def notes_of(config: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The notes server as a session's run.json names it, and the hook and the settings read it: its name,
    the only tools a session may call, and the ones to hide. None when there is none."""
    setting = config["notes"]
    if setting is None:
        return None
    hidden = list(setting.get("hide_tools", []))
    return {"name": setting["server"], "tools": [tool for tool in setting["tools"] if tool not in hidden],
            "hide_tools": hidden}


def allow_rules(notes: Mapping[str, Any]) -> List[str]:
    return [notes_prefix(notes) + tool for tool in notes["tools"]]


def deny_rules(notes: Mapping[str, Any]) -> List[str]:
    """By name, because a rule that names a tool also takes it off the session's list. A session that never
    sees a tool does not ask for it, and one refused call is enough to fail a check that only reads."""
    return [notes_prefix(notes) + tool for tool in notes.get("hide_tools", [])]


# --- its answers ------------------------------------------------------------------------------


def _walk(value: Any, note: str) -> Iterator[Tuple[str, str]]:
    if isinstance(value, dict):
        named = value.get("path") or value.get("name")
        note = named if isinstance(named, str) else note
        for item in value.values():
            yield from _walk(item, note)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item, note)
    elif isinstance(value, str):
        yield note, _FRAME.sub(" ", value)


def texts(response: Any, asked: str) -> List[Tuple[str, str]]:
    """Every piece of text in an answer, each with the note it is from (else what was asked)."""
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except ValueError:
            pass
    if isinstance(response, list) or isinstance(response, dict):
        # MCP content blocks: the text of a block can be JSON of its own.
        found = []
        for note, text in _walk(response, asked):
            inner = None
            if text[:1] in ("{", "["):
                try:
                    inner = json.loads(text)
                except ValueError:
                    pass
            found += list(_walk(inner, note)) if isinstance(inner, (dict, list)) else [(note, text)]
        return found
    return list(_walk(response, asked))


def notes_named(response: Any, limit: int) -> List[str]:
    names = []
    for note, _ in texts(response, ""):
        if note and note not in names:
            names.append(note)
    return names[:limit]


# --- whether a session has it -------------------------------------------------------------------


class NotesServer:
    def __init__(self, setting: Optional[Mapping[str, Any]], words: Mapping[str, Any]):
        """`setting` is the person's, None for no server. `words` are the shipped ones."""
        self._setting = setting
        self._words = words

    @property
    def name(self) -> Optional[str]:
        return self._setting["server"] if self._setting else None

    @property
    def guidance(self) -> str:
        """What a session that has the server is told: the shipped words, then the person's own."""
        if self._setting is None:
            return ""
        return "\n\n".join(part for part in (self._words["guidance"], self._setting.get("guidance", "").strip()) if part)

    def _problem(self, key: str, **values: Any) -> str:
        return self._words["problems"][key].format(server=self.name, **values)

    def for_session(self) -> Tuple[Dict[str, Any], Optional[str]]:
        """(the servers of a session as `--mcp-config` reads them, why the notes server is not among them)."""
        if self._setting is None:
            return {"mcpServers": {}}, None
        try:
            with open(os.path.expanduser(self._words["claude_config"]), encoding="utf-8") as handle:
                entry = json.load(handle)["mcpServers"][self.name]
        except (OSError, ValueError, KeyError, TypeError):
            return {"mcpServers": {}}, self._problem("not_added")
        if not _is_web_server(entry):
            return {"mcpServers": {}}, self._problem("not_usable")
        return {"mcpServers": {self.name: entry}}, None

    def state_in(self, servers: Any) -> Optional[str]:
        """Why a session did not have it, by the session's own first message, or None when it did."""
        for one in servers if isinstance(servers, list) else []:
            if isinstance(one, dict) and one.get("name") == self.name:
                return None if one.get("status") == CONNECTED \
                    else self._problem("not_connected", status=str(one.get("status"))[:40])
        return self._problem("not_connected", status="missing")


def _is_web_server(entry: Any) -> bool:
    """A command would run outside the sandbox. A web address does not, and goes over the network only
    encrypted, as the sign-in travels with every search."""
    if not isinstance(entry, dict) or entry.get("type") != "http" or not isinstance(entry.get("url"), str):
        return False
    try:
        address = urlparse(entry["url"])
        return bool(address.hostname) and (address.scheme == "https"
                                           or address.scheme == "http" and address.hostname in THIS_MACHINE)
    except ValueError:
        return False
