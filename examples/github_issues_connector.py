#!/usr/bin/env python3
"""Offers the open GitHub issues that carry a label to Lightkeeper, through the `gh` you are signed in to.

    LIGHTKEEPER_KEY_FILE=~/keys/github.env github_issues_connector.py octo/demo [octo/tools ...]

Run it on a schedule. It closes an issue when you accepted its work. Anyone can write a public issue, so read what
you approve, and leave triage on `never` for this source. See docs/connections.md."""
import json, os, pathlib, subprocess, sys, urllib.error, urllib.request

URL = os.environ.get("LIGHTKEEPER_URL", "http://127.0.0.1:8747")
try:
    KEY_FILE = pathlib.Path(os.environ["LIGHTKEEPER_KEY_FILE"]).expanduser()
    KEY = KEY_FILE.read_text().strip().split("=")[-1]
except (KeyError, OSError) as error:
    raise SystemExit("There is no key to use (%s). LIGHTKEEPER_KEY_FILE names its file, as `lightkeeper keys create` printed it." % error)
CURSOR = KEY_FILE.with_suffix(".cursor")
LABEL = os.environ.get("LABEL", "lightkeeper")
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
        raise SystemExit("Nothing answers at %s. Is Lightkeeper running?" % URL)


def gh(*words):
    return subprocess.run(["gh", *words], check=True, stdout=subprocess.PIPE, timeout=60).stdout


def read_cursor(installation):
    """How far the news was read. It is counted anew in a new database, so a number from another one means nothing."""
    kept = CURSOR.read_text().split() if CURSOR.exists() else []
    return kept[1] if len(kept) == 2 and kept[0] == installation else "0"


me = call("GET", "/v1/whoami")
base = "/v1/sources/" + me["source"]
tasks = []
try:
    for repo in sys.argv[1:]:
        for issue in json.loads(gh("issue", "list", "-R", repo, "--label", LABEL, "--limit", "200", "--json", "number,title,body,url")):
            tasks.append({"ref": "%s-%d" % (repo.replace("/", "."), issue["number"]), "repo": repo, "url": issue["url"],
                          "title": " ".join(issue["title"].split())[:200], "outcome": (issue["body"] or "")[:6000]})
except (subprocess.SubprocessError, OSError) as error:
    # An empty list would take every task back. Say what is wrong instead, and send nothing.
    call("POST", base + "/status", {"problem": "gh could not list the issues: %s" % type(error).__name__})
    raise SystemExit("gh could not list the issues. Is it signed in?")

for refused in call("POST", base + "/sync", {"tasks": tasks, "complete": True, "allow_empty": True})["refused"]:
    print("not taken: %(ref)s: %(field)s %(reason)s" % refused)
news = call("GET", "%s/news?after=%s" % (base, read_cursor(me["installation"])))
for item in news["news"]:
    if item["what"] == "finished":      # the one signal to close on. Closing a closed issue again does no harm
        name, number = item["ref"].rsplit("-", 1)
        try:
            gh("issue", "close", number, "-R", name.replace(".", "/", 1), "--comment", "Done. " + (item["pr_url"] or ""))
        except (subprocess.SubprocessError, OSError):
            call("POST", base + "/status", {"ref": item["ref"], "problem": "It is done, but gh could not close the issue. Close it on GitHub."})
CURSOR.write_text("%s %s" % (me["installation"], news["next"]))
call("POST", base + "/status", {"name": "GitHub issues"})   # its name on the page, unless you gave it one
