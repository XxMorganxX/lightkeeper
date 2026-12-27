"""The `lightkeeper` command.

It sets machines up, runs Lightkeeper, adds work and reads. It cannot approve, accept or merge: the page is
the one place that shows what is being approved, and the page's key is not used here.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Sequence, TextIO

from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceError, ServiceUnreachable
from lightkeeper.common.version import ROOT, version
from lightkeeper.control import (checks, identity, jobs, joining, keys, page_link, page_tool, service_tool, settings_edit,
                                 setup, status, worker_tool)
from lightkeeper.control.autostart import Autostart
from lightkeeper.control.identity import HOST, JOINED, Identity
from lightkeeper.control.machines import Added, RemoteMachine
from lightkeeper.control.package import Package, code_folder, environment, key_ring
from lightkeeper.control.remote import prove_isolation, shared
from lightkeeper.control.ssh import Ssh
from lightkeeper.control.supervisor import RESTART_NOW, RESTART_SOON, HostSupervisor, JoinedSupervisor, run_until_signalled
from lightkeeper.control.up_record import UpRecord
from lightkeeper.control.view import visible
from lightkeeper.control.words import ControlError, load_config, messages, refusal, refuse, words
from lightkeeper.settings import SETTINGS_VARIABLE, Settings

OK, FAILED = 0, 1


class Again(NamedTuple):
    """`up` ended because it is to be started again, with these words after `lightkeeper`."""
    arguments: List[str]


def _nobody_reads_on() -> None:
    """`lightkeeper job list | head`. Python would complain once more while it exits."""
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


class Commands:
    """One method for each command. Each returns the exit code."""

    def __init__(self, home: Home, config: Mapping[str, Any], out: TextIO, settings_environment: Mapping[str, str],
                 root: str, launcher: Sequence[str]):
        self._home = home
        self._config = config
        self._out = out
        self._environment = settings_environment
        self._root = root
        self._launcher = list(launcher)

    def _say(self, text: str = "") -> None:
        try:
            self._out.write(text + "\n")
            self._out.flush()
        except BrokenPipeError:
            _nobody_reads_on()
        except (OSError, ValueError):
            pass  # the terminal is gone; stopping in order matters more than saying so

    def _package(self) -> Package:
        return Package(self._home, self._config, self._root)

    def _settings(self) -> Settings:
        return settings_edit.load(self._home, self._environment)

    def _ring(self) -> keys.KeyRing:
        return key_ring(self._home, self._config, self._package())

    def _host(self) -> Identity:
        me = identity.load(self._home)
        if me.role != HOST:
            raise refuse("only_on_the_host", host=me.host.ssh if me.host else "-")
        return me

    def _remote(self, machine: Added) -> RemoteMachine:
        return RemoteMachine(machine, Ssh(self._config, machine.settings["ssh_check"]), self._package(), self._config,
                             setup.installation_id(self._home))

    def _added(self) -> Dict[str, Added]:
        return {name: Added(name, machine) for name, machine in settings_edit.added_machines(self._settings()).items()}

    # ------------------------------------------------------------ setting up

    def init(self, options: argparse.Namespace) -> int:
        me = setup.init(self._home, self._environment, self._config, options.dir, options.name, options.settings)
        self._ring().ensure(me.name, keys.ON_THE_HOST)
        self._report_here(me)
        self._say(words("init_done", name=me.name, home=self._home.root,
                        settings=settings_edit.folder_of(self._home, self._environment)))
        self._say(words("init_while_up" if UpRecord(self._home).is_up() else "init_start", command=self._command()))
        return OK

    def join(self, options: argparse.Namespace) -> int:
        me = joining.join(self._home, self._environment, self._config, options.host, options.dir, options.name,
                          options.host_dir, not options.no_page, options.settings)
        self._report_here(me)
        self._say(words("join_done", name=me.name, host=options.host))
        self._say(words("join_while_up" if UpRecord(self._home).is_up() else "join_start", command=self._command()))
        return OK

    def _command(self) -> str:
        """What to type here to run this: its name alone works only once it is in a folder on PATH."""
        return "lightkeeper" if shutil.which("lightkeeper") \
            else shlex.quote(os.path.join(self._root, "bin", "lightkeeper"))

    def leave(self, options: argparse.Namespace) -> int:
        me = identity.load(self._home)
        if me.host is None:
            raise refuse("not_joined")
        if UpRecord(self._home).is_up():
            raise refuse("leave_while_up")
        told = joining.leave(self._home, self._config, me, self._settings().machine(me.name)["ssh_check"], options.anyway)
        self._say(words("left" if told else "left_untold", name=me.name, host=me.host.ssh, home=self._home.root))
        return OK

    def _report_here(self, me: Identity) -> List[checks.Finding]:
        facts = checks.look_here(self._home, self._settings().machine(me.name), self._config)
        return self._report(me.name, facts, bool(os.environ.get("SSH_CONNECTION")), me.page)

    # ------------------------------------------------------------ machines

    def machine_add(self, options: argparse.Namespace) -> int:
        me = self._host()
        name = identity.checked_name(options.name)
        if name == me.name:
            raise refuse("machine_is_this_one", name=name)
        # A machine that joined by itself holds a key under its name, and a second one would share it.
        if name not in self._added() and self._ring().is_live(name, keys.WORKER):
            raise refuse("machine_has_joined", name=name)
        entry = {"ssh": options.ssh, "folders": [options.dir]}
        if options.lightkeeper_dir:
            entry["lightkeeper_dir"] = options.lightkeeper_dir
        settings_edit.add_machine(self._home, self._environment, name, entry)
        self._say(words("machine_added", name=name))
        return OK

    def machine_list(self, options: argparse.Namespace) -> int:
        me = identity.load(self._home)
        settings = self._settings()
        try:
            service: Any = status.command_line_service(self._home, me, self._config)
        except (ControlError, shared.Refused):
            service = None
        heard = status.machines_or_none(service, self._config)
        added = settings_edit.added_machines(settings) if me.role == HOST else {}
        for name in sorted({me.name} | set(added) | set(heard)):
            if name in added:
                how = words("machine_added_over", ssh=added[name]["ssh"])
            else:
                how = words("machine_is_here" if name == me.name else "machine_other")
            folders = ", ".join(settings.machine(name)["folders"]) or "-"
            self._say("  ".join((visible(name), how, heard.get(name) or words("not_heard_from"), visible(folders))))
        return OK

    def machine_remove(self, options: argparse.Namespace) -> int:
        """Off the list first, so a running `up` lets go of it and cannot make it a new key; then its keys,
        which ends its access whether or not it can be reached."""
        me = self._host()
        if options.name == me.name:
            raise refuse("machine_is_this_one", name=me.name)
        machine, ring = self._added().get(options.name), self._ring()
        if machine is None and not ring.is_live(options.name, keys.WORKER):
            raise refuse("no_such_machine", name=options.name)
        if not options.anyway:
            self._refuse_to_lose_work(me, options.name)
        if machine is not None:
            settings_edit.remove_machine(self._home, self._environment, options.name)
        ring.end(options.name)
        self._say(words("machine_removed", name=options.name))
        return self._stop_worker(machine) if machine is not None else OK

    def _refuse_to_lose_work(self, me: Identity, name: str) -> None:
        """Until you accept a result, it is only on the machine that made it."""
        try:
            held = service_tool.held_by(status.command_line_service(self._home, me, self._config), name)
        except ServiceUnreachable:
            raise refuse("refused_cannot_tell_what_it_holds", machine=name) from None
        if held:
            raise refuse("refused_holds_work", machine=name,
                         jobs=", ".join("%s (%s)" % (job.get("id"), job.get("status")) for job in held))

    # ------------------------------------------------------------ checking

    def check(self, options: argparse.Namespace) -> int:
        me = identity.load(self._home)
        added = self._added() if me.role == HOST else {}
        if options.name not in (None, me.name) and options.name not in added:
            raise refuse("no_such_machine", name=options.name)
        good = True
        if options.name in (None, me.name):
            facts = checks.look_here(self._home, self._settings().machine(me.name), self._config)
            good = _nothing_lacking(self._report(me.name, facts, bool(os.environ.get("SSH_CONNECTION")), me.page))
            if options.isolation and facts["agents_kept_apart"]:  # else it is known already, and needs no session
                good = self._prove(me.name, lambda: self._prove_here(facts)) and good
        for name, machine in added.items():
            if options.name in (None, name):
                good = self._check_added(machine, options.isolation) and good
        return OK if good else FAILED

    def _check_added(self, machine: Added, isolation: bool) -> bool:
        remote = self._remote(machine)
        try:
            facts = remote.look()
        except ControlError as error:
            self._say(words("about_machine", name=machine.name, text=error))
            return False
        good = _nothing_lacking(self._report(machine.name, facts, over_ssh=True, page=False))
        if isolation and facts["agents_kept_apart"]:
            good = self._prove(machine.name, lambda: remote.prove_isolation(facts)) and good
        return good

    def _report(self, name: str, facts: Mapping[str, Any], over_ssh: bool, page: bool) -> List[checks.Finding]:
        self._say(words("machine_heading", name=name, has=checks.has(facts)))
        found = checks.findings(facts, self._config, over_ssh, page)
        for finding in found:
            self._say(words("finding_" + finding.weight, text=finding.text))
        if not found:
            self._say(words("nothing_lacking"))
        return found

    def _prove_here(self, facts: Mapping[str, Any]) -> Dict[str, Any]:
        code = shared.code_in_use(self._home)
        if code is None or not os.path.isfile(self._home.machine_file):
            if UpRecord(self._home).is_up():  # its worker writes that file, and was not started
                raise refuse("no_worker_to_prove")
            raise refuse("refused_not_set_up")
        return prove_isolation.prove(self._home, self._home.code_version(code), facts["path"],
                                     self._config["proof_timeout_seconds"])

    def _prove(self, name: str, prove: Callable[[], Dict[str, Any]]) -> bool:
        self._say(words("proving", name=name))
        try:
            answer = prove()
        except shared.Refused as refused:
            self._say(words("finding_stops", text=refusal(refused)))
            return False
        except ControlError as error:
            self._say(words("finding_stops", text=error))
            return False
        passed, details = worker_tool.read_proof(answer)
        self._say(words("proof_passed" if passed else "proof_failed", name=name))
        for line in details:
            self._say("    " + visible(line))
        return passed

    # ------------------------------------------------------------ running

    def up(self, options: argparse.Namespace) -> Any:
        me = identity.load(self._home)

        def show_link(link: str) -> None:
            # The link lets its holder in, so it is printed for a person and never into a log.
            self._say(words("page_is_at", link=link) if self._out.isatty() else words("page_is_up"))
            if not options.no_browser:
                page_link.open_in_browser(link)
        rest = (self._home, self._config, self._environment, me, self._say, show_link)
        supervisor = HostSupervisor(self._package(), *rest) if me.role == HOST else JoinedSupervisor(*rest)
        return Again(["up", "--no-browser"]) if run_until_signalled(supervisor) else OK

    def down(self, options: argparse.Namespace) -> int:
        me = identity.load(self._home)
        setup.make_folders(self._home)
        record = UpRecord(self._home)
        state = record.stop_up(self._config["down_wait_seconds"])
        self._say(words("down_" + state))
        good = state != "still_stopping"
        if good and record.take():
            left = record.stop_leftovers(self._config["stop_seconds"]["worker"])
            record.let_go()
            if left:
                self._say(words("stopped_leftovers", names=", ".join(left)))
        if me.role == HOST:
            for machine in self._added().values():
                good = self._stop_worker(machine) == OK and good
        if self._autostart([]).is_on():
            self._say(words("down_until_login"))
        return OK if good else FAILED

    def _stop_worker(self, machine: Added) -> int:
        try:
            state = self._remote(machine).stop_worker()
        except ControlError as error:
            self._say(words("worker_not_reached", name=machine.name, reason=error))
            return FAILED
        self._say(words("about_machine", name=machine.name, text=words("stop_" + state)))
        return FAILED if state == "still_stopping" else OK

    def restart(self, options: argparse.Namespace) -> int:
        record = UpRecord(self._home)
        before = record.signal_up(RESTART_NOW if options.now else RESTART_SOON)
        if before is None:
            raise refuse("not_up")
        ends = time.monotonic() + self._config["down_wait_seconds" if options.now else "restart_wait_seconds"]
        while time.monotonic() < ends:
            if record.current_run() not in (None, before) and self._is_ready():
                self._say(words("restarted"))
                return OK
            time.sleep(0.1)
        self._say(words("restart_not_yet" if options.now else "restart_later"))
        return FAILED if options.now else OK

    def _is_ready(self) -> bool:
        """So that the command you type next finds the service. A joined machine may have to wait for its host."""
        me = identity.load(self._home)
        return me.role == JOINED or service_tool.answers(self._home, 2)

    def open(self, options: argparse.Namespace) -> int:
        identity.load(self._home)
        link = page_tool.new_link(self._home, self._config["service_timeout_seconds"])
        self._say(words("page_is_at", link=link))
        if not options.no_browser:
            page_link.open_in_browser(link)
        return OK

    def autostart(self, options: argparse.Namespace) -> int:
        me = identity.load(self._home)
        path: List[str] = []
        if options.what == "on":
            setup.make_folders(self._home)
            path = checks.look_here(self._home, self._settings().machine(me.name), self._config)["path"]
        entry = self._autostart(path)
        if options.what == "on":
            already_up = UpRecord(self._home).is_up() and not entry.is_on()
            for line in entry.turn_on():
                self._say(line)
            if already_up:
                self._say(words("autostart_while_up"))
        elif options.what == "off":
            self._say(entry.turn_off())
        else:
            self._say(words("autostart_is_on", file=entry.file) if entry.is_on() else words("autostart_is_off"))
        return OK

    def _autostart(self, path: Sequence[str]) -> Autostart:
        folder = self._environment.get(SETTINGS_VARIABLE)
        return Autostart(self._home, self._config, self._launcher, path, {SETTINGS_VARIABLE: folder} if folder else {})

    # ------------------------------------------------------------ reading, and adding work

    def status(self, options: argparse.Namespace) -> int:
        me = identity.load(self._home)
        for line in status.what_runs_here(self._home, me):
            self._say(line)
        service = status.command_line_service(self._home, me, self._config)
        for name, said in status.machines(service, self._config).items():
            self._say(words("about_machine", name=name, text=said))
        for line in status.repos_without_work(service):
            self._say(visible(line))
        self._say(status.jobs(service))
        return OK

    def keys(self, arguments: Sequence[str]) -> int:
        """The service's own command, with your words as they are: its answers may hold a key, so they do not
        come through here."""
        self._host()
        folder = code_folder(self._home, self._package())
        self._out.flush()
        return subprocess.call(service_tool.keys_command(sys.executable, self._home, list(arguments) or ["list"]),
                               env=environment(self._home, self._config, folder), cwd=self._home.root)

    def job(self, options: argparse.Namespace) -> int:
        jobs.run(status.command_line_service(self._home, identity.load(self._home), self._config), options, self._out)
        return OK


def _nothing_lacking(found: Sequence[checks.Finding]) -> bool:
    return all(finding.weight == checks.NOTE for finding in found)


def build_parser(version_text: str = "") -> argparse.ArgumentParser:
    say = messages()
    parser = argparse.ArgumentParser(prog="lightkeeper", description=say["help_lightkeeper"], epilog=say["help_epilog"])
    parser.add_argument("--version", action="version", version=version_text)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(name: str, among: Any = commands, key: Optional[str] = None) -> argparse.ArgumentParser:
        key = key or name
        made = among.add_parser(name, help=say["help_" + key], description=say["help_" + key])
        made.set_defaults(run=key)
        return made

    init = command("init")
    init.add_argument("dir", metavar="DIR", nargs="?", help=say["help_dir"])
    init.add_argument("--name", metavar="NAME", help=say["help_name"])
    init.add_argument("--settings", metavar="FOLDER", help=say["help_settings"])
    check = command("check")
    check.add_argument("name", nargs="?", metavar="NAME", help=say["help_check_name"])
    check.add_argument("--isolation", action="store_true", help=say["help_isolation"])
    command("up").add_argument("--no-browser", action="store_true", help=say["help_no_browser"])
    command("down")
    command("restart").add_argument("--now", action="store_true", help=say["help_restart_now"])
    command("status")
    command("open").add_argument("--no-browser", action="store_true", help=say["help_no_browser"])
    command("autostart").add_argument("what", nargs="?", choices=("on", "off"), help=say["help_autostart_what"])
    command("keys")
    jobs.add_commands(command("job").add_subparsers(dest="what", required=True, metavar="WHAT"))
    machine = command("machine").add_subparsers(dest="what", required=True, metavar="WHAT")
    add = command("add", machine, "machine_add")
    add.add_argument("name", metavar="NAME")
    add.add_argument("--ssh", required=True, metavar="HOST", help=say["help_ssh"])
    add.add_argument("--dir", required=True, metavar="DIR", help=say["help_machine_dir"])
    add.add_argument("--lightkeeper-dir", metavar="DIR", help=say["help_lightkeeper_dir"])
    command("list", machine, "machine_list")
    remove = command("remove", machine, "machine_remove")
    remove.add_argument("name", metavar="NAME")
    remove.add_argument("--anyway", action="store_true", help=say["help_anyway"])
    join = command("join")
    join.add_argument("host", metavar="HOST", help=say["help_ssh"])
    join.add_argument("--dir", required=True, metavar="DIR", help=say["help_dir"])
    join.add_argument("--name", metavar="NAME", help=say["help_name"])
    join.add_argument("--settings", metavar="FOLDER", help=say["help_settings"])
    join.add_argument("--host-dir", metavar="DIR", help=say["help_host_dir"])
    join.add_argument("--no-page", action="store_true", help=say["help_no_page"])
    command("leave").add_argument("--anyway", action="store_true", help=say["help_anyway"])
    return parser


def main(argv: Optional[Sequence[str]] = None, environment: Optional[Mapping[str, str]] = None,
         out: Optional[TextIO] = None, err: Optional[TextIO] = None, config: Optional[Mapping[str, Any]] = None,
         root: str = ROOT, launcher: Optional[Sequence[str]] = None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    argv = list(sys.argv[1:] if argv is None else argv)
    environment = os.environ if environment is None else environment
    launcher = launcher or ("/bin/sh", os.path.join(root, "bin", "lightkeeper"))
    os.umask(0o077)
    try:
        # Everything after `keys` is for the service's own command, its options and its --help too.
        options = None if argv[:1] == ["keys"] else build_parser(version(root)).parse_args(argv)
        commands = Commands(Home.find(environment), config or load_config(), out, environment, root, launcher)
        done = commands.keys(argv[1:]) if options is None else getattr(commands, options.run)(options)
        if isinstance(done, Again):
            out.flush()
            os.execv(launcher[0], [*launcher, *done.arguments])
        return done
    except ControlError as error:
        err.write("lightkeeper: %s\n" % error)
    except shared.Refused as refused:
        err.write("lightkeeper: %s\n" % refusal(refused))
    except ServiceUnreachable:
        err.write("lightkeeper: %s\n" % words("service_not_running"))
    except ServiceError as error:
        err.write("lightkeeper: %s\n" % words("service_says", message=error.message, code=error.code))
    except ValueError as error:
        err.write("lightkeeper: %s\n" % visible(error))  # LIGHTKEEPER_HOME that is no whole path
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        _nobody_reads_on()
    return FAILED
