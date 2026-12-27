"""The settings file a run gets. With `--setting-sources ""` it is the run's whole Claude
Code configuration, so every limit on a run (SPEC, Isolation, and the proof) is written here.

The hook command runs OUTSIDE the sandbox with cwd = the worktree, which the agent controls.
`python3 -m worker` would put that cwd first on sys.path, so a `worker/` package or a
`json.py` planted in the worktree would run in place of ours. The command therefore runs a
bootstrap file in isolated mode (`-I`: neither cwd nor the script's folder is on sys.path,
PYTHON* variables are ignored; `-S`: no installed packages either); the bootstrap puts only
the Lightkeeper repo on the path.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from . import caches, notes_server, platforms
from .claude_logins import other_homes
from .config import MachineConfig, WorkerConfig
from .git_workspace import GitError
from .global_git_config import global_config_files
from .policy import notes_prefix
from .run_folder import HOOK_META_KEYS, RunFolder

WORKER_DIR = os.path.dirname(os.path.abspath(__file__))
HOOK_ENTRY = os.path.join(WORKER_DIR, "hook_entry.py")
# The code that decides what a session may do. A change to any of it calls for a new proof.
ISOLATION_CODE = ("caches.py", "claude_runner.py", "config.py", "global_git_config.py", "hook.py", "hook_entry.py",
                  "isolation_check.py", "notes_server.py", "outcome.py", "platforms.py", "policy.py", "processes.py", "run_folder.py",
                  "run_settings.py", "session_shell.sh")
# The rules the hook decides by, and its words. They go into each run's policy.json, so that a change of the
# config or of a person's settings cannot reach a session under way, in either direction.
HOOK_KEYS = ("work_tools", "read_tools", "answer_tool", "file_tools_with_required_path",
             "file_tools_with_optional_path", "protected_names", "bash_max_nesting", "bash_keywords",
             "bash_forbidden_assignment_prefixes", "bash_eval_commands", "bash_definition_commands",
             "bash_takes_text", "bash_runs_text",
             "bash_exec_options", "bash_shells_with_command_string", "bash_shell_value_options",
             "bash_wrapper_commands", "bash_global_value_options", "git_forbidden_config_prefixes",
             "bash_blocklist", "policy_messages", "hook_summaries", "hook_summary_max_chars",
             "hook_input_max_chars", "hook_notes_max")
NOTES_EVENTS = ("PostToolUse", "PostToolUseFailure")
# In a rule these mean "any": the rule would then name another place than the path it was made from.
# And Claude Code does not close the home folder to the shell when the session's own path has one.
_PATTERN_CHARACTERS = re.compile(r"[*?\[\]{}()!\\\n]")


class SettingsError(Exception):
    """The settings cannot be built as configured."""


class Places(NamedTuple):
    """The folders of this machine that a session's limits are drawn around."""
    state_dir: str
    key_dir: str
    work_dir: str
    code_dirs: Tuple[str, ...]  # Lightkeeper's code may look in them, no session may


def machine_places(config: WorkerConfig, machine: MachineConfig, state_dir: str) -> Places:
    code_dirs = machine.folders if machine.folders is not None else config["folders"]
    settings = [machine.settings_folder] if machine.settings_folder else []
    return Places(state_dir, os.path.dirname(machine.key_file), machine.worktrees_dir, tuple(list(code_dirs) + settings))


def places_of(worker: Any) -> Places:
    return machine_places(worker.config, worker.machine, worker.state_dir)


# --- what a proof is for ------------------------------------------------------------------------


def settings_fingerprint(config: WorkerConfig) -> str:
    """A hash of everything that decides what an agent may do: the limits in force, and the code behind them."""
    digest = hashlib.sha256(json.dumps(config.isolation, sort_keys=True).encode("utf-8"))
    for name in ISOLATION_CODE:
        with open(os.path.join(WORKER_DIR, name), "rb") as handle:
            content = handle.read()
        digest.update(("\0%s\0%d\0" % (name, len(content))).encode("utf-8"))
        digest.update(content)
    return digest.hexdigest()


# --- hooks --------------------------------------------------------------------------------------


def hook_command(config: WorkerConfig, run_dir: str, event: str) -> str:
    command = " ".join(shlex.quote(part) for part in [
        config["hook_python"], "-I", "-S", HOOK_ENTRY, "--run-dir", run_dir, "--event", event,
        "--deadline", str(config["hook_deadline_seconds"]),
    ])
    if event == "PreToolUse":
        # Claude Code treats any exit other than 2 as a non-blocking error and lets the
        # call through. If Python cannot even start, or is killed, this still refuses it.
        command += " || exit 2"
    return command


def _hooks(config: WorkerConfig, run_dir: str, notes: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    hooks: Dict[str, Any] = {}
    for event in list(config["hook_events"]) + (list(NOTES_EVENTS) if notes else []):
        hook: Dict[str, Any] = {"type": "command", "command": hook_command(config, run_dir, event),
                                "timeout": config["hook_timeout_seconds"]}
        entry: Dict[str, Any] = {"hooks": [hook]}
        if event == "PreToolUse":
            # A hook that runs out of time decides nothing, and the call goes on, unless this is set. The
            # versions that do not know it are too old for the isolation check to pass.
            hook["onFailure"] = "block"
            entry["matcher"] = ""
        elif event in NOTES_EVENTS and notes:
            entry["matcher"] = notes_prefix(notes) + ".*"
        hooks[event] = [entry]
    return hooks


# --- places -------------------------------------------------------------------------------------


def _rule_path(path: str) -> str:
    """Permission rules write an absolute path with a double leading slash."""
    return "/" + path if path.startswith("/") else path


def _full(path: str) -> str:
    return os.path.normpath(os.path.expanduser(path))


def contains(directory: str, path: str) -> bool:
    directory, path = os.path.realpath(_full(directory)), os.path.realpath(_full(path))
    return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)


def _private_folders(config: WorkerConfig, places: Places) -> List[str]:
    return [places.state_dir, places.key_dir] + list(config["own_folders"]) + list(places.code_dirs)


def denied_read_paths(config: WorkerConfig, places: Places) -> List[str]:
    """What no session may read: Lightkeeper's own files, the code folders (agents see copies), the shipped
    list of places where credentials and private data lie, and what only this machine can tell: every other
    Claude login, Codex's sign-in, the inboxes of the person's Claude sessions, and the files the
    person's global git config takes in. A link is named by both its ends."""
    home = os.path.expanduser("~")
    found = _private_folders(config, places) + [config["codex"]["home"]] + [folder for _, folder in other_homes(home)] \
        + platforms.claude_inbox_folders()
    try:
        found += global_config_files(config.path("git_bin"), home)
    except GitError as error:
        raise SettingsError(str(error))
    for path in found:
        if _PATTERN_CHARACTERS.search(path):
            raise SettingsError("%s cannot be closed to agents: its path holds one of * ? [ ] { } ( ) ! \\" % path)
    paths: List[str] = []
    for path in found + list(config["denied_read_paths"]):
        real = os.path.realpath(_full(path))
        paths += [path] if real == _full(path) else [path, real]
    return list(dict.fromkeys(paths))


def _check_places(denied: Sequence[str], needed: Sequence[str]) -> None:
    """A denied folder that holds what the run works in would break it in ways that are hard to read, or be
    quietly opened again. It is refused here instead, with the reason."""
    for path in needed:
        if not os.path.isabs(path) or _PATTERN_CHARACTERS.search(path):
            raise SettingsError("a session cannot work in %r: its path must be absolute and hold none of "
                                "* ? [ ] { } ( ) ! \\" % path)
        for directory in denied:
            if contains(directory, path):
                raise SettingsError("agents may not read %s, and it holds %s, which this session needs. Keep the "
                                    "work folder and the clones outside it." % (directory, path))


def _deny_rules(denied: Sequence[str], protected: Sequence[str]) -> List[str]:
    rules = []
    for path in denied:
        for tool in ("Read", "Edit"):
            rules += ["%s(%s)" % (tool, _rule_path(path)), "%s(%s/**)" % (tool, _rule_path(path))]
    for path in protected:
        rules += ["Edit(%s)" % _rule_path(path), "Edit(%s/**)" % _rule_path(path)]
    return rules


# --- the files of a run ---------------------------------------------------------------------------


def build_settings(config: WorkerConfig, places: Places, worktree: str, run_dir: str,
                   readable_paths: Sequence[str] = (), tools: Optional[Sequence[str]] = None,
                   extra_read_dirs: Sequence[str] = (), inner_worktrees: Sequence[str] = (),
                   notes: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """`config` holds the limits in force: the shipped ones, tightened by the person's settings.
    `readable_paths` are what the run must be able to read besides its worktree (the shared git dir): they
    are only checked against what is denied.

    A reading run (SPEC, Research, plans and checks) passes its read-only `tools`, and gets no network;
    `extra_read_dirs` is its
    reading folder: Claude Code's `permissions.additionalDirectories` (observed with 2.1.353
    to let Read reach a folder outside the cwd while blockReadsOutsideWorkingDirectories still
    refuses everything else).

    A fix (SPEC, Results and delivery) works in a folder that holds several worktrees, `inner_worktrees`: each
    gets the protection a run's own worktree has. `notes` is the one server the session may ask, if any."""
    allowed = list(config["work_tools"] if tools is None else tools)
    reads_only = set(allowed) <= set(config["read_tools"])
    if not reads_only and not set(allowed) <= set(config["work_tools"]):
        raise SettingsError("no session gets the tools %s" % ", ".join(allowed))
    denied = denied_read_paths(config, places)
    _check_places(denied, [worktree] + list(readable_paths) + list(extra_read_dirs) + list(inner_worktrees))
    protected = [os.path.join(one, name) for one in [worktree] + list(inner_worktrees)
                 for name in config["protected_names"]]
    permissions: Dict[str, Any] = {
        "allow": allowed + (notes_server.allow_rules(notes) if notes else []),
        "deny": _deny_rules(denied, protected) + (notes_server.deny_rules(notes) if notes else []),
        "blockReadsOutsideWorkingDirectories": True,
        "blockWritesOutsideWorkingDirectories": True,
    }
    if extra_read_dirs:
        permissions["additionalDirectories"] = list(extra_read_dirs)
    filesystem: Dict[str, Any] = {"denyRead": denied, "denyWrite": protected + list(config["denied_write_paths"])}
    if not reads_only:  # to its shell alone: the file tools have no business there
        filesystem["allowRead"] = filesystem["allowWrite"] = [caches.folder_of(worktree)]
    settings = dict(config["session_settings"])
    settings.update({
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "allowUnsandboxedCommands": False,
            "filesystem": filesystem,
            "network": {"allowedDomains": [] if reads_only else list(config["allowed_domains"]),
                        "strictAllowlist": True},
        },
        "permissions": permissions,
        "hooks": _hooks(config, run_dir, notes),
    })
    return settings


def write_run_files(folder: RunFolder, config: WorkerConfig, settings: Dict[str, Any],
                    notes: Optional[Mapping[str, Any]] = None) -> None:
    """Everything the hook and Claude Code go by in the next turn: settings.json, policy.json, and the notes
    server in run.json. run.json must already say what the run is."""
    meta = folder.update_meta(notes=None if notes is None else {"name": notes["name"], "tools": list(notes["tools"])})
    missing = [key for key in HOOK_META_KEYS if key not in meta]
    if missing:  # the hook would refuse every call of the session, one by one
        raise SettingsError("run.json does not say %s" % ", ".join(missing))
    folder.write_json(folder.policy_path, {key: config[key] for key in HOOK_KEYS})
    folder.write_json(folder.settings_path, settings)
