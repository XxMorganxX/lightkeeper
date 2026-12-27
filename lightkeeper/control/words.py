"""Control's config and its words. No number or sentence is written in the code that uses it."""

from __future__ import annotations

import functools
import os
from typing import Any, Dict, Optional

from lightkeeper.common import private_files
from lightkeeper.control.remote.shared import Refused
from lightkeeper.control.view import visible

_FOLDER = os.path.dirname(os.path.abspath(__file__))


class ControlError(Exception):
    """Something to tell the user in plain words, and then stop."""


def load_config() -> Dict[str, Any]:
    return private_files.read_json(os.path.join(_FOLDER, "config.json"))


@functools.lru_cache(maxsize=None)
def messages() -> Dict[str, str]:
    return private_files.read_json(os.path.join(_FOLDER, "messages.json"))


def words(message: str, /, **values: Any) -> str:
    """The sentence, with its values made safe to print: some come from a server or an agent."""
    return messages()[message].format(**{name: visible(value) for name, value in values.items()})


def words_if_any(message: str, /, **values: Any) -> Optional[str]:
    return words(message, **values) if message in messages() else None


def refuse(message: str, /, **values: Any) -> ControlError:
    return ControlError(words(message, **values))


def refusal(refused: Refused) -> ControlError:
    """What a program of `remote/` refused, here or on another machine, in words."""
    return ControlError(refusal_text(refused.code, refused.values))


def refusal_text(code: str, values: Any) -> str:
    return words_if_any("refused_" + code, **values) or words("refused_there", code=code)
