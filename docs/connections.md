# Connections

Lightkeeper needs no other software. When you want it to work with yours, each kind of thing has one
standard way in or out. Whatever is particular to you stays in a small program of your own, a
**connector**, which talks to Lightkeeper over HTTP with a key. No connector needs a change to
Lightkeeper.

[Every connection](#every-connection) · [a connector in ten minutes](#a-connector-in-ten-minutes) · [the
whole contract](#the-contract-for-a-task-source) · [what a connector can never
do](#what-a-connector-can-never-do) · [keys](#keys) · [limits](#limits) · [brain dumps and
signals](#brain-dumps-and-signals) · [events and history out](#events-and-history-out) · [what will not
change](#what-will-not-change)

## Every connection

| Connection | Which way | How | You need |
|---|---|---|---|
| **Task source** | Tasks in, news of them out | HTTP: `/v1/sources` | A key of role `source`, and a program |
| **Brain dump** | A text in, to be sorted into ideas | HTTP: `/v1/task_lake` | A key of role `source` that can `dumps` |
| **Signal** | "Something happened in this repository", for scouts | HTTP: `/v1/scout_signals` | A key of role `source` that can `signals` |
| **Events and history** | Out | HTTP: `/v1/events` and other reads | A key of role `reader` |
| **Machines** | Work out to your other computers, results back | SSH, set up by `lightkeeper join` and `lightkeeper machine add` | [Settings](settings.md#machines) |
| **Rules and prompts** | Your own text, added to what agents are told | Your settings folder | [Settings](settings.md#prompts) |
| **Notes server** | Agents search your notes, read only. None by default | An MCP server that Claude Code already knows | [Settings](settings.md#notes) |

With one machine and none of these, everything still works: you type tasks on the page.

## A connector in ten minutes

You need Lightkeeper running, and any language that can make an HTTP call. This is Python with nothing
installed.

**1. Make a key.** On the host. `home-tasks` is the id of your source: it is in the name of every task it
sends, so choose it once.

```sh
lightkeeper keys create home-tasks --role source --source home-tasks
```

The page makes one too, under *API keys* or *Sources*. Either way it writes the key to a file that only
you can read, and says where. The first call with the key puts the source on the page, under Sources,
with settings that let nothing start by itself.

**2. Send a task.** Save this as `my_connector.py`, and put a repository of yours where it says
`octo/demo`: one that `lightkeeper status` lists, or `local.MACHINE/FOLDER` for one that is not on GitHub.

```python
import json, os, urllib.request

URL = os.environ.get("LIGHTKEEPER_URL", "http://127.0.0.1:8747")
KEY = open(os.path.expanduser(os.environ["LIGHTKEEPER_KEY_FILE"])).read().strip().split("=")[-1]
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # a proxy must never be given the key


def call(method, path, body=None):
    request = urllib.request.Request(URL + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    with DIRECT.open(request, timeout=30) as answer:
        return json.load(answer)


tasks = [{"ref": "demo-1", "title": "Say why a sign-in failed", "repo": "octo/demo",  # yours goes here
          "outcome": "The sign-in page shows the reason in words.",
          "done_when": ["A wrong password shows a message", "The tests pass"]}]

print(call("POST", "/v1/sources/home-tasks/sync", {"tasks": tasks, "complete": True}))
print(call("GET", "/v1/sources/home-tasks/news?after=0")["news"])
```

```sh
LIGHTKEEPER_KEY_FILE=~/.lightkeeper/state/keys/issued/home-tasks.env python3 my_connector.py
```

The answer names what was `accepted` and what was `refused`, and why. The task is on the page. Press
Approve there, run the program again, and the second line says `approved`. A task for
a repository that no machine of yours has stands under *Can't start*, with the reason.

**3. Make it yours.** Replace the list `tasks` with what your own software holds. Send the whole list
each time with `"complete": true`: what you leave out is taken back. So send every task that is still
open on your side, also one you declined here. Sending the same again costs nothing.

**4. Follow the news.** Keep the number `next` from each answer and send it back as `after`. Keep the
`installation` of [whoami](#whoami) beside it, and start from 0 when that has changed. When an item says
`finished`, close the task on your side. That is the one signal to close on.

**5. Run it on a schedule,** with `cron`, `launchd` or a loop. It opens no port, and Lightkeeper never
calls it.

Three programs of about this length are in [examples/](../examples/README.md): a folder of files, GitHub
issues, and a script that sends one brain dump. Copy one.

**From another computer,** forward the port over SSH and use the same address: `ssh -N -L
8747:127.0.0.1:8747 buildbox`. There is no other way in: Lightkeeper never listens on a network.

**With curl,** keep the key off the command line, where every program on the computer can read it:

```sh
(umask 077; sed 's/^.*=/Authorization: Bearer /' KEY_FILE > auth.txt)
curl -H @auth.txt http://127.0.0.1:8747/v1/whoami
```

## The contract for a task source

Address: `http://127.0.0.1:8747`. Every call carries `Authorization: Bearer <key>`. Bodies and answers
are JSON. A refusal has a status of 400 or more and the body `{"error": {"code": "...", "message":
"..."}}`. The message is a sentence you can show; the code is for your program.

| Call | What it does |
|---|---|
| `GET /v1/whoami` | Which source this key speaks for, what it may do, and which [installation](#whoami) answers |
| `POST /v1/sources/{id}/sync` | Offers, changes and closes tasks |
| `POST /v1/sources/{id}/tasks/{ref}/withdraw` | Takes one task back. Again: the same answer |
| `GET /v1/sources/{id}/tasks` | The tasks you offer now, and where each stands |
| `GET /v1/sources/{id}/news?after=N&limit=M` | What became of them |
| `POST /v1/sources/{id}/status` | Says that you are alive, or what is wrong, with you or with one task |

A key of role `source` can call these for its own source and nothing else. Every other call is refused,
and the try is written in the trace.

### whoami

```json
{"name": "home-tasks", "role": "source", "source": "home-tasks", "can": ["tasks", "results"], "repos": null,
 "tasks_per_day": 1000, "expires_at": null, "machine": null, "installation": "in_5f0c9a1b2d3e4f60"}
```

`installation` is a random id that Lightkeeper's database gets when it is made. When you start again with
an empty one, the news is counted from 1 again, and a number you kept from before would hide it for a
long time. So keep `installation` beside your `after`, and when the two do not belong together any more,
use 0.

### sync

```json
{"tasks": [], "complete": false, "allow_empty": false}
```

- `complete: false` creates or replaces the tasks in the list and leaves the others.
- `complete: true` also takes back every open task that is not in the list.
- An empty complete list is refused with `empty_sync` unless `allow_empty` is true, so a connector that
  lost its sign-in does not wipe the list by accident. Set it only when you know that the list is really
  empty.

The answer:

```json
{"accepted": ["demo-1"], "changed": [], "unchanged": 12, "withdrawn": [],
 "refused": [{"ref": "demo-2", "field": "title", "reason": "must be one line of 1 to 200 characters"}]}
```

One bad task never stops the others. A refused one is left as it was, neither replaced nor taken back.

### A task

Only `ref` and `title` are required. A field that is not in this table is refused, so a typing error
shows at once.

| Field | What it may be | What it is for |
|---|---|---|
| `ref` | Letters, digits, `.` `_` `-`, up to 64, starting with a letter or digit | Your own handle for it. Never use one again for another thing |
| `title` | One line, 200 characters | |
| `repo` | `owner/name`, or null | Where the work is done. Null: it is shown, and cannot be started |
| `base_branch` | A branch name, or null | Null: the repository's default branch |
| `outcome` | Text, 6,000 characters | What should be true afterwards. Markdown is fine |
| `why` | Text, 3,000 characters | Why it matters |
| `done_when` | Up to 20 lines of 300 | Each becomes a check that the work is held to |
| `evidence` | Up to 10 `{"text", "trust"}`, 300 each | `trust` is `owner` (you wrote it), `observed` (seen in a repository) or `derived` (worked out). `derived` is shown to you and never given to an agent |
| `premise` | `{"checked_sha", "seen": [{"path", "line", "quote", "shows"}]}` | Code your software looked at, and at which commit. Checked again before work begins |
| `actor` | `agent` (default), `owner`, `owner_decides`, `someone_else` | Who it is for. Only one for an `agent` can be started |
| `work` | `code` (default), `other`, `unstated` | Only `code` can be started |
| `blocked` | A sentence, 300 characters, or null | Your own reason why it must not be started now. The page shows it |
| `closed` | true or false (default) | It is finished on your side |
| `purpose` | `protect`, `requested`, `surface`, `idea`, `own`, or null | Why it exists. Triage may only ever start the first two |
| `approved_there` | `{"by", "at"}`, or null | It was approved in your software. That is shown. It is never an approval here |
| `stage`, `kind`, `work_category` | A label of 40 characters, or null | Shown |
| `project` | One line, 80 characters, or null | Groups tasks |
| `idea` | `{"insight", "today", "proposed", "first_test"}`, 2,000 each, or null | Shown, for a proposal rather than a fix |
| `priority` | 1 (first) to 4, or null | The order in the list |
| `links`, `note_ids` | Up to 20 short ids | Tasks that share one are shown together |
| `blocked_by` | Up to 20 refs of this source | |
| `reading` | Up to 8 `{"title", "kind", "when", "path", "why"}` | What is worth reading before deciding |
| `url` | An `http` or `https` address, 500 characters | Where to see it on your side |
| `updated_at` | Seconds since 1970 | Only sorts the list. A change of it alone is no change |

Send `actor`, `work` and `blocked` truthfully. They are how your software says no: Lightkeeper cannot ask
it.

### When a task changes

An approval is for the exact text you read. Lightkeeper takes a digest (`revision`) of what an agent
would be given: `ref`, `repo`, `base_branch`, `title`, `outcome`, `why`, `done_when`, the evidence that
is not `derived`, and `premise`.

- **Changed, taken back or closed before work began:** the job is cancelled, and the task needs a new
  approval. The news says `lapsed`.
- **While an agent works, or after:** nothing is stopped or thrown away. You see that the task changed
  when you decide about the result.
- **Any other field changed:** the approval stands.
- **You declined it:** it stays declined, whatever is sent, until you take it out of the Trash. A
  connector goes on sending it as long as it exists on its side. Leaving it out takes it back, and a task
  that was taken back cannot be restored: there is nothing to restore it to. When it is sent again, it
  can be.

### withdraw, and the list of your own tasks

`GET /v1/sources/{id}/tasks` answers `{"tasks": [...]}`, and `withdraw` answers `{"task": ...}`, with
these fields:

| Field | |
|---|---|
| `ref`, `title`, `revision`, `changed_at` | |
| `state` | `open`, `declined`, `withdrawn`, `closed` or `finished` |
| `job` | `{"id", "status", "kind"}` of the job that has it now, or null |
| `can_start`, `why_not` | Whether you could approve it now, and if not, why, in a sentence |
| `lapsed` | It was approved, and changed before work began |
| `finished_at` | When it was finished, or null |
| `problem` | What you last said is wrong with it, in [status](#status), or null |

### news

```json
{"news": [{"n": 812, "at": 1800000000.0, "ref": "demo-1", "what": "finished", "revision": "...", "by": "owner",
           "job": "jb_...", "pr_url": "https://github.com/octo/demo/pull/7", "reason": null, "note": null}],
 "next": 812, "more": false}
```

Send `next` back as `after`, also when the list was empty. When `more` is true, ask again at once.
`limit` is 100 by default and 200 at most; a page can be a little longer, because things that happened
together are never split. Save `next` after you acted on the page. If your program stops in between, the
same news comes again, so do each thing in a way that is harmless twice.

`note` is one line that comes with `finished` when you closed the task because a check found it done already:
the evidence, to put beside the task on your side. `pr_url` is then null. Otherwise `note` is null.

| `what` | When | What to do |
|---|---|---|
| `approved` | It may start. `by` is `owner` or `triage` | Mark it as taken |
| `lapsed` | The approval no longer holds, because the task changed, was taken back or was closed before work began. `reason` says which | |
| `declined` | You threw it away. `reason` is what you typed | Mark it, if you like. Go on sending it while it exists on your side, so that it can be restored |
| `restored` | You took it back out of the Trash | |
| `started` | A machine began | |
| `delivered` | The work is finished and waits, on the machine that did it, for you to read it | |
| `accepted` | You accepted it. It comes again once the work has left that machine, with `pr_url` when there is a pull request | |
| `merged` | With `pr_url`. Also when you merged it on GitHub, which is noticed within some minutes | |
| `finished` | The task is done: its work was merged, or you said by hand that it is, or when you accepted the work. Then it comes as soon as the branch is made or the pull request is open | **Close it.** Then send it as `closed`, or leave it out |
| `sent_back` | You asked for another round | |
| `rejected`, `failed`, `cancelled` | As it says. The task is open again, unless it was finished already | |

**A merge on GitHub** is noticed only for pull requests that you accepted here, and only while the host
has a `gh` that is signed in: it asks every five minutes about up to 20 that are open. It then finishes
the tasks the work was made for. For work that was checked it leaves out those that still wait for
something else. A merge into another branch, or with other commits, is not taken for yours: it is on
*Needs attention*, for you to settle. Without `gh` nothing is noticed, and you mark the task done on the
page.

`by` is null when it happened by itself, a merge on GitHub too. News never holds a transcript, a log, an
agent's words, a machine's name or anything of another source.

### status

`{"every_seconds": 300, "problem": null}`. Every field may be left out.

| Field | |
|---|---|
| `every_seconds` | How often you call. After three times that without a call, the page says that the source is silent |
| `problem` | One sentence for the page, 300 characters, such as "The tracker refused the sign-in". Null, or left out: it is over |
| `ref` | Then `problem` is about this one task, and says nothing about the source: "It is done, but the tracker would not close it". The page shows it on that task and under *Needs attention*, until you send the same `ref` without a problem, or the task is closed or taken back |
| `name` | What the page calls your source, one line of 60 characters. It is taken once, when nobody gave it a name yet, and only if no other source is called that. The name you type on the page always wins, so a connector may send its name each time |

### Refusals

| Code | Status | Meaning |
|---|---|---|
| `not_this_source` | 403 | The key is another source's |
| `source_paused` | 409 | You paused it. Try again later. Taking back and reading still work |
| `source_removed` | 409 | You removed it. Stop: its id is never used again |
| `source_too_busy`, `too_many_open_tasks`, `source_cap_reached` | 409 | A [limit](#limits). The whole call changed nothing |
| `slow_down` | 429 | More than 120 calls in a minute. `Retry-After` says how long to wait |
| `forbidden` | 403 | The key was not given this: see [keys](#keys) |
| `empty_sync` | 400 | See [sync](#sync) |
| `invalid_field`, `missing_field`, `bad_json` | 400 | The message names the field |
| `body_too_large` | 413 | |
| `task_not_found` | 404 | |

## What a connector can never do

- **Approve, start, accept, reject or merge anything.** No key you can give it reaches those calls.
- **Slip in a text you did not read.** Every version it sends is kept, and an approval holds for one of
  them.
- **Stop or throw away work under way,** or keep you from accepting it by changing the task: you are
  shown the change, and you decide.
- **Loosen the isolation,** or say what an agent may do. A task is text, and an agent that works on it is
  held in like any other.
- **See other sources' tasks,** your machines, transcripts, or what agents wrote.
- **Bring back what you declined.**

It *can* send you a bad or a malicious task. Anyone may write a public issue, for example. So read what
you approve.

**Triage** can start small work without you, when you have turned it on. For a source it does so only if
you also say so: each source has a setting that is `never` at first, `judge` (it only says what it
thinks), or `may_start`. Leave it on `never` when strangers can write in the source.

You decide about a source on the page, under Sources: pause it, name it, hold it to some repositories, or
remove it. Removing takes back its open tasks and ends its keys.

## Keys

| Role | For | Can |
|---|---|---|
| `source` | Outside software | What you gave it, for one source: `tasks` and `results` unless you say otherwise, `dumps`, `signals` |
| `reader` | Your own dashboards and backups | Read everything, or with `--can results` only what runs came to. Change nothing |

```sh
lightkeeper keys create home-tasks --role source --source home-tasks --repo octo/demo --expires 90d
lightkeeper keys create meeting-notes --role source --source meeting-notes --can dumps
lightkeeper keys create dashboard --role reader --can results
lightkeeper keys                      # every key, what it can do, and when it was last used
lightkeeper keys rotate home-tasks    # a new secret; the old one works a little longer
lightkeeper keys revoke home-tasks    # ends it at once
```

- One key for each program, with the least it needs. `tasks` sends tasks and takes them back; `results`
  only reads the source's own list and its news; `--repo` refuses a task for any other repository, by
  name, and takes the rest.
- A connector reads its key from the file, never from its own code or from a settings file. Never give a
  connector the key of the page or of the command line.
- Connect without a proxy, as the examples do. Many HTTP libraries send even local calls to the proxy
  your system names, and the key with them.

## Limits

| What | At most |
|---|---|
| Tasks in one call, and open tasks of one source | 1,000. More is not something a person can decide on |
| One `sync` | 8 MB |
| Changes of one source in 24 hours | 5,000. Sending the same again is no change, so ask as often as you like |
| New tasks and brain dumps of one source in 24 hours | 1,000, or what you gave the key with `--tasks-per-day`. A task that changes is not new |
| Calls of one source in a minute | 120 |
| Sources | 50 |
| Brain dumps in 24 hours | 40, of 100,000 characters. Adding to one counts too |

If `source_too_busy` surprises you, a clock or a counter is in one of your texts.

## Brain dumps and signals

**A brain dump** is a text as it came: what you dictated, or a page of notes. A read-only session
sorts it into ideas and looks into each. Nothing is started before you approve an idea.

`POST /v1/task_lake` with `{"title": "After the meeting", "text": "..."}` answers `201 {"dump": {...},
"duplicate": false}`, or `200` with `duplicate: true` for a text it already has.

One conversation is one brain dump. When your program saves more of the same one, send only the new words, with
`"continues": "BD-7"`, the `ref` of the first answer. They are added to it, its title stays, and all of it is sorted again;
ideas that you decided on stay. It must be one this source saved, with a key for the same repositories.

`GET /v1/task_lake/mine`
lists the last ones this key saved, how far each is, and in `last_saved_at` when words were last added. `POST /v1/task_lake/7/delete` with `{}` deletes
`BD-7`, if this source saved it, with the ideas in it that you have not decided on. Again: the same answer.
Only you can restore it, on the page.
[send_a_brain_dump.py](../examples/send_a_brain_dump.py) does this.

**A signal** tells scouts that watch a repository that something happened there: `POST /v1/scout_signals`
with `{"repo": "octo/demo", "kind": "deploy", "note": "Version 2 went live"}`. A scout that listens for
signals may look sooner. Without scouts it does nothing.

## Events and history out

A key of role `reader` can read what happened, for a dashboard, a message on your phone, or a copy of the
record. It can read **everything**, transcripts and prompts too, so give it only to a program of your
own.

A program that only needs to know how the work goes gets a key with `--can results`. It can make the
calls marked with a star and no other: no transcript, no diff, no trace. A job does hold the order it was
given, and a machine its folders and the accounts it is signed in to.

| Call | What it gives |
|---|---|
| `GET /v1/events?after=N&limit=M` | `{"events": [...], "last_seq": N}`: the whole trace in order. Send `last_seq` back as `after` |
| `GET /v1/events/stream?after=N` | The same as it happens, as server-sent events. The id of each is its number |
| `GET /v1/notifications` | What the bell shows, in words |
| `GET /v1/attention` | What failed and waits for you |
| `GET /v1/jobs`, `GET /v1/jobs/{id}` * | Jobs and where they stand |
| `GET /v1/run_outcomes` * | What each run came to. `head_sha` is its commit; `how` (`branch`, `pull_request` or `merge`) and `pr_url` say how that very commit went out, and are null until it did |
| `GET /v1/workers` * | Your machines: whether each is on and may work, its repositories, and how its sign-ins are |
| `GET /v1/decisions` | What you decided, and on what |
| `GET /v1/trajectory?ref=home-tasks:demo-1` | What a task came from, and everything that came of it |
| `GET /v1/sources`, `GET /v1/sources/tasks?closed=1` | Every source and every task |
| `GET /v1/sources/{id}/results` * | What each finished run of a source's tasks came to |

An event has `seq`, `ts`, `kind`, `summary` (a sentence), `actor`, `job_id`, `subject` and `detail`. Go
by `kind`; show `summary`. A program that sends you a message when something waits is twenty lines around
the first call.

## What will not change

For the calls and fields on this page, as long as their path begins with `/v1`:

- none is taken away, renamed or given another meaning, and no limit gets tighter;
- a field you may leave out stays one you may leave out;
- a new version may add calls, fields in answers, words in `what` and optional fields in a task. **Ignore
  what you do not know,** and your connector keeps working.

A change that would break this gets a new path, and the old one stays beside it for at least one released
version. Calls that are not on this page belong to Lightkeeper's own parts and may change with any
version.
