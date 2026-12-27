"""The plan check's work order (SPEC, Research, plans and checks): what the worker takes from the
service's check order, and the prompt it writes from it. No git and no HTTP in here.

The order comes from the service, which fixed the commits when it made the job. The worker still
checks every value that reaches git or a path before using it.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import WorkerConfig
from .slugs import is_valid_slug
from .git_workspace import JOB_BRANCH_PATTERN, SHA_PATTERN


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def valid_targets(order: Any) -> Optional[List[Dict[str, Any]]]:
    """The runs to check, in block order, or None when the order is not in the shape the worker
    knows: each a block number, a job branch, a commit, and at least one success criterion."""
    targets = order.get("targets") if isinstance(order, dict) else None
    if not isinstance(targets, list) or not targets:
        return None
    seen = set()
    for target in targets:
        if not isinstance(target, dict):
            return None
        block, criteria, fork = target.get("block"), target.get("done_when"), target.get("head_repo")
        if not isinstance(block, int) or isinstance(block, bool) or block < 1 or block in seen:
            return None
        seen.add(block)
        if not SHA_PATTERN.match(str(target.get("head_sha"))) or not JOB_BRANCH_PATTERN.match(str(target.get("branch"))):
            return None
        if fork is not None and not is_valid_slug(fork):
            return None
        if not isinstance(criteria, list) or not criteria or not all(_is_text(item) for item in criteria):
            return None
    return sorted(targets, key=lambda target: target["block"])


def _blast_radius(config: WorkerConfig, value: Any) -> str:
    if isinstance(value, dict) and _is_text(value.get("level")) and _is_text(value.get("why")):
        return "%s: %s" % (value["level"], value["why"])
    return config["check_words"]["not_stated"]


def merge_words(config: WorkerConfig, targets: List[Dict[str, Any]], merge: Dict[str, Any]) -> str:
    """What the worker's own git found when it put the runs together, in a sentence or two."""
    words = config["check_words"]
    if merge.get("error"):
        return words["merge_not_tried"].format(reason=merge["error"])
    if len(targets) == 1:
        return words["one_run"]
    if not merge["conflicts"]:
        return words["all_merge"].format(combined=merge["combined"])
    conflicts = "; ".join(words["conflict"].format(block=entry["block"], files=", ".join(entry["files"]) or words["no_files"])
                          for entry in merge["conflicts"])
    merged = ", ".join(str(block) for block in merge["merged"]) or words["none"]
    return words["some_merge"].format(combined=merge["combined"], merged=merged, conflicts=conflicts)


def work_order(config: WorkerConfig, worktree: str, title: str, base_branch: str, base_sha: str,
               targets: List[Dict[str, Any]], merge: Dict[str, Any]) -> str:
    words = config["check_words"]
    runs = []
    for target in targets:
        criteria = "\n".join("%d. %s" % (number, text) for number, text in enumerate(target["done_when"], start=1))
        touches = target.get("touches") if isinstance(target.get("touches"), list) else []
        runs.append(config["check_run_template"].format(
            block=target["block"], title=target.get("title") or words["not_stated"], head_sha=target["head_sha"],
            criteria=criteria, touches="\n".join("- %s" % item for item in touches) or words["not_stated"],
            leaves_alone=target.get("leaves_alone") or words["not_stated"],
            risk=target.get("risk") or words["not_stated"],
            blast_radius=_blast_radius(config, target.get("blast_radius"))))
    return config["check_work_order_template"].format(
        worktree=worktree, title=title, base_branch=base_branch, base_sha=base_sha, runs="\n".join(runs),
        merge=merge_words(config, targets, merge))
