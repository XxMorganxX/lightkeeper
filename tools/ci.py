#!/usr/bin/env python3
"""Runs on this computer what the workflows in .github/workflows run on GitHub.

    python3 tools/ci.py           the steps of ci.yml, in order
    python3 tools/ci.py --all     the steps of wide.yml: everything, as before a version

The commands are read from the workflow files. As on GitHub, a step has no terminal, CI=true and an empty
home folder, so your own word list is not read here (your git hooks read it). What differs: the files are
those in this folder as they are now, only this system is tried, and nothing is installed.
"""

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SETUP = ["actions/checkout", "actions/setup-python", "actions/setup-node"]
CHANGED = "Does the worker have to be tested?"
SSH = "The real ssh path, against a private sshd"
GATE = 'echo "quick: $QUICK, worker: $WORKER"'  # sums up the other jobs; the end of this command does that

# Every step this command knows. A step that is not listed is not run, and counts as failed: decide what it means
# on a person's own computer, then list it here. A listed step or job that is not found counts as failed too.
KNOWN = {
    "ci.yml": {
        "quick": SETUP + ["Nothing private in any file", "Nothing private in any commit of this change", CHANGED,
                          "The Python is no newer than 3.9", "Page tests", "Python tests, all but the worker's"],
        "worker": SETUP + ["python3 tests/run_shard.py --group worker --shard ${{ matrix.part }}"],
        "tests": [GATE],
    },
    "wide.yml": {"test": SETUP + ["Nothing private in any file", "Page tests", "Python tests", SSH]},
}


def read_workflow(path):
    """{job: {"steps": [...], "text": the job's lines}}. Reads the shape these files have, not YAML in general."""
    with open(path, encoding="utf-8") as file:
        lines = file.read().split("\n")
    jobs, job, step, block, in_jobs = {}, None, None, False, False
    for line in lines:
        indent = len(line) - len(line.lstrip(" "))
        if block and (indent >= 10 or not line.strip()):
            step["run"] += line[10:] + "\n"
            continue
        block = False
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if indent == 0:
            in_jobs = line.startswith("jobs:")
        elif in_jobs and indent == 2:
            job = jobs[line.strip().rstrip(":")] = {"steps": [], "text": "", "in_steps": False}
            step = None
        elif in_jobs and job is not None:
            job["text"] += line + "\n"
            if indent == 4:
                job["in_steps"], step = line.strip() == "steps:", None
                continue
            if not job["in_steps"]:
                continue
            if line.startswith("      - "):
                step = {}
                job["steps"].append(step)
                line, indent = "        " + line[8:], 8
            if indent == 8:
                key, _, value = line.strip().partition(":")
                value = value.strip()
                if key == "run" and value == "|":
                    step["run"], block = "", True
                else:
                    step[key] = value
            elif indent > 8 and "run" in step:
                step["unread"] = True  # a command that goes on in a further line: not read, so not run in part
    for job in jobs.values():
        for step in job["steps"]:
            step["label"] = (step.get("name") or step.get("uses", "").split("@")[0]
                             or step.get("run", "").split("\n")[0])
    return jobs


def version_of(program):
    try:
        said = subprocess.run([program, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"(\d+(?:\.\d+)+)", said.stdout.decode("utf-8", "replace"))
    return found.group(1) if found else None


def same_version(have, wanted):
    return have is not None and (have == wanted or have.startswith(wanted + "."))


def find_python(wanted):
    """The first Python of the wanted version, else the one running this."""
    for program in (shutil.which("python" + wanted), shutil.which("python3"), sys.executable, "/usr/bin/python3"):
        if program and same_version(version_of(program), wanted):
            return program
    return sys.executable


def git(root, *args):
    done = subprocess.run(["git", "-C", root] + list(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""


def change(root, base):
    """BASE and HEAD as GitHub gives them. No BASE (nothing is ahead of origin/main) means: read every commit."""
    head = git(root, "rev-parse", "HEAD")
    if base is None:
        base = git(root, "merge-base", "origin/main", "HEAD")
        base = "" if base == head else base
    return {"BASE": base, "HEAD": head}


def shell(script, folder, environment):
    """As GitHub runs a step: bash -e, no input, no terminal. Its processes are ended if this command is."""
    process = subprocess.Popen(["bash", "-e", "-c", script], cwd=folder, env=environment,
                               stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        return process.wait()
    except BaseException:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait()
        raise


class Report:
    def __init__(self):
        self.lines = []

    def add(self, state, what):
        self.lines.append((state, what))
        print("%-9s %s" % (state, what), flush=True)

    def end(self):
        print("\n" + "=" * 60)
        for state, what in self.lines:
            print("%-9s %s" % (state, what))
        failed = sum(state == "FAILED" for state, _ in self.lines)
        missing = sum(state in ("not run", "differs") for state, _ in self.lines)
        print("\n%d failed. %d not run here, or not as on GitHub." % (failed, missing))
        return 1 if failed else 0


def run_job(name, job, known, context, report):
    root, environment, temp = context["root"], context["environment"], context["temp"]
    parts = re.search(r"part: \[(.*)\]", job["text"])
    for part in re.findall(r'"([^"]+)"', parts.group(1)) if parts else [None]:
        title = name if part is None else "%s %s" % (name, part)
        # A new home folder for every job, as every job has a new machine on GitHub.
        environment = dict(environment, HOME=tempfile.mkdtemp(dir=temp))
        for step in job["steps"]:
            label = "%s: %s" % (title, step["label"])
            if step["label"] not in known:
                report.add("FAILED", label + " (a step this command does not know, so it was not run)")
                continue
            if step.get("unread"):
                report.add("FAILED", label + " (its command goes on in a further line, so it was not run: use run: |)")
                continue
            if step["label"] == "actions/checkout" or step["label"] == GATE:
                continue
            if step["label"] == "actions/setup-python":
                wanted = re.search(r'python(?:-version)?: "([\d.]+)"', job["text"]).group(1)
                python = context["python"] or find_python(wanted)
                link = os.path.join(tempfile.mkdtemp(dir=temp), "python3")
                os.symlink(os.path.abspath(python), link)
                environment["PATH"] = os.path.dirname(link) + os.pathsep + environment["PATH"]
                have = version_of(python)
                report.add("used" if same_version(have, wanted) else "differs",
                           "%s: Python %s, GitHub uses %s" % (title, have, wanted))
                continue
            if step["label"] == "actions/setup-node":
                wanted = re.search(r'node-version: "([\d.]+)"', job["text"]).group(1)
                have = version_of("node")
                report.add("used" if same_version(have, wanted) else "differs",
                           "%s: Node %s, GitHub uses %s" % (title, have or "not found", wanted))
                continue
            script = step["run"]
            if part is not None:
                script = script.replace("${{ matrix.part }}", part)
            if step["label"] == SSH:
                if not sys.platform.startswith("linux"):
                    report.add("not run", label + " (GitHub does this on Linux only)")
                    continue
                if not os.path.exists("/usr/sbin/sshd"):
                    report.add("not run", label + " (no sshd here)")
                    continue
                script = "\n".join(line for line in script.split("\n") if not line.startswith("sudo "))
            if context["jobs"]:
                script = script.replace("tests/run_shard.py", "tests/run_shard.py --jobs %d" % context["jobs"])
                script = script.replace("node --test", "node --test --test-concurrency=%d" % context["jobs"])
            print("\n--- %s" % label, flush=True)
            output = os.path.join(temp, "output")
            open(output, "w").close()
            code = shell(script, os.path.join(root, step.get("working-directory", ".")),
                         dict(environment, GITHUB_OUTPUT=output))
            report.add("passed" if code == 0 else "FAILED", label)
            if step["label"] == CHANGED:
                with open(output) as file:
                    context["worker"] = "worker=false" not in file.read() or context["uncommitted"]


def unread(jobs, known):
    """What should have run and was not found in the file, so that it cannot be left out without a word."""
    found = {name: [step["label"] for step in job["steps"]] for name, job in jobs.items()}
    missing = ["%s (a job with no steps this command can read)" % name for name in found if not found[name]]
    for name, labels in known.items():
        missing += ["%s: %s (a step this command knows, not found in the workflow)" % (name, label)
                    for label in labels if label not in found.get(name, [])]
    return missing


def main(argv=None, root=REPO_ROOT):
    parser = argparse.ArgumentParser(description="Runs here what the workflows run on GitHub.")
    parser.add_argument("--all", action="store_true", help="the steps of wide.yml instead of ci.yml")
    parser.add_argument("--base", help="the commit the change starts from (default: where origin/main was left)")
    parser.add_argument("--python", help="use this Python instead of looking for the version the workflow names")
    parser.add_argument("--jobs", type=int, help="at most this many tests at once (default: as the workflow says)")
    options = parser.parse_args(argv)
    workflow = "wide.yml" if options.all else "ci.yml"
    jobs = read_workflow(os.path.join(root, ".github", "workflows", workflow))
    report = Report()
    with tempfile.TemporaryDirectory(prefix="lkci.") as temp:
        environment = {name: value for name, value in os.environ.items()
                       if name in ("PATH", "LANG", "TMPDIR", "USER", "LOGNAME", "SHELL") or name.startswith("LC_")}
        environment.update(CI="true", RUNNER_OS="macOS" if sys.platform == "darwin" else "Linux",
                           **change(root, options.base))
        context = {"root": root, "environment": environment, "temp": temp, "python": options.python, "jobs": options.jobs,
                   "worker": True, "uncommitted": bool(git(root, "status", "--porcelain"))}
        other = "Linux" if sys.platform == "darwin" else "macOS"
        if options.all:
            report.add("not run", "%s: this computer is not one" % other)
        for what in unread(jobs, KNOWN[workflow]):
            report.add("FAILED", what)
        for name, job in jobs.items():
            if name == "worker" and not context["worker"]:
                report.add("skipped", "worker: nothing it depends on changed, so GitHub skips it too")
                continue
            run_job(name, job, KNOWN[workflow].get(name, []), context, report)
    return report.end()


if __name__ == "__main__":
    sys.exit(main())
