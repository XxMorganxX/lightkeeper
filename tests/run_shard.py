#!/usr/bin/env python3
"""Runs the Python tests side by side, each file in a process of its own, the slowest first.

    python3 tests/run_shard.py                      all of them
    python3 tests/run_shard.py queue_service ssh    only the files with one of these texts in their path
    python3 tests/run_shard.py --group quick        what CI runs for every change (the rest is --group worker)
    python3 tests/run_shard.py --shard 2/3          one part of three, for running the parts on three machines

The page's tests are JavaScript: `cd ui && node --test`.
"""

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Files that start many real processes, with rough seconds. Everything else counts as DEFAULT_SECONDS. The numbers only
# spread the work evenly; a file that is missing here still runs.
SLOW_SECONDS = {
    "test_loop.py": 95, "test_graph_runner.py": 90, "test_research_loop.py": 55, "test_scout_intentions.py": 40, "test_fixes.py": 40,
    "test_run_outcome_report.py": 35, "test_scouts.py": 30, "test_check_loop.py": 25, "test_premise.py": 20, "test_preflight.py": 15,
    "test_claude_runner.py": 15, "test_git_workspace.py": 15, "test_lanes.py": 15, "test_discussions.py": 12, "test_jobs.py": 12,
    "test_delivery.py": 60, "test_nothing_leaves_before_accept.py": 40, "test_notes_server.py": 30, "test_isolation_check.py": 25,
    "test_a_task_from_a_source.py": 15, "test_connectors.py": 15,
    "test_boundary.py": 20, "test_private_copy.py": 20, "test_joining.py": 45, "test_up.py": 30, "test_real_parts.py": 40, "test_whole_path.py": 40, "test_held_repos.py": 25, "test_setting_up.py": 15, "test_machines.py": 15,
}
DEFAULT_SECONDS = 2
WORKER_FOLDER = "tests/worker/"


def test_files():
    found = []
    for folder, folders, names in os.walk(os.path.join(REPO_ROOT, "tests")):
        folders[:] = [name for name in folders if name != "__pycache__"]
        found += [os.path.relpath(os.path.join(folder, name), REPO_ROOT).replace(os.sep, "/")
                  for name in names if name.startswith("test_") and name.endswith(".py")]
    return sorted(found)


def seconds(path):
    return SLOW_SECONDS.get(path.rsplit("/", 1)[-1], DEFAULT_SECONDS)


def in_group(path, group):
    return group is None or path.startswith(WORKER_FOLDER) == (group == "worker")


def shard(paths, number, count):
    """Part `number` of `count`: the slowest first, each to the part with the least to do. The same on every machine."""
    parts, loads = [[] for _ in range(count)], [0] * count
    for path in sorted(paths, key=lambda path: (-seconds(path), path)):
        lightest = loads.index(min(loads))
        parts[lightest].append(path)
        loads[lightest] += seconds(path)
    return parts[number - 1]


def run(path):
    started = time.time()
    done = subprocess.run([sys.executable, "-m", "unittest", path[:-len(".py")].replace("/", ".")], cwd=REPO_ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return path, done.returncode, time.time() - started, done.stdout.decode("utf-8", "replace")


def skipped(output):
    """How many tests of a file were skipped, as unittest's last line says."""
    found = re.findall(r"^(?:OK|FAILED) \(.*?\bskipped=(\d+)", output, re.MULTILINE)
    return int(found[-1]) if found else 0


def shard_name(text):
    number, _, count = text.partition("/")
    if not (number.isdigit() and count.isdigit() and 1 <= int(number) <= int(count)):
        raise argparse.ArgumentTypeError("a part looks like 2/3")
    return int(number), int(count)


def main():
    parser = argparse.ArgumentParser(description="Runs the Python tests side by side.")
    parser.add_argument("only", nargs="*", help="run only files with one of these texts in their path")
    parser.add_argument("--group", choices=["quick", "worker"], help="everything but the worker's tests, or only those")
    parser.add_argument("--shard", type=shard_name, metavar="K/N", default=(1, 1), help="part K of N")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 2, help="how many at once")
    options = parser.parse_args()
    paths = [path for path in test_files() if in_group(path, options.group)
             and (not options.only or any(text in path for text in options.only))]
    paths = shard(paths, *options.shard)
    if not paths:
        print("No test file matches.")
        return 2
    failed, passed_over = [], 0
    with concurrent.futures.ThreadPoolExecutor(max(1, options.jobs)) as pool:
        for future in concurrent.futures.as_completed([pool.submit(run, path) for path in paths]):
            path, code, took, output = future.result()
            left_out = skipped(output)
            passed_over += left_out
            print("%s %5.0fs  %s%s" % ("ok    " if code == 0 else "FAILED", took, path,
                                       "  (%d skipped)" % left_out if left_out else ""), flush=True)
            if code:
                failed.append(path)
                print(output, flush=True)
    print("\n%d files, %d failed, %d tests skipped%s"
          % (len(paths), len(failed), passed_over, "".join("\n  " + path for path in sorted(failed))))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
