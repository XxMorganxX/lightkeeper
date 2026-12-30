"""A whole pretend installation: your home folder, another machine, the parts, and an `ssh` between them.

Nothing outside a temporary folder is read or written, and no real ssh, launchd or systemd is asked."""

import importlib
import io
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from unittest import mock

from lightkeeper.common.paths import Home
from lightkeeper.common.version import ROOT
from lightkeeper.control import cli, keys, remote_call, settings_edit, setup
from lightkeeper.control.machines import Added
from lightkeeper.control.package import Package, key_ring
from lightkeeper.control.remote import shared
from lightkeeper.control.ssh import SshTrouble
from lightkeeper.control.words import load_config

HERE = os.path.dirname(os.path.abspath(__file__))
A_KEY = "lk_" + "0" * 64
NODE = shutil.which("node")

TOOLS = {
    "git": "echo git version 2.99.0",
    # Its login is whatever `signed-in` beside it says.
    "claude": 'if [ "$1" = auth ]; then echo "{\\"loggedIn\\": $(cat "$(dirname "$0")/signed-in")}"; '
              'else echo "99.0.0 (Claude Code)"; fi',
    "gh": "exit 0", "bwrap": "exit 0", "socat": "exit 0",
    "node": 'exec "%s" "$@"' % (NODE or "/nonexistent/node")}


def wait_until(condition, seconds=60, what="it never happened"):
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        found = condition()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError(what() if callable(what) else what)


def free_ports(count):
    probes = [socket.socket() for _ in range(count)]
    try:
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [probe.getsockname()[1] for probe in probes]
    finally:
        for probe in probes:
            probe.close()


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    return path


def read(path):
    with open(path) as handle:
        return handle.read()


def executable(path, text):
    write(path, text)
    os.chmod(path, 0o755)
    return path


def mode_of(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def call_without_ssh(there, calls):
    """`remote_call.call`, but the program runs in this process: many times faster than two shells and
    three Pythons, for the tests that are about what the program does and not how it gets there."""
    def call(ssh, host, program, arguments, timeout, payload=b""):
        calls.append(program)
        fails = os.path.join(there, "fails")
        if os.path.exists(fails):
            raise SshTrouble(ssh.explain(host, read(fails)))
        module = importlib.import_module("lightkeeper.control.remote." + program)
        environment = {"HOME": os.path.join(there, "home"), "PATH": "/usr/bin:/bin"}
        with mock.patch.dict(os.environ, environment, clear=True), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)  # the worker is left running on purpose
            try:
                return json.loads(json.dumps(module.main(json.loads(json.dumps(arguments)), io.BytesIO(payload))))
            except shared.Refused as refused:
                raise remote_call.MachineTrouble(remote_call.refusal_text(refused.code, refused.values))
    return call


class Installation(unittest.TestCase):
    """`self.home` is this machine, `desk`. `self.there` is another account, reached by the pretend ssh as
    `buildbox`, and `self.their_home` is Lightkeeper's folder in it."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="lk", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The person's home folder, so that Lightkeeper's lies in it, as on a machine that agents run on.
        at_home = mock.patch.dict(os.environ, {"HOME": self.root})
        at_home.start()
        self.addCleanup(at_home.stop)
        self.home = Home(os.path.join(self.root, "me"))
        self.code_dir = os.path.join(self.root, "code")
        os.mkdir(self.code_dir)
        self.tools = os.path.join(self.root, "tools")
        for name, body in TOOLS.items():
            executable(os.path.join(self.tools, name), "#!/bin/sh\n%s\n" % body)
        write(os.path.join(self.tools, "signed-in"), "true")
        self.there = os.path.join(self.root, "there")
        self.their_home = Home(os.path.join(self.there, "home", ".lightkeeper"))
        os.makedirs(os.path.join(self.there, "home", "src"))
        self.tree = self._pretend_code()
        not_real = os.path.join(self.root, "system")
        self.config = dict(
            load_config(), tool_folders=[self.tools, "/usr/bin", "/bin"],
            ssh_program=executable(os.path.join(self.root, "ssh"), '#!/bin/sh\n'
                                   'FAKE_SSH_PYTHON="%s" FAKE_SSH_FORWARD="%s" exec /bin/sh "%s" "$@"\n' % (
                                       sys.executable, os.path.join(HERE, "fakes", "forward.py"),
                                       os.path.join(HERE, "fakes", "ssh.sh"))),
            ssh_options=["-F", self.there], loop_seconds=0.02, settings_look_seconds=0.05, passes_look_seconds=0.1,
            restart_first_seconds=0.05, restart_most_seconds=0.2, retry_first_seconds=0.05,
            retry_most_seconds=0.2, forward_settle_seconds=0.2, look_again_seconds=60, host_look_seconds=0.5,
            finishing_look_seconds=0.1, socket_timeout_seconds=2, link_wait_seconds=3, start_watch_seconds=0.05,
            stop_wait_seconds=5, down_wait_seconds=15, restart_wait_seconds=0.5,
            stop_seconds={"service": 5, "page": 5, "worker": 15, "triage": 5, "research": 5},
            hurried_stop_seconds={"service": 0, "page": 0, "worker": 2, "triage": 0, "research": 0},
            # Never the real ones, whatever a test does.
            launchd_folder=os.path.join(not_real, "LaunchAgents"), systemd_folder=os.path.join(not_real, "systemd"),
            launchctl=os.path.join(not_real, "launchctl"), systemctl=os.path.join(not_real, "systemctl"),
            loginctl=os.path.join(not_real, "loginctl"))
        self.environment = {"LIGHTKEEPER_HOME": self.home.root}
        self.said = []
        self.called = []

    def _pretend_code(self):
        """A copy of the code in which the service, the worker and the page are pretend ones."""
        tree = os.path.join(self.root, "tree")
        shutil.copytree(os.path.join(ROOT, "lightkeeper"), os.path.join(tree, "lightkeeper"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(os.path.join(ROOT, "VERSION"), tree)
        for folder, fake in (("queue_service", "service"), ("worker", "worker")):
            write(os.path.join(tree, folder, "__init__.py"))
            shutil.copy(os.path.join(HERE, "fakes", fake + ".py"), os.path.join(tree, folder, "__main__.py"))
        for name in ("serve", "triage", "research"):
            write(os.path.join(tree, "ui", name + ".js"), read(os.path.join(HERE, "fakes", "part.js")))
        return tree

    # ------------------------------------------------------------ pieces

    def without_ssh(self):
        patch = mock.patch.object(remote_call, "call", call_without_ssh(self.there, self.called))
        patch.start()
        self.addCleanup(patch.stop)

    def package(self):
        return Package(self.home, self.config, self.tree)

    def ring(self):
        return key_ring(self.home, self.config, self.package())

    def settings(self):
        return settings_edit.load(self.home, self.environment)

    def init(self, name="desk"):
        code, out, err = self.command("init", self.code_dir, "--name", name)
        self.assertEqual((code, err), (0, ""), out)

    def add_machine(self, name="buildbox"):
        settings_edit.add_machine(self.home, self.environment, name, {"ssh": name, "folders": ["~/src"]})
        return self.added(name)

    def added(self, name="buildbox"):
        machine = settings_edit.added_machines(self.settings()).get(name)
        return Added(name, machine) if machine else None

    def command(self, *arguments, home=None):
        """(exit code, stdout, stderr) of one `lightkeeper` command, run in this process."""
        out, err = io.StringIO(), io.StringIO()
        environment = dict(self.environment, LIGHTKEEPER_HOME=(home or self.home).root)
        code = cli.main(list(arguments), environment, out, err, self.config, self.tree)
        return code, out.getvalue(), err.getvalue()

    def start_service(self):
        """The service alone, from the pretend code."""
        setup.make_folders(self.home)
        service = subprocess.Popen(
            [sys.executable, "-m", "queue_service", "serve", "--home", self.home.root],
            env=shared.part_environment(self.home, self.tree, ["/usr/bin", "/bin"]), cwd=self.home.root,
            stdout=subprocess.DEVNULL)
        self.addCleanup(self.end, service)
        wait_until(lambda: os.path.exists(self.home.service_socket))
        return service

    def up(self, *arguments, home=None, log="up.log"):
        """`lightkeeper up` as a process of its own. What it says goes to a log in `self.root`."""
        write(os.path.join(self.root, "config.json"), json.dumps(self.config))
        with open(os.path.join(self.root, log), "w") as handle:
            process = subprocess.Popen(
                [sys.executable, os.path.join(HERE, "run_command.py"), os.path.join(self.root, "config.json"),
                 self.tree, "up", "--no-browser", *arguments], stdout=handle, stderr=subprocess.STDOUT,
                env=dict(os.environ, LIGHTKEEPER_HOME=(home or self.home).root, PYTHONPATH=ROOT, UNWANTED="secret"))
        self.addCleanup(self.end, process)
        return process

    def up_said(self, log="up.log"):
        return read(os.path.join(self.root, log))

    @staticmethod
    def end(process):
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    # ------------------------------------------------------------ what happened

    def notes(self, home, part="worker"):
        """What a pretend part in that home wrote down."""
        try:
            with open(os.path.join(home.root, part + ".jsonl")) as handle:
                return [json.loads(line) for line in handle if line.endswith("\n")]
        except FileNotFoundError:
            return []

    def did(self, home, what):
        return [note for note in self.notes(home) if note["what"] == what]

    def ssh_calls(self):
        """Every command line the pretend ssh got, whole."""
        return read(os.path.join(self.there, "calls"))

    def kill_workers_after(self, home):
        """The worker of an added machine is detached on purpose, so a test has to end it itself."""
        def end():
            for note in self.did(home, "started"):
                try:
                    os.kill(note["pid"], signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.addCleanup(end)

    def service_keys(self, home=None):
        try:
            return {one["name"]: one for one in json.loads(read(os.path.join((home or self.home).service_state, "keys.json")))}
        except FileNotFoundError:
            return {}

    def change_key(self, name, home=None, **changes):
        """As somebody does with the service's own command, or on the page."""
        listed = self.service_keys(home)
        listed[name] = dict(listed.get(name, {"name": name, "key": A_KEY}), **changes)
        write(os.path.join((home or self.home).service_state, "keys.json"), json.dumps(list(listed.values())))

    def tell_service(self, name, value, home=None):
        write(os.path.join((home or self.home).root, name), json.dumps(value))

    def key_of(self, file, home=None):
        return keys.read(home or self.home, file)
