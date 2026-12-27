#!/usr/bin/env python3
"""Sends one text to Task Lake, where a read-only session sorts it into ideas for you to decide on. It starts no work.

    LIGHTKEEPER_KEY_FILE=~/keys/dumps.env send_a_brain_dump.py "What I said after the meeting" < notes.txt

The key needs `dumps` and nothing else. The same text sent twice is kept once. See docs/connections.md."""
import json, os, pathlib, sys, urllib.error, urllib.request

URL = os.environ.get("LIGHTKEEPER_URL", "http://127.0.0.1:8747")
try:
    KEY = pathlib.Path(os.environ["LIGHTKEEPER_KEY_FILE"]).expanduser().read_text().strip().split("=")[-1]
except (KeyError, OSError) as error:
    raise SystemExit("There is no key to use (%s). LIGHTKEEPER_KEY_FILE names its file, as `lightkeeper keys create` printed it." % error)
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # a proxy must never be given the key

if len(sys.argv) != 2:
    raise SystemExit("Give it one title, and the text on standard input.")
request = urllib.request.Request(URL + "/v1/task_lake", json.dumps({"title": sys.argv[1], "text": sys.stdin.read()}).encode(),
                                 headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
try:
    with DIRECT.open(request, timeout=30) as answer:
        said = json.load(answer)
except urllib.error.HTTPError as error:
    raise SystemExit("Not saved: " + json.load(error)["error"]["message"])
except urllib.error.URLError as error:
    raise SystemExit("Not saved: nothing answers at %s (%s). Is Lightkeeper running?" % (URL, error.reason))
print("Lightkeeper has this one already." if said["duplicate"] else "Saved.")
