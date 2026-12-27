"""`lightkeeper job`: add work to the queue and read what became of it.

It uses the command line's own key, which may add jobs, signals and brain dumps, and read. Nothing here can
approve, accept or merge: those are presses on the page. What is printed went through `visible`, because
titles, summaries and notes were written by agents.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.parse
from typing import Any, Callable, Dict, List, Mapping, Optional, TextIO

from lightkeeper.common import private_files
from lightkeeper.common.unix_http import ServiceConnection
from lightkeeper.control.view import shorten, visible, visible_lines
from lightkeeper.control.words import ControlError

JOB_ID_PATTERN = re.compile(r"jb_[0-9a-f]{12}")


def load_config() -> Dict[str, Any]:
    return private_files.read_json(os.path.join(os.path.dirname(os.path.abspath(__file__)), "jobs.json"))


class Client:
    def __init__(self, service: ServiceConnection):
        self._service = service

    def get_json(self, path: str, query: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        return self._service.json("GET", path + _query(query))

    def post_json(self, path: str, body: Mapping[str, Any]) -> Dict[str, Any]:
        return self._service.json("POST", path, body)

    def get_bytes(self, path: str, query: Optional[Mapping[str, Any]] = None) -> bytes:
        return self._service.raw("GET", path + _query(query))


def _query(values: Optional[Mapping[str, Any]]) -> str:
    return "?" + urllib.parse.urlencode(values) if values else ""


def require_job_id(value: str, config: Dict[str, Any]) -> str:
    if JOB_ID_PATTERN.fullmatch(value) is None:
        raise ControlError(config["messages"]["bad_job_id"].format(value=value))
    return value


def format_time(value: Optional[float], config: Dict[str, Any]) -> str:
    if value is None:
        return "-"
    try:
        return datetime.datetime.fromtimestamp(value).strftime(config["time_format"])
    except (OverflowError, OSError, ValueError, TypeError):
        # A worker's clock or a bad value must not make the rest of a trace unreadable.
        return visible(value)


# ---------------------------------------------------------------------- commands


def premise_from_checkout(checkout: str, places: List[str], messages: Dict[str, str]) -> Dict[str, Any]:
    """The premise of a job. The caller names the lines and says what they show;
    the words and the commit are read from git, so neither can be mistyped."""
    def git(*arguments: str) -> str:
        try:
            done = subprocess.run(["git", "-C", checkout, *arguments], stdin=subprocess.DEVNULL, capture_output=True)
        except OSError as error:
            raise ControlError(messages["seen_unreadable"].format(place=visible(checkout), reason=error.strerror))
        if done.returncode:
            raise ControlError(messages["seen_unreadable"].format(
                place=visible(arguments[-1]), reason=visible(done.stderr.decode("utf-8", "replace").strip())), 2)
        return done.stdout.decode("utf-8", "replace")

    commit = git("rev-parse", "--verify", "HEAD").strip()
    seen = []
    for place in places:
        match = re.fullmatch(r"([^:\n]+):([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?=(.*\S.*)", place)
        if not match:
            raise ControlError(messages["seen_shape"].format(value=visible(place)))
        path, first, last = match[1], int(match[2]), int(match[3] or match[2])
        quote = "\n".join(git("show", commit + ":" + path).splitlines()[first - 1:last])
        if not quote.strip():
            raise ControlError(messages["seen_empty"].format(value=visible(place)))
        seen.append({"path": path, "line": first, "quote": quote, "shows": match[4].strip()})
    return {"checked_sha": commit, "seen": seen}


def command_add(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    messages = config["messages"]
    prompt = args.prompt
    if args.prompt_file:
        try:
            with open(args.prompt_file, "r", encoding="utf-8") as handle:
                prompt = handle.read()
        except OSError as error:
            raise ControlError(messages["prompt_file_unreadable"].format(path=args.prompt_file, reason=error.strerror))
    if not prompt:
        raise ControlError(messages["prompt_needed"])
    body: Dict[str, Any] = {"repo": args.repo, "title": args.title, "prompt": prompt}
    for field, value in (("base_branch", args.base), ("pin_machine", args.pin), ("task_ref", args.task_ref)):
        if value is not None:
            body[field] = value
    if args.seen:
        body["premise"] = premise_from_checkout(args.checkout, args.seen, messages)
    job = client.post_json("/v1/jobs", body)["job"]
    out.write(messages["added"].format(id=visible(job["id"]), status=visible(job["status"]),
                                       title=visible(job["title"])) + "\n")
    if job["status"] == "held":
        out.write(messages["added_held"] + "\n")
    held = sorted({repo for one in client.get_json("/v1/workers")["workers"] for repo in one["repos"]})
    if args.repo.lower() not in (repo.lower() for repo in held):
        # It may be on a machine that is off, so this is said and not refused.
        out.write(messages["added_nowhere" if held else "added_no_repos"].format(repo=visible(args.repo), names=visible(", ".join(held))) + "\n")


def command_list(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    messages = config["messages"]
    jobs = client.get_json("/v1/jobs", {"status": args.status} if args.status else None)["jobs"]
    if not jobs:
        out.write(messages["no_jobs"] + "\n")
        return
    out.write(messages["list_header"] + "\n")
    for job in jobs:
        status = job["status"] + (messages["stalled_suffix"] if job.get("stalled") else "")
        out.write("\t".join(visible(cell) for cell in [
            job["id"], job_kind(job, config), status, job.get("machine") or "-", "{}/{}".format(job["attempt"], job["round"]), job["repo"],
            shorten(job["title"], config["title_width"])]) + "\n")


def job_kind(job: Dict[str, Any], config: Dict[str, Any]) -> str:
    """`code` or `research`; a block's job also names its plan and number. A row from
    before research has no kind and is a coding job."""
    kind = job.get("kind") or config["messages"]["default_kind"]
    if job.get("parent_job"):
        return config["messages"]["block_of"].format(kind=kind, parent=job["parent_job"], block=job.get("block"))
    return kind


def command_show(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    job = client.get_json("/v1/jobs/" + require_job_id(args.job_id, config))["job"]
    width = max(len(field) for field in config["show_fields"])
    for field in config["show_fields"]:
        value = job.get(field)
        if field in config["time_fields"]:
            shown = format_time(value, config)
        elif field == "kind":
            shown = visible(value or config["messages"]["default_kind"])
        elif isinstance(value, list):
            shown = visible(", ".join(str(item) for item in value)) if value else "-"
        elif value is None:
            shown = "-"
        else:
            shown = visible(value)
        out.write("{}  {}\n".format(field.ljust(width), shown))
    out.write("\nprompt\n" + visible_lines(job.get("prompt", "")) + "\n")


def command_trace(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    job_id = require_job_id(args.job_id, config)
    page_size = int(config["trace_page_size"])
    after = 0
    printed = 0
    while True:
        events = client.get_json("/v1/events", {"job": job_id, "after": after, "limit": page_size})["events"]
        for event in events:
            # Who (and in which role), where, and in which attempt and round: the trace's point.
            who = "{} ({})".format(event["actor"], event.get("actor_role") or "-")
            run = "a{}/r{}".format(event.get("attempt", "-"), event.get("round", "-"))
            out.write("  ".join(visible(cell) for cell in [
                event["seq"], format_time(event["ts"], config), who, event.get("machine") or "-", run,
                event["kind"], event["summary"]]) + "\n")
            after = event["seq"]
            printed += 1
        if len(events) < page_size:
            break
    if printed == 0:
        out.write(config["messages"]["no_events"].format(id=job_id) + "\n")


def command_transcript(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    query: Dict[str, Any] = {}
    if args.attempt is not None:
        query["attempt"] = args.attempt
    if args.round is not None:
        query["round"] = args.round
    data = client.get_bytes("/v1/jobs/{}/transcript".format(require_job_id(args.job_id, config)), query or None)
    # A transcript is whatever a worker uploaded. Raw bytes are for pipes; on a terminal every
    # control character is shown as an escape so the text cannot drive the terminal.
    if out.isatty():
        for line in data.decode("utf-8", errors="replace").splitlines():
            out.write(visible(line) + "\n")
        return
    binary = getattr(out, "buffer", None)
    if binary is not None:
        out.flush()
        binary.write(data)
        binary.flush()
    else:
        out.write(data.decode("utf-8", errors="replace"))


def command_transcripts(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    job_id = require_job_id(args.job_id, config)
    stored = client.get_json("/v1/jobs/{}/transcripts".format(job_id))["transcripts"]
    out.write("\t".join(config["transcripts_columns"]) + "\n")
    for entry in stored:
        out.write("\t".join(visible(cell) for cell in [
            entry["attempt"], entry["round"], entry["session_id"], entry["bytes"],
            format_time(entry["stored_at"], config), entry["sha256"]]) + "\n")


def command_report(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """A research job's report as plain text. Reading only: approving a plan is
    your press on the page, with a key that this command does not have."""
    messages = config["messages"]
    labels = messages["report_block_fields"]
    query = {"attempt": args.attempt} if args.attempt is not None else None
    answer = client.get_json("/v1/jobs/" + require_job_id(args.job_id, config) + "/research_report", query)
    report = answer["report"]
    # An old report has no verdict; it had blocks, so it read as consolidate.
    verdict = report.get("verdict") or messages["report_default_verdict"]
    verdict_words = messages["report_verdicts"].get(verdict, verdict)
    lines = [messages["report_header"].format(
        id=visible(args.job_id), attempt=visible(answer.get("attempt")),
        stored_at=format_time(answer.get("stored_at"), config), sha256=visible(answer.get("sha256"))), "",
        messages["report_verdict"].format(verdict=visible(verdict_words))]
    if verdict == "decline":
        lines.append(messages["report_decline_reason"].format(reason=visible_lines(report.get("reason", ""))))
    lines += ["", messages["report_summary"], visible_lines(report.get("summary", ""))]
    for number, block in enumerate(report.get("blocks") or [], start=1):
        lines += ["", messages["report_block"].format(number=number, title=visible(block.get("title", "")))]
        lines.append(visible_lines(block.get("explanation", "")))
        lines.append("{}: {}".format(labels["tickets"], visible(", ".join(block.get("tickets") or []))))
        # Blast radius is told in words; the list of what a block touches stays in the
        # report and its work order and is not printed as a list here.
        blast = block.get("blast_radius") or {}
        if blast:
            lines.append(messages["report_blast_radius"].format(level=visible(blast.get("level", "")),
                                                                 why=visible(blast.get("why", ""))))
        for field in ("leaves_alone", "size", "risk"):
            lines.append("{}: {}".format(labels[field], visible_lines(block.get(field, ""))))
        lines.append(labels["done_when"] + ":")
        lines += [messages["report_done_when_item"].format(item=visible(item)) for item in block.get("done_when") or []]
        lines += [labels["work_order"] + ":", visible_lines(block.get("work_order", ""))]
    lines += ["", messages["report_left_out"]]
    left_out = report.get("left_out") or []
    lines += [messages["report_left_out_item"].format(ticket=visible(item.get("ticket", "")),
                                                      why=visible(item.get("why", ""))) for item in left_out]
    if not left_out:
        lines.append(messages["report_nothing_left_out"])
    out.write("\n".join(lines) + "\n")


def command_outcomes(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """How runs ended over the last 14 days, and what each said last."""
    messages = config["messages"]
    query = {key: value for key, value in (("status", args.status), ("job", args.job)) if value}
    answer = client.get_json("/v1/run_outcomes", query or None)
    out.write(messages["outcomes_counts"].format(days=answer["window_days"], **answer["counts"]) + "\n")
    for mode in answer["failure_modes"]:
        out.write("\t".join(visible(cell) for cell in [mode["mode"], mode["count"], mode["status"],
                                                       format_time(mode["last_at"], config)]) + "\n")
    if not answer["outcomes"]:
        out.write(messages["no_outcomes"] + "\n")
        return
    out.write(messages["outcomes_header"] + "\n")
    for outcome in answer["outcomes"]:
        out.write("\t".join(visible(cell) for cell in [
            format_time(outcome["recorded_at"], config), outcome["job_id"],
            "{}/{}".format(outcome["attempt"], outcome["round"]), outcome["status"], outcome.get("failure_mode") or "-",
            outcome.get("machine") or "-", outcome["repo"], shorten(outcome["title"], config["title_width"])]) + "\n")
        # What the run wrote is untrusted text: escaped, and indented under its own line.
        for label, text in ((messages["outcome_note"], outcome.get("note")),
                            (messages["outcome_said"], outcome.get("final_response"))):
            if text:
                out.write("    {} {}\n".format(label, visible(shorten(" ".join(str(text).split()),
                                                                     config["outcome_text_width"]))))
    if answer.get("truncated"):
        out.write(messages["outcomes_truncated"] + "\n")


def command_calls(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """The model calls triage and the proposer made, newest first, no texts."""
    messages = config["messages"]
    query = {key: value for key, value in (("purpose", args.purpose), ("since", args.since)) if value is not None}
    calls = client.get_json("/v1/model_calls", query or None)["calls"]
    if not calls:
        out.write(messages["no_model_calls"] + "\n")
        return
    out.write(messages["model_calls_header"] + "\n")
    for call in calls:
        out.write("\t".join(visible(cell) for cell in [
            call["n"], format_time(call["recorded_at"], config), call["purpose"], call["model"], call["actor"],
            "yes" if call["ok"] else "no", call.get("duration_ms") if call.get("duration_ms") is not None else "-",
            (call.get("client_commit") or "-")[:12]]) + "\n")
        if call.get("reason"):
            out.write("    {} {}\n".format(messages["model_call_failed"],
                                           visible(shorten(call["reason"], config["outcome_text_width"]))))


def command_call(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """One model call whole: what the model was given and what it said."""
    messages = config["messages"]
    if not re.fullmatch(r"[0-9]{1,12}", args.n):
        raise ControlError(messages["bad_call_number"].format(value=visible(args.n)))
    call = client.get_json("/v1/model_calls/" + args.n)["call"]
    fields = {key: visible(call.get(key) if call.get(key) is not None else "-") for key in (
        "n", "purpose", "actor", "model", "effort", "ok", "exit_code", "duration_ms", "cost_usd", "client_commit")}
    fields["when"] = format_time(call.get("recorded_at"), config)
    fields["cut"] = visible(", ".join(call.get("cut") or []) or "-")
    lines = [messages["model_call_header"].format(**fields)]
    for key, label in messages["model_call_sections"].items():
        value = call.get(key)
        if value is None:
            continue
        text = json.dumps(value, indent=2, sort_keys=True) if key == "schema" else str(value)
        lines += ["", "== {} ==".format(label), visible_lines(text)]
    out.write("\n".join(lines) + "\n")


def command_dump(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """Save a typed brain dump: the way in for typed text."""
    if args.file == "-":
        text = sys.stdin.read()
    else:
        try:
            with open(os.path.expanduser(args.file), encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError) as error:
            raise ControlError(config["messages"]["dump_unreadable"].format(path=visible(args.file), reason=error)) from None
    answer = client.post_json("/v1/task_lake", {"title": args.title, "text": text})
    words = config["messages"]["dump_again" if answer["duplicate"] else "dump_saved"]
    out.write(words.format(ref=visible(answer["dump"]["ref"])) + "\n")


def command_decisions(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """What you decided on each idea, with what made it: the record to tune on."""
    answer = client.get_json("/v1/task_lake/decisions")
    if args.json:
        out.write(json.dumps(answer, indent=2) + "\n")
        return
    for one in answer["decisions"]:
        out.write("  ".join(visible(part) for part in (
            one["idea"], one["decision"], one["reason"] or one["job_status"] or "-", one["kind"], one["repo"] or "-",
            shorten(one["title"], 70))) + "\n")
    out.write(json.dumps(answer["counts"], sort_keys=True) + "\n")


def command_trail(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """What a thing came from and what came of it."""
    answer = client.get_json("/v1/trajectory", {"ref": args.ref})
    for node in answer["nodes"]:
        cost = "-" if node["cost_usd"] is None else "$%.2f" % node["cost_usd"]
        out.write("  ".join(visible(part) for part in (
            ">" if node["ref"] == answer["ref"] else " ", node["ref"], node["kind"] or "-", node["state"] or "-", cost,
            shorten(node["title"] or "-", 70))) + "\n")


def command_signal(client: Client, args: argparse.Namespace, config: Dict[str, Any], out: TextIO) -> None:
    """Something happened in a repo: wakes the scouts that watch it for signals."""
    answer = client.post_json("/v1/scout_signals", {"repo": args.repo, "kind": args.kind, "note": args.note})["signal"]
    names = ", ".join(visible(name) for name in answer["watchers"])
    out.write((config["messages"]["signalled"].format(names=names) if names
               else config["messages"]["signalled_nobody"].format(repo=visible(args.repo))) + "\n")


Command = Callable[[Client, argparse.Namespace, Dict[str, Any], TextIO], None]
COMMANDS: Dict[str, Command] = {
    "add": command_add, "list": command_list, "show": command_show, "trace": command_trace,
    "transcript": command_transcript, "transcripts": command_transcripts, "report": command_report,
    "outcomes": command_outcomes, "trail": command_trail, "calls": command_calls, "call": command_call,
    "dump": command_dump, "decisions": command_decisions, "signal": command_signal}


def run(service: ServiceConnection, options: argparse.Namespace, out: TextIO,
        config: Optional[Dict[str, Any]] = None) -> None:
    COMMANDS[options.what](Client(service), options, config or load_config(), out)


def add_commands(commands: Any) -> None:
    """The words after `lightkeeper job`."""
    say = load_config()["help"]

    def command(name: str) -> argparse.ArgumentParser:
        return commands.add_parser(name, help=say[name], description=say[name])

    add = command("add")
    add.add_argument("--repo", required=True, metavar="OWNER/NAME", help=say["add_repo"])
    add.add_argument("--title", required=True)
    add.add_argument("--prompt", help=say["add_prompt"])
    add.add_argument("--prompt-file", metavar="FILE", help=say["add_prompt_file"])
    add.add_argument("--base", metavar="BRANCH", help=say["add_base"])
    add.add_argument("--pin", metavar="MACHINE", help=say["add_pin"])
    add.add_argument("--task-ref", metavar="REF", help=say["add_task_ref"])
    add.add_argument("--seen", action="append", metavar="PATH:LINE[-LINE]=WHAT IT SHOWS", help=say["add_seen"])
    add.add_argument("--checkout", default=".", metavar="DIR", help=say["add_checkout"])
    command("list").add_argument("--status", help=say["list_status"])
    for name in ("show", "trace", "transcripts", "transcript", "report"):
        one = command(name)
        one.add_argument("job_id", metavar="JOB")
        if name in ("transcript", "report"):
            one.add_argument("--attempt", type=int)
        if name == "transcript":
            one.add_argument("--round", type=int)
    outcomes = command("outcomes")
    outcomes.add_argument("--status", help=say["outcomes_status"])
    outcomes.add_argument("--job", help=say["outcomes_job"])
    command("trail").add_argument("ref", metavar="REF")
    calls = command("calls")
    calls.add_argument("--purpose", choices=("triage", "propose"))
    calls.add_argument("--since", type=int, metavar="UNIX_TIME", help=say["calls_since"])
    command("call").add_argument("n", metavar="N")
    dump = command("dump")
    dump.add_argument("file", metavar="FILE", help=say["dump_file"])
    dump.add_argument("--title", required=True)
    command("decisions").add_argument("--json", action="store_true")
    signal = command("signal")
    signal.add_argument("--repo", required=True, metavar="OWNER/NAME")
    signal.add_argument("--kind", required=True, help=say["signal_kind"])
    signal.add_argument("--note", required=True, help=say["signal_note"])
