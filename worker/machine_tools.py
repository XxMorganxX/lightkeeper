"""The programs of this machine: where `lightkeeper` found them, from `machine.json`.

    "tools": {"claude": "/usr/local/bin/claude", "gh": null, ...}     whole paths; null: not on this machine
    "path": ["/usr/local/bin", "/usr/bin", "/bin"]                    the folders a session finds programs in

What is not named there stays as the config ships it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .config import ConfigError, WorkerConfig

# In machine.json, and in the config.
NAMES = {"python": "hook_python", "git": "git_bin", "claude": "claude_bin", "gh": "gh_bin", "codex": "codex_bin",
         "ffmpeg": "film_ffmpeg_bin"}


def use_tools(config: WorkerConfig, state_dir: Path) -> None:
    with open(str(state_dir / "machine.json")) as handle:
        machine = json.load(handle)
    tools, path = machine.get("tools", {}), machine.get("path")
    if not isinstance(tools, dict):
        raise ConfigError("machine.json: tools must name programs by their whole path")
    for name, key in NAMES.items():
        if tools.get(name) is not None:
            config.values[key] = _whole(tools[name], "tools.%s" % name)
    if path is not None:
        if not isinstance(path, list) or not path:
            raise ConfigError("machine.json: path must be a list of folders")
        config.values["child_path"] = [_whole(folder, "path") for folder in path]


def _whole(value: Any, field: str) -> str:
    # A name that is looked up when it is needed could become another program later.
    if not isinstance(value, str) or not os.path.isabs(value) or os.pathsep in value:
        raise ConfigError("machine.json: %s must be a whole path" % field)
    return value
