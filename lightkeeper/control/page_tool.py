"""How the page and the two passes beside it are started and spoken to: the one place in the command that
knows.

    node ui/serve.js      the page. It answers `POST /entry` on state/page/page.sock with a one-time link
    node ui/triage.js     judges new tasks, once you turn triage on
    node ui/research.js   proposes research, once you watch a project; draws plans and groups learnings, when your
                          settings say so

All three find their folders, keys and settings through LIGHTKEEPER_HOME.
"""

from __future__ import annotations

import http.client
import json
import os
import re
from typing import Dict, List

from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceConnection, UnixHTTPConnection
from lightkeeper.control.words import refuse
from lightkeeper.settings import Settings

PROGRAMS = {"page": "serve.js", "triage": "triage.js", "research": "research.js"}
# Nothing but the page's own address is ever handed to the system to open.
OWN_ADDRESS = re.compile(r"http://(127\.0\.0\.1|localhost):\d{1,5}/[A-Za-z0-9_\-./?&=#%~]*")


def command(part: str, node: str, code_folder: str) -> List[str]:
    return [node, os.path.join(code_folder, "ui", PROGRAMS[part])]


def passes_wanted(service: ServiceConnection, settings: Settings) -> Dict[str, bool]:
    """Which passes are on. You turn them on and off on the page, so it is the service that knows. The drawing of
    plans and the grouping of learnings, which the research pass does too, are settings."""
    return {"triage": service.json("GET", "/v1/triage/mode").get("mode") in ("shadow", "act"),
            "research": bool(settings.get("page.draw_plans") or settings.get("learnings.group")
                             or service.json("GET", "/v1/research/watches").get("watches"))}


def new_link(home: Home, seconds: float) -> str:
    connection = UnixHTTPConnection(home.page_socket, timeout=seconds)
    try:
        connection.request("POST", "/entry", headers={"Content-Length": "0"})
        response = connection.getresponse()
        answer = response.read()
    except (OSError, http.client.HTTPException):
        raise refuse("page_not_running") from None
    finally:
        connection.close()
    try:
        link = json.loads(answer.decode("utf-8"))["url"] if response.status == 200 else None
    except (ValueError, KeyError, TypeError):
        link = None
    if not isinstance(link, str) or not OWN_ADDRESS.fullmatch(link):
        raise refuse("page_gave_no_link")
    return link
