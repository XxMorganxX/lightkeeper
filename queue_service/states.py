"""The states of a job from the moment it has a result (SPEC, A job and its states; Results and delivery).

    running -> in_review -> delivering -> delivered                  a branch in your own repo
                                       -> pr_open -> merging -> merged

`in_review`: a result waits for you, and it is only on the machine that made it. `delivering`: you accepted it, and
that machine is to take it out. `pr_open`: exactly this commit is in an open pull request.
"""
from __future__ import annotations

IN_REVIEW = "in_review"
DELIVERING = "delivering"
DELIVERED = "delivered"
PR_OPEN = "pr_open"
MERGING = "merging"
MERGED = "merged"

# A result rests here until the owner does something with it.
RESTING = (IN_REVIEW, PR_OPEN)
# The work was accepted and is where it was to go. Its task may be closed.
LANDED = (MERGED, DELIVERED)
# The commit exists and nothing about it changes while a job moves between these, so what was found out about it holds.
STANDING = RESTING + (DELIVERING, MERGING, DELIVERED)

# What accepting does.
BRANCH, PULL_REQUEST, MERGE = "branch", "pull_request", "merge"
WAYS = (BRANCH, PULL_REQUEST, MERGE)


def on_github(job) -> bool:
    """Is exactly this commit what the pull request shows?"""
    return bool(job["pr_url"]) and job["delivered_sha"] == job["head_sha"]


def resting(job) -> str:
    """Where a job with a result goes back to when something did not happen: a round that failed or was stopped, a
    delivery that was refused or withdrawn."""
    return PR_OPEN if on_github(job) else IN_REVIEW
