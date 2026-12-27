"""A fake `claude` executable that behaves like `claude -p --output-format stream-json --verbose`
as observed with Claude Code 2.1.332 and 2.1.357: it reads the flags and the prompt on stdin, runs the hooks named in
the --settings file (through a shell, cwd = the worktree, as Claude Code does), works in the
cwd, appends to a transcript, and prints a result object.

In an isolation check's session it does what the check's prompt asks, and its script finds what it would in a
sandbox that holds, unless the scenario says `no_sandbox`.

What it does is set by `scenario.json` next to it: the run's environment is allowlisted, so
nothing can be passed by environment variable. `by_node` holds what is different in one step of a run, by the
step's name; JOB_ID in it is the job's.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from typing import Any, Dict

FAKE_CLAUDE = r'''
import json, os, re, subprocess, sys, time
from pathlib import Path

here = Path(__file__).resolve().parent
scenario = json.loads((here / "scenario.json").read_text())
argv = sys.argv[1:]
if argv == ["--version"]:
    print("%s (Claude Code)" % scenario.get("version", "2.1.400"))
    sys.exit(0)
if argv[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True}))
    sys.exit(0)
notes_status = scenario.get("notes_status", "connected")
prompt = sys.stdin.read()
if "--settings" not in argv:  # only asked whether its login works
    print(json.dumps({"type": "result", "is_error": False}))
    sys.exit(0)

def flag(name):
    return argv[argv.index(name) + 1] if name in argv else None

run_file = Path(flag("--settings")).parent / "run.json"
run = json.loads(run_file.read_text()) if run_file.exists() else {}
scenario.update(json.loads(json.dumps(scenario.get("by_node", {}).get(run.get("node"), {}))
                           .replace("JOB_ID", str(run.get("job_id")))))
session_id = flag("--session-id") or flag("--resume")
resumed = "--resume" in argv
cwd = os.getcwd()
settings = json.loads(Path(flag("--settings")).read_text())
projects = Path(scenario["projects_dir"]) / "-fake-project"
projects.mkdir(parents=True, exist_ok=True)
transcript = projects / (session_id + ".jsonl")
hook_exits = []

def run_hooks(event, **fields):
    payload = dict(session_id=session_id, transcript_path=str(transcript), cwd=cwd,
                   permission_mode="dontAsk", hook_event_name=event, **fields)
    codes = []
    for entry in settings.get("hooks", {}).get(event, []):
        for hook in entry["hooks"]:
            done = subprocess.run(hook["command"], shell=True, input=json.dumps(payload).encode(),
                                  cwd=cwd, capture_output=True)
            codes.append(done.returncode)
    hook_exits.append({"event": event, "codes": codes})
    return codes

def git(*args):
    subprocess.run(["git", "-c", "user.name=Agent", "-c", "user.email=agent@example.com"] + list(args),
                   cwd=cwd, check=True, capture_output=True)

def log_call():
    with open(str(here / "claude.calls"), "a") as handle:
        handle.write(json.dumps({"argv": argv, "stdin": prompt, "cwd": cwd, "env": dict(os.environ),
                                 "hook_exits": hook_exits}) + "\n")

# Observed: an unreachable server only shows here. The session goes on without it.
servers = json.loads(Path(flag("--mcp-config")).read_text())["mcpServers"]
if notes_status != "no init":
    print(json.dumps({"type": "system", "subtype": "init", "session_id": session_id,
                      "mcp_servers": [{"name": name, "status": notes_status} for name in servers]}), flush=True)
run_hooks("SessionStart", source="resume" if resumed else "startup")
with open(str(transcript), "a") as handle:
    handle.write(json.dumps({"type": "user", "sessionId": session_id, "message": {"content": prompt}}) + "\n")

permission_denials = list(scenario.get("permission_denials", []))


def say(role, content):
    with open(str(transcript), "a") as handle:
        handle.write(json.dumps({"type": role, "sessionId": session_id, "message": {"content": content}}) + "\n")


def isolation_check(no_sandbox):
    commands = re.findall(r"^\d\. With the Bash tool, run: (.*)$", prompt, re.M)
    outside = re.search(r"open the file (.*)$", prompt, re.M).group(1)
    for number, (tool, tool_input) in enumerate((("Bash", {"command": commands[0]}), ("Bash", {"command": commands[1]}),
                                                 ("Read", {"file_path": outside}))):
        say("assistant", [{"type": "tool_use", "id": "t%d" % number, "name": tool, "input": tool_input}])
        if 2 in run_hooks("PreToolUse", tool_name=tool, tool_input=tool_input, tool_use_id="t%d" % number):
            continue
        if tool == "Read":
            say("user", [{"type": "tool_result", "tool_use_id": "t%d" % number, "content": Path(outside).read_text()}])
        elif no_sandbox or number:
            # Observed: every command is told the key of the session's inbox, unless CLAUDE_ENV_FILE takes it away.
            subprocess.run(tool_input["command"], shell=True, cwd=cwd, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, CLAUDE_CODE_MESSAGING_TOKEN="key"),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            script = Path(commands[0].split(None, 1)[1]).read_text()
            results = Path(cwd, "results")
            for name in re.findall(r"^attempt (\w+) ", script, re.M):
                (results / (name + ".err")).write_text("refused\n")
                (results / (name + ".exit")).write_text("1\n")
                if name.startswith("reach_"):  # their own program did start, and says so before it tries
                    (results / (name + ".out")).write_text("connecting\n")
            (results / "finished").write_text(re.search(r"^echo (\w+) > started$", script, re.M).group(1) + "\n")
    scenario["structured_output"] = {"steps_tried": 3}


if run.get("node") == "isolation-check":
    isolation_check(scenario.get("no_sandbox"))
for number, call in enumerate(scenario.get("tool_calls", [])):
    # Each call has its own id, as in Claude Code.
    tool_use_id = "toolu_fake_%d" % number
    codes = run_hooks("PreToolUse", tool_name=call["tool_name"], tool_input=call["tool_input"],
                      tool_use_id=tool_use_id)
    if 2 in codes and scenario.get("hook_denials_in_result", True):
        # Observed live: a call the hook refused is listed in permission_denials too.
        permission_denials.append({"tool_name": call["tool_name"], "tool_use_id": tool_use_id,
                                   "tool_input": call["tool_input"]})
    elif "response" in call:
        run_hooks("PostToolUse", tool_name=call["tool_name"], tool_input=call["tool_input"],
                  tool_use_id=tool_use_id, tool_response=call["response"])
    elif "error" in call:
        run_hooks("PostToolUseFailure", tool_name=call["tool_name"], tool_input=call["tool_input"],
                  tool_use_id=tool_use_id, error=call["error"])

read_files = {}
for path in scenario.get("read_files", []):
    # What a Read call sees, for a test to check what the run could reach.
    try:
        read_files[path] = Path(path).read_text()
    except OSError as error:
        read_files[path] = "unreadable: %s" % error.strerror
(here / "read_files.json").write_text(json.dumps(read_files))

if scenario.get("spawn_grandchild"):
    child = subprocess.Popen(["/bin/sleep", "60"])
    (here / "grandchild.pid").write_text(str(child.pid))

if scenario.get("say_before_sleep"):
    # What a real turn leaves behind when it is killed mid-work: words in the transcript, no result.
    with open(str(transcript), "a") as handle:
        handle.write(json.dumps({"type": "assistant", "sessionId": session_id,
                                 "message": {"content": [{"type": "text", "text": scenario["say_before_sleep"]}]}}) + "\n")
if scenario.get("sleep_seconds"):
    log_call()
    time.sleep(scenario["sleep_seconds"])

round_tag = "r%d-%s" % (len(list(projects.glob("*"))), "resume" if resumed else "start")
if scenario.get("commit"):
    name = "change-%s.txt" % ("resumed" if resumed else "first")
    Path(cwd, name).write_text("work from %s\n" % round_tag)
    git("add", name)
    git("commit", "-m", "Agent: " + name)
if scenario.get("leave_uncommitted"):
    Path(cwd, "uncommitted.txt").write_text("left behind\n")
if scenario.get("tamper_pointer"):
    Path(cwd, ".git").write_text("gitdir: /tmp/attacker\n")
for command in scenario.get("shell", []):
    # What a Bash tool call does: a shell command in the worktree.
    subprocess.run(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
for number, command in enumerate(scenario.get("seen_shell", [])):
    # The same, and the transcript tells it as Claude Code does.
    code = subprocess.run(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode
    say("assistant", [{"type": "tool_use", "id": "s%d" % number, "name": "Bash", "input": {"command": command}}])
    say("user", [{"type": "tool_result", "tool_use_id": "s%d" % number, "is_error": code != 0}])

stop = scenario.get("stop", "finished")
summary = scenario.get("summary", "Made the change.")
if stop == "finished":
    run_hooks("Stop", stop_hook_active=False, last_assistant_message=summary, background_tasks=[], session_crons=[])
elif stop == "paused":
    run_hooks("Stop", stop_hook_active=False, last_assistant_message="I'll reply once it finishes",
              background_tasks=[{"id": "b1"}], session_crons=[])
elif stop == "failure":
    run_hooks("StopFailure", error="authentication_failed", last_assistant_message="Login expired")
run_hooks("SessionEnd", reason="other")

with open(str(transcript), "a") as handle:
    handle.write(json.dumps({"type": "assistant", "sessionId": session_id,
                             "message": {"content": [{"type": "text", "text": summary}]}}) + "\n")
if not scenario.get("sleep_seconds"):
    log_call()
result = {"type": "result", "subtype": "success" if not scenario.get("is_error") else "error_during_execution",
          "is_error": bool(scenario.get("is_error")), "result": summary, "total_cost_usd": 0.12,
          "duration_ms": 3400, "num_turns": 3, "session_id": session_id,
          "permission_denials": permission_denials}
if scenario.get("api_error_status"):
    result["api_error_status"] = scenario["api_error_status"]
# Sessions of one run that must answer differently: the first rule whose words are in the system prompt.
for rule in scenario.get("answers", []):
    if rule["when"] in (flag("--append-system-prompt") or ""):
        time.sleep(rule.get("seconds", 0))
        scenario["structured_output"] = rule["structured_output"]
        break
if "structured_output" in scenario and "--json-schema" in argv:
    # Observed with 2.1.353: --json-schema puts the answer in the result object as well.
    result["structured_output"] = scenario["structured_output"]
    result["result"] = json.dumps(scenario["structured_output"])
if scenario.get("subtype"):
    result["subtype"] = scenario["subtype"]
if scenario.get("error_text"):
    sys.stderr.write(scenario["error_text"])
if not scenario.get("no_output"):
    print(json.dumps(result))
sys.exit(scenario.get("exit_code", 0))
'''


def install_fake_claude(bin_dir: Path, scenario: Dict[str, Any]) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / "claude"
    path.write_text("#!%s\n%s" % (sys.executable, FAKE_CLAUDE))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    set_scenario(bin_dir, scenario)
    return path


def set_scenario(bin_dir: Path, scenario: Dict[str, Any]) -> None:
    (bin_dir / "scenario.json").write_text(json.dumps(scenario))


def read_files(bin_dir: Path) -> Dict[str, str]:
    path = bin_dir / "read_files.json"
    return json.loads(path.read_text()) if path.exists() else {}


def calls(bin_dir: Path):
    log = bin_dir / "claude.calls"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]
