"""`up`: everything that runs on this machine, in the foreground until Ctrl-C.

On the host the service comes first, because everything else talks to it, and goes last, so that a worker
can still report what it was doing. On a joined machine the link to the host comes first, and says which
code to run.
"""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional

from lightkeeper.common import private_files
from lightkeeper.common.paths import Home
from lightkeeper.common.unix_http import ServiceError, ServiceUnreachable
from lightkeeper.control import checks, keys, page_tool, service_tool, settings_edit, setup, worker_tool
from lightkeeper.control.identity import Identity
from lightkeeper.control.joining import HostLink
from lightkeeper.control.machines import Added, Link, MachineLink
from lightkeeper.control.package import Package, environment, key_ring
from lightkeeper.control.processes import BoundedLog, Child
from lightkeeper.control.remote import install_code, shared
from lightkeeper.control.up_record import UpRecord
from lightkeeper.control.words import ControlError, refusal, refuse, words
from lightkeeper.settings import Settings, concerning, for_worker

# For a link's thread to notice that its ssh was ended and to put the forward away.
LINK_END_SECONDS = 6
STOP_ORDER = ("worker", "triage", "research", "page", "service")
# Which parts of the settings each program goes by, in the order they are started.
READS = {"service": ("service",), "page": ("ui", "research"), "triage": ("triage",), "research": ("research",)}
RESTART_SOON, RESTART_NOW = signal.SIGUSR1, signal.SIGUSR2


class Supervisor:
    """What `up` does on either kind of machine."""

    def __init__(self, home: Home, config: Mapping[str, Any], settings_environment: Mapping[str, str], me: Identity,
                 say: Callable[[str], None], show_link: Callable[[str], None]):
        self._home = home
        self._config = config
        self._settings_environment = settings_environment
        self._me = me
        self._say = say
        self._show_link = show_link
        self._record = UpRecord(home)
        self._children: Dict[str, Child] = {}
        self._links: Dict[str, Link] = {}
        self._stop = threading.Event()
        self._hurry = threading.Event()
        self._restart: Optional[int] = None
        self._told_worker_to_finish = False
        self._settings_seen: Any = None
        self._next_settings_look = 0.0
        self._settings = Settings()  # as this machine runs by now

    # ------------------------------------------------------------ from outside

    def stop(self) -> None:
        """Once: stop in order. Again: stop as soon as no agent would be left running."""
        self._restart = None
        if self._stop.is_set():
            self._hurry.set()
        self._stop.set()

    def restart(self, number: int) -> None:
        """RESTART_SOON waits for the worker here to finish its work, RESTART_NOW ends it."""
        if not self._stop.is_set():
            self._restart = number
            if number == RESTART_NOW:
                self._stop.set()

    def run(self) -> bool:
        """Whether it is to be started again."""
        settings = settings_edit.load(self._home, self._settings_environment)
        problems = setup.problems_here(settings, self._me.name, self._home)
        if problems:
            raise ControlError(" ".join(problems))
        setup.make_folders(self._home)
        if not self._record.take():
            raise refuse("already_up")
        try:
            left = self._record.stop_leftovers(self._config["stop_seconds"]["worker"])
            if left:
                self._say(words("stopped_leftovers", names=", ".join(left)))
            self._record.track("up", os.getpid())
            self._settings = settings
            if self._start(settings):
                self._watch()
        except shared.Refused as error:
            raise refusal(error) from None
        finally:
            self._shut_down()
            self._record.let_go()
        return self._restart is not None

    # ------------------------------------------------------------ for each kind of machine

    def _start(self, settings: Settings) -> bool:
        """False when it was asked to stop before everything had started."""
        raise NotImplementedError

    def _follow(self) -> None:
        """Called again and again while everything runs."""

    def _settings_changed(self, before: Settings, settings: Settings) -> None:
        """Your settings are other ones now, and right."""
        raise NotImplementedError

    def _its_folder(self) -> Optional[str]:
        """The code that the parts here run from, None while nothing may run."""
        raise NotImplementedError

    def _worker_needs(self, settings: Settings) -> Any:
        """What a worker on this machine is given when it starts. The rest it asks the service for, and it
        starts again by itself when that is something else (`worker_tool.py`)."""
        return settings.machine(self._me.name)

    # ------------------------------------------------------------ the children

    def _look_here(self, settings: Settings) -> Dict[str, Any]:
        """What this machine has, with what it lacks said."""
        self._machine = settings.machine(self._me.name)
        facts = checks.look_here(self._home, self._machine, self._config)
        found = checks.findings(facts, self._config, bool(os.environ.get("SSH_CONNECTION")), self._me.page)
        for finding in found:
            self._say(words("about_machine", name=self._me.name, text=finding.text))
        self._worker_may_run = not any(finding.weight == checks.STOPS for finding in found)
        self._node = None if checks.is_older(facts["node_version"] or "0", self._config["node_version_min"]) \
            else facts["tools"]["node"]
        return facts

    def _command(self, part: str, code_folder: str) -> List[str]:
        if part == "service":
            return service_tool.serve_command(sys.executable, self._home)
        if part == "worker":
            return worker_tool.run_command(self._facts["python"], self._home)
        return page_tool.command(part, self._node or "", code_folder)

    def _run_child(self, part: str, code_folder: str) -> None:
        """Starts it, or has the one that runs replaced: a worker once it has finished its work."""
        command = self._command(part, code_folder)
        its_environment = environment(self._home, self._config, code_folder, self._facts["path"])
        if part in self._children:
            finish = worker_tool.FINISH if part == "worker" else signal.SIGTERM
            self._children[part].replace(command, its_environment, finish)
            return
        log = BoundedLog(os.path.join(self._home.logs, part + ".log"), self._config["log_bytes_max"])
        child = Child(part, command, its_environment, self._home.root, log, self._config["restart_first_seconds"],
                      self._config["restart_most_seconds"], self._config["settled_after_seconds"])
        self._children[part] = child
        child.start()
        self._record.track(part, child.pid)

    def _drop_old_code(self, code: str) -> None:
        """Once every part runs `code`, and none an older version."""
        install_code.drop_old(self._home, code, self._config["unfinished_code_seconds"])

    def _drop_child(self, part: str) -> None:
        child = self._children.pop(part, None)
        if child:
            self._end(child)
            child.log.close()
            self._record.track(part, None)

    def _run_worker(self, code_folder: str, service_socket: str) -> None:
        if not self._worker_may_run:
            self._say(words("no_worker_here"))
            return
        private_files.write_private_json(self._home.machine_file, worker_tool.machine_file(
            self._me.name, self._home, service_socket, self._machine, self._facts,
            settings_edit.folder_of(self._home, self._settings_environment)))
        self._run_child("worker", code_folder)

    def _show_page(self) -> None:
        if "page" not in self._children:
            self._say(words("no_page_here"))
            return
        ends = time.monotonic() + self._config["page_ready_seconds"]
        while not self._stop.is_set():
            try:
                self._show_link(page_tool.new_link(self._home, 5))
                return
            except ControlError as error:
                if time.monotonic() > ends:
                    self._say("%s %s" % (error, words("see_the_log", path=self._children["page"].log.path)))
                    return
            self._stop.wait(0.1)

    # ------------------------------------------------------------ running

    def _watch(self) -> None:
        self._say(words("up_and_running"))
        while not self._stop.is_set():
            for child in list(self._children.values()):
                self._look_at(child)
            if self._restart == RESTART_SOON and self._worker_has_finished():
                return
            self._follow_settings()
            self._follow()
            self._stop.wait(self._config["loop_seconds"])

    def _worker_has_finished(self) -> bool:
        worker = self._children.get("worker")
        if worker and worker.is_running() and not self._told_worker_to_finish:
            self._told_worker_to_finish = True
            self._say(words("restart_waits"))
            worker.signal(worker_tool.FINISH)
        return worker is None or not worker.is_running()

    def _look_at(self, child: Child) -> None:
        if self._restart is not None and child.name == "worker":
            return  # it was told to finish, and is not to be started again
        state = child.look()
        if state == "died":
            self._say(words("child_died", name=child.name, code=child.exit_code(), log=child.log.last_line(),
                            path=child.log.path))
        elif state == "not_started":
            self._say(words("child_not_started", name=child.name, reason=child.trouble))
        elif state == "restarted":
            self._record.track(child.name, child.pid)

    def _follow_settings(self) -> None:
        """Your settings are read again when the file changes, and what they concern starts again with them: a
        worker once it has finished what it is doing. A file that is wrong is said, and changes nothing."""
        if time.monotonic() < self._next_settings_look or self._restart is not None:
            return
        self._next_settings_look = time.monotonic() + self._config["settings_look_seconds"]
        try:
            seen = _stamp(settings_edit.folder_of(self._home, self._settings_environment))
            if seen == self._settings_seen:
                return
            self._settings_seen = seen
            settings = settings_edit.load(self._home, self._settings_environment)
            problems = setup.problems_here(settings, self._me.name, self._home)
            if problems:
                raise ControlError(" ".join(problems))
        except ControlError as error:
            self._say(words("settings_not_followed", reason=" ".join(str(error).split())))  # it can have a line for each mistake
            return
        before, self._settings = self._settings, settings
        self._settings_changed(before, settings)

    def _start_concerned(self, before: Settings, settings: Settings) -> List[str]:
        """Has every part here that the change concerns start again with it, and says which."""
        folder = self._its_folder()
        if folder is None:
            return []  # they start with the settings of that moment
        programs = [one.machine(self._me.name)["programs"] for one in (before, settings)]
        concerned = [part for part, reads in READS.items() if part in self._children and (
            any(concerning(name, before) != concerning(name, settings) for name in reads)
            # The page and the two passes call claude, and find where it is in the settings.
            or part != "service" and programs[0] != programs[1])]
        if "service" in self._children and for_worker(before) != for_worker(settings) and "service" not in concerned:
            concerned.insert(0, "service")  # it hands them to every worker
        worker = self._worker_needs(before) != self._worker_needs(settings)
        if concerned or worker:
            self._say(words("settings_changed", names=", ".join(concerned + ["worker"] * worker)))
        if worker:
            self._facts = self._look_here(settings)
        for part in concerned:
            self._run_child(part, folder)
            if part == "service":
                self._service_replaced()
        return concerned + ["worker"] * worker

    def _service_replaced(self) -> None:
        """Before anything that talks to it starts."""

    # ------------------------------------------------------------ stopping

    def _shut_down(self) -> None:
        for link in self._links.values():
            if not isinstance(link, HostLink):
                link.stop()
        for name in STOP_ORDER:
            if name in self._children:
                self._end(self._children[name])
        for link in self._links.values():
            link.stop()  # the link to the host last: the worker still reports through it
        for link in self._links.values():
            link.join(LINK_END_SECONDS)
        for child in self._children.values():
            child.log.close()
        busy = sorted(name for name, link in self._links.items() if isinstance(link, MachineLink) and link.has_worker)
        if busy and self._restart is None:
            self._say(words("machines_go_on", names=", ".join(busy)))

    def _end(self, child: Child) -> None:
        """In a hurry it waits less, but a worker always gets the time to end its agents: only it knows
        them, and they would go on for as long as they like with nobody watching."""
        if child.is_running():
            self._say(words("stopping", name=child.name))
        child.ask_to_stop()
        began, told = time.monotonic(), False
        while not child.wait(0.1):
            hurry = self._hurry.is_set()
            seconds = self._config["hurried_stop_seconds" if hurry else "stop_seconds"][child.name]
            if time.monotonic() - began > seconds:
                child.kill()
                return
            if hurry and not told:
                self._say(words("ending_agents", seconds=seconds))
                told = True


class HostSupervisor(Supervisor):
    """The host: service, page, worker, the passes that you turned on, and a link to each added machine."""

    def __init__(self, package: Package, *rest: Any):
        super().__init__(*rest)
        self._package = package
        self._next_passes_look = 0.0

    def _its_folder(self) -> Optional[str]:
        return self._package.folder

    def _start(self, settings: Settings) -> bool:
        self._facts = self._look_here(settings)
        self._package.install()
        self._package.use()
        self._ring = key_ring(self._home, self._config, self._package)
        self._ring.ensure(self._me.name, keys.ON_THE_HOST)
        folder = self._package.folder
        self._run_child("service", folder)
        if not self._wait_for_service():
            return False
        self._renew_unknown_keys()
        if self._node:
            self._run_child("page", folder)
        self._run_worker(folder, self._home.service_socket)
        self._drop_old_code(self._package.hash)
        self._show_page()
        return not self._stop.is_set()

    def _wait_for_service(self) -> bool:
        service = self._children["service"]
        ends = time.monotonic() + self._config["service_ready_seconds"]
        while not self._stop.is_set():
            if service_tool.answers(self._home, 2):
                return True
            if not service.is_running():
                service.look()  # lets the log take the last of what it said
                raise refuse("service_did_not_start", log=service.log.last_line(), path=service.log.path)
            if time.monotonic() > ends:
                raise refuse("service_slow", path=service.log.path)
            self._stop.wait(0.05)
        return False

    def _renew_unknown_keys(self) -> None:
        """A key in a file here that the service never made, as after its data was deleted. One that you
        revoked is made again too, because you started this on the host, where you can make any key."""
        for holder in keys.ON_THE_HOST:
            try:
                self._ask(holder).json("GET", "/v1/whoami")
            except ServiceError as error:
                if error.status != 401:
                    raise
                keys.write(self._home, holder.file, self._ring.make(self._me.name, holder))

    def _ask(self, holder: keys.Holder) -> Any:
        return service_tool.connection(self._home.service_socket, keys.read(self._home, holder.file),
                                       self._config["socket_timeout_seconds"])

    def _follow(self) -> None:
        """Triage and the research pass run while they are on."""
        if self._node is None or self._restart is not None or time.monotonic() < self._next_passes_look:
            return
        self._next_passes_look = time.monotonic() + self._config["passes_look_seconds"]
        try:
            wanted = page_tool.passes_wanted(self._ask(keys.CLI), self._settings)
        except (ServiceError, ServiceUnreachable):
            return  # the service is starting again; what runs goes on
        for name, on in wanted.items():
            if on and name not in self._children:
                self._run_child(name, self._package.folder)
            elif not on:
                self._drop_child(name)

    def _service_replaced(self) -> None:
        service = self._children["service"]
        old, ends = service.pid, time.monotonic() + self._config["service_ready_seconds"]
        try:
            while service.pid == old and not self._stop.is_set() and time.monotonic() < ends:
                self._look_at(service)
                self._stop.wait(0.02)
            self._wait_for_service()
        except ControlError as error:
            self._say(str(error))  # it is tried again like any part that ended

    def _settings_changed(self, before: Settings, settings: Settings) -> None:
        if "worker" in self._start_concerned(before, settings):
            self._run_worker(self._package.folder, self._home.service_socket)
        added = {name: Added(name, machine) for name, machine in settings_edit.added_machines(settings).items()
                 if name != self._me.name}
        for name, link in list(self._links.items()):
            if added.get(name) != link.machine:
                link.stop()
                del self._links[name]
        for name, machine in added.items():
            if name not in self._links:
                link = MachineLink(machine, self._home, self._package, self._ring, self._config, self._say,
                                   self._still_listed, self._record.track)
                self._links[name] = link
                link.start()

    def _still_listed(self, machine: Added) -> bool:
        settings = settings_edit.load(self._home, self._settings_environment)
        return settings_edit.added_machines(settings).get(machine.name) == machine.settings


class JoinedSupervisor(Supervisor):
    """A machine that joined a host: the link, and once it is there, a worker and a page of the host's code."""

    def __init__(self, *rest: Any):
        super().__init__(*rest)
        self._wanted: Optional[str] = None  # the code to run, or None: nothing may run
        self._runs: Optional[str] = None
        self._old_code_is_gone = False
        self._shown = False

    def _start(self, settings: Settings) -> bool:
        self._facts = self._look_here(settings)
        assert self._me.host is not None
        self._links["host"] = link = HostLink(
            self._me, self._home, self._config, self._machine["ssh_check"], self._say,
            lambda code: self._want(code), lambda: self._want(None), self._record.track)
        link.start()
        return not self._stop.is_set()

    def _its_folder(self) -> Optional[str]:
        return self._home.code_version(self._runs) if self._runs else None

    def _worker_needs(self, settings: Settings) -> Any:
        """Its own limits on agents too: the host does not know them."""
        return super()._worker_needs(settings), settings.values.get("isolation")

    def _settings_changed(self, before: Settings, settings: Settings) -> None:
        if "worker" in self._start_concerned(before, settings):
            self._run_worker(self._its_folder() or "", self._home.forwarded_socket)
        if before.machine(self._me.name)["ssh_check"] != settings.machine(self._me.name)["ssh_check"]:
            self._say(words("settings_need_restart"))

    def _want(self, code: Optional[str]) -> None:
        self._wanted = code

    def _follow(self) -> None:
        wanted = self._wanted
        if self._restart is not None:
            return
        if wanted == self._runs:
            if wanted and not self._old_code_is_gone and not any(child.waits_to_be_replaced for child in self._children.values()):
                self._old_code_is_gone = True
                self._drop_old_code(wanted)
            return
        self._runs, self._old_code_is_gone = wanted, False
        if wanted is None:
            for part in ("worker", "page"):
                self._drop_child(part)
            return
        folder = self._home.code_version(wanted)
        self._run_worker(folder, self._home.forwarded_socket)
        if self._me.page and self._node:
            self._run_child("page", folder)
        if self._me.page and not self._shown:
            self._shown = True
            self._show_page()


def _stamp(folder: str) -> Any:
    """Changes when the settings file, or a text file where they usually are, does. Not a walk through the
    whole folder: it may be a repository of yours with much else in it."""
    found = []
    for place in (folder, os.path.join(folder, "prompts")):
        try:
            names = os.listdir(place)
        except OSError:
            continue
        for name in names:
            if name == settings_edit.FILE or name.endswith((".md", ".txt")):
                try:
                    stat = os.stat(os.path.join(place, name))
                except OSError:
                    continue
                found.append((place, name, stat.st_mtime_ns, stat.st_ino, stat.st_size))
    return folder, sorted(found)


def run_until_signalled(supervisor: Supervisor) -> bool:
    """Ctrl-C, `down` and a closed terminal all stop it in order. A second Ctrl-C waits only until the
    worker has ended its agents."""
    handlers: Dict[int, Callable[..., None]] = {
        signal.SIGINT: lambda *_: supervisor.stop(), signal.SIGTERM: lambda *_: supervisor.stop(),
        RESTART_SOON: lambda *_: supervisor.restart(RESTART_SOON), RESTART_NOW: lambda *_: supervisor.restart(RESTART_NOW)}
    # `nohup` says to outlive the terminal by having this one ignored.
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:
        handlers[signal.SIGHUP] = handlers[signal.SIGTERM]
    earlier = {number: signal.signal(number, handler) for number, handler in handlers.items()}
    try:
        return supervisor.run()
    finally:
        for number, handler in earlier.items():
            signal.signal(number, handler)
