#!/usr/bin/env python3
"""Lightkeeper's version number (SPEC, The parts, and how they talk). How to choose the level is in CONTRIBUTING.md.

  python3 tools/version.py                          the version, and what has changed since it was raised
  python3 tools/version.py bump <level> "<what>"    raise it, in a commit of its own; level: major, minor, patch
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = "VERSION"
MAIN = "origin/main"
LEVELS = ("major", "minor", "patch")
# What runs on a machine. Docs and tests inside these folders do not.
SHIPPED = ["bin", "lightkeeper", "queue_service", "ui", "worker",
           ":(exclude,glob)**/*.md", ":(exclude,glob)**/tests/**"]


class VersionError(Exception):
    pass


def git(*arguments: str) -> str:
    done = subprocess.run(["git", "-C", str(ROOT)] + list(arguments), capture_output=True, text=True)
    if done.returncode != 0:
        raise VersionError("git %s: %s" % (arguments[0], done.stderr.strip() or "failed"))
    return done.stdout.strip()


def parse(text: str) -> Tuple[int, int, int]:
    match = re.match(r"\A(\d+)\.(\d+)\.(\d+)\s*\Z", text)
    if not match:
        raise VersionError("%s does not hold a version like 1.2.3" % VERSION_FILE)
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def raised(version: Tuple[int, int, int], level: str) -> Tuple[int, int, int]:
    major, minor, patch = version
    return {"major": (major + 1, 0, 0), "minor": (major, minor + 1, 0), "patch": (major, minor, patch + 1)}[level]


def current() -> Tuple[int, int, int]:
    return parse((ROOT / VERSION_FILE).read_text(encoding="utf-8"))


def words(version: Tuple[int, int, int]) -> str:
    return "%d.%d.%d" % version


def changes_since_raise() -> List[str]:
    last = git("log", "-1", "--format=%H", "--", VERSION_FILE)
    if not last:
        raise VersionError("%s is not committed" % VERSION_FILE)
    log = git("log", "--no-merges", "--format=%h %s", last + "..HEAD", "--", *SHIPPED)
    return log.splitlines()


def status() -> None:
    print(words(current()))
    changes = changes_since_raise()
    if not changes:
        print("Nothing that runs has changed since it was raised.")
        return
    print("Changed since it was raised:")
    for line in changes:
        print("  " + line)


def bump(level: str, what: str) -> None:
    git("fetch", "--quiet", "origin")
    if git("rev-list", "--count", "HEAD.." + MAIN) != "0":
        raise VersionError("%s has commits this checkout lacks. Merge it first, then raise the version." % MAIN)
    # Counted from the remote, so a raise that was never pushed does not skip a number.
    new = raised(parse(git("show", "%s:%s" % (MAIN, VERSION_FILE))), level)
    if new <= current():
        raise VersionError("The version is already raised to %s and not pushed yet." % words(current()))
    (ROOT / VERSION_FILE).write_text(words(new) + "\n", encoding="utf-8")
    # Naming the file commits it alone and leaves whatever else is staged where it is.
    git("commit", "--quiet", "-m", "Version %s: %s" % (words(new), what), "--", VERSION_FILE)
    print(words(new))


def main() -> int:
    parser = argparse.ArgumentParser(description="Lightkeeper's version number.")
    commands = parser.add_subparsers(dest="command")
    raise_it = commands.add_parser("bump", help="raise the version in a commit of its own")
    raise_it.add_argument("level", choices=LEVELS)
    raise_it.add_argument("what", help="what changed for the person running it, in a few words")
    arguments = parser.parse_args()
    try:
        if arguments.command == "bump":
            bump(arguments.level, arguments.what)
        else:
            status()
    except (VersionError, OSError) as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
