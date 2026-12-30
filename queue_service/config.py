"""Loads queue_service/config.json, the one place every tunable value and message lives."""
from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict, Optional

from lightkeeper.settings import Settings, apply

from queue_service import merge_watch, task_checks
from queue_service import modules, research, validation

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

REQUIRED_KEYS = (
    "port", "settings_look_seconds", "database_file", "keys",
    "transcripts_dir", "live_dir", "sessions", "trajectory", "trash", "decisions", "live_chunk_max_bytes", "live_read_max_bytes", "sqlite_busy_timeout_ms", "sqlite_synchronous", "lease_seconds",
    "worker_offline_after_seconds", "lost_run_after_seconds", "merge_retry_seconds", "recovery", "attention", "notifications", "sessions_at_once_max", "machine_preference", "triage_default_mode", "preflight_model", "triage_release_daily_max", "triage_miss", "research_auto_daily_max", "research_watches_max", "plan_check_max", "merge_concerns", "task_checks", "fixes", "scouts", "films", "run_outcomes", "worker_about", "model_calls", "research", "branch_template", "forks", "base_branches",
    "merge_method", "pull_request_look", "delete_branch_on_merge", "delete_branch_on_close", "gh_bin", "gh_timeout_seconds", "gh_error_max_chars",
    "transcript_max_bytes", "max_body_bytes", "source_sync_max_body_bytes", "events_max_body_bytes",
    "request_timeout_seconds", "max_connections", "max_event_streams", "max_event_streams_per_key",
    "sse_poll_seconds",
    "sse_keepalive_seconds", "events_page_default", "events_page_max", "log_path_max_chars", "limits",
    "pr_close_comments", "pr_close_branch_results", "pr_close_problems", "event_summaries", "refusal_reasons", "field_reasons", "event_rejections",
    "gh_messages", "merge_problems", "messages", "error_messages",
)

MERGE_METHODS = ("squash", "merge", "rebase")


class ConfigError(Exception):
    pass


def _merge(base: Dict[str, Any], overrides: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


def _add_modules(config: Dict[str, Any]) -> None:
    """Each module's own config.json: its settings under its name, and its words beside the
    service's. A module may add words, never change one, and its events carry its name."""
    for module in modules.installed():
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), module.name, "config.json")
        with open(path, "r", encoding="utf-8") as handle:
            own = json.load(handle)
        if module.name in config:
            raise ConfigError("the config already has " + module.name)
        config[module.name] = own["settings"]
        for section in ("event_summaries", "error_messages", "refusal_reasons", "field_reasons"):
            for key, text in own.get(section, {}).items():
                if key in config[section] or (section == "event_summaries" and not key.startswith(module.name + ".")):
                    raise ConfigError("module %s may not set %s.%s" % (module.name, section, key))
                config[section][key] = text


def load_config(overrides: Optional[Dict[str, Any]] = None, path: str = CONFIG_PATH,
                settings: Optional[Settings] = None) -> Dict[str, Any]:
    """What is shipped, then the owner's `settings`, then `overrides`, which only tests use. The checks below
    look at what came out. Without `settings` there are none: nothing here goes to look for a file."""
    with open(path, "r", encoding="utf-8") as handle:
        config = json.load(handle)
    _add_modules(config)
    if settings is not None:
        config = apply("service", config, settings)
    if overrides:
        _merge(config, overrides)
    missing = [key for key in REQUIRED_KEYS if key not in config]
    if missing:
        raise ConfigError("config.json is missing: " + ", ".join(missing))
    if config["triage_default_mode"] not in ("off", "shadow"):
        raise ConfigError("triage_default_mode must be off or shadow: only an approver's press lets triage act")
    miss = config["triage_miss"]
    if (not isinstance(miss, dict) or set(miss) != {"window", "allowed"}
            or not all(type(value) is int for value in miss.values()) or not 0 <= miss["allowed"] < miss["window"]):
        raise ConfigError("triage_miss needs whole numbers window and allowed, with 0 <= allowed < window")
    if config["merge_method"] not in MERGE_METHODS:
        raise ConfigError("merge_method must be one of " + ", ".join(MERGE_METHODS))
    if config["port"] is not None and (type(config["port"]) is not int or not 0 <= config["port"] <= 65535):
        raise ConfigError("port must be a port of this machine, or null for none")
    wrong = task_checks.problem(config["task_checks"])
    if wrong:
        raise ConfigError(wrong)
    if config.get("preflight_mode") not in ("off", "shadow", "enforce"):
        raise ConfigError("Invalid preflight mode")
    graph = config.get("graph")
    if (not isinstance(graph, dict) or not isinstance(graph.get("repos"), list)
            or (graph["repos"] != ["*"] and not all(
                validation.is_repo_slug(r, config["limits"]["repo_max"]) for r in graph["repos"]))
            or any(type(graph.get(k)) is not int or graph[k] <= 0
                   for k in ("max_seconds", "max_cost_usd", "follow_ups_max", "open_tasks_max", "gap_chars", "title_chars"))
            or not isinstance(graph.get("words"), dict)):
        raise ConfigError("Invalid graph repositories or budgets")
    _check_forks(config)
    _check_base_branches(config)
    _check_pull_request_look(config)
    _check_project_starts(config)
    _check_recovery(config["recovery"])
    # A block of an approved plan becomes a job's prompt: it must always fit.
    needed = research.longest_block_prompt(config)
    if needed > config["limits"]["prompt_max"]:
        raise ConfigError(config["research"]["report_problems"]["block_prompt_too_long"].format(
            needed=needed, limit=config["limits"]["prompt_max"]))
    needed = events_batch_bytes_needed(config["limits"])
    if config["events_max_body_bytes"] < needed:
        raise ConfigError(config["messages"]["events_body_too_small"].format(needed=needed))
    return config


def _check_forks(config: Dict[str, Any]) -> None:
    """Each repo maps to a fork that is another repo."""
    forks = config["forks"]
    slug_max = config["limits"]["repo_max"]
    if not isinstance(forks, dict) or not all(
            validation.is_repo_slug(repo, slug_max) and validation.is_repo_slug(fork, slug_max)
            and repo.lower() != fork.lower() for repo, fork in forks.items()):
        raise ConfigError(config["gh_messages"]["bad_fork"])


def _check_project_starts(config: Dict[str, Any]) -> None:
    """A suggestion is a place the list could take."""
    settings = config["scouts"]
    levels = {level["key"]: level for level in settings["levels"]}
    intentions = {entry["key"] for entry in settings["intentions"]}
    for key, start in settings["project_starts"].items():
        wanted = start.get("intentions") or []
        if (key != key.lower() or start["level"] not in levels or not set(wanted) <= intentions
                or (levels[start["level"]]["every_hours"] is not None and not wanted)):
            raise ConfigError("scouts.project_starts: %s is not a place" % key)


def _check_base_branches(config: Dict[str, Any]) -> None:
    """A repository's work goes into one branch, which is not one of those it never goes into."""
    limits, rules = config["limits"], config["base_branches"]
    if not isinstance(rules, dict) or not all(
            validation.is_repo_slug(repo, limits["repo_max"]) and isinstance(rule, dict) and "branch" in rule
            and set(rule) <= {"branch", "never"} and isinstance(rule.get("never", []), list)
            and rule["branch"] not in rule.get("never", [])
            and all(validation.is_branch_name(name, limits["base_branch_max"]) for name in [rule["branch"], *rule.get("never", [])])
            for repo, rule in rules.items()):
        raise ConfigError("base_branches: each repository needs a branch that work goes into, and may list the"
                          " branches it never goes into, which cannot hold that one")


def _check_pull_request_look(config: Dict[str, Any]) -> None:
    settings, words = config["pull_request_look"], config["attention"]["words"]
    if any(type(settings.get(key)) is not int or settings[key] < 0 for key in (
            "every_seconds", "news_seconds", "gap_seconds", "settle_seconds", "silent_after_seconds", "stale_after_seconds", "most")):
        raise ConfigError("pull_request_look times and most must be whole numbers, 0 or above")
    if any(kind not in settings["stops"] for kind in merge_watch.KINDS):
        raise ConfigError("pull_request_look.stops must have words for every stop")
    shown = [kind + (".verified" if kind == "base_moved" else "") for kind in merge_watch.KINDS if kind != "checks_pending"]
    shown += [kind + ".verified" for kind in merge_watch.RUN_AGAIN] + ["by_hand", "other_base.session", "other_base.yourself"]
    if any("merge_stopped." + kind not in words for kind in shown):
        raise ConfigError("attention.words must have words for every stop that is on the list")


def _check_recovery(settings: Dict[str, Any]) -> None:
    """Every mode names a group with a limit and words that exist."""
    for mode, rule in settings["modes"].items():
        if rule.get("group") not in ("interrupted", "technical") or rule.get("guidance") not in settings["guidance"]:
            raise ConfigError("recovery.modes: %s names no known group or guidance" % mode)
    if any(type(settings[key]) is not int or settings[key] < 0 for key in ("interrupted_limit", "technical_limit", "wait_seconds")):
        raise ConfigError("recovery limits must be whole numbers, 0 or more")


# JSON may escape one character of a summary as up to 12 bytes (a surrogate pair of \uXXXX);
# the allowance covers the id, kind, job id, ts and the punctuation of one event.
SUMMARY_BYTES_PER_CHARACTER = 12
EVENT_FRAMING_BYTES = 1024


def events_batch_bytes_needed(limits: Dict[str, Any]) -> int:
    """The largest POST /v1/events body whose events are each within the per-event limits."""
    per_event = (limits["event_summary_max"] * SUMMARY_BYTES_PER_CHARACTER + limits["event_detail_max_bytes"]
                 + EVENT_FRAMING_BYTES)
    return limits["events_per_request_max"] * per_event
