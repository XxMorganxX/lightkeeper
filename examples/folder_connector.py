#!/usr/bin/env python3
"""Offers a folder of task files to Lightkeeper: one .md or .json file is one task, and its file name is the task's ref.

    LIGHTKEEPER_KEY_FILE=~/keys/folder.env folder_connector.py ~/my-tasks [--watch]

A file whose work you accepted moves to the folder `done`. See docs/connections.md; examples/README.md shows a file."""
import json, os, pathlib, sys, time, urllib.error, urllib.request

FOLDER = pathlib.Path(sys.argv[1]).expanduser()
URL = os.environ.get("LIGHTKEEPER_URL", "http://127.0.0.1:8747")
try:
    KEY = pathlib.Path(os.environ["LIGHTKEEPER_KEY_FILE"]).expanduser().read_text().strip().split("=")[-1]
except (KeyError, OSError) as error:
    raise SystemExit("There is no key to use (%s). LIGHTKEEPER_KEY_FILE names its file, as `lightkeeper keys create` printed it." % error)
CURSOR, EVERY = FOLDER / ".lightkeeper-cursor", 60
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # a proxy must never be given the key


def call(method, path, body=None):
    request = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(), method=method,
                                     headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    try:
        with DIRECT.open(request, timeout=30) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        raise SystemExit("%s: %s" % (path, json.load(error)["error"]["message"]))
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        raise ConnectionError("Nothing answers at %s. Is Lightkeeper running?" % URL)


def read_task(path):
    if path.suffix == ".json":
        return dict(json.loads(path.read_text(encoding="utf-8")), ref=path.stem)
    task, text, in_done = {"ref": path.stem, "title": path.stem, "done_when": []}, [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            task["title"] = line[2:].strip()
        elif line.startswith("Repo: "):
            task["repo"] = line[6:].strip()
        elif line.startswith("## "):
            in_done = line[3:].strip().lower() == "done when"
        elif in_done and line.startswith("- "):
            task["done_when"].append(line[2:].strip())
        elif not in_done:
            text.append(line)
    return dict(task, outcome="\n".join(text).strip())


def read_cursor(installation):
    """How far the news was read. It is counted anew in a new database, so a number from another one means nothing."""
    kept = CURSOR.read_text().split() if CURSOR.exists() else []
    return kept[1] if len(kept) == 2 and kept[0] == installation else "0"


def once(base, installation):
    # Every file there is, also one you declined: a task that is left out is taken back, and cannot be restored.
    files = [path for path in sorted(FOLDER.iterdir()) if path.suffix in (".md", ".json")]
    answer = call("POST", base + "/sync", {"tasks": [read_task(path) for path in files], "complete": True, "allow_empty": True})
    for refused in answer["refused"]:
        print("not taken: %(ref)s: %(field)s %(reason)s" % refused, flush=True)
    news = call("GET", "%s/news?after=%s" % (base, read_cursor(installation)))
    for item in news["news"]:
        print(item["ref"], item["what"], item["pr_url"] or item["reason"] or "", flush=True)
        for path in FOLDER.glob(item["ref"] + ".*") if item["what"] == "finished" else ():
            (FOLDER / "done").mkdir(exist_ok=True)
            path.replace(FOLDER / "done" / path.name)
    CURSOR.write_text("%s %s" % (installation, news["next"]))    # only now: after a crash the same news comes again, and does no harm


while True:
    try:
        me = call("GET", "/v1/whoami")
        base = "/v1/sources/" + me["source"]
        once(base, me["installation"])
        if "--watch" in sys.argv:
            call("POST", base + "/status", {"every_seconds": EVERY})
    except ConnectionError as error:
        if "--watch" not in sys.argv:
            raise SystemExit(str(error))
        print(error, flush=True)    # it starts again, or your settings changed: asked again below
    if "--watch" not in sys.argv:
        break
    time.sleep(EVERY)
