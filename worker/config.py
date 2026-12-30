"""The worker's two configs: what the repo ships (`worker/config.json`, every tunable and every prompt, and
`worker/isolation.json`, every limit on an agent) and `<state dir>/machine.json` (what differs per machine,
never in the repo).

`isolation.json` stands apart because the proof that a machine holds an agent in covers exactly what it
says: a reworded prompt must not cost a new proof, and a changed limit must.

The API key is read from the file machine.json names. It never comes from argv and is never put
in an error message, a log line or an event.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from lightkeeper.common import address, key_file

from . import platforms

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
ISOLATION_PATH = CONFIG_PATH.with_name("isolation.json")
SESSION_SHELL_PATH = CONFIG_PATH.with_name("session_shell.sh")
# A module of the platform keeps its prompts and settings in a file of its own.
MODULE_CONFIGS = ("task_lake", "discussions", "learnings")


class ConfigError(Exception):
    pass


class WorkerConfig:
    def __init__(self, values: Dict[str, Any]):
        self.values = values

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    def path(self, key: str) -> str:
        return os.path.expanduser(self.values[key])

    @property
    def isolation(self) -> Dict[str, Any]:
        """The limits in force: the keys of isolation.json, with the values this worker runs under."""
        return {key: self.values[key] for key in _read_object(ISOLATION_PATH)}


def _read_object(path: Path) -> Dict[str, Any]:
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ConfigError("cannot read %s: %s" % (path, error))
    if not isinstance(values, dict):
        raise ConfigError("%s is not an object" % path)
    return values


# A research run reads and searches, and nothing else. The config may narrow this list,
# never widen it: the check is here so a config edit cannot give a research run a shell.
READ_ONLY_TOOLS = ("Read", "Glob", "Grep")
# How `claude --json-schema` hands back a structured answer: a research report, a check report or
# a coding run's own report. It reads no file and runs nothing.
ANSWER_TOOL = "StructuredOutput"
# The report's fields, as queue_service/research.py's ReportChecker takes them (SPEC, Research, plans and checks).
REPORT_FIELDS = ("verdict", "reason", "summary", "blocks", "left_out", "todo")
REPORT_BLOCK_FIELDS = ("title", "explanation", "tickets", "touches", "leaves_alone", "done_when", "size", "risk",
                       "blast_radius", "work_order", "todo")
REPORT_VERDICTS = ("consolidate", "decline")
REPORT_BLAST_RADIUS_FIELDS = ("level", "why")
REPORT_BLAST_RADIUS_LEVELS = ("narrow", "moderate", "broad")
REPORT_LEFT_OUT_FIELDS = ("ticket", "why")
RESEARCH_KEYS = ("research_model", "research_turn_timeout_seconds",
                 "research_note_max_bytes", "research_note_suffixes", "research_report_schema",
                 "research_work_order_template", "research_repos_line", "research_notes_line", "research_no_repos",
                 "research_no_notes", "research_note_refusals")


def _object_fields(schema: Any, where: str) -> set:
    if not isinstance(schema, dict) or schema.get("type") != "object" or schema.get("additionalProperties") is not False:
        raise ConfigError("config.json: %s must be an object schema with additionalProperties false" % where)
    properties = schema.get("properties")
    if not isinstance(properties, dict) or sorted(schema.get("required") or []) != sorted(properties):
        raise ConfigError("config.json: every field of %s must be required" % where)
    return set(properties)


def check_isolation_config(values: Mapping[str, Any]) -> None:
    tools = values["read_tools"]
    if not isinstance(tools, list) or not tools or not set(tools) <= set(READ_ONLY_TOOLS):
        raise ConfigError("isolation.json: read_tools may only hold %s" % ", ".join(READ_ONLY_TOOLS))
    # The hook lets this one tool through unchecked, so it may only be the CLI's own answer tool.
    if values["answer_tool"] != ANSWER_TOOL:
        raise ConfigError("isolation.json: answer_tool must be %s" % ANSWER_TOOL)


# How each limit may differ from the shipped one: `more` only adds to a list, `fewer` only takes away.
# Every other key of isolation.json must be as shipped.
_MAY_TIGHTEN = {"denied_read_paths": "more", "allowed_domains": "fewer", "work_tools": "fewer",
                "read_tools": "fewer", "bash_blocklist": "more"}


def check_not_looser(shipped: Mapping[str, Any], effective: Mapping[str, Any]) -> None:
    """A person's settings may only tighten what a session can do. The settings are checked where they are
    read; this looks at what came out, so that a mistake there cannot loosen a session."""
    for key, value in shipped.items():
        mine = effective.get(key)
        if key == "bash_blocklist":
            holds = isinstance(mine, dict) and set(mine) == set(value) \
                and _only_more(value["commands"], mine["commands"]) \
                and all(_only_more(blocked, mine["subcommands"].get(tool)) for tool, blocked in value["subcommands"].items())
        elif _MAY_TIGHTEN.get(key) == "more":
            holds = _only_more(value, mine)
        elif _MAY_TIGHTEN.get(key) == "fewer":
            holds = isinstance(mine, list) and set(mine) <= set(value)
        else:
            holds = mine == value
        if not holds:
            raise ConfigError("the settings would loosen %s, which they may only tighten" % key)


def _only_more(shipped: List[str], mine: Any) -> bool:
    return isinstance(mine, list) and set(shipped) <= set(mine)


def check_research_config(values: Dict[str, Any]) -> None:
    missing = [key for key in RESEARCH_KEYS if key not in values]
    if missing:
        raise ConfigError("config.json: missing %s" % ", ".join(missing))
    for key in ("research_turn_timeout_seconds", "research_note_max_bytes"):
        if not isinstance(values[key], (int, float)) or isinstance(values[key], bool) or values[key] <= 0:
            raise ConfigError("config.json: %s must be a positive number" % key)
    schema = values["research_report_schema"]
    if _object_fields(schema, "research_report_schema") != set(REPORT_FIELDS):
        raise ConfigError("config.json: research_report_schema must have exactly %s" % ", ".join(REPORT_FIELDS))
    properties = schema["properties"]
    if _object_fields((properties["blocks"] or {}).get("items"), "a block") != set(REPORT_BLOCK_FIELDS):
        raise ConfigError("config.json: a block must have exactly %s" % ", ".join(REPORT_BLOCK_FIELDS))
    if (properties["verdict"] or {}).get("enum") != list(REPORT_VERDICTS):
        raise ConfigError("config.json: verdict must be one of %s" % ", ".join(REPORT_VERDICTS))
    blast = properties["blocks"]["items"]["properties"]["blast_radius"]
    if _object_fields(blast, "blast_radius") != set(REPORT_BLAST_RADIUS_FIELDS):
        raise ConfigError("config.json: blast_radius must have exactly %s" % ", ".join(REPORT_BLAST_RADIUS_FIELDS))
    if (blast["properties"]["level"] or {}).get("enum") != list(REPORT_BLAST_RADIUS_LEVELS):
        raise ConfigError("config.json: blast_radius level must be one of %s" % ", ".join(REPORT_BLAST_RADIUS_LEVELS))
    if _object_fields((properties["left_out"] or {}).get("items"), "left_out") != set(REPORT_LEFT_OUT_FIELDS):
        raise ConfigError("config.json: left_out entries must have exactly %s" % ", ".join(REPORT_LEFT_OUT_FIELDS))


# The plan check (SPEC, Research, plans and checks). The run's answer has these fields; the worker adds
# merge_conflicts itself, so the schema the model is held to must not have it.
CHECK_KEYS = ("check_model", "check_turn_timeout_seconds", "check_merge_limits", "check_report_schema",
              "check_work_order_template", "check_run_template", "check_words")
CHECK_REPORT_FIELDS = ("summary", "runs", "conflicts")
CHECK_RUN_FIELDS = ("block", "criteria", "alerts")
CHECK_CRITERION_FIELDS = ("criterion", "result", "evidence")
CHECK_RESULTS = ("met", "unmet", "unverified")


def check_plan_check_config(values: Dict[str, Any]) -> None:
    missing = [key for key in CHECK_KEYS if key not in values]
    if missing:
        raise ConfigError("config.json: missing %s" % ", ".join(missing))
    timeout = values["check_turn_timeout_seconds"]
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ConfigError("config.json: check_turn_timeout_seconds must be a positive number")
    schema = values["check_report_schema"]
    if _object_fields(schema, "check_report_schema") != set(CHECK_REPORT_FIELDS):
        raise ConfigError("config.json: check_report_schema must have exactly %s" % ", ".join(CHECK_REPORT_FIELDS))
    run = (schema["properties"]["runs"] or {}).get("items")
    if _object_fields(run, "a checked run") != set(CHECK_RUN_FIELDS):
        raise ConfigError("config.json: a checked run must have exactly %s" % ", ".join(CHECK_RUN_FIELDS))
    criterion = (run["properties"]["criteria"] or {}).get("items")
    if _object_fields(criterion, "a criterion") != set(CHECK_CRITERION_FIELDS):
        raise ConfigError("config.json: a criterion must have exactly %s" % ", ".join(CHECK_CRITERION_FIELDS))
    if (criterion["properties"]["result"] or {}).get("enum") != list(CHECK_RESULTS):
        raise ConfigError("config.json: a criterion's result must be one of %s" % ", ".join(CHECK_RESULTS))


# A fix (SPEC, Results and delivery): one answer per pull request.
FIX_KEYS = ("fix_model", "fix_turn_timeout_seconds", "fix_subject_max_chars", "fix_report_schema",
            "fix_work_order_template", "fix_target_template", "fix_words", "fix_commit_message")
FIX_FIELDS = ("n", "summary", "change", "base_branch", "left")


def check_fix_config(values: Dict[str, Any]) -> None:
    missing = [key for key in FIX_KEYS if key not in values]
    if missing:
        raise ConfigError("config.json: missing %s" % ", ".join(missing))
    schema = values["fix_report_schema"]
    if _object_fields(schema, "fix_report_schema") != {"summary", "fixes"}:
        raise ConfigError("config.json: fix_report_schema must have exactly summary, fixes")
    if _object_fields((schema["properties"]["fixes"] or {}).get("items"), "a fix") != set(FIX_FIELDS):
        raise ConfigError("config.json: a fix must have exactly %s" % ", ".join(FIX_FIELDS))


# A coding run's structured answer, as queue_service/run_outcomes.py reads it.
RUN_REPORT_KEYS = ("answer_chunk_bytes", "run_report_schema", "final_response_max_chars", "transcript_tail_bytes")
PUBLIC_REPORT_FIELDS = ("status", "summary", "blockers", "follow_ups")
RUN_REPORT_FIELDS = PUBLIC_REPORT_FIELDS + ("explanation", "tests", "remaining_work", "risks", "actions")
RUN_REPORT_STATUSES = ("done", "partial", "blocked")


def check_run_report_config(values: Dict[str, Any]) -> None:
    missing = [key for key in RUN_REPORT_KEYS if key not in values]
    if missing:
        raise ConfigError("config.json: missing %s" % ", ".join(missing))
    size = values["answer_chunk_bytes"]
    if type(size) is not int or not 0 < size <= 102400:
        raise ConfigError("config.json: answer_chunk_bytes must be between 1 and 102400")
    schema = values["run_report_schema"]
    if _object_fields(schema, "run_report_schema") != set(RUN_REPORT_FIELDS):
        raise ConfigError("config.json: run_report_schema must have exactly %s" % ", ".join(RUN_REPORT_FIELDS))
    if (schema["properties"]["status"] or {}).get("enum") != list(RUN_REPORT_STATUSES):
        raise ConfigError("config.json: a run's status must be one of %s" % ", ".join(RUN_REPORT_STATUSES))
    for key in ("final_response_max_chars", "transcript_tail_bytes"):
        if not isinstance(values[key], int) or isinstance(values[key], bool) or values[key] <= 0:
            raise ConfigError("config.json: %s must be a positive whole number" % key)


def load_worker_config(path: Optional[Path] = None,
                       apply: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None) -> WorkerConfig:
    """The shipped values. `apply` lays a person's settings over them: it gets a copy and returns what is
    to be in force, and it may not loosen a limit."""
    with open(str(path or CONFIG_PATH)) as handle:
        values = json.load(handle)
    shipped = _read_object(ISOLATION_PATH)
    twice = sorted(set(values) & set(shipped))
    if twice:  # one of the two would silently lose
        raise ConfigError("%s is in both config.json and isolation.json" % ", ".join(twice))
    values.update(shipped)
    for name in MODULE_CONFIGS:
        with open(str(CONFIG_PATH.parent / (name + ".json"))) as handle:
            values[name] = json.load(handle)
    if apply is not None:
        values = apply(json.loads(json.dumps(values)))
        check_not_looser(shipped, values)
    _say_who_reads(values)
    check_isolation_config(values)
    if values.get("graph_versions") != [1, 2, 3] or type(values["graph_versions"][0]) is not int:
        raise ConfigError("config.json: graph_versions must be [1, 2, 3]")
    for key in ("graph_timeout_seconds", "graph_cost_limit_usd"):
        if type(values.get(key)) is not int or values[key] <= 0:
            raise ConfigError("config.json: %s must be a positive integer" % key)
    for key in ("network_retry_seconds", "service_wait_seconds"):
        waits = values.get(key)
        if not isinstance(waits, list) or not all(isinstance(wait, (int, float)) and wait >= 0 for wait in waits):
            raise ConfigError("config.json: %s must be a list of waits in seconds" % key)
    _places(values.get("sessions_at_once"), "config.json")
    room = values.get("room")
    if not isinstance(room, dict) or not all(isinstance(room.get(key), (int, float)) and room[key] >= 0 for key in (
            "memory_free_percent_min", "disk_free_gb_min", "load_per_core_max", "margin")) or room["margin"] < 1:
        raise ConfigError("config.json: room needs its three limits, and a margin of 1 or more")
    check_research_config(values)
    check_run_report_config(values)
    check_plan_check_config(values)
    check_fix_config(values)
    from .notes_server import check_setting as check_notes  # it needs ConfigError from here
    check_notes(values["notes"])
    return WorkerConfig(values)


def _say_who_reads(values: Dict[str, Any]) -> None:
    """Puts what the owner says of themselves and of their work into the prompts that name it. Only sessions
    whose answer stays in the app have such a prompt: a run could copy these words into what it publishes."""
    about, direction = values["owner_about"], values["owner_direction"].strip()
    words = values["owner_direction_words"]
    said = words["given"].replace("{direction}", direction) if direction else words["none"]
    for prompts, name, filled_in_later in ((values, "scout_system_template", True), (values, "film_prompt", True),
                                           (values, "film_plan_prompt", True), (values["discussions"], "system", False),
                                           *((values["task_lake"]["system"], name, False) for name in values["task_lake"]["system"])):
        for mark, text in (("{owner_about}", about), ("{owner_direction}", said)):
            if filled_in_later:  # by str.format, which reads a brace as a sign
                text = text.replace("{", "{{").replace("}", "}}")
            prompts[name] = prompts[name].replace(mark, text)


class MachineConfig:
    def __init__(self, service: str, key_file: str, repos_dir: str,
                 setup_commands: Dict[str, Any], worktrees_dir: str,
                 git_identity: Optional[Dict[str, str]] = None, notes_root: Optional[str] = None,
                 folders: Optional[List[str]] = None, codex_home: Optional[str] = None,
                 sessions_at_once: Optional[int] = None, skip: Sequence[str] = (),
                 settings_folder: Optional[str] = None):
        self.service = service
        self.key_file = key_file
        # Where the worker keeps its own clones (held_repos.py).
        self.repos_dir = repos_dir
        self.setup_commands = setup_commands
        self.worktrees_dir = worktrees_dir
        # Who the worker's own commits (what a run left uncommitted) are by: the user, never an invented
        # agent identity. None means the user's global git config.
        self.git_identity = git_identity
        # Where a research run's notes may come from. None: no note is copied.
        self.notes_root = notes_root
        # The person's code folders: where repos are found, and where a scout may point at. Agents may
        # not read them. None: the config's `folders`.
        self.folders = folders
        # Folders in there to leave alone, by name.
        self.skip = list(skip)
        # The person's settings, when they are on this machine. Never a repo to work in, and closed to agents.
        self.settings_folder = settings_folder
        # Where Codex's sign-in is on this machine. None: the config's `codex.home`.
        self.codex_home = codex_home
        # How many things this machine does at once. None: the config's `sessions_at_once`.
        self.sessions_at_once = sessions_at_once


# The service refuses more in a heartbeat (`sessions_at_once_max` in its config).
SESSIONS_AT_ONCE_MAX = 1000


def _places(value: Any, file: str) -> int:
    if type(value) is not int or not 1 <= value <= SESSIONS_AT_ONCE_MAX:
        raise ConfigError("%s: sessions_at_once must be a whole number from 1 to %d" % (file, SESSIONS_AT_ONCE_MAX))
    return value


def _absolute(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ConfigError("machine.json: %s must be a path" % field)
    expanded = os.path.expanduser(value)
    if not os.path.isabs(expanded):
        raise ConfigError("machine.json: %s must be an absolute path" % field)
    return os.path.normpath(expanded)


def _service_address(value: Any) -> str:
    try:
        return str(address.parse_address(value))
    except address.BadAddress as error:
        raise ConfigError("machine.json: service: %s" % error) from None


def load_machine_config(state_dir: Path) -> MachineConfig:
    path = Path(state_dir) / "machine.json"
    try:
        with open(str(path)) as handle:
            values = json.load(handle)
    except (OSError, ValueError) as error:
        raise ConfigError("cannot read %s: %s" % (path, error))
    if not isinstance(values, dict):
        raise ConfigError("machine.json must be an object")
    setup_commands = values.get("setup_commands") or {}
    if not isinstance(setup_commands, dict) or not all(
        isinstance(command, str) or (isinstance(command, list) and all(isinstance(part, str) for part in command))
        for command in setup_commands.values()
    ):
        raise ConfigError("machine.json: setup_commands must map a slug to a command string or argument list")
    git_identity = values.get("git_identity")
    if git_identity is not None and not is_git_identity(git_identity):
        raise ConfigError("machine.json: git_identity must be {\"name\": ..., \"email\": ...}, one line each")
    folders = values.get("folders")
    if folders is not None and not isinstance(folders, list):
        raise ConfigError("machine.json: folders must be a list of folders")
    skip = values.get("skip") or []
    if not isinstance(skip, list) or not all(isinstance(name, str) for name in skip):
        raise ConfigError("machine.json: skip must be a list of folder names")
    return MachineConfig(
        service=_service_address(values.get("service")),
        key_file=_absolute(values.get("key_file"), "key_file"),
        repos_dir=_absolute(values.get("repos_dir"), "repos_dir"),
        setup_commands=setup_commands,
        worktrees_dir=_absolute(values.get("worktrees_dir"), "worktrees_dir"),
        git_identity=dict(git_identity) if git_identity is not None else None,
        notes_root=_absolute(values["notes_root"], "notes_root") if values.get("notes_root") is not None else None,
        folders=None if folders is None else [_absolute(root, "folders") for root in folders],
        codex_home=_absolute(values["codex_home"], "codex_home") if values.get("codex_home") is not None else None,
        sessions_at_once=None if values.get("sessions_at_once") is None
        else _places(values["sessions_at_once"], "machine.json"),
        skip=skip,
        settings_folder=_absolute(values["settings_folder"], "settings_folder")
        if values.get("settings_folder") is not None else None,
    )


def is_git_identity(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    return all(isinstance(value.get(key), str) and value[key].strip() and "\n" not in value[key]
               and "<" not in value[key] and ">" not in value[key] for key in ("name", "email"))


def read_key(path: Any) -> str:
    try:
        return key_file.read_key(str(path))
    except key_file.BadKeyFile as error:
        raise ConfigError(str(error)) from None


def child_path(config: WorkerConfig, home: str) -> str:
    """The run's PATH: the folders config names, else the usual ones of this system. `~` means the run's HOME."""
    entries = []
    for entry in config["child_path"] or ["~/.local/bin"] + platforms.tool_folders():
        entries.append(home + entry[1:] if entry.startswith("~") else entry)
    return os.pathsep.join(entries)


def child_environment(config: WorkerConfig, source: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """The environment a run gets: allowlisted names only, an explicit PATH, and the
    fixed values. Nothing else from whatever started the worker reaches it."""
    source = os.environ if source is None else source
    environment = {name: source[name] for name in config["child_environment_allowlist"] if name in source}
    home = environment.get("HOME") or os.path.expanduser("~")
    environment["PATH"] = child_path(config, home)
    environment.update(config["child_environment_fixed"])
    return environment


def session_environment(config: WorkerConfig, source: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """An agent's own environment: a child's, and what closes the person's global git config to it. A setup
    command keeps that config: it runs outside the sandbox, and may need it to fetch a private dependency.
    CLAUDE_ENV_FILE names what Claude Code runs before each command of the session's shell."""
    return dict(child_environment(config, source), CLAUDE_ENV_FILE=str(SESSION_SHELL_PATH), **config["session_environment"])


def git_environment(source: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """The worker's own environment for git and gh, minus every GIT_* variable (they can
    point git at another directory or index), and never prompting."""
    source = os.environ if source is None else source
    environment = {name: value for name, value in source.items() if not name.startswith("GIT_")}
    environment["GIT_TERMINAL_PROMPT"] = "0"
    return environment
