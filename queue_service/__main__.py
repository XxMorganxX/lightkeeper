"""python3 -m queue_service serve | keys list | keys create | keys rotate | keys revoke | keys roles

Every path is a place in Lightkeeper's own folder: `--home DIR`, else LIGHTKEEPER_HOME, else ~/.lightkeeper.

`serve` reads the owner's settings (`lightkeeper/settings`) and does not start while something in them is
wrong. `keys` goes by none of them: a key can be taken away whatever the file says.

`keys` opens the database itself, so it works while the service is stopped and needs no key: being able to
open the state folder is the credential. A new key goes into a file and only its path is printed, so the key
is not left in a terminal's history or in the transcript of an agent that ran the command.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import os
import re
import signal
import sys
import threading
import time
from typing import Any, Dict, List, Optional, TextIO

from lightkeeper.common import key_file, private_files
from lightkeeper.common.paths import Home
from lightkeeper.common.unix_server import CannotListen, hold_lock
from lightkeeper.settings import Settings, SettingsError, load as load_settings
from queue_service import run_outcomes, worker_about
from queue_service.api import QueueApp
from queue_service.config import ConfigError, load_config
from queue_service.decision_archive import DecisionArchive, archive_path
from queue_service.errors import ServiceError, error_message, render_template
from queue_service.jobs import JobService
from queue_service.key_routes import date_of, roles_in_words
from queue_service.keys import CAN, READER_CAN, ROLES, KeyRegistry
from queue_service.owner_settings import OwnerSettings
from queue_service.pull_requests import GhPullRequestHost
from queue_service.server import PortServer, SocketServer
from queue_service.store import Store

SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _seconds(text: str) -> int:
    match = re.fullmatch(r"([0-9]{1,6})([smhd]?)", text)
    if not match:
        raise argparse.ArgumentTypeError("%r is not a time such as 10m, 24h or 90d" % text)
    return int(match.group(1)) * SECONDS[match.group(2) or "s"]


def _ends(text: str) -> Optional[int]:
    return None if text == "never" else _seconds(text)


def _names(text: str) -> List[str]:
    return [one.strip() for one in text.split(",") if one.strip()]


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--home", help="Lightkeeper's own folder (default: LIGHTKEEPER_HOME, else ~/.lightkeeper)")
    parser = argparse.ArgumentParser(prog="python3 -m queue_service", description="Lightkeeper queue service")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", parents=[common], help="run the service on this machine")
    serve.add_argument("--port", type=int, help="override the port in the settings (0 picks a free one)")

    keys = commands.add_parser("keys", help="API keys: who may call the service, and for what")
    actions = keys.add_subparsers(dest="action", required=True)
    actions.add_parser("list", parents=[common], help="every key, never the key itself")
    actions.add_parser("roles", parents=[common], help="what each role can do, and what a leaked one could do")
    out = argparse.ArgumentParser(add_help=False)
    where = out.add_mutually_exclusive_group()
    where.add_argument("--out", metavar="FILE", help="write the key there; - prints it for another program to read"
                                                     " (default: a file of its own in the state folder)")
    where.add_argument("--show", action="store_true", help="print the key once, on a terminal only")
    create = actions.add_parser("create", parents=[common, out], help="make a key")
    create.add_argument("name")
    create.add_argument("--role", required=True, choices=ROLES)
    create.add_argument("--machine", help="the machine it is for; a worker's key must name it")
    create.add_argument("--source", help="role source: the short name of the software, such as home-tasks")
    create.add_argument("--can", type=_names, help="role source: any of %s, with commas; role reader: %s, to read no more"
                                                   " than that" % (", ".join(CAN), ", ".join(READER_CAN)))
    create.add_argument("--repo", action="append", help="only this repo, owner/name; may be given again")
    create.add_argument("--tasks-per-day", type=int, help="role source: the most new tasks a day")
    create.add_argument("--expires", type=_ends, help="how long it works, such as 90d, or never (the default)")
    create.add_argument("--note", help="what it is for, in your own words")
    rotate = actions.add_parser("rotate", parents=[common, out], help="replace a key; what it may do stays the same")
    rotate.add_argument("name")
    rotate.add_argument("--overlap", type=_seconds, help="how long the old one still works (default 10m; 0 after a leak)")
    revoke = actions.add_parser("revoke", parents=[common], help="take a key away, now and for good")
    revoke.add_argument("name")
    return parser


def _stamp(value: Optional[float], nothing: str) -> str:
    return nothing if value is None else datetime.datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")


def _list(registry: KeyRegistry, config: Dict[str, Any], stdout: TextIO) -> None:
    stdout.write(config["messages"]["keys_header"] + "\n")
    for key in registry.list():
        limits = [", ".join(key["can"]), ", ".join(key["repos"] or []),
                  "%d a day" % key["tasks_per_day"] if key["tasks_per_day"] else ""]
        stdout.write("\t".join([key["name"], key["role"], key["source"] or key["machine"] or "-",
                                "; ".join(filter(None, limits)) or "-", _stamp(key["last_used_at"], "never"),
                                date_of(key["expires_at"]) if key["expires_at"] else "-", key["state"]]) + "\n")


def _roles(config: Dict[str, Any], stdout: TextIO) -> None:
    for role in roles_in_words(config):
        stdout.write("%s: %s\n  %s\n" % (role["role"], role["label"], role["for"]))
        for mark, texts in (("+", role["can_do"]), ("-", role["cannot"])):
            stdout.writelines("  %s %s\n" % (mark, text) for text in texts)


def _make_or_replace(args: argparse.Namespace, registry: KeyRegistry, home: Home, config: Dict[str, Any],
                     stdout: TextIO, stderr: TextIO) -> int:
    messages, creating = config["messages"], args.action == "create"
    if args.show and not stdout.isatty():
        stderr.write(messages["show_needs_terminal"] + "\n")
        return 2
    path = None
    if not args.show and args.out != "-":
        try:
            path = os.path.abspath(os.path.expanduser(args.out)) if args.out else home.issued_key_file(args.name)
        except ValueError as error:
            stderr.write(str(error) + "\n")
            return 2
        if creating and os.path.lexists(path):
            stderr.write(render_template(messages["key_file_exists"], {"path": path}) + "\n")
            return 2
    if creating:
        spec = {"name": args.name, "role": args.role, "machine": args.machine, "source": args.source, "can": args.can,
                "repos": args.repo, "tasks_per_day": args.tasks_per_day, "note": args.note,
                "expires_at": None if args.expires is None else int(time.time()) + args.expires}
        key = registry.make(spec)
    else:
        key = registry.rotate(args.name, args.overlap)
    if path is None:
        stdout.write(key + "\n")
        return 0
    try:
        # A folder that is there already is the caller's own; its mode is not ours to change.
        if not os.path.isdir(os.path.dirname(path)):
            private_files.make_private_dir(os.path.dirname(path))
        private_files.write_private(path, "%s=%s\n" % (key_file.VARIABLE, key))
    except OSError as error:
        said = {"path": path, "reason": error.strerror, "name": args.name}
        stderr.write(render_template(messages["key_file_failed"], said) + "\n")
        if creating:
            registry.revoke(args.name)
        else:
            said["until"] = _stamp(registry.get(args.name)["old_ends_at"], "-")
        stderr.write(render_template(messages["key_file_failed_new" if creating else "key_file_failed_old"], said) + "\n")
        return 2
    stderr.write(render_template(messages["key_written"], {"name": args.name, "path": path}) + "\n")
    stdout.write(path + "\n")
    return 0


def _keys(args: argparse.Namespace, home: Home, config: Dict[str, Any], stdout: TextIO, stderr: TextIO) -> int:
    if args.action == "roles":
        _roles(config, stdout)
        return 0
    registry = KeyRegistry(Store(home.service_state, config), config)
    if args.action == "list":
        _list(registry, config, stdout)
    elif args.action == "revoke":
        registry.revoke(args.name)
        # Only from the folder that is ours. A file that was named with --out is the caller's.
        with contextlib.suppress(OSError):
            os.unlink(home.issued_key_file(args.name))
        stderr.write(render_template(config["messages"]["key_revoked"], {"name": args.name}) + "\n")
    else:
        return _make_or_replace(args, registry, home, config, stdout, stderr)
    return 0


def _read_settings(home: Home) -> Settings:
    return load_settings(environ=dict(os.environ, LIGHTKEEPER_HOME=home.root))


def _serve(home: Home, config: Dict[str, Any], settings: Settings, port: Optional[int], stderr: TextIO) -> int:
    private_files.make_private_dir(home.service_state)
    # Two services on one database would each settle leases, and each take the other's socket for a stale one.
    lock = hold_lock(home.service_lock)
    try:
        return _run(home, config, OwnerSettings(settings, lambda: _read_settings(home)),
                    Store(home.service_state, config), port, stderr)
    finally:
        os.close(lock)


def _run(home: Home, config: Dict[str, Any], settings: OwnerSettings, store: Store, port: Optional[int],
         stderr: TextIO) -> int:
    keys = KeyRegistry(store, config)
    # gh runs in the state dir, never in whatever checkout started the service, so --delete-branch
    # never touches a local branch.
    host = GhPullRequestHost(config["gh_bin"], config["gh_timeout_seconds"], config["gh_error_max_chars"],
                             config["gh_messages"], working_dir=store.state_dir)
    jobs = JobService(store, config, host, settings=settings)
    settings.note_start(jobs)
    messages = config["messages"]
    # The run outcomes file for other software: where the environment says, if it
    # says. Written now, so a restart leaves a current file, and again after every report.
    try:
        jobs.run_outcomes_export_path = run_outcomes.export_path(config, os.environ)
    except ValueError as error:
        stderr.write(render_template(messages["run_outcomes_export_bad_path"], {"reason": str(error)}) + "\n")
    if jobs.run_outcomes_export_path:
        stderr.write(render_template(messages["run_outcomes_export"], {"path": jobs.run_outcomes_export_path}) + "\n")
        problem = jobs.export_run_outcomes()
        if problem:
            stderr.write(problem + "\n")
    # The Claude logins file, the same way; an unusable path only means no file.
    jobs.claude_logins_export_path = worker_about.export_path(config["worker_about"], os.environ)
    problem = jobs.export_claude_logins()
    if problem:
        stderr.write(problem + "\n")
    settled = jobs.settle_merging_jobs()
    if settled:
        stderr.write(render_template(messages["settled_merging"], {"count": settled}) + "\n")
    settled = jobs.settle_closing_pull_requests()
    if settled:
        stderr.write(render_template(messages["settled_closing"], {"count": settled}) + "\n")

    app = QueueApp(config, jobs, keys, stderr)
    servers: List[Any] = [SocketServer(home.service_socket, app)]
    port = config["port"] if port is None else port
    if port is not None:
        try:
            servers.append(PortServer(port, app))
        except OSError as error:
            servers[0].server_close()
            raise CannotListen(render_template(messages["port_taken"], {"port": port, "reason": error.strerror})) from None
    addresses = ["unix:" + home.service_socket] + [server.address for server in servers[1:]]
    stderr.writelines(render_template(messages["listening"], {"address": address}) + "\n" for address in addresses)
    stderr.flush()

    stop_requested = threading.Event()
    # The long copy of the decision record, where the settings say, if they say.
    copy = config["decisions"]["archive"]
    archive = archive_path(copy)
    if archive:
        jobs.decision_archive = DecisionArchive(store, archive, copy, jobs.clock, jobs.tell_archive)
        jobs.decision_archive.start(stop_requested)
        stderr.write(render_template(messages["decision_archive"], {"path": archive}) + "\n")
        stderr.flush()

    def request_stop(signum: int, frame: Any) -> None:
        stop_requested.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    threads = [threading.Thread(target=server.serve_forever, name="queue-service", daemon=True) for server in servers]
    for thread in threads:
        thread.start()
    try:
        next_look, next_merges, last_merges = 0.0, 0.0, 0.0
        while not stop_requested.wait(0.5):
            keys.watch.write_down()
            if time.monotonic() >= next_look:
                next_look = time.monotonic() + config["settings_look_seconds"]
                settings.look(jobs)
            look = config["pull_request_look"]
            if jobs.pull_request_news.is_set():
                # Sooner than the clock says: GitHub needs a moment after a change, and never more than one a gap.
                jobs.pull_request_news.clear()
                next_merges = min(next_merges, max(time.monotonic() + look["news_seconds"], last_merges + look["gap_seconds"]))
            if time.monotonic() >= next_merges:
                last_merges = time.monotonic()
                next_merges = last_merges + look["every_seconds"]
                jobs.beside(jobs.notice_merges)
    finally:
        for server in servers:
            server.stop()
        for thread in threads:
            thread.join(timeout=10)
        keys.watch.write_down(everything=True)
    return 0


def main(argv: Optional[List[str]] = None, stdout: TextIO = sys.stdout, stderr: TextIO = sys.stderr) -> int:
    args = _parser().parse_args(argv)
    try:
        home = Home(args.home) if args.home else Home.find()
        settings = None if args.command == "keys" else _read_settings(home)
        config = load_config(settings=settings)
        private_files.make_private_dir(home.state)
        if settings is not None:
            return _serve(home, config, settings, args.port, stderr)
        return _keys(args, home, config, stdout, stderr)
    except ServiceError as error:
        stderr.write(error_message(config, error) + "\n")
    except (ConfigError, SettingsError, CannotListen, ValueError) as error:
        stderr.write(str(error) + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
