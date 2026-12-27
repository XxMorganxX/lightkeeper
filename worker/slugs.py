"""What a repo is called. `owner/name` is a repo on GitHub, and only for that is a GitHub address ever made.
`local.<machine>/<folder>` is any other git repo of one machine: no origin, or one that is not GitHub. No
GitHub owner has a dot in it, so the two are never taken for each other."""

from __future__ import annotations

import re
from typing import Any, Iterable, Optional

# GitHub's rules: owner is alphanumeric or single hyphens, up to 39 characters; repo names
# are letters, digits, '.', '-', '_'. "." and ".." are not names.
_NAME = r"[A-Za-z0-9._-]{1,100}\Z"
GITHUB_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/" + _NAME)
LOCAL_PATTERN = re.compile(r"local\.(?P<machine>[a-z0-9][a-z0-9_-]*)/" + _NAME)
_FORMS = [
    re.compile(r"^https://github\.com/(?P<slug>[^/]+/[^/]+?)(?:\.git)?/?$", re.IGNORECASE),
    re.compile(r"^git@github\.com:(?P<slug>[^/]+/[^/]+?)(?:\.git)?$", re.IGNORECASE),
    re.compile(r"^ssh://git@github\.com/(?P<slug>[^/]+/[^/]+?)(?:\.git)?/?$", re.IGNORECASE),
]


def _names_a_repo(slug: Any, pattern: "re.Pattern[str]") -> bool:
    return isinstance(slug, str) and pattern.match(slug) is not None and slug.split("/", 1)[1] not in (".", "..")


def is_github(slug: Any) -> bool:
    return _names_a_repo(slug, GITHUB_PATTERN)


def is_local(slug: Any) -> bool:
    return _names_a_repo(slug, LOCAL_PATTERN)


def is_valid_slug(slug: Any) -> bool:
    return is_github(slug) or is_local(slug)


def local_slug(machine: str, folder_name: str, taken: Iterable[str] = ()) -> str:
    """The name of a folder's repo, given once and then kept in the machine's `repos`: a second folder of the
    same name becomes `notes-2`."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", folder_name).strip("-.")[:90] or "repo"
    used, number, slug = {one.lower() for one in taken}, 1, "local.%s/%s" % (machine, name)
    while slug.lower() in used:
        number += 1
        slug = "local.%s/%s-%d" % (machine, name, number)
    return slug


def github_slug_from_url(url: Any) -> Optional[str]:
    """owner/name for a plain GitHub https or ssh URL; None for anything else (another host,
    a port, credentials in the URL, a path)."""
    if not isinstance(url, str):
        return None
    for form in _FORMS:
        match = form.match(url.strip())
        if match:
            # The host matched case-blind; the slug keeps the case it was written in.
            slug = url.strip()[match.start("slug"):match.end("slug")]
            return slug if is_github(slug) else None
    return None


def fork_url(origin_url: Any, fork: Any) -> Optional[str]:
    """The URL of `fork` in the form `origin_url` is written in (https, scp-like ssh or ssh://),
    so a push there uses the credentials a push to origin does. None when the origin is not
    a plain GitHub URL or the fork is not a slug."""
    if github_slug_from_url(origin_url) is None or not is_github(fork):
        return None
    origin = origin_url.strip()
    if origin.startswith("git@"):
        return "git@github.com:%s.git" % fork
    if origin.startswith("ssh://"):
        return "ssh://git@github.com/%s.git" % fork
    return "https://github.com/%s.git" % fork


def same_slug(first: Any, second: Any) -> bool:
    """GitHub owner and repo names are case-blind, as is the service's routing."""
    return isinstance(first, str) and isinstance(second, str) and first.lower() == second.lower()
