"""What the config says of a repo, and what can be done with a result in it. Which repos there are is
`held_repos.py`'s."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import MachineConfig
from .slugs import fork_url, github_slug_from_url, is_github, is_local, local_slug, same_slug  # noqa: F401 - used through here

BRANCH, PULL_REQUEST = "branch", "pull_request"


def setup_command_for(machine: MachineConfig, slug: Any) -> Any:
    key: Optional[str] = next((key for key in machine.setup_commands if same_slug(key, slug)), None)
    return machine.setup_commands[key] if key is not None else None


def ways_out(held: List[str], can_open_pull_requests: bool) -> Dict[str, List[str]]:
    """What accepting a result can do here, for each repo: a branch in your own repo always, a pull request only
    on GitHub and only with a signed-in gh."""
    return {slug: [BRANCH, PULL_REQUEST] if can_open_pull_requests and is_github(slug) else [BRANCH] for slug in held}
