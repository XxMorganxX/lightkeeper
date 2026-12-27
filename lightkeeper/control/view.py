"""Printing text an agent, a repo or a server wrote.

Control characters could rewrite or hide earlier lines on a terminal, and bidirectional and other
invisible characters could make text read as something else, so they are shown as escapes.
"""

from __future__ import annotations

import re
from typing import Any

# C0 and C1 controls, line separators, zero-width and bidirectional marks, lone surrogates (which
# cannot be written out at all), and the invisible tag characters.
_UNSAFE = ("\x00-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff"
           "\ud800-\udfff\U000e0000-\U000e007f")
_UNSAFE_CHARACTERS = re.compile("[%s]" % _UNSAFE)


def _escape(match: "re.Match[str]") -> str:
    code = ord(match.group(0))
    if code == 0x0A:
        return "\\n"
    if code <= 0xFF:
        return "\\x%02x" % code
    return ("\\u%04x" if code <= 0xFFFF else "\\U%08x") % code


def visible(value: Any) -> str:
    """One line, safe to write to a terminal."""
    return _UNSAFE_CHARACTERS.sub(_escape, str(value))


def visible_lines(value: Any) -> str:
    """The same, but line breaks stay."""
    return "\n".join(visible(line) for line in str(value).split("\n"))


def shorten(text: str, width: int) -> str:
    return text if len(text) <= width else text[:width - 1] + "\u2026"
