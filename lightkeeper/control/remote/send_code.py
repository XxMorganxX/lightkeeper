"""Gives a joined machine the code that this host runs. The host decides the version: a service and a
worker of two versions do not understand each other."""

from __future__ import annotations

import base64
import io
import os
import tarfile
from typing import Any, Dict, Mapping

from lightkeeper.common.version import tree_files
from lightkeeper.control.remote import shared
from lightkeeper.control.remote.install_code import holds_exactly


def main(arguments: Mapping[str, Any], payload: Any) -> Dict[str, Any]:
    home, code = shared.host_at(arguments["lightkeeper_dir"])
    if code != arguments["code"] or not holds_exactly(home, code):
        raise shared.Refused("code_missing")
    return {"tar": base64.b64encode(packed(home.code_version(code))).decode("ascii")}


def packed(folder: str) -> bytes:
    """Every shipped file under the folder, as a tar. No links, owners or modes: none is wanted there."""
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as writer:
        for relative, path in tree_files(folder):
            with open(path, "rb") as handle:
                content = handle.read()
            member = tarfile.TarInfo(relative.replace(os.sep, "/"))
            member.size = len(content)
            writer.addfile(member, io.BytesIO(content))
    return archive.getvalue()
