"""Opening the page in a browser."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Mapping


def open_in_browser(link: str, environment: Mapping[str, str] = os.environ) -> bool:
    """Whether a browser was asked. Only on a Mac, and not in an ssh session.

    The link lets its holder in, and other accounts can read a command line. macOS takes it on stdin;
    `xdg-open` takes it on its command line only, so on Linux you open the printed link yourself. A file
    that leads to the link would not do: the page's cookie is not sent after a visit that began in one."""
    if sys.platform != "darwin" or environment.get("SSH_CONNECTION"):
        return False
    return _ask_macos(link)


def _ask_macos(link: str) -> bool:
    try:
        done = subprocess.run(["/usr/bin/osascript"], input=('open location "%s"\n' % link).encode("ascii"),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0
