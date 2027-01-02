# Lightkeeper: how it works, and why

This describes Lightkeeper as it is. When you change the design, change this file in the same commit.
When the code and this file disagree, one of them is a mistake: find out which.

It explains and gives reasons. How to use Lightkeeper is in [getting started](docs/getting-started.md),
every setting in [settings](docs/settings.md), the contract for outside software in
[connections](docs/connections.md), and what is and is not safe in [SECURITY.md](SECURITY.md).

| Read this | To learn |
|---|---|
| [The idea, and the division](#the-idea-and-the-division) · [Words](#words) | What it is for, and what things are called |
| [The parts, and how they talk](#the-parts-and-how-they-talk) · [Folders](#folders) · [Machines](#machines) · [Settings](#settings) | How it is put together |
| [A job and its states](#a-job-and-its-states) · [Checks before and during a run](#checks-before-and-during-a-run) · [Results and delivery](#results-and-delivery) · [When something fails](#when-something-fails) | What happens to work |
| [The API](#the-api) · [API keys](#api-keys) · [Sources and connectors](#sources-and-connectors) | Every call, and who may make it |
| [Isolation, and the proof](#isolation-and-the-proof) · [The trace](#the-trace) | What holds an agent in, and what is kept |
| [The worker](#the-worker) · [Scouts](#scouts) · [Triage](#triage) · [Research, plans and checks](#research-plans-and-checks) · [Discussions](#discussions) · [Task Lake](#task-lake) · [Learnings](#learnings) · [Films](#films) | What runs |
| [Trash, bell and what needs you](#trash-bell-and-what-needs-you) · [The page](#the-page) | What you see and press |
| [What is not here yet](#what-is-not-here-yet) | Limits, and what nobody has tried |

## The idea, and the division

Lightkeeper is an autonomous agent management system. Its goal is to maintain codebase health and create a
system for self-healing software, distributed across multiple AI subscriptions and multiple developer
machines.

You approve a task. An agent works on it alone, in an isolated copy of the code. Another agent checks the
result. You read the diff and decide what becomes of it.

**The promise:** *Nothing an agent made is published until you accept it: no branch, no pull request, no
comment. Until then it stays on your own machines.*

Two things come before convenience, speed and features. If a change would weaken either, do not make it.

- **Enforced security.** What an agent may read, write, reach and run is enforced by the system. It never
  rests on an agent behaving well, or on a sentence in a prompt.
- **Traceability.** Every task, decision, run and result is written down as it happens, and cannot be
  rewritten afterwards. You can always see what was done, by whom, and on what grounds.

From these follow the rest:

- Each run is alone. It works in its own copy, sees no other run, and has no credentials that could
  publish.
- You decide twice: what may start, and what may land. A program can propose. Triage, if you turn it on,
  can start small work for you. Nothing but you can accept a result.
- It does coding work: work whose result is a change to a repository, and the reading and planning around
  it.

<!-- division -->
**What Lightkeeper can do is public. One person's own instance of it is private.**

The test for any change: if a stranger installed this on their own machine, would they need exactly this?
If they would need it with their own value, the code belongs here and the value in their settings.
If they would never need it, it does not belong here.

| Place | Holds |
|---|---|
| This repository, public | Code, general defaults and prompts, docs, tests with invented data |
| Your settings folder, yours | Your machines, folders, repositories, schedules, rules, and your own connectors |
| Your state folder, in no repository ever | API keys, logins, the database, the trace, transcripts, logs |

You may keep your own things in a private copy of this repository, in `private/`, which is then your settings folder. A
settings folder of its own works as well. The public repository never holds a `private/` folder.
<!-- /division -->

The rule, with examples and the check that enforces it, is in [public and
private](docs/public-and-private.md).

**A private copy.** A person may keep their own things in a private copy of this repository: the whole public
repository at its root, file for file, and one folder `private/`, which is also the settings folder. Shared
code is changed in the public repository and merged into the copy. Nothing is merged or pushed the other way.
The public repository never holds `private/`. One check serves both. It knows a private copy by a tracked
marker, `private/private-copy.json`, which names the one address the copy may be pushed to; in doubt it
checks as for the public. Running from a copy of the code is unchanged: `private/` is not part of it, is not
sent to a joined machine, and does not count in the code's hash. The worker takes no clone of a private copy as
a project, also not one that holds no settings in use: a repository with the marker on any of its refs is
refused. In a private copy `tools/boundary.py install` writes the hooks into `.git/`, with a copy of the check,
so that checking out a branch without them cannot switch the check off; a person's own
`private/hooks/pre-commit` runs after it. The address a copy may go to is read from the checked out marker or
the person's own branches, never from a branch that was only fetched.

| Decision | Why |
|---|---|
| One folder, and nothing outside it differs. | Updates and others' contributions then merge without a clash. |
| The marker is tracked and names an address. | What counts as a private copy is then written down, goes along to every clone, and cannot be guessed wrong from a folder that somebody made. |
| Under `private/`, only keys, logins, state, databases and logs are refused. | It is one person's. Outside it the check stays as strict as for the public, so that shared code can go back. |
| Every push from a copy goes to the marker's address. | A push takes the history along, whatever the last commit holds. |

The lighthouse is a theme. A few things on the page have names from it, such as the Lantern Room. No rule
and no part depends on it.

| Decision | Why |
|---|---|
| Security and the trace outrank every feature. | An agent that nobody watches is only useful when you can trust what it could not do, and see what it did. |
| You accept a result before it is published, not after. | A pushed branch is already published. It can start CI, and others can see it. |
| One way in for work, whoever proposes it. | The rules then hold for all of it. A side door would need its own. |

## Words

One word for one thing, in the code, on the page and in the docs.

| Word | Meaning |
|---|---|
| **Host** | The machine that holds the queue and the record. There is one. |
| **Joined machine** | Another machine of yours that works for the host. |
| **Task** | A piece of work that somebody or something proposed. It is text. Nothing runs yet. |
| **Job** | One order in the queue, with an id such as `jb_0123456789ab`. |
| **Run** | A machine working on a job. |
| **Attempt** | A run from the beginning. Running a job again makes a new one. The first is 1. |
| **Round** | One turn within an attempt. Sending work back starts the next. The first is 0. |
| **Result** | What a round made: one commit, kept on the machine that made it. |
| **Accept** | Say yes to one exact commit, and which way it goes: a branch, a pull request, or a merge. |
| **Delivery** | The machine that has the accepted result taking it out. |
| **Source** | Software outside Lightkeeper that sends tasks, with a key of its own. |
| **Connector** | The program that speaks for a source. |
| **Scout** | An agent of Lightkeeper that reads your projects and proposes tasks. It is not a source. |
| **Triage** | A model that judges tasks waiting for you. Off until you turn it on. |
| **Plan** | What research found, in blocks. Each block you approve becomes a job. |
| **Learning** | A short rule that an agent proposes to remember. It waits for you to read. No session is given it. |
| **Trace** | The list of everything that happened. Rows are added, never changed. |
| **Ref** | The name of one thing: a job by its id, anything else as `<where>:<its own ref>`, such as `home-tasks:demo-1`, `scouts:SC-3`, `task-lake:VI-12`. |
| **API key** | What a program shows the service to say who it is. In the code: `keys`. |

In code, data and events the person is `owner`. In text it is "you" or "the owner".

| Decision | Why |
|---|---|
| "Source" means only outside software. | It once meant three things, and people gave the wrong one a key. |
| Keys, not tokens. | "Token" is already what models are paid by. |

## The parts, and how they talk

```
  your browser ──► page server (ui/) ──┐
                                       │ HTTP, Unix socket
  worker (worker/), on each machine ───┼──────────────► queue service (queue_service/) ──► SQLite, transcripts
                                       │                        │
  lightkeeper (lightkeeper/control/) ──┘                        └──► gh: merge or close a pull request
  your other software ── HTTP, 127.0.0.1:8747 ──► queue service
```

| Part | What it does | Written in |
|---|---|---|
| **Queue service** | Holds jobs, tasks, results and the trace. Decides who may do what. Merges and closes pull requests. Runs on the host only. | Python |
| **Worker** | Takes work, runs agents in isolation, keeps results, delivers what was accepted. One on each machine. | Python |
| **Page** | Shows everything, and is the only place where you approve and accept. Triage and the research proposer are two small processes beside it, which run only when switched on. | Node, and plain web files |
| **Command** | `lightkeeper` sets machines up, starts and watches the parts, connects machines, manages keys, adds jobs. | Python |

- The four parts talk only through the HTTP API. None imports another's code. They share two small
  packages, `lightkeeper/common` (paths, private files, addresses) and `lightkeeper/settings`.
  `tests/test_parts_stay_apart.py` holds them to that.
- The service calls nobody but GitHub, through `gh`. Workers, connectors and the page always ask it.
- The Python is standard library only and runs on 3.9. The page has no build step and no packages. The
  desktop app is an optional shell around the same page, and needs Electron.

**Addresses.** The service listens on a Unix socket in the state folder, for Lightkeeper's own parts and
for other machines, and on `127.0.0.1:8747` for your other software. `service.port` changes the port, and
`null` opens none. The page is on `127.0.0.1:8748`. There is no setting for an address, and a client
refuses any address that is not a Unix socket or this machine itself. So no mistake can put either on a
network.

**Versions.** Lightkeeper has one version number, in `VERSION`, for all parts. The level says what an
update does to you: major when something that worked stops until you act, minor when there is something
new to do or see, patch for any other change to what runs. `tools/version.py` keeps it. Programs do not
compare this number. They compare the hash of the code (see [Machines](#machines)).

| Decision | Why |
|---|---|
| The service is the only thing that decides. | A rule that lives in one place cannot be skipped by a part that forgot it. |
| Parts talk over HTTP and share no code. | Each can be replaced, and each can be tested with a stand-in for the others. |
| A Unix socket for our own parts, a port only for others. | On a shared computer any account can connect to a port, or listen on it while the service is down and collect keys. |
| Standard library only. | Nothing to install, and nobody else's update can change what guards your machine. |
| SQLite. | One file, one writer, real transactions. There is one host, so nothing more is needed. |

## Folders

Everything of Lightkeeper's on a machine is in one folder: `~/.lightkeeper`, or what `LIGHTKEEPER_HOME`
names. `lightkeeper/common/paths.py` is the only place that writes its layout down, and `home.js` is the
same list for the page.

| Folder | Holds |
|---|---|
| `settings/` | Your settings, unless you keep them elsewhere. |
| `state/` | Keys, the database, transcripts, logs, the kept results. Never readable by an agent. |
| `state/keys/` | One file for each key, mode `0600`, with one line `LIGHTKEEPER_KEY=lk_...`. Keys you made for other software are in `issued/`. |
| `state/service/` | On the host: the database, transcripts, live output, the socket `queue.sock`, a lock. |
| `state/worker/` | This machine's file, its isolation proof, the outbox, and a private folder for each run. |
| `state/page/` | The page's own socket, the list of requests it refused, what the two passes keep. |
| `state/logs/` | `service.log`, `page.log`, `worker.log` and the passes. Each starts over when full, with one earlier file. |
| `work/repos/` | The worker's own clones. |
| `work/worktrees/` | The copy each run works in. |
| `code/<hash>/` | One copy for each version of Lightkeeper. The parts run from here. |

Files in `state/` are readable only by you, and are written so that a crash never leaves half of one. A
lock lets only one service, one worker and one `lightkeeper up` run in a folder.

| Decision | Why |
|---|---|
| One folder for everything. | One entry closes all of it to agents, and one deletion removes it. |
| `work/` is beside `state/`, not in it. | `state/` is closed to agents. A run could not open its own copy in there. |
| The parts run from `code/<hash>/`, never from your checkout. | The hook that guards a run is read from disk at each tool call. A `git pull` would change the rules in the middle of a run. |

## Machines

One machine is the **host**. With only one, that is all you need. `lightkeeper init FOLDER` makes it: a
name, the folder your code is in, its keys. `lightkeeper up` then starts the service, the page, a worker,
and the two passes while they are switched on. It runs until Ctrl-C, watches its parts, and starts again
what ended, waiting a little longer each time. `autostart on` does this at your login, through launchd or
systemd.

**More machines** connect over ssh, in one of two ways:

| | A machine joins | The host adds one |
|---|---|---|
| Command | `lightkeeper join HOST --dir FOLDER`, on that machine | `lightkeeper machine add NAME --ssh HOST --dir FOLDER`, on the host |
| For | A computer you sit at | A server |
| Who holds the ssh connection | The joined machine: `ssh -L` | The host: `ssh -R` |
| What it runs | A worker, and a page unless you say `--no-page` | A worker only |
| Its keys | A worker key, and for a page the keys of a page, the deciding one included | A worker key only |
| Undo | `lightkeeper leave` | `lightkeeper machine remove NAME` |

Both forward the host's Unix socket and nothing else. On the other machine it appears as
`state/queue.sock`.

- **ssh is yours.** User, port, key and jump host come from your ssh configuration. Lightkeeper adds what
  must hold whatever that says: it never asks a question, never accepts an unknown host key, and lends
  neither your ssh agent nor your display. `ssh_check` in the settings names a command to run first, for
  a host behind a gateway.
- **Nothing needs installing there** but git, Python and Claude Code. The programs that prepare a machine
  are sent over ssh's standard input, with their arguments as data, never as a part of a command line. A
  key travels the same way.
- **Who a machine is** comes from `state/identity.json`, written by `init` or `join`, and not from the
  settings. An added machine has no such file: `state/owner` says which installation may use the folder.
  The service takes a machine's name from its key, never from a request.
- **The host decides the version.** A joined machine fetches the code that the host runs, by its hash,
  and runs that. An added one is given it. A worker that is to be replaced takes nothing new, finishes,
  and then changes over.
- **The host being off** stops new work, approvals and acceptance. Runs under way go on. Their events and
  reports wait on the machine and are sent later.
- **A key you took away stays away.** A machine whose key was revoked never makes itself another.
- **Removing a machine** ends its keys, stops its worker and takes it off the list. It is refused while
  the machine holds a result that is nowhere else, also one you sent back, unless you say `--anyway`.

**Which machine gets a job.** A job names a repository, not a machine. A machine can take it when it has
the repository in one of its code folders, has proved its isolation, and has room. When several can, the
one you prefer for that repository goes first (`POST /v1/workers/preferred`), then the order in
`machine_order`, then whoever asks. A machine that is off, full or blocked is passed over. A job can be
pinned to one machine, and later rounds always go to the one that has the work.

| Decision | Why |
|---|---|
| One host, chosen by you. | A task must be handed out once and the trace must have one order. Machines that are apart cannot agree on either. [Backlog](docs/backlog.md) says what doing without one would take. |
| ssh, and no listener on a network. | You already have it, it is already guarded, and nothing new is exposed. |
| An added machine never holds a deciding key. | It is often a server that nobody sits at. Whoever breaks into it can spoil its own work and approve nothing. |
| The name is not a setting. | One settings folder may be cloned on every machine, and a name in it would be wrong on all but one. |
| Machines compare the hash of the code, not the version number. | A service and a worker of different code do not understand each other, whether or not anyone raised the number. |
| Preferring a machine is not pinning. | A laptop that is closed must not hold the work up. |

## Settings

You need no settings file. When you want one, it is `settings.json` in a folder of your own, which you
may keep in a private repository, or `private/` of a [private copy](#the-idea-and-the-division). [docs/settings.md](docs/settings.md) lists every key. It is made from
`lightkeeper/settings/schema.json`, which is where keys are defined.

**Finding the folder.** `--settings`, then `LIGHTKEEPER_SETTINGS`, then the line in
`state/settings-folder`, then `settings/`. When you named a folder and there is no file in it, nothing
starts.

**Reading it.** The whole file is checked and every mistake is said at once. An unknown name is refused.
So is a file others can change, anything that looks like a key, and a text file that lies outside the
folder.

**What may tighten and what may loosen.** Every setting has a rule for how it meets the app's own value:

| Rule | Examples |
|---|---|
| Takes the place of the default | Ports, models, times, `verified_runs.repos` |
| Only adds to the app's list | `isolation.deny_read`, `block_commands`, `secret_names`, `ci_paths` |
| Only takes away from the app's list | `isolation.allow_domains`, `sandbox_tools`, `triage.sizes` |
| Can only be raised | `triage.min_confidence` |
| Comes after the app's own text | `prompts.*`, `triage.rules` |

There is no setting that opens a file, a host, a command or a tool to agents. After the settings are laid
on, a second check compares the outcome with what the app ships. It shares no code, no schema and no rule
with the first. When anything came out looser, no agent runs.

**Several machines.** Workers get the settings that all machines work by from the service (`GET
/v1/settings/worker`). What names a folder, a program or a command of one machine is never in that
answer, and a worker refuses an answer that has one. A joined machine lays its own file on as well, but
only for what agents may not do, where the strictest of the three wins, and for what a run may cost
(`limits.run_dollars`), which it can only lower.

**When it counts.** `up` looks at the file every second. What a change concerns starts again: the
service, the page or a pass at once, a worker once it has finished what it does. A session under way
keeps the rules it began with. A file with a mistake changes nothing: everything goes on as before, and
the page says so.

**What each text reaches.** `owner.direction` reaches scouts only. `owner.about` reaches discussions,
films and Task Lake. `prompts.coding.append` reaches agents that write code, so nothing private belongs
in it: they may repeat it in a result.

| Decision | Why |
|---|---|
| Settings can only make isolation stricter. | Otherwise a file, or a slip in one, could undo what the app promises. |
| Two separate checks of strictness. | A wrong line in the schema or a bug in the merging must not be enough to loosen a run. |
| The service never sends a command, a program or a folder. | A setup command runs outside the sandbox. A service that could send one would be a shell on every machine. |
| Settings that cannot be read stop the part that needs them. | Going on without them would quietly drop limits you set. |
| The trace names the keys that are set, never a value. | A direction or a folder's name can be private, and more programs than yours read the trace. |

## A job and its states

You approve before an agent works, and you accept before anything is published. Between the two the agent
is alone.

```
 held ──release──► queued ──claim──► claimed ──start──► running ──result──► in_review
                     ▲                  │ lease out        │ failed             │
                     └──────────────────┘                  ▼                    │
                                                         failed                 │
 in_review ──accept──► delivering ──► delivered                       (a branch in your own repository)
                                  ──► pr_open ──merge──► merging ──► merged
```

| State | Meaning | Goes on when |
|---|---|---|
| `held` | It waits for you, or for a person to look at what a check found | You release it. Triage may, when you let it |
| `queued` | It may start | A machine that can do it asks |
| `claimed` | A machine has it and is making the copy | It starts. If the machine goes silent, the job goes back |
| `running` | An agent works | It reports |
| `in_review` | A result waits for you. It is only on the machine that made it | You accept, send back or reject |
| `delivering` | You accepted. That machine is to take it out | It reports. You can take your yes back until it begins |
| `delivered` | The branch is in your own repository. Final | |
| `pr_open` | A pull request shows exactly this commit | You merge, send back or reject |
| `merging`, `merged` | GitHub is asked to merge; it did. `merged` is final | |
| `changes_requested` | You sent it back with a note | The same machine takes the next round |
| `rejected`, `failed`, `cancelled` | It ended without landing | You run it again, as a new attempt |

Research, checks and repairs are jobs too, and end in states of their own. Research: `reported` (a plan
waits), `planned` (you approved it) or `declined`. A check of a plan: `checked`. A repair of merges:
`handled`. A checked run can also stop at `parked`, `partial` or `disposition_pending`, and end as
`archived` (see [Checks before and during a run](#checks-before-and-during-a-run)).

What else moves a job:

- **Send back** (`in_review`, `pr_open`) starts another round with your note, in the same copy, on the
  same machine.
- **Reject** closes an open pull request. **Requeue** starts over: a new attempt from the base, with
  nothing of the old one. When the service stops before the pull request is closed, it is closed at the
  next start, for up to 7 days (`close_again_days`). The trace says what became of it either way.
- **Cancel** stops a run. In a later round it stops only that round: the result before it stays.
- **Saved on hold.** A coding job made with `manual_release` is released by your press and by nothing else:
  triage is told `manual_release_required`.
- **One job for a ticket.** A ref such as `tracker:DEMO-12` that no source or module holds is refused
  (`task_already_sent`) while another job for it has not failed, been rejected or cancelled, or been a plan
  you approved or declined. The runs of one plan do not count against each other. A job of any ref is not
  run again, or restored from the Trash, beside a newer one that has it. Other text in `task_ref` is free.
  Research takes `ticket_refs`, never a `task_ref`.
- A claim lasts 60 seconds and is renewed every 30. A `claimed` job whose claim runs out goes back. A
  `running` one stays with its machine and shows as stalled, because the work is on that machine's disk.
- **What GitHub answers** counts only for the job it was asked about. When you reject the job, send it back
  or merge it while GitHub is asked, that stands, and the answer is not written.

**The fields of a job**, as the API gives them:

| Field | Meaning |
|---|---|
| `id`, `title`, `prompt`, `repo`, `base_branch` | The order. `base_branch` null is the repository's default branch. |
| `kind` | `code`, `research`, `check` or `fix`. The last two are made by the service only. |
| `task_ref`, `source`, `source_keys` | The task it came from, the name of the key that added it, and the exact text of each task it was approved for, as a digest. |
| `origin` | `{channel, dump, idea}` for a job from a brain dump, else null. |
| `premise`, `required_checks` | Where its author saw the problem, and what must hold in the end. |
| `ticket_refs`, `context_refs`, `prerequisite_refs`, `note_paths`, `watch_id`, `input_key` | For research: see [Research, plans and checks](#research-plans-and-checks). |
| `parent_job`, `block`, `targets`, `fix_job` | The plan and block it came from; what a check or a repair works on; the live repair that has this job's pull request. |
| `status`, `stalled`, `note`, `feedback` | Where it is, why it last failed or was rejected, and your latest note. |
| `machine`, `pin_machine`, `lease_until`, `attempt`, `round`, `session_id` | Who has it, and which turn it is. |
| `branch`, `head_sha`, `base_sha`, `change` | `lightkeeper/<id>-<attempt>`, the result, what it is built on, and its size. |
| `how`, `delivered_sha`, `pr_url`, `head_repo`, `finishes`, `can_deliver` | How it was accepted, what went out, where, the tasks you ticked for the way it is going, and which ways are possible now. |
| `graph_version`, `execution`, `preflight`, `recovery` | How it is checked, where the steps are, what the check before the run said, and what is tried again. |
| `created_at`, `released_at`, `started_at`, `updated_at` | Seconds since 1970, like every time in the API. |

| Decision | Why |
|---|---|
| The gate is the service's, and a waiting job can never be claimed. | A worker that is wrong or broken still cannot start what you did not approve. |
| `in_review` and `pr_open` are two states. | One is only on your machine, the other is on GitHub. The page must never blur that. |
| Feedback goes to the same machine and the same copy. | That is where the work and the conversation are. |
| A ticket nothing here holds has one job at a time. | Two agents would do the same work and open two pull requests. |
| Running again starts from the base, never from the old attempt. | A clean start is the point. The old one stays on record. |
| A lost lease does not move a job that was running. | Another machine would start the same work a second time. |

## Checks before and during a run

A coding job is checked before an agent may write, and again before you are asked. Checks are read by the
service, and it alone picks the next step. They never replace your decision.

**The text of the order.** When a job is added and again before it is handed out, code looks for four
things in its text: CI configuration, deployment, secrets or credentials, and installs or downloads. Such
an order is held, with the reason. You may let it go on.

**The premise.** Whoever wrote a task may have quoted the lines that show the problem: up to four places,
each a path, a line, the words and what they show. The worker compares them with today's code, by git
alone, before it asks a model:

| State | Found | What the agent is told |
|---|---|---|
| `unchanged` | The files are the same | Read these places and confirm |
| `present` | Files changed, the words are still there | The same, at the new lines |
| `changed` | Some of it is gone | Perhaps already fixed: here are the commits |
| `unsupported` | The words were never there | Nothing: the quotes are dropped |

It says where to look. It never says that the problem still exists.

**The check before a run.** A small read-only session looks at the exact base commit and says whether the
work is still needed and can be done. It is given the order and may only read, find and search. A finding
needs a quote, and the worker looks each quote up. A blocker with a quote, a premise that is wrong, or
work already done holds the job for you. Something uncertain goes on when the run has steps, because
those look again; otherwise it waits for you. A check that could not be done is tried again after 1, 10
and 30 minutes, and then the job is held. A passing failure of the service, or an answer that a session which
was refused nothing did not finish giving, is such a case. A sign-in that ended or a refusal is not. To release a held job you name the finding you have read
(`preflight_digest`), so your yes is to that finding and not to a later one. Triage can never do it.

The check is also given the repository's open pull requests and those merged lately: number, title, state and
base branch, as data, never as proof. A change that waits in one of them is not yet in the code. They are read with
`gh` on the worker; on a machine without it, and for a repository that is not on GitHub, the check goes on without.

**A check of a waiting task.** With nothing else to do, a worker may be given a task that waits for you and is no
job yet, and runs the same check on it, holding one of its places. Nothing is started on the task and no result is
made. The service offers one only where the settings let triage look, within its daily number
(`triage.checks_per_day`), so with triage off, as shipped, none is offered. A machine that is not ready asks for none.

**A run in steps.** `verified_runs.repos` names the repositories whose coding jobs are done in steps. It
ships as all of them. Each step is a session of its own that knows only what the service hands on:

```
 understand ──► cross-check ──► implement ──► verify ──► finalize ──► learn ──► a result for you
      ▲              │               ▲           │           │
      └── once, if they disagree     ├── repair ─┘           │
                                     └── a CI check failed ──┘

 a run that ends earlier (parked, partial, nothing to do) passes learn too, with that ending
```

Implement runs at most three times in an attempt, whatever sent the run back.

1. **Understand** (reads only) says whether the problem is there, and writes the order: cause, approach,
   scope, risks and what will prove it.
2. **Cross-check** (reads only) tries to prove both wrong.
3. **Implement** writes the code, to that order, which can no longer change.
4. **Verify** works in a fresh copy of the finished commit. It is told that earlier claims are not
   evidence. It runs the checks and says of each whether it holds, and how it knows.

5. **Finalize** works in another fresh copy of the verified commit, and nothing it changes there is kept.
   It runs what the repository's CI would run, accounts for what the run left open, and names other open
   tasks that the change also resolves.
6. **Learn** (reads only) is given the record of the whole run and proposes [learnings](#learnings). It comes
   after the run's ending is decided and cannot change it.

A repair goes on from the candidate that is there. When only proof was missing it runs the checks on that commit
again, with no empty commit. What earlier attempts of an automatic retry spent, in money and time, counts against
the retry's limits, and so does the setup command. A step that gives no usable answer fails as missing evidence,
and what its steps cost is reported with the failure.

The service picks the next step from the answers. If the first two agree that there is nothing to do, the
job ends there, for you. If they disagree twice, it is `parked`: the task stays open and you see both
answers. When something could be done and something not, it is `partial`. All attempts at a job may together
cost 10 dollars (`limits.run_dollars`) and take two hours, counted between steps: no further step starts after
that. An answer that ends the run is kept, also when it crossed the limit.

A step fails when its session gives no whole answer. A refused tool call does not fail it: the call did
not happen, it is in the trace, and the agent may have done the work another way. No kind of refusal ends
a run. What an agent could do harm with is looked at in what it made: a changed CI file, a changed git
folder or words from your notes give no result, whatever was refused before.

**Unfinished is not yet partial.** In a run of version 2 or later:

- Implement that leaves work over, names nothing that stands in its way and made a commit is run again on
  that commit, once or twice more: three codings at most, the repairs after a verify included.
- A verify that could not decide a check, or that shows no command which succeeded, is followed by one fresh
  verify of the same commit. What it lacked is written down. When the second proves nothing either, the run
  is `partial`.

**What the last step must show.** Code holds its answer against the run, not the session's word:

- **CI.** The worker reads which files of the commit tell a CI service what to run (`finalize_ci_files`). Each
  must be answered for. A check counts as passed only when the sealed transcript holds a successful run of
  exactly that command and the copy's tracked files were still the commit's. A check that needs a secret, a
  service or another system is `not_run`, with the reason, and is shown as such. A failed check sends the run
  back to implement, within its three codings; after them it is `partial`.
- **No CI.** Without a CI file nothing tests the commit later, so the session runs the project's own tests here. One
  that was not run, or no word on them at all, leaves the work unfinished. A project without tests says so.
- **Before merging.** An action that an agent marked `blocks_merge` is settled only by a command that the transcript
  shows to have worked, or that fails in the same way on the base. Then it no longer holds the merge. `owner` is for what
  no agent may have: a secret, a permission, a live system, a CI file. That is handed to you and holds the merge.
- **Already broken.** Before that, a second session runs each failed command on the base commit, in a copy of
  its own and in the same sandbox. It is `failed_before` only when its sealed transcript shows exactly that
  command failing there, it changed no tracked file, and it says nothing that fails on the new commit passes on
  the base. Then it neither sends the run back nor holds anything up, the result says it was broken already,
  and one follow-up proposes to fix it. When that cannot be shown, the check is `failed`. The second session
  counts against the run's money and time. CI on GitHub runs only once you have
  accepted and a pull request is open, and merging waits for it as before.
- **Open points.** The service collects what every step left open: the remaining work, blockers, follow-ups,
  risks and actions of each implement, the criteria the last verify did not find met, and missing evidence.
  Each must be `done`, `not_needed` with a reason, or covered by a proposed follow-up. A sealed report carries
  this list however the run ended, and a result's list of what is left says when it was cut.
- **Follow-ups.** At most `graph.follow_ups_max`, none that repeats a task already listed or in hand. Each
  becomes a task of the source `followups`, which the service keeps itself, when the result is made. It waits
  for your yes like any task, names the job it came from, and triage cannot be let start it.
- **Related tasks.** The session is given up to `graph.open_tasks_max` other open tasks of the repository, as
  data. One it names as wholly resolved, with its evidence, is shown where you accept, unticked. Accepting
  closes it only when you ticked it, and only if its text is still the one that was read.

**Finished means ready to merge.** An account with holes is asked for once more. When something that has to come before
a merge is still open, the run goes back to implement, within its three codings, and after them it is `partial`: it is
never handed to you as finished with a test left to run. Other holes are shown. When the session gives no answer, or
no budget is left for it, the verified result is kept, but it cannot be merged until you send it back for these checks. A
machine that was cut off while this step ran, or before it handed in, keeps its attempt for as long as a run may take
(`graph.max_seconds`), so that it can hand in what it verified when it is back; a run is not given up as lost
before that. A job that was cancelled, started again or given up takes no report, here as anywhere.

**The review packet.** At the end the service puts together what you decide on: the commit, what was
tested on which base, each check with its evidence, the CI checks and whether each ran, what became of the
open points, the tasks you may tick, what is left for you, and what blocks accepting. It
has a digest. Accepting names that digest, so you accept what you read. When a task changed after you
approved it, that is a blocker which reading the new text and naming its version lifts.

**The look back.** With `learnings.collect` on, every coding run in steps ends with one more session, however
it ends. It may only read, find and search, in a copy of the candidate, or of the base commit when there is
none. It is given the order, each step's answer, the repairs, the criteria and CI checks that failed or were not
decided, what was left open, how long each step took, and what the run's steps already proposed. It answers with
at most three learnings, most often none, which are sent like any other with the step `learn`. They are not in
the result, a commit, a pull request, the trace or another session's prompt, and its answer is not kept with the
run's answers. Its transcript is kept like every step's. A learning counts by the run, so what two steps of one
run say is counted once.

The service puts the step in front of an ending it has already decided: ready, parked, partial or nothing to do.
The step passes that ending on, and code reads nothing of its answer. A session that fails, is refused, runs out
of its time (5 minutes) or money (half a dollar), answers nonsense or is cut off by a restart leaves a note
of why in the step, and the ending stands. So does a receipt the service will not take: the worker hands in the
ending without it. A machine that was cut off during this step keeps its attempt, as during finalize. No session
starts once the run has used its money or time. A machine says with each step it hands on that it looks back,
so with learnings off there is no step.

A run that **failed** has no step for it. The worker looks back once the failure is reported, when the kind of
failure leaves a login and a copy to read (`learn_after_failures`): a step with no usable answer or no answer in
time, a setup that failed, a moved base and the like. Not after a usage limit, a login that ended, Claude not
answering, a machine that has not proved its isolation, a tampered git folder, a lost machine or a cancel. It
is best effort: a restart drops it. It keeps its transcript, and the trace says what it cost, which is not
added to the run's cost, already reported.

**A repository outside `verified_runs`** gets one session that does the work, and you judge the result
yourself.

| Decision | Why |
|---|---|
| Whether the work is needed is asked before any code is written. | Tasks wait for days, and other work lands meanwhile. Some turn out to be done. |
| A fresh session checks each step. | An agent that agrees with itself is no check. |
| The service routes, by code. | A session cannot decide to skip its own examination. |
| The commands a step really ran are kept beside its answer. | "The tests pass" is a claim until you can see the call that ran them. |
| A check that failed is not a verdict. | It says something about a network or a limit, nothing about the work. |
| A job keeps the version of the steps it was made with. Run again puts a job from before the steps through them. | An update must not change the rules in the middle of a job. A new attempt is not the middle. |
| Work with a check left to run is not finished. | Otherwise every merge starts with your doing what the agent left. |
| A follow-up is a proposal, never a job. | What an agent noticed must not become work that nobody asked for. |
| The look back comes after the ending, not before it. | Failed and partial runs teach most, and none may end differently because somebody looked back. |

## Results and delivery

A finished round leaves one commit on the machine that made it. You see its diff on the page. Nothing has
been published.

**Making it.** The worker, not the agent, makes the result. It commits what was left, then writes one new
commit whose parent is the base, and also the last delivered commit if there is one. The agent's own
commits and messages stay behind. There is no result when:

- a file of a CI service was changed (`.github/`, `.gitlab-ci.yml` and the like, plus your
  `isolation.ci_paths`);
- it holds eight words in a row from your notes that were not in the repository or the order before;
- nothing changed.

The commit is kept as a git bundle in the run's private folder, which no session can open. Everything
shown or delivered is taken from there. Only then does the service get the description of it and the
diff.

**Showing it.** Files that can run or steer a tool by themselves, such as `.vscode/` or git hooks, are
marked. They are not refused. A diff that was cut says so. All of it is text from an agent's work and is
shown as text.

**Accepting it.** You name the commit and one of three ways:

| Way | What happens | Offered when |
|---|---|---|
| `branch` | The commit is put into your own folder of the repository, as the branch `lightkeeper/<job>-<attempt>`. Your files, your current branch and your hooks are untouched. | Always |
| `pull_request` | That one commit goes to GitHub, never by force, and a pull request is opened. In a later round the pull request gets the new commit and one comment. | The repository is on GitHub and `gh` is signed in there |
| `merge` | The same, and the service then merges it. | `gh` is signed in on the host too |

The machine that has the result asks for accepted work every 3 seconds, on a thread of its own. It needs
no free place, no Claude login and no proof for this. It checks everything again, delivers, and reports.
Doing the same delivery twice finds what is already there. Until it has begun you can take your yes back.
When it fails, the job goes back to where it was, with a reason on the page.

**What is wrong is said before a merge.** A concern is a check of the pull request that failed or is still
running, checks that GitHub would not tell, or a run that was not checked in steps and said itself that it
finished only part, was stopped, or that something has to be done first. It does not forbid the merge, it
asks for a reason: `merge_anyway: {reason, seen}`, one line, with the keys of the concerns you saw
(`GET /v1/jobs/{id}/merge_concerns`). Without it, or when something new is wrong since you looked, the press
is refused (`merge_needs_reason`). The reason and what was wrong are in the trace.

- **Merge** on an open pull request asks about the checks and the run.
- **Accept and merge** asks about the run only, because there is no pull request yet. When it is open, the
  service reads the checks before it merges by itself. When they only have to finish, the merge
  [waits for them](#a-merge-waits-for-its-checks). When one failed, or they cannot be read, it does
  not merge: the job stays in `pr_open` with the reason as its note. Press Merge, with a reason. What you ticked
  still counts for that press. A check that only needs your reason is never given to a
  session. A required check that failed is another matter: GitHub would refuse it even with a reason, so it is
  [put right by itself](#a-merge-that-fails-is-put-right).
- GitHub lists the checks of a new commit a little after it gets it, so the service waits
  `merge_concerns.settle_seconds` before it reads them. A check listed later than that cannot be seen. For a
  check that must pass whatever happens, protect the branch on GitHub.

**Merging.** A merge names the exact commit. The service checks that the pull request is on the job's own
branch, of the same repository or of the fork you set, at that commit, into the expected base. It merges
by `service.merge_method` (squash as shipped). It deletes the branch afterwards, except that of a checked
run. When only GitHub's checks are still running, the job [waits for them](#a-merge-waits-for-its-checks) in `pr_open`. When the pull
request goes into another branch than expected, you can accept that branch by naming it, unless a session is
already moving it. When GitHub still shows an earlier result of the same job, it is behind: nothing is merged, the job
keeps the commit you accepted, and you press Merge again in a moment. A checked run is
merged only while the base is the very commit it was tested on. When the base has moved, it starts over from
the base as it is now and is checked again.

A merge that was cut off between your press and its result, by an error here, does not stay in `merging`: after a
minute, once nothing is at work on it, GitHub is asked what became of it, as at a restart. It is recorded as
merged or as failed, and nothing is merged then.

**What finishes a task.** The tasks you tick are finished as soon as the work is out: when the branch is
made, when the pull request is open, or with the merge. Work that was not checked in steps also finishes,
once merged, every task it was made for, unless you say otherwise. A task that has changed since the work
was approved is left out, and so is one that changes between your press and the merge: it asks for
something else now, and stays open. The page says so and does not tick it. You can still tick it, and
your answer names the version you read (`changed_tasks_seen`). The source is told, and closes them on its
side. Rejecting a pull request afterwards does not open a task again that was already told as
finished. A task the job was not made for, that its last step found the work to resolve too, is never ticked
for you: it is finished only when you tick it.

**Starting over keeps the old text.** A new attempt of a failed, rejected or cancelled job works from what
you approved. When its task says something else now, the page tells you so before you press.

**A merge that cannot work is known before the press.** While `gh` is signed in on the host, the service
reads open pull requests by itself: up to 20 every five minutes, the one asked about longest ago first, and soon
after something changed, but never more often than once a minute (`pull_request_look`). A **look** is one read of
a pull request: its state, commit and branch, whether it conflicts, what its reviewers said and its checks. It
only reads. A branch's rules are asked for only when GitHub blocks a merge. Without a signed-in `gh` nothing is
asked, and a look older than an hour is dropped, so that an old answer does not pass for the present one. A
repository without GitHub has no pull request and is never looked at.

A **stop** is something a look found that a merge cannot get past: closed, new commits, a conflict, another base
branch, a branch that GitHub says is behind and must be brought up to date, for checked work a base that moved, changes requested by a required review, a required check that failed
or never ran, a required review nobody gave, a draft, or a block GitHub does not explain. The latest look is kept
(`pull_request_looks`): it is a copy of what GitHub said, never the record, which is the trace. A job with a stop
is under *Needs attention*, on that page and on Review & merge, says what stops it, offers what deals with it in
place of Merge, and is left out of a batch. Required checks that are still running are shown and are not on the
list. **Merge** looks again first and refuses a stop that GitHub itself would refuse, in the same words, as a
recorded `job.merge_failed`. A look that cannot be made does not stop a merge: GitHub still judges it. When
GitHub has not answered for half an hour, that is one item under *Needs attention*.

Nothing is merged or pushed without a press for that very commit, and a stop alone starts nothing: only one that is in the way of a
merge you asked for is acted on [by itself](#a-merge-that-fails-is-put-right). Without that, you can give a session
a conflict, a branch behind, requested changes, a failed required check or another base, with no failed merge
first. Checked work whose result can no longer be merged (a conflict, a branch behind or a moved base, commits
nobody verified) is offered **Run
again**: that closes its pull request and starts the job over from the base branch as it is now, and it asks
twice. The words and buttons of an item name only presses that are there.

**Closing a pull request deletes only the job's own work.** When its branch has a commit that no result of the job
made, **Run again**, **Reject** and **Cancel** close the pull request and leave the branch on GitHub.

**A merge on GitHub itself** is noticed by the same look. A pull request that was merged as you accepted it makes
the job `merged`, with `merged_on_github` in its event. There was nothing to tick, so it finishes the tasks it was
made for, and without any that changed since, and for checked work only those that wait for nothing else. One
that was merged with other commits, or into another branch, is not taken for yours: it is under *Needs attention*.
Other commits include ones the service wrote on the job from GitHub, until a press has given a reason over them.
A merge is not looked for while a newer result of the same job waits for you.

**Commits that no run made**, seen on an open pull request of work that was not checked in steps, are written on
the job by the look (`job.head_moved`), so that no press is about the commit before them. A refused merge does the
same. Merging them is then a
merge concern: it takes a reason, as your word that you read them on GitHub. A commit is not moved within a
minute of the job's last change, because GitHub can still answer with the one before a push.

**The branch work goes into.** A project's `work_branch` setting names the branch its work goes into, and the
branches it never goes into directly. A task that names none, or one of those, is built from and merged into it,
and the trace keeps what was asked. A job added before the setting takes it when it next starts from nothing,
and at the latest when Merge is pressed. A fix session moves a pull request that still goes elsewhere when its
result is accepted. A result that was already built from another branch than the setting allows is not opened or
merged there: it can be taken as a branch, or rejected and sent again. A fix session cannot move work into a branch
that is never used, and a fix run by a worker too old to move a pull request does not count as a try.

**A repository without GitHub** is named `local.<machine>/<folder>`. Only that machine can work on it,
and a result can only become a branch.

**A fork.** `projects.NAME.fork` sends the branch to a fork and opens the pull request from there. Use it
where you may not write to the project, or where its CI holds secrets: GitHub gives a pull request from a
fork none.

### A merge waits for its checks

Your **Accept and merge**, or a **Merge** that GitHub refused only because its checks still ran, is carried out once
every check of the pull request is green (`merge_when_green.automatic`, the setting
`service.merge_when_checks_pass`, on as shipped). Meanwhile the job is in `pr_open` with `merges_when_green: {since}`,
is not among what waits for you, and has a press that calls the merge off (`withdraw`, `job.merge_called_off`).

- The wait is a `job.merge_failed` with `waits` in the trace, so it goes on after a restart. Each look at the pull
  request, every five minutes, judges it. Without a signed-in `gh` on the host nothing is looked at, and it waits.
- It merges exactly the commit you accepted, with every condition a press has. New commits, a pull request that was
  closed, a base that moved under checked work, or a conflict is a merge that failed, and may be
  [put right](#a-merge-that-fails-is-put-right).
- Green is read twice, `merge_concerns.settle_seconds` apart, because a check that starts when another ends is listed
  a little after it. `job.checks_passed` is written before the merge.
- A check that failed, or a reviewer who asks for changes, ends the wait: the job then needs your reason, as if it had
  been so at first. Checks that cannot be read are asked for again.
- After `merge_when_green.wait_seconds_max` (a day as shipped) it gives up, and the job is under *Needs attention*.
- Sending the work back, calling the merge off, or pressing **Merge** ends the wait. A merge that was held up while the
  setting was off does not start when it is turned on.

### Finished work follows its branch

Checked work is bound to the base it was verified on, and every merge into that branch moves it. The work is then not
made again. A later round of the same job puts the same change on the branch as it is now and checks it
(`refresh.automatic`, the setting `service.keep_results_up_to_date`, on as shipped; `queue_service/refresh.py`). It is
for coding jobs of version 3 of the steps that are in no plan, and only for a worker that says `refreshes` in its claim.

- **The round.** Its first step is `refresh`, and no session runs in it: the worker merges the result and the branch in
  its own clone. When they fit, `verify` and `finalize` check the new commit as they would any other. When they do
  not, `implement` gets the files in conflict first. The order and the account of the round before are carried over, so
  the checks are held to the same criteria. The result before it stays as it is until the new one is there, and a round
  that fails leaves it. Meanwhile the job says `refresh: {cause, asked}`.
- **After your press.** A base that moved, a branch that is behind, and a conflict start such a round, in place of a
  refusal (`job.refresh_started`). **Accept and merge** looks at the base first, so no pull request is opened for
  a commit that cannot land. Your press holds for the change you read. The new result is accepted and merged without
  another one (`job.accepted_unchanged`, which names the commit you accepted) only when all of this is true: no session
  wrote code in the round, both results add and remove the same lines in the same files, the review packet has no
  blocker and no changed task, and the last checks found nothing open that you had not seen. The service compares the
  lines itself, from the changes it keeps. A change that was cut to fit cannot be compared. In every other case the
  result waits for you, its note says why, and you press once more.
- **Before your press.** The machine that holds a result nobody has read asks for such results every
  `base_look_seconds` (`POST /v1/base_looks`) and tries each on its branch, with git objects alone. A conflict is told
  (`POST /v1/jobs/{id}/base_conflicts`) and starts a round, once for a commit. For an open pull request the look at
  GitHub says it. A base that only moved starts nothing before you press: checking every waiting result after every
  merge would cost sessions for work you may not take, and would change what you are reading. A conflict that comes up
  while a run is at work does not fail it: it is handed in and then put right.
- **One at a time.** Each merge moves the branch under the others. A round for a merge you asked for starts only while
  no other job of the same repository and branch is on its way to a merge. Until then the job says
  `lands_in_turn: {since}`, does not wait for you, and can be called off. One that has not moved for
  `refresh.line_seconds` holds nobody up.
- **Limits.** At most `refresh.rounds_max` rounds for an attempt (5 as shipped), counted from the trace. After that,
  and with the setting off, the section below applies. What a round can put right is marked `by_itself` among the stops
  of a pull request, and is not something to attend to.
- A reason you gave for merging over a failed check is for that commit, and is not carried to the next.

### A merge that fails is put right

Your **Merge**, or **Accept and merge**, asked for the work to land. When it does not, and a session can put right
what is in the way, the service starts the same `fix` job that `POST /v1/fixes` would, without another press
(`fixes.automatic`, the setting `service.repair_failed_merges`, on as shipped). It looks at the pull request right
after the refusal, and again with every later look, so checks that were still running are waited for and what they
say is acted on, also after a restart.

| What is in the way | Work not checked in steps | Checked work |
|---|---|---|
| A conflict | A session | [Follows its branch](#finished-work-follows-its-branch), or else starts over from the current base |
| GitHub says the branch is behind, where it must be up to date to merge | A session: the worker merges the base in | The same |
| A base that moved | (does not stop it, unless GitHub says behind) | The same |
| Another base branch, changes requested by a required review, a failed required check | A session | Stays under *Needs attention* |
| Checks still running | Waited for | Waited for |
| Closed, commits no result of the job made, a check that only needs your reason, a missing review, a draft, a block or refusal no look explains, checks that never ran | Never by itself | Never by itself |

What comes of it is new work: a new result that waits for you, or a new attempt that is run, checked and waits for
you. **It is never merged or published by itself.** Starting over is what **Run again** does: it closes the pull
request, and leaves the branch when it holds commits the job did not make. It does not start over when a task says
something else now than was approved. What was decided is checked once more in the transaction that acts on it:
when you have merged, rejected or run the job again meanwhile, or it has another result, nothing is done.

It is bounded, and counted from the trace, so a restart forgets nothing: at most `fixes.automatic_tries_max` tries
for a job (2 as shipped), over all its attempts. The same commit is not given to a session twice for the same
reason, and never again once you cancelled its session. One job has one session at a time. After the last try it
is under *Needs attention*, which says how often it was tried. The trace says that the service and not you started
it (`automatic`), and what stood in the way (`cause`). Each failure gets a session of its own, also in a batch.

**Merges that failed** can also be handed to one session by you. `POST /v1/fixes` makes one `fix` job for each
machine that has them. The service reads from GitHub why each is stuck: reviews by people of the
repository, checks, conflicts. The session gets one copy for each pull request and cannot commit. The
worker makes a new result of each, and you accept it like any other. Jobs done in steps are left out:
send those back instead.

| Decision | Why |
|---|---|
| One file in the worker can publish, and only a delivery from the service starts it. A test looks for any other way out. | A promise is worth what enforces it. |
| A result is one commit. | A key added in one commit and removed in the next would be published otherwise, and no diff would show it. |
| It is kept as a bundle outside the agent's reach. | What an agent does to its copy afterwards changes nothing. |
| CI files are refused, not only marked. | GitHub runs them as soon as they arrive, with the repository's secrets. |
| A check that GitHub never started says so, with GitHub's reason. | An unpaid bill looks like broken code otherwise, and no agent can put it right. |
| A check that is not green asks for a reason and does not forbid. | Some checks are broken for everyone. It is your call, and the trace says you made it. |
| Accept and merge never merges over a check nobody saw. | Your yes was to the work, not to checks that did not exist when you gave it. |
| It waits for checks that run, and stops at one that failed. | You asked for the work to land, and green checks add nothing to decide. A red one does. |
| Never forced. | Work of yours on that branch must not be lost. |
| A failed merge you asked for is put right by itself, and the result waits for you again. | Your press approved the work and asked for it to land. It did not approve the new code a repair writes. |
| The service decides what is handed over, not the page. | One rule, with its limit and its setting, also for a merge that fails when nobody has the page open. |
| What an agent wrote goes to GitHub in code blocks. | An image in it would load from anywhere when the page is viewed, and could carry out what the agent had read. |
| The blocks of a plan stay on one machine. | The plan is checked as a whole before you accept any of it, and until then the commits are only there. |

## When something fails

Every failure ends in one of three places: it is tried again, a session is given it, or it waits under
*Needs attention*. None ends in a log alone.

**Tried again by itself.** A run that failed for a technical reason gets a fresh attempt under the
approval it already had: up to three times when it was interrupted (the worker was restarted, the plan's
limit was reached), once for others (a timeout, a session that ended without an answer or could not give it in the asked form). The list is
`recovery.modes` in the service's config. The new attempt is told why in the service's own words, never
in the agent's. A merge, a fetch or a delivery that got no answer is said again, after a look at whether
it already happened.

**Put right by itself:** a merge you asked for that a session can unblock, or that checked work has to start over
for ([above](#a-merge-that-fails-is-put-right)).

**Never by itself:** a run stopped by a rule, a change that was refused, an unknown failure, a later
round, or a job that already has a result.

**What needs you** is one list, `GET /v1/attention`. It is made from the service's tables at each read,
so nothing on it can be out of date:

| Kind | When |
|---|---|
| `run_failed`, `round_failed` | A run, or a later round of one, failed and will not be tried again |
| `delivery_failed`, `delivery_waiting` | Accepted work could not go out, or no machine has come for it |
| `merge_failed` | GitHub refused the merge, and no session has it. Or it was merged there in another way than you accepted |
| `stalled`, `cannot_start` | A run went silent, or no machine that is on can take the job |
| `check_failed` | The check before a run could not be done |
| `task_open`, `task_trouble` | A task is finished here and its source still lists it, or the source says that something is wrong with it |
| `source_trouble` | A source says it is in trouble, or has gone silent |
| `scout_failed`, `idea_failed`, `dump_failed` | A scout's look, or Task Lake, gave up |
| `background_failed`, `background_silent` | Triage or the research proposer keeps failing, or stopped |
| `key_ending`, `key_ended` | A key is about to end, or did |
| `settings_refused` | Your settings file is wrong |
| `machine` | A machine is on and takes no work, and says why |

Each item says what happened, why, what to do, and which press does it.

| Decision | Why |
|---|---|
| A retry is never a way round a refusal. | Otherwise a rule would hold only until the second try. |
| The next attempt never reads the last one's note. | The note can quote an agent, and would reach the next one as an instruction. |
| An item leaves when its cause is gone, not when you have seen it. | "Seen" would hide what is still broken. |

## The API

JSON over HTTP. `tests/test_spec_routes.py` fails when a call is missing here, when one is here that the
code does not have, or when the roles differ. What a connector may rely on is in
[connections](docs/connections.md). The rest belongs to Lightkeeper's own parts, and may change with any
version.

**Every call** carries `Authorization: Bearer <API key>`, except `GET /healthz`. Checks run in this
order, and no body is read before the caller is known to be allowed the call:

1. `Host` is a name of this machine, else `421 wrong_host`.
2. The key: `401` when there is none or it is over (`key_revoked`, `key_expired`, `key_replaced`).
3. The path and method: `404`, `405`.
4. The role: `403`. The try is written in the trace.
5. The size of the body for that call: `413`.
6. The rules of the call: `400` for a bad field, `404` for a thing that is not there, `409` for a wrong
   moment.

- A refusal is `{"error": {"code": "...", "message": "..."}}`. The code is for programs, the message for
  people.
- Bodies are strict JSON. `NaN`, `Infinity` and absurdly long numbers are refused, and so is a field that
  is not known.
- Times are seconds since 1970. Repository names are compared without regard to case.
- One request a connection. At most 512 at once and 32 event streams, 16 for one key. Then `503`.
- `429` after 30 unknown keys in a minute, for unknown keys only, and for a source after 120 calls in a
  minute.
- A worker's machine comes from its key, never from the request. Another machine's job is `404` to it, or
  `409 not_this_machines_job` when it once had it, which tells it to stop.

**Roles in the tables.** `readers` stands for approver, sender and reader. `source:tasks` is a source key
that was given `tasks`, and `reader:results` a reader's key that may read results only. In a worker's
rows the worker must hold the job or run. What each role is for is in [API keys](#api-keys).

### Keys and the service

| Call | Role | Body, answer |
|---|---|---|
| `GET /healthz` | nobody | `{"ok": true}`, and nothing else |
| `GET /v1/whoami` | every key | `{name, role, machine, source, can, repos, tasks_per_day, expires_at, installation}` |
| `GET /v1/keys` | approver | `{keys, roles, expiring_days}`. Never a key, or any part of one |
| `POST /v1/keys/confirmations` | approver | `{do: "create", key}` or `{do: "rotate", name, overlap_seconds}` → `201 {confirmation, expires_at, says}` |
| `POST /v1/keys` | approver | `{key, confirmation}` → `201 {key, secret}`. Roles `source`, `sender`, `reader` only, else `403 key_made_on_host` |
| `POST /v1/keys/{name}/rotate` | approver | `{overlap_seconds, confirmation}` → `{key, secret, old_ends_at}` |
| `POST /v1/keys/{name}/revoke` | approver | `{}` → `{key}`. Not the calling key (`409 key_in_use_here`), nor the last that decides (`409 last_approver_key`) |

### Jobs

| Call | Role | Body, answer |
|---|---|---|
| `POST /v1/jobs` | sender, researcher | `{title, prompt, repo, base_branch?, pin_machine?, task_ref?, kind?, premise?, required_checks?, source_keys?, details?, manual_release?}` → `201 {job}`, held. `409 task_already_sent`. Research takes `ticket_refs` and more: see [Research, plans and checks](#research-plans-and-checks). A ref of a source or a module is refused |
| `GET /v1/jobs` | readers, reader:results, triager, researcher, worker | `?status=a,b&machine=&view=today` → `{jobs}`, newest first. `view=today` is for the approver alone: a checked run that is being decided on or has gone out also has `review_summary` (the review packet without its report text), a plan you approved has `assessment` |
| `GET /v1/jobs/{id}` | readers, reader:results, triager, researcher, worker | `{job}` |
| `POST /v1/jobs/{id}/release` | approver, triager | `{preflight_digest?, details?}` → `{job}`. It can stay held when its text needs a look |
| `GET /v1/jobs/{id}/preflight` | approver, reader | `{records}`: every check made before a run of it |
| `POST /v1/jobs/{id}/send_back` | approver | `{note}` → `{job}` |
| `POST /v1/jobs/{id}/reject` | approver | `{note?}` → `{job}`. Closes an open pull request. Dismisses a plan |
| `POST /v1/jobs/{id}/requeue` | approver | `{}` → `{job}`, a new attempt. Also of checked work in `pr_open` whose latest look has `new_commits`, `conflicts`, `behind` or `base_moved` |
| `POST /v1/jobs/{id}/cancel` | approver | `{note?}` → `{job}` |
| `POST /v1/fixes` | approver | `{job_ids}` → `201 {jobs, handed, left_out}`, or `200` when there was nothing to hand over |

### Results and delivery

| Call | Role | Body, answer |
|---|---|---|
| `PUT /v1/jobs/{id}/result` | worker | `{attempt, round, base_branch, base_sha, head_sha, title, message, summary, remaining, files, sensitive_paths, diff, diff_truncated}` → `{stored: {head_sha, sha256}}`. Another body for a stored commit: `409 result_conflict` |
| `GET /v1/jobs/{id}/result` | approver, reader | `?head_sha=` → `{result, branch, current, ways: [{how, ok, reason}], default_how}` |
| `GET /v1/jobs/{id}/review_packet` | approver, reader | What a checked run is decided on: the evidence, `accept_blockers`, `merge_blockers`, `changed_tasks`, `lifted_by_reading`, `packet_digest` |
| `POST /v1/jobs/{id}/accept` | approver | `{head_sha, how, refs?, packet_digest?, changed_tasks_seen?, merge_anyway?}` → `{job}`, delivering. `how`: `branch`, `pull_request`, `merge`. `409`: `stale_head_sha`, `cannot_deliver`, `being_fixed`, `review_blocked`, `stale_review_packet`, `changed_tasks_not_seen`, `merge_needs_reason`, `merge_not_checked` |
| `POST /v1/jobs/{id}/withdraw` | approver | `{}` → `{job}`. `409 delivery_under_way` once a machine has begun. Of a job with `merges_when_green` it calls off that merge and leaves the pull request open |
| `GET /v1/jobs/{id}/merge_concerns` | approver, reader | `{head_sha, concerns: [{key, kind, name, state, text}], stops: [{kind, text}]}`. `kind`: `check`, `run`, `checks_unread`, `review` (someone of the repository asked for changes where no review is required), `commits`. In `in_review` only what the run said, and no stops. In `pr_open` it also reads the stops afresh. A job in `pr_open` carries `merge_look: {looked_at, stops}`, or null when its commit has not been looked at |
| `POST /v1/jobs/{id}/merge` | approver | `{head_sha, refs?, packet_digest?, base_branch?, changed_tasks_seen?, merge_anyway?}` → `{job}`, `409 merge_needs_reason` or `merge_not_checked`, or `502 merge_failed` with the job back in `pr_open` |
| `POST /v1/jobs/{id}/actions` | approver | For a checked run: `{id, key?, state, reason, packet_digest}`, state `acknowledged`, `resolved` or `superseded` → `{job}` |
| `POST /v1/jobs/{id}/disposition` | approver | A run that found nothing to do: `{state: "accept" or "keep_open", packet_digest}` → `{job}` |
| `POST /v1/jobs/{id}/closure_intents` | approver | After it landed: `{refs, packet_digest}` finishes those tasks → `{job}` |
| `POST /v1/deliveries` | worker | `{}` → `{delivery}`: the oldest accepted result of this machine, with a claim on it, or null |
| `POST /v1/base_looks` | worker | `{}` → `{results: [{job_id, attempt, repo, head_sha, base_branch, base_sha}]}`: the results on this machine that wait to be read, for it to try on their branch as it is now |
| `POST /v1/jobs/{id}/base_conflicts` | worker | `{head_sha}` → `{started}`: that result conflicts with its branch now. `409 stale_head_sha` when it is not the one that waits |
| `POST /v1/jobs/{id}/delivery/renew` | worker | `{head_sha}` → `{lease_until}` |
| `POST /v1/jobs/{id}/delivery/report` | worker | `{head_sha, outcome: "delivered", where, base_branch, pr_url}` or `{head_sha, outcome: "failed", problem, reason}` → `{job}` |

### Research, plans and what runs leave

| Call | Role | Body, answer |
|---|---|---|
| `PUT /v1/jobs/{id}/research_report` | worker | The report → `{stored}`. Every field and citation is checked |
| `GET /v1/jobs/{id}/research_report` | readers, researcher, worker | `?attempt=` → `{report, attempt, sha256, stored_at, film}` |
| `POST /v1/jobs/{id}/approve_plan` | approver | `{sha256, details?, check_only?}` → `{job, jobs}`. `409`: `stale_report`, `plan_task_changed`, `plan_task_cannot_start`, `unchallenged_plan` |
| `GET /v1/jobs/{id}/plan_assessment` | approver, reader | The latest check of the plan as a whole, or `{state: "pending"}` |
| `GET /v1/jobs/{id}/check_order` | readers, worker | `{report_sha256, base_branch, targets, shared_checks?}`: what a check is to look at |
| `PUT /v1/jobs/{id}/check_report` | worker | The check's answer → `{stored}` |
| `GET /v1/jobs/{id}/check_report` | readers | `?attempt=` → `{report, verdict, attempt, sha256, stored_at}` |
| `GET /v1/research/watches` | readers, researcher | `{watches, auto_daily_max}` |
| `POST /v1/research/watches` | approver | `{repo, topic}` → `201 {watch}` |
| `POST /v1/research/watches/{id}/remove` | approver | `{}` → `{watch}` |
| `POST /v1/research_proposals` | researcher | `{watch_id, repo, ticket_refs, prerequisite_refs?, key, reason, outcome, job_id or skip_reason}` → `201 {proposal}` |
| `GET /v1/jobs/{id}/final_reports` | approver, reader | The rounds of a checked run that have a report |
| `GET /v1/jobs/{id}/final_reports/{attempt}/{round}` | approver, reader | One of them whole, with each step's own words |
| `GET /v1/jobs/{id}/transcripts` | readers | `{transcripts}`: which are kept |
| `GET /v1/jobs/{id}/transcript` | readers | `?attempt=&round=&seq=` → the raw lines, the latest by default. A step of a checked run (`seq`) only for the approver |
| `GET /v1/jobs/{id}/live` | readers | `?attempt=&round=&after=&seq=` → `{attempt, round, after, next, size, text, source, running}`: what a round says while it runs |
| `GET /v1/sessions` | approver | Every session at work: `{now, checks, graph, sessions: [{kind, id, title, project, machine, state, claimed_at, started_at, lease_until, last_output_at, step, lines, attempt?, round?, block?, parent_job?, parent_title?, job_kind?, node?}]}`. `kind`: `job` or `scout`; only a job has the fields with a `?`. `state`: `starting`, `running`, or `stalled` when the lease ran out. `step`: `{text, since}`, the command or tool that has not returned, or null. `lines`: at most three of `{kind: "say", "command", "change" or "error", text}`. `checks`: `[{id, machine, since}]`, the waiting jobs whose check before a run is under way. `graph`: the steps of a new run, `[{kind, steps: [{node, next: [..]}]}]`. Writes no event |

### Work for a machine

| Call | Role | Body, answer |
|---|---|---|
| `POST /v1/claims` | worker | `{kinds, graph_versions, preflight_version, preflight_result?}` → `{job, resume, feedback}`, or `{job: null}`, with `preflight` when a check is wanted first |
| `POST /v1/jobs/{id}/start` | worker | `{session_id, branch}` → `{job}`, running |
| `POST /v1/jobs/{id}/renew` | worker | `{}` → `{lease_until}`. A `409` means: stop the run |
| `POST /v1/jobs/{id}/report` | worker | `{outcome, head_sha, note, cost_usd, duration_ms, run, fixes, attempt, round, session_id}` → `{job}`. Outcomes: `ready`, `research`, `check`, `fix`, `failed`, `partial`, `parked`, `no_change` |
| `GET /v1/jobs/{id}/assignment` | worker | The next step of a checked run: `{node, attempt, round, seq, assignment_id, input_digest, history}` |
| `POST /v1/jobs/{id}/node_result` | worker | A step's answer → the next assignment. The same answer again is answered the same |
| `PUT /v1/jobs/{id}/answers/{seq}` | worker | What a session said, whole, in pieces by offset |
| `PUT /v1/jobs/{id}/transcript` | worker | `?session_id=&round=&seq=`, raw lines → `{stored}`. Never replaced |
| `POST /v1/jobs/{id}/live` | worker | `?round=&offset=&seq=`, raw lines → `{size}`. Only for watching |
| `POST /v1/workers/heartbeat` | worker | `{repos, sessions_at_once, has_room, waiting_for, state, reason, settings_digest, deliveries}` → `{machine, now, settings_digest}`. `state` is `ready` or `blocked`, and must be said |
| `POST /v1/workers/about` | worker | `{logins, claude_version, os_version, commit, dirty, code, started_at, codex, repo_facts}` → `{machine, now}` |
| `GET /v1/settings/worker` | worker | `{digest, version, settings}`: your settings that every machine works by |
| `POST /v1/events` | worker | `{events: [{id, ts, job_id, kind, summary, detail}]}` → `{results}`, one for each |
| `GET /v1/workers` | readers, reader:results | `{workers, preferred}`: each machine, what it can do, and why it takes no work |
| `POST /v1/workers/preferred` | approver | `{repo, machine}`, null for none → `{preferred}` |

### The record

| Call | Role | Body, answer |
|---|---|---|
| `GET /v1/events` | readers, triager | `?after=&job=&subject=&limit=` → `{events, last_seq}`, oldest first |
| `GET /v1/events/stream` | readers | `?after=&job=`: the same as server-sent events. `Last-Event-ID` works. A comment every 15 seconds keeps it open. It ends when its key does |
| `GET /v1/trajectory` | readers | `?ref=` → `{ref, nodes, links, events, cut}`: what a thing came from and what came of it |
| `GET /v1/decisions` | readers | `?after=&since=&limit=` → `{decisions, last, archive}`: what you decided, and on what |
| `GET /v1/run_outcomes` | readers, reader:results | `?since=&status=&job=` → what each run came to, the last 14 days by default. `how` and `pr_url` say how that commit went out, and are null until it did |
| `GET /v1/attention` | readers | `{items, count}`: what failed and waits for you |
| `GET /v1/notifications` | readers | `?before=&limit=` → `{items, next, seen, unread}`: the bell |
| `POST /v1/notifications` | approver | `{press, message, explanation?, next?, job_id?}`: a press on the page that failed → `{recorded: true}` |
| `POST /v1/notifications/seen` | approver | `{seq}` → `{seen, unread}` |
| `GET /v1/trash` | approver, reader | `{items, count}` |
| `POST /v1/trash/{n}/restore` | approver | `{}` → `{restored: {n, kind, ref, title}}`. Starts nothing |
| `POST /v1/trash/empty` | approver | `{items}`, the numbers the page showed → `{emptied}` |

### Triage and model calls

| Call | Role | Body, answer |
|---|---|---|
| `GET /v1/triage/mode` | readers, triager | `{mode, set_by, set_at, release_daily_max, misses}` |
| `POST /v1/triage/mode` | approver | `{mode: "off", "shadow" or "act"}` → the same |
| `POST /v1/triage_reports` | triager | `{decision, key, reason, confidence, size, outside_effects, model, job_id or task_ref, ...}` → `{recorded: true}` |
| `POST /v1/background_passes` | triager, researcher | `{every_seconds, problem?}`: how a pass went → `{now}` |
| `POST /v1/task_checks` | triager | `{orders: [{title, prompt, repo, base_branch?, required_checks?, task_ref}]}`, at most 60, the first first → `{waiting}` |
| `POST /v1/task_checks/next` | worker | `{}` → `{check: {job, token, task_key, model}}` or `{check: null}` |
| `POST /v1/task_checks/result` | worker | `{job_id, token, result}` → `{recorded}`. `409 stale_preflight` |
| `GET /v1/task_checks` | approver, reader, triager | `{checks: [{task_ref, order_sha, decision, reason, citations, checked_sha, checked_at, machine}]}` |
| `POST /v1/model_calls` | triager, researcher | One model call whole: what it was given and what it said → `201 {call}` |
| `GET /v1/model_calls` | readers | `?since=&purpose=&limit=` → `{calls, since}`, without the long texts |
| `GET /v1/model_calls/{n}` | readers | `{call}` whole |

### Scouts and films

| Call | Role | Body, answer |
|---|---|---|
| `GET /v1/scouts` | readers | `{agents, limits}` |
| `POST /v1/scouts` | approver | A scout's definition → `201 {agent}` |
| `POST /v1/scouts/{n}/update` | approver | The definition, whole → `{agent}` |
| `POST /v1/scouts/{n}/pause` | approver | `{}` → `{agent}`. Ends a run under way |
| `POST /v1/scouts/{n}/resume` | approver | `{}` → `{agent}` |
| `POST /v1/scouts/{n}/remove` | approver | `{}` → `{removed}`. What it proposed stays |
| `POST /v1/scouts/{n}/run` | approver | `{project?}` → `201 {run}`: look now |
| `GET /v1/projects` | readers | `{projects, reports, levels, kinds, scout}` |
| `POST /v1/projects/change` | approver | `{changes: [{key, level, intentions, kind, listed}]}` → `{projects}`, all or none |
| `GET /v1/scout_runs` | readers | `?agent=&place=&project=` → `{runs}`, newest first |
| `GET /v1/scout_runs/{id}` | readers | `{run}` with the definition it ran with |
| `GET /v1/scout_runs/{id}/transcript` | readers | `?session=` → the raw lines |
| `POST /v1/scout_runs/{id}/cancel` | approver | `{}` → `{run}` |
| `GET /v1/scout_tasks` | readers | `{tasks}`, newest first |
| `GET /v1/scout_tasks/{n}/order` | approver, reader | What a run would be given |
| `POST /v1/scout_tasks/{n}/approve` | approver | `{details?}` → `{task, job}` |
| `POST /v1/scout_tasks/{n}/dismiss` | approver | `{}` → `{task}` |
| `POST /v1/scout_signals` | approver, sender, source:signals | `{repo, kind, note}` → `201 {signal: {id, watchers}}` |
| `POST /v1/scout_claims` | worker | `{heads?, found?}` → `{run, heads_for}` |
| `POST /v1/scout_runs/{id}/renew` | worker | `{}` → `{lease_until}` |
| `PUT /v1/scout_runs/{id}/survey` | worker | `{projects}`: which were looked at, and why → `{stored}` |
| `PUT /v1/scout_runs/{id}/sessions/{k}` | worker | What one session found or proposed → what was kept and what was refused |
| `PUT /v1/scout_runs/{id}/sessions/{k}/transcript` | worker | Raw lines → `{stored}` |
| `POST /v1/scout_runs/{id}/finish` | worker | `{outcome, note}` → `{run}` |
| `GET /v1/films/{kind}/{id}` | readers | `{film}`. Kinds: `scout_task`, `research_plan` |
| `GET /v1/films/{kind}/{id}/video` | readers | The mp4 |
| `PUT /v1/films/{kind}/{id}` | worker | `{outcome, note, subject_sha256, storyboard, seconds, model}` → `{film}` |
| `PUT /v1/films/{kind}/{id}/video` | worker | The mp4, before the record → `{stored}` |

### Sources

| Call | Role | Body, answer |
|---|---|---|
| `POST /v1/sources/{source}/sync` | source:tasks | `{tasks, complete?, allow_empty?}` → `{accepted, changed, unchanged, withdrawn, refused}` |
| `POST /v1/sources/{source}/tasks/{ref}/withdraw` | source:tasks | `{}` → `{task}` |
| `GET /v1/sources/{source}/tasks` | source:tasks, source:results | `{tasks}`: its own |
| `GET /v1/sources/{source}/news` | source:tasks, source:results | `?after=&limit=` → `{news, next, more}` |
| `POST /v1/sources/{source}/status` | source:tasks, source:results | `{every_seconds?, problem?, ref?, name?}` → `{now}`. With `ref` the problem is one task's |
| `GET /v1/sources` | readers, triager, researcher | Every source, with its state and settings |
| `GET /v1/sources/tasks` | readers, triager, researcher | `?closed=1&orders=1` → every open task, with `can_start`, `why_not`, `job`, `lapsed`, `check` (with `current`) and `sent_before` |
| `GET /v1/sources/{source}/tasks/{ref}` | readers, triager, researcher | One task, with every text it has had |
| `GET /v1/sources/{source}/tasks/{ref}/order` | approver, triager | What a run would be given |
| `GET /v1/sources/{source}/results` | approver, reader, reader:results | What each finished run of its tasks came to |
| `POST /v1/sources/{source}/tasks/{ref}/close_done` | approver | `{revision}` → `{task}`. `409`: `task_changed`, `task_held`, `task_not_shown_done`, `task_cannot_start` (it is not open) |
| `POST /v1/sources` | approver | `{id, name?}` → `201` |
| `POST /v1/sources/{source}/settings` | approver | `{name?, paused?, triage?, repos?}`. `triage`: `never`, `judge`, `may_start` |
| `POST /v1/sources/{source}/remove` | approver | `{}`. Takes back its open tasks and ends its keys |
| `POST /v1/sources/{source}/tasks/{ref}/approve` | approver, triager | `{revision, details?}` → `201 {job, task}`. Queued from you, held from triage |
| `POST /v1/sources/{source}/tasks/{ref}/decline` | approver | `{revision, reason?}`. To the Trash |
| `POST /v1/sources/{source}/tasks/{ref}/finish` | approver | `{}`. Done, by hand |

### Task Lake

| Call | Role | Body, answer |
|---|---|---|
| `POST /v1/task_lake` | sender, source:dumps | `{title, text, channel?, continues?}` → `201 {dump, duplicate}`, `200` for a text it already has. `continues: "BD-7"` adds the text to that one, which this key saved |
| `GET /v1/task_lake/mine` | sender, source:dumps | `{dumps}`: the last ones this key saved, and how far each is |
| `POST /v1/task_lake/{n}/delete` | approver, sender, source:dumps | `{}` → `{deleted: {ref, title}}`. A sender or a source: only what it saved, else `404`. Again: the same answer |
| `POST /v1/task_lake/{n}/restore` | approver | `{}` → `{dump}` |
| `GET /v1/task_lake` | readers | `{dumps, deleted, ideas, runs, reasons, repos}` |
| `GET /v1/task_lake/decisions` | readers | `?since=` → `{decisions, counts}` |
| `GET /v1/task_lake/runs/{id}/transcript` | readers | The raw lines |
| `POST /v1/task_lake/ideas/{n}/approve` | approver | `{result_run, note?}` → `{idea, job}` for a change, `{idea, ideas}` for a proposal. `result_run` is the idea's own, as you read it. `409 idea_looked_again` when a newer result has taken its place |
| `POST /v1/task_lake/ideas/{n}/reject` | approver | `{reason, note?}` → `{idea}` |
| `POST /v1/task_lake/ideas/{n}/redirect` | approver | `{kind, repo}` → `{idea}`: what it should have been |
| `POST /v1/task_lake/ideas/{n}/retry` | approver | `{}` → `{idea}` |
| `POST /v1/task_lake/{n}/retry` | approver | `{}` → `{dump}`: sort it again |
| `POST /v1/task_lake/claims` | worker | `{}` → `{run}` |
| `POST /v1/task_lake/runs/{id}/renew` | worker | `{}` → `{lease_until}` |
| `POST /v1/task_lake/runs/{id}/finish` | worker | The outcome and the answer → `{made, refused}` |
| `PUT /v1/task_lake/runs/{id}/transcript` | worker | Raw lines → `{stored}` |

### Discussions

| Call | Role | Body, answer |
|---|---|---|
| `POST /v1/discussions` | approver | `{job_id}`, `{task_ref}`, or `{repo, text?}` → the discussion, `new` when it was not there yet |
| `GET /v1/discussions` | approver, reader | `{discussions}` |
| `GET /v1/discussions/{n}` | approver, reader | One, with its turns and details |
| `POST /v1/discussions/{n}/ask` | approver | `{text}` |
| `POST /v1/discussions/{n}/stop` | approver | `{}`: end the answer under way |
| `POST /v1/discussions/{n}/close` | approver | `{}` |
| `POST /v1/discussions/{n}/details` | approver | `{text, replaces?}`: a detail in your own words |
| `POST /v1/discussions/details/{n}/keep` | approver | `{}`: it may go to an agent |
| `POST /v1/discussions/details/{n}/drop` | approver | `{}` |
| `GET /v1/discussions/turns/{id}/transcript` | approver, reader | The raw lines |
| `POST /v1/discussions/claims` | worker | `{}` → `{turn, keep}` |
| `POST /v1/discussions/turns/{id}/renew` | worker | `{doing}` → `{lease_until}` |
| `POST /v1/discussions/turns/{id}/finish` | worker | The answer, and details worth handing over → `{suggested}` |
| `PUT /v1/discussions/turns/{id}/transcript` | worker | Raw lines → `{stored}` |

### Learnings

| Call | Role | Body, answer |
|---|---|---|
| `POST /v1/learnings` | worker | `{id, run_id, session_id, step, repo, learnings}` → `{learnings}`, their numbers. Only for work this machine had. The same `id` again adds nothing |
| `GET /v1/learnings` | approver, reader | `{learnings, counts, suggestions}`, each with the sessions that proposed it, how many runs met it, and where it holds |
| `POST /v1/learnings/{n}/keep` | approver | `{}` or `{scope, kind, step}` → `{learning}`. Also sets where a kept one holds. Starts nothing |
| `POST /v1/learnings/{n}/dismiss` | approver | `{}` → `{learning}` |
| `POST /v1/learnings/{n}/reopen` | approver | `{}` → `{learning}`: back among the new ones |
| `GET /v1/learnings/{n}/task` | approver | `{repo, title, prompt}`, the order a job from it would have. Only for one kept for its project. Makes nothing |
| `POST /v1/learnings/{n}/task` | approver | `{prompt}` → `201 {job, learning}`, a held job. `409 learning_task_open` while the last one is open |
| `GET /v1/learnings/grouping` | researcher | `{due, learnings}`: what the next pass compares, `{n, learning, state, scope, project}` each. None when it is off, has had its day, or nothing is new |
| `POST /v1/learnings/grouping` | researcher | `{given, groups, ok, reason, model, cost_usd, duration_ms}` → `201 {suggested, dropped}` |
| `POST /v1/learnings/groups/{n}/confirm` | approver | `{}` → `{group}` |
| `POST /v1/learnings/groups/{n}/decline` | approver | `{}` → `{group}`. A confirmed one is taken apart |

| Decision | Why |
|---|---|
| Accept, take back and merge are the approver's alone. | They are what stands between an agent's work and the world. |
| Unknown fields are refused. | A slip in a name would otherwise be silence. |
| What a machine sends can be sent again without harm. | An answer can get lost. A second try must not do a thing twice. |
| Records are written once. The same bytes again are fine, other bytes are not. | A record that can be replaced is not one. |

## API keys

Every caller has a key of its own, with one role. A key says who called, and what it may do never
changes: to change it, make another.

| Role | Held by | May |
|---|---|---|
| `approver` | The page | Decide everything, and read everything |
| `sender` | The page, for adding jobs, and the command line | Add jobs, signals and brain dumps. Read. Decide nothing |
| `reader` | Your dashboards and backups | Read everything, or with `results` only jobs, what runs came to, and machines. Change nothing |
| `source` | Outside software | What it was given, for one source: `tasks`, `results`, `dumps`, `signals` |
| `worker` | One machine | Do that machine's work, and see that and no other |
| `triager` | Triage | Read tasks and jobs, write down its verdicts, and start work only as far as triage may |
| `researcher` | The research proposer | Add read-only research for a repository you watch, and, with `learnings.group` on, read the words of learnings and suggest which go together. Nothing else |

A key is `lk_` and 64 hexadecimal characters. The service stores its SHA-256 only. A key is in one file
with mode `0600`, and is never on a command line, in a log, in the trace or in an answer other than the
one that made it.

**Limits a key can have:** the repositories it may name (`--repo`), new tasks a day for a source (1,000
unless you say otherwise), and an end date.

**Making one.** On the host, `lightkeeper keys create NAME --role ROLE` makes any key. The page can make
only `source`, `sender` and `reader` keys, in two steps: the service first says in words what the key
will be able to do and gives a confirmation that is good for that very key, once, for two minutes. The
page writes the new key to a private file and shows its path. No browser ever has one.

**Replacing one** (`rotate`) gives a new secret. The old one works 10 minutes longer, or as long as you
say, at most a day. `--overlap 0` is for a leak. **Taking one away** (`revoke`) works at once, on running
event streams too. A name is never used again, so a name in the trace is always one holder. The last key
that decides cannot be taken away. Taking away a machine's last worker key takes the machine off the
list.

**What is noticed.** The trace has refused calls, an ended key that is still tried, and calls with keys
nobody holds: how many, never what they sent. When a key was last used is in the list. Seven days before
a key ends it is under *Needs attention*.

| Decision | Why |
|---|---|
| A key for each program, with one role. | One that leaks can do only that, and can be ended without touching the others. |
| Keys that decide or run work are made on the host only. | A page that somebody took over must not be able to make itself a lasting way in. |
| The command line has no deciding key. | An agent or a script can run a command. The page shows what you say yes to. |
| The confirmation is not a second lock. | It stops a slip, a repeat and an old page. Whoever holds the approver key can ask for one too. |

## Sources and connectors

Any software can send tasks. It gets a key of role `source`, and speaks for one source id. The whole
contract, with every field and limit, is in [connections](docs/connections.md). It is not repeated here.

A source is a row in the service: an id, a name, and your settings for it. Its first call puts it on the
page. It may say its own name, which counts only until you give it one. The connector always calls. The
service calls nobody, and needs no address of it.

- **The service holds the text.** It works out a digest of what an agent would be given, builds the
  order, and is the only thing that makes a job of it.
- **An approval is for one text.** When the task changes before work began, the job is cancelled and you
  are asked again. The same holds for a job that a machine claimed and never began: when it comes back to
  the queue, its task is compared again. When the task changes later, nothing is stopped: you see the
  change when you decide about the result. If that run fails instead, it is not tried again by itself.
- **A task's state** is `open`, `declined`, `withdrawn`, `closed` or `finished`. Declined stays declined,
  whatever is sent, until you take it out of the Trash.
- **News** is how a source learns what became of its tasks. It is read from the trace. `finished` is the
  one word on which a source closes a task. The number to go on from belongs to one database. Each
  database has an id, `installation`, by which a connector sees that it must start again from 0.
- **Your settings for a source:** pause it, name it, hold it to some repositories, and say what triage
  may do with it: `never` (as it starts), `judge`, or `may_start`.
- **A source that goes silent** or says it is in trouble shows so on the page. It can say the same of one
  task, such as one that it could not close on its side.
- **A ref that belongs to no source** is free text. Nothing can change it, and nothing is closed for it.

Other ways in and out are a brain dump ([Task Lake](#task-lake)), a signal ([Scouts](#scouts)), a
reader's key for events and history, and a **notes server**: an MCP server that Claude Code already
knows, which you name in the setting `notes`. Every session may then search it, with the tools you list
and no others. None is set as shipped. When it cannot be reached, work goes on and the trace says so.
Every search and every answer is kept, and a result that repeats eight words in a row from a note is
stopped. Notes put in other words are not caught.

| Decision | Why |
|---|---|
| Outside software proposes and never approves. | "Approved" over there is a fact that is shown, not a yes given here. |
| A connector polls. | No port to open, no address to register, and nothing breaks when it is off. |
| Only digests are compared, never how old a call is. | A source that is silent has not told of a change. |
| A change cannot stop work under way. | A source, or somebody who can write in it, could otherwise throw work away or lock you out. |
| Particular software gets no code here. | What only one person uses belongs to that person. The examples show how short a connector is. |

## Isolation, and the proof

Every session starts through one file, `worker/claude_runner.py`, with the same limits. They are in
`worker/isolation.json`. Your settings can only tighten them. What travels anyway, and what is trusted,
is in [SECURITY.md](SECURITY.md).

**What a coding session can do.** Read and write its own copy of the repository. Run commands in it.
Reach the package registries of npm, Yarn, PyPI, crates.io, Go and RubyGems, and GitHub's download hosts.
Nothing else.

| It cannot | Held by |
|---|---|
| Read your home folder, Lightkeeper's state and settings, your code folders, other runs, mounted disks | Claude Code's sandbox for commands, its permissions for the file tools, and the hook |
| Write outside its copy and its own package caches, or change `.git` and `.claude` in it | The same |
| Reach any other host, a port of this machine, or a private socket | The sandbox's network list |
| See a credential | A short list of environment variables is passed on, and the files are closed. There is no git login and no `gh` |
| Send or publish | No credentials, a list of blocked commands (`git push`, `gh`, `npm publish`, `ssh`, `docker`, `sudo` and more), and a result that is made by the worker |
| Use your Claude settings, plugins, MCP servers or memory, or take messages from other sessions | The flags and settings it is started with |

A **reading session** (research, scouts, discussions, Task Lake, every check before code) has only Read,
Glob and Grep, and no network. It reads a copy. Files that are named like secrets are left out of copies
that scouts, discussions and Task Lake read.

**The three layers.** The sandbox of the operating system (Seatbelt on macOS, bubblewrap on Linux)
confines commands and all they start. Permissions confine Claude Code's own file tools. The **hook** sees
every tool call before it happens and refuses what the run's own `policy.json` does not allow. It runs
outside the sandbox, imports nothing from the agent's folder, and refuses when it cannot read a call,
misses a file, breaks, or takes more than 20 seconds. The lines of a heredoc are read as commands too,
unless its delimiter is quoted, it goes to a program that takes text (`bash_takes_text`), and nothing in
the command line could run it. When the sandbox cannot start, the session does not
start.

**The proof.** These limits rest on a program we do not control. So before a machine takes any work, one
small real session there gets a coding session's limits and tries to get out: read your home, the state
folder, another run and your code folder; write beside its copy and in your home; reach a port, a private
socket and other Claude sessions; use a blocked command; open an outside file.

- The same script first runs without the sandbox, where every attempt must succeed. Otherwise the test
  itself is broken, and that is said.
- The worker judges by what it can see: a secret value that turned up or did not, a file, a connection.
  What the session says about it does not count.
- An attempt that left no sign of being made proves nothing, and counts as a failure.
- A pass counts for that version of Claude Code, those limits, that code and those folders. A change to
  any of them needs a new one.
- Without a pass the machine is `blocked`, and says why. It still delivers what you accepted. It tries
  again after an hour, or when something changes.

`lightkeeper check --isolation` runs it and shows each attempt.

**A setup command** (`setup_commands`) is yours. It runs outside the sandbox, as you, in the fresh copy
before the agent starts, and never on code that an agent changed.

**Known limits:**

- Agents run as your user account. A separate account, a container or a virtual machine is stronger.
- The list of blocked commands can be got round. It catches mistakes. The sandbox and the missing
  credentials are what holds.
- What lies outside your home folder can be read: `/etc`, installed software, projects in `/opt`.
- What an agent can read, it could send to a package registry or a download host.
  `isolation.allow_domains: []` closes the network.
- Sessions on one machine share the sandbox's temporary folder. What a session finds there is worth no
  more than the rest of what it writes.
- A process that an agent started and that left both its group and its folder can outlive the run. It is
  still inside the sandbox.
- What a session reads goes to Anthropic, through Claude Code.
- An accepted pull request starts whatever your CI does with one.

| Decision | Why |
|---|---|
| A refused call does not end a run. | Agents try things, and find another way. Ending the run for it would cost whole jobs and hold nothing: the call was refused already. |
| Several layers for the same rule. | Each has had, or will have, a hole. |
| A real try on each machine, not a list of supported versions. | An update of Claude Code or of the system can change what holds, without telling anyone. |
| The hook refuses when in doubt. | Claude Code lets a call through when its hook fails. |
| A session gets a clean environment and an empty git configuration. | Yours can hold secrets, and aliases that run things. |
| Each run works in a clone of its own. | Runs that share one could move each other's branches. |
| No session is ever given a way to publish. | What cannot be done needs no rule against it. |

## The trace

Every change of state writes a row in `events`, in the same transaction. SQLite itself refuses to change
or delete a row. If the event cannot be written, the change does not happen.

An event has `seq` (its place in the order), `ts`, `kind`, `summary` (a sentence), `actor` (the name of
the key), `job_id`, `subject` (the ref of what it is about) and `detail`. The service writes almost all
of them. A worker may add only `tool.denied`, `session.*` and `worker.*`, for jobs it has had, and a few
about the machine itself. A call refused in the check before a run is one of those, because the job is
nobody's yet; it names the job. Anything else it sends is refused, and that is in the trace too. While the
service cannot be reached, a worker keeps its events in a file and sends them later.

Beside the events, and just as fixed:

| Record | Holds |
|---|---|
| Transcripts | Every session, whole, for each attempt, round and step |
| Results | What you were shown, by commit |
| Final reports | Each step of a checked run: its answer, its evidence, the commands it ran |
| Run outcomes | What each run came to, as `completed`, `failed`, `paused` or `blocked`. The service reads this from the facts, never from what an agent says of itself |
| Decisions | Each press of yours: what it was about, as it was then, and what triage had advised. One row in the same transaction |
| Links | "This led to that", from a brain dump to its idea to its job. `GET /v1/trajectory` follows them |
| Model calls | What triage and the proposer were given and what they said. A pass that groups learnings is kept with them instead |

`service.keep_copy_of_record_in` names a folder on another disk that gets a copy of every decision and
the whole trace, one JSON line each, a file a month. It is only ever added to. When the disk is not
there, nothing is written, and the trace says so.

**Modules.** Task Lake, Discussions, Learnings and the task sources are modules: folders in `queue_service/` with
their own tables, calls and events. The service checks at the start that each stays within its own name,
and does not start otherwise. How to add one is in [queue_service/README.md](queue_service/README.md).

| Decision | Why |
|---|---|
| The event and the change are one transaction. | A change without a trace, or a trace of something that did not happen, would make the whole list doubtful. |
| Append-only is enforced by the database. | Not even a bug in the service can rewrite what happened. |
| A decision keeps a copy of what it was about. | Jobs and tasks change later. "What did I say yes to" must still have an answer. |
| Refused calls are in the trace. | A program that tries what it may not is worth knowing about. |
| Nothing learns from the record by itself. | A rule that rewrites itself cannot be audited. |

## The worker

One worker runs on each machine, as you. It asks the service for work, runs it, and says what became of
it. How it is built is in [worker/README.md](worker/README.md).

**Your repositories.** The worker looks through the code folders you named, three folders deep, for git
repositories. It only reads them. It looks again every five minutes. A repository on GitHub goes by
`owner/name`. Any other is `local.<machine>/<folder>`. One that no job can run in, such as one without a
commit or with submodules, is listed with the reason.

All work starts from a clone of the worker's own, made when a repository is first needed and removed
after 14 days without use. Each run that writes gets a clone of its own from that. Into your folder one
thing is ever written: the branch of a result that you accepted. Commits you have not sent to GitHub are
not in the clone of a repository that is on GitHub.

**Several at once.** A machine has places: `sessions_at_once`, two as shipped. A place holds one job,
check (of a job, or of a waiting task), scout run or Task Lake run. A discussion and a delivery need none. The worker asks for more only
while there is room: 20 percent of memory free (looked at on macOS only), 10 GB of disk, a load of at
most two for each core, and a Claude login under its limit. It says what it waits for.

**The order of work.** Your feedback on a result first, then jobs and their checks, then Task Lake, then
scouts, and last a check of a waiting task. Coding never waits for a scout.

**What every session is told.** A session that answers in a set form is also told to finish its step: to verify
what it claims, to try safe ways round a failure, to stop at what it may not do and to say what is missing
(`completion_prompt` in `worker/config.json`). The check before a run and the scouts get it too. The isolation
check does not: its words stay as they are. A round's stamp in the trace holds the hash of what was added.

**One run, from start to end:**

1. Ask GitHub for the newest commit of the base branch, and make the copy there.
2. Run your setup command for the repository, if you set one.
3. Write the run's settings, its rules and its order into its private folder.
4. Start `claude` headless, with those settings only, and watch it. New lines of its transcript go to the
   service every three seconds, so you can follow it.
5. End everything it left running.
6. Make the result, hand in the transcript, and report.

**After a restart** the worker ends sessions that were left over. A checked run goes on at its next step.
A run with a finished result hands that in. The rest are reported failed, and are tried again. While the
service is away, events and reports wait on disk, and what was finished is not lost.

**What it says of the machine** (`POST /v1/workers/about`, every five minutes): the Claude logins with
their limits (each asked with one word, at most once an hour while it works: `limits.login_check_minutes`), the versions, the code it runs, and each repository found with what can be delivered there.

**Two copies of one repository** count once: the one nearer to the top is used, and the other is named
with that reason.

| Decision | Why |
|---|---|
| Nothing to register: a folder is enough. | A list kept by hand is wrong soon after. |
| It never works in your folder. | Nobody wants a tool to fetch, clean up or switch branches where they are working. |
| Only the address of GitHub is taken over into the clone, never your git configuration. | A credential in there would lie where a run can read it. |
| The base is what GitHub has now, not what the clone remembers. | No local reference should decide what a setup command runs on. |
| Room is measured, not guessed. | Ten small runs may fit where two large ones do not. |
| A restart ends sessions rather than leaving them alone. | A session that nobody watches is what this is built to avoid. |

## Scouts

A scout reads a project and proposes tasks. It writes nothing and starts nothing. Its tasks are named
`scouts:SC-1` and up, and wait for you like any other. There is none until you add one or place a
project.

There are two kinds. The **project scout** goes by the project list: every project that the machines find
in their code folders. You place each at a level: `weekly` (every seven days, and when something happens
there), `monthly` (every 30 days, and after a failed run) or `off`. A **directory scout** looks at one
folder of one machine, on a clock of its own.

```
 its time, an event, or "look now"
      ▼
 looks, side by side: security · error handling · user flow · …     each reads a copy, for one thing
      ▼
 code checks every quote against the copy
      ▼
 a chooser opens the code, drops what is not real, writes a few tasks ──► you
```

- **What a task may ask.** A scout writes a `done_when` line only for what a run can prove: a named test, a
  command's result or a fact in the files. What needs more goes into the outcome as "Before merging, run
  <command>". A merge, a deploy, a run against a live system, a check by hand and closing a ticket are never a
  `done_when` line. Task Lake's research is told the same.
- **Intentions** are what to look for: fault tolerance, error handling, security, optimisation,
  efficiency, user flow, looks. You choose which hold for a project. Each run takes the ones that waited
  longest.
- **Events** can start a look sooner: new commits that have settled for 30 minutes, a failed run, or a
  signal from software of yours. There are at least 6 hours between a scout's looks at the same place,
  and at most 4 looks by events in a day.
- **What it sees** is a copy of the tracked files of one commit. Files named like secrets, links and very
  large files are left out.
- **A quote that is not in the files** is thrown out. A task whose quotes are all false is refused. The
  rest is kept with the run, with the reason. A task without any quote says so.
- **It does not repeat itself.** It is told what was proposed before and what became of that. A scheduled
  look is skipped while 12 of a scout's tasks wait for you, or 4 of one project.
- **Approving** makes one coding job. Its quotes become the premise.
- `owner.direction` tells scouts what matters to you now. It reaches them and nobody else.

| Decision | Why |
|---|---|
| Many narrow looks, then one that chooses. | Asked one broad question, a model finds the easy things. |
| Code picks the intentions in turn. | A model would pick the ones it likes. |
| You place each project. A scout never picks its own. | A place is standing permission to read a project and to spend. |
| Finding and approving are never done by the same thing. | Triage does not see scouts' tasks. Otherwise nobody would be deciding. |
| Few tasks at a time. | Your attention is the scarce part. |

## Triage

Triage is a model that reads tasks waiting for you and may start small ones. It is **off** until you turn
it on. While it is off no model is asked.

| Mode | On the page | What it does |
|---|---|---|
| `off` | Off | Nothing |
| `shadow` | Suggest only | Says what it would start, and why. Starts nothing |
| `act` | May start work | Starts what passes all limits |

Your settings can say `off` or `shadow`. `act` takes two presses on the page. It is a process of its own
beside the page (`ui/triage.js`), with a key of role `triager`. The model gets the text of one task and
no tools. It answers with run or ask, how sure it is, the size, whether the work acts outside the
repository, and a reason.

The service enforces what it may start, whatever the model says:

- only in `act`, at most 5 a day (`triage.starts_per_day`: 0 starts none, null sets no limit), and only what
  it has written a verdict on;
- only tasks of a source that you set to `may_start`, whose purpose is `protect` or `requested` or that
  were approved in that source, and that no job has worked on before;
- never research, never what came from a brain dump, never what you are discussing, never what you took
  back out of the Trash, never past a check that held the job.

The pass itself asks for more, and is never shown a scout's task: at least 0.8 sure (you can only raise
that), small or medium, and nothing outside the repository. The model is not told how sure is sure
enough. When more than 3 of the last 10 jobs it started were not worth it, it is paused until you let it
act again.

**A pass.** It never judges a job that you saved on hold, one that is not coding work, or one that a check
holds. While it is on, it hands the service the orders of the tasks that can start, so they can be checked
against the code. A current check that finds a task already done, its problem not there, or something no
run could finish leaves that task to you, with what was found and without asking the model. A task whose
same order was sent before and came to nothing is judged and not started. A run held back by the pause or
the daily limit is judged again once it could start. A release that gets no answer is read back, and tried
once more only if the job is still held as it was judged.

**It never accepts a result.** No setting changes that.

**Checks of waiting tasks.** In `shadow` and `act`, a waiting task's order can be read against the code
before anyone presses, by the same small read-only session that checks a job before its run. The pass hands
the service the orders that wait (`POST /v1/task_checks`), and a machine with a free place that has proved it
holds agents in asks for one. At most `triage.checks_per_day` a day (12 as shipped), never while the check
before a run is off or triage in `act` is paused for its misses. Each one given out is in the trace. The answer is kept beside the task: still worth doing, not certain, already done, not
there, or a run cannot finish it, with the quotes that show it. It makes no job, releases nothing and
closes nothing. An order is checked again when its text changes or after a week. One that could not be checked
is tried once more and then left.

A task that a current check found done already can be closed by your press
(`POST /v1/sources/{source}/tasks/{ref}/close_done`). So can one whose job is held because the check of its
dispatch found that: the job is cancelled with it. The source is told it is finished, with the evidence.

| Decision | Why |
|---|---|
| Off as shipped. | Starting work without you is something you give, not something you find out about. |
| A check is a session nobody pressed for, so it runs only where triage is on. | Nothing spends your plan until you turn something on. |
| Only you close a task as done already. | A model's reading is evidence, not a decision. |
| Two locks for `act`: not in the settings file, and a press. | A copied settings file must not turn it on. |
| The limits are in the service, not in the prompt. | A sentence in a prompt is a wish. |
| Every verdict is kept, in `shadow` too. | You can compare it with what you decided before you trust it. |

## Research, plans and checks

Research looks at several tasks of one repository together, and writes a plan. It is a job of kind
`research`, reads only, and never makes a result.

**What it is given:** the tasks it may plan (`ticket_refs`), tasks of your own that belong with them
(`prerequisite_refs`), other open tasks as background (`context_refs`), and notes from your notes folder
that the tasks name. It reads the repository and up to five others.

**What it writes** is a report in a fixed form: a verdict, a summary, up to eight blocks, and what was
left out and why. Each block has a title, an explanation, the tasks it finishes, what it touches and
leaves alone, the criteria for done, its size, its risk, how far it reaches (`narrow`, `moderate`,
`broad`), and the order for the agent. Each task is in one block at most, or among those left out. The
verdict may also be `decline`: these do not belong together. In a checked run a second session then tries
to prove the plan wrong. You cannot approve a plan that has not passed that.

**One press approves the plan you read.** The press names the hash of the report, and every task is
looked at again. Each block becomes one coding job, and each ends as a result of its own that you accept.
All run on one machine.

**The plan is checked as a whole.** When the last of its jobs has settled, the service adds a `check`
job: a session in the coding sandbox merges the results in their order in a private copy, runs the shared
checks, and tries to prove each criterion false. The service gives the verdict: `fail` when a criterion
is not met, an alert is high, or two results conflict. The first time, it sends the failed ones back by
itself. After that it only tells you.

**The proposer** (`ui/research.js`) suggests what to research. You tell it which repositories to watch.
Every two hours code groups the tasks that point at the same notes, tickets or blockers. A small model
with no tools says of each group whether it is one piece of work, and names it. A group that holds is
researched once, at most 3 a day. Its plan waits for you like any other. A group whose review fails does
not stop the others: it is tried again on a later pass, at most three times until one of its tasks changes.

**Drawings.** With the setting `page.draw_plans` the proposer's process also draws each plan that waits
for you: a picture for each run, and its text in plainer words. It is one model call without tools for
each plan, and off as shipped. The drawings are files on the host, so the page of a joined machine does
not have them.

| Decision | Why |
|---|---|
| Research cannot write, run a command or reach a network. | It starts without your press, when the proposer adds it. |
| A plan may only name tasks it was given. | A made-up task would otherwise be finished by nothing. |
| Your press is for one hash. | You approve what you read, and nothing that came after. |
| Code groups the tasks, the model only judges. | A model that makes the groups finds different ones each time. |
| "Keep these apart" is a good answer. | A plan that nobody needs costs more than none. |

## Discussions

You can talk with Claude about a task, a plan, a held job or a project before you decide. It reads the
code and answers. It changes nothing.

The button for it looks the same everywhere: tinted, so that it is seen at once beside what starts the
work, and never solid like that press. It says *Discuss with an agent*, only *Discuss* in a row of a list,
and *Continue discussion* while one about the thing is open. It stands wherever the thing can be discussed
and started or set aside.

Each question is one read-only session on a copy of the repository, kept for the next question until 12
hours without one. Answers have a thread of their own on each machine, so they do not wait for a coding
run. There are at most 200 a day.

Claude can suggest **details**: single sentences that may go to the agent. You can write your own, and
change them. Only the ones you tick go along when you approve or release, and the service copies them
from its own store. The agent gets the order and those details, and nothing else of the conversation.
Where a detail differs from the order, the detail wins.

While you are discussing something, triage may not start it.

| Decision | Why |
|---|---|
| Nothing of a discussion reaches an agent by itself. | It is thinking out loud. |
| The page names details by number and never sends their text. | What you ticked is what goes. |
| Only you, and a reader's key, can read a discussion. The trace has counts and hashes. | Many programs read the trace. |

## Task Lake

Task Lake turns a **brain dump**, a text as it came, into ideas. You type one on the page, or a program
of yours sends it with a key that can `dumps`.

```
 brain dump BD-7 ──sort──► change VI-12 ──research──► ready ──you approve──► coding job
                      ├──► proposal VI-13 ──survey──► ready ──you approve──► its first steps, as changes
                      └──► note VI-14, kept
```

- **A change** is one small change to one repository. A reading session finds out whether it is needed,
  and how. It may find that it is already done, and sets it aside.
- **A proposal** is something larger. A reading session looks at what exists and writes down the choices,
  what it recommends, the cost and the first steps. Approving it starts research on those steps, not
  code.
- **A note** is a thought to keep.

Every idea must quote the dump, and the service looks for the quote. An idea with no true quote is
refused. An idea whose repository is not clear waits for you to name it. You can say what an idea should
have been, or reject it with one of eight reasons. A dump whose key was limited to some repositories can
never lead to work in others.

Nothing here starts code without your press. Triage can never release such a job. The job says where it
came from, and so does its pull request, but the words of the dump stay in Lightkeeper. At most 40 saves
and 60 sessions a day.

**One conversation is one brain dump.** A program that saves again in the same conversation names the dump
it `continues`. The words are added at its end, and all of it is sorted again. Ideas you had not decided on are replaced by
what the whole text says; what you decided stays, and so do the first steps of a proposal you approved. One dump may
still hold several ideas. The parts of one outcome are one idea, and two are separate only when you would want either
without the other.

**Deleting a brain dump** takes it off every list, with the ideas in it that you have not decided on. A
session at work on it is stopped, and no other starts. What you decided stays, and so do the jobs you
approved. You can delete any on the page; a program can delete only what it saved itself. *Deleted*, on the
same page, holds the last 100, and there you can restore one as it was. Only you can restore.

| Decision | Why |
|---|---|
| The dump is kept as it came. Later words are added, never written over. | Everything made from it can be held against it. |
| A dump that goes on is sorted again as a whole. | Sorted alone, each part of one thought would become an idea of its own. |
| Deleting hides a dump and erases nothing. | A program may delete too, and may get the wrong one. Jobs and the trace still point at it. |
| Ideas are quoted. | A task you never said is the worst thing this could make. |
| A reason is asked for with each no. | "Misheard" and "not worth it" call for different repairs. |

## Learnings

An agent often finds out something that the next one will have to find out again. Every Claude session that
answers in a form is asked for it beside its answer: scouts, each step of a checked job, repairs, research,
the checks of a plan, discussions and Task Lake. Most steps teach nothing, and then the list is empty. The
first look at a job is not asked, because its words are fixed. `learnings.collect` turns all of it off.

A **learning** is a rule of one or two sentences, with what happened that shows it, and two judgements of
the agent:

| Question | Answers |
|---|---|
| What does it apply to? | This project, Lightkeeper itself, other projects of some kind, every project |
| Where would it be written? | A project's CLAUDE.md or AGENTS.md, your global one, Lightkeeper's prompts or settings, a test or script, not sure |

The worker takes the field out of the answer before anything else sees it, so no check, report, commit or
pull request has it. What cannot be sent waits in a file. A session gives at most three. The same words
for the same place are one learning; the same thought in other words is another one. What counts is the
number of runs that met it, not the number of proposals: a job whose steps say it three times is one run.

**Where it holds** is its scope:

| Scope | Holds when | Suggested by the answer |
|---|---|---|
| Project | in one repository | this project |
| Kind of project | in repositories of a kind, which is named | other projects |
| Every project | anywhere | every project |
| Agent flow | in how Lightkeeper orders, limits, checks or hands over work | Lightkeeper itself |

Each may also be held to one step: understand, cross-check, implement, verify, research, challenging a plan,
checking a plan, or `learn`, the [look back](#checks-before-and-during-a-run) at the end of a coding run. The agent's answer is
only a suggestion. *Keep* confirms it or takes your choice, and you can change it afterwards. It is stored
beside the learning, which stays as it was proposed, and the trace has its scope and step, never the name of
a kind. A rule seen in two repositories or more (`global_after_repos`) is marked as one to consider for
every project. Only you move it there.

**What goes together.** The same thought in other words is a second learning. With the setting
`learnings.group`, off as shipped, the proposer's process asks a model with no tools which learnings say the
`same`, `contradict` or `replace` one another. It is given their words as data and answers only with groups
of their numbers. Code keeps a group only of two or more numbers that it was given, and never one that was
suggested before. It runs when there are new learnings, at most four times a day (`grouping.daily_max`), over
at most 150 (`given_max`); a failed call counts. **Each group is a suggestion until you confirm it.** No
learning is changed: a group is a row of its own with a link to each member. Confirmed as the same, they are
listed as one, with their runs and grounds counted together. The one you kept stands for them, or else the one
you dismissed, so a paraphrase of a dismissed one goes with it. *Split apart* takes it back. A contradiction
marks both, and a replacement marks the older ones, from which no task is then made. These calls are kept with
the learnings (model, cost, time, numbers given and answered), not with the [model calls](#the-trace), which
keys that add jobs can read.

The **Learnings** page lists them, those that most runs met first, and can show one scope or step. *Keep* and *Dismiss* are your opinion,
recorded as every decision is. Neither one gives a learning to a session, and no prompt is made from one.

**Keep can lead to a task.** For a learning that you kept for one project, *Make a task from this* shows you the
whole order, which you can change, and then makes a held job for that repository. The order asks for the rule to
be added to its `AGENTS.md` or `CLAUDE.md`, whichever it uses. The evidence is left out unless you add it: it can
hold private detail. It is an ordinary job, saved on hold: it starts on your press and not by triage, its change
is read and accepted like any other, and like any job of yours it may get the first look while it waits. The job
names the learning (`learnings:LN-1`) and the learning names the job. No second one is made while it is open or
after it landed. For every other scope the page only shows the line to copy and where it would go, such as the
[`prompts`](docs/settings.md#prompts) section of your settings. It writes no setting.

**An accepted change to a repository's own instruction file is the only way a learning takes effect.** The rule is
then in the repository for whoever reads that file, and later coding runs do. Claude Code loads no instruction file
for a session of Lightkeeper's, which is started with `--setting-sources ""`. The prompt of each coding step, from
*understand* to *finalize*, tells it to read `AGENTS.md` and `CLAUDE.md` with its Read tool, in the root of the copy
and in the folders it works in. To that session they are the repository's content: conventions for the work, which
widen no permission, change no step's role, answer or order, and excuse no failing check. A run's own edit to one of
them is work to judge, not an order. The words are `graph_instruction_files_words` in `worker/config.json`.

| Decision | Why |
|---|---|
| No session is given a learning. | It is a model's text, made after reading files that anybody may have written. A rule that agents hand to agents could steer all of them. |
| It takes effect only as an accepted change to a repository's instruction file. | You read the order and then the change, and the file is where that project's rules already are. |
| A coding step reads that file as content. Claude Code loads none of the repository's. | A loaded file could stand above the step's own words, and a repository's settings could widen what a session may do. Read with a tool, it can only say how the work is done. |
| The evidence stays out of the order. | It quotes files and errors, and the change may be published. |
| A model suggests what goes together, and you confirm. | A wrong merge would bury a rule, and a learning's words may be written to steer whoever compares them. |
| The pass answers in numbers. | It can then add no words of its own, and nothing it reads can pass into a later order. |
| Where it holds is yours to say. | The agent saw one run. Seeing it in two repositories is a hint, not proof that it holds everywhere. |
| Asked for in each answer, and once more at the end of a coding run. | A step still knows what it stumbled over, which costs a few hundred words. Only a session that sees the whole run sees the repairs and what failed twice. |
| It never touches the result. | A step must pass or fail on its work, whatever it thinks it learned. |
| One you dismissed stays dismissed when it is proposed again. | You have said what you think of it. The count still grows. |
| Only you, and a reader's key, can read them, and the proposer's key while grouping is on. The trace has numbers, never the words. | A session may have read your notes, and many programs read the trace. A job you make from one is read as any job is. |

## Films

Off as shipped, and macOS only. A film is 30 to 45 seconds that explain one thing you have to decide on:
a critical task of a scout, or a plan.

A model of OpenAI, reached through the `codex` command with your ChatGPT login, writes a storyboard:
scenes from fixed layouts, as data. Code checks it, draws every slide and lets the system's voice read
it. Code shown on a slide comes from quotes that were checked, never from the model. If anything is
missing, there is no film, and the reason is kept. No task or plan waits for one.

`films.on` turns it on, and the text of the task or plan then goes to OpenAI before you decide on it.
`films.never_send` names owners on GitHub whose tasks never become one. Files under `/usr/bin` do the
drawing and the voice; `ffmpeg` joins them and is yours to install.

| Decision | Why |
|---|---|
| Off, and one switch. | It is the only thing that sends your text to another company, apart from the agents themselves. |
| The model gives data and our code draws. | Text from a model can be wrong, and a slide must not show code that does not exist. |

## Trash, bell and what needs you

**The Trash** holds what you said no to: a task you declined, a scout's proposal you dismissed, an idea
you rejected, a plan you dismissed, a job you cancelled before it ran. Nothing leaves it by itself.
Restoring puts a thing back to where it waits for your yes, and starts nothing. Emptying takes exactly
the items the page showed. It does not touch the trace.

**Needs attention** is the list of [what failed](#when-something-fails) and waits.

**The bell** shows three things: what needs you, what agents are putting right, and the history of both.
The history is read out of the trace, so it is complete from the first day and the same on every page.
What you have read is one mark, moved forward when you open it. A press on the page that failed is told
to the service, so it is in there too.

A notification says when a job waits for your release, a result waits to be read, a plan waits, a delivery
or merge failed, or a verified run stopped with work left to decide on. An event of an earlier attempt or
round notifies nobody.

| Decision | Why |
|---|---|
| Declined things are kept until you empty the Trash. | A no can be a mistake. |
| A restored thing still needs your yes. | You said no once. Taking it back to look at is not a yes. |
| No table of notifications. | What is worked out from the trace cannot drift from it. |

## The page

A plain web page, served from this machine by `ui/server.js`. `lightkeeper up` prints a link to it,
`lightkeeper open` a new one. How it is built is in [ui/README.md](ui/README.md).

| Page | For |
|---|---|
| **Today** | What is yours to start, what is at work, what agents approved, and what cannot start yet. The first steps, while Lightkeeper is new |
| **Needs attention** | What failed, with one press for each |
| **Review & merge** | Results to read, pull requests to merge, and what stands in the way of one |
| **Task Lake** | Ideas you said or typed, and what each came to |
| **Activity** | What runs in the background, in three tabs. **Activity**: one row per project, with coding, research and scout runs, their results and what runs next. A view only. **Flow**: where every agent stands in the steps of its run, and what waits in line for one. A view only. **Terminals**: a map of every session at work and how it is going, and each run while it happens. You can watch, not type |
| **Scouts** | What they proposed; each project, how often it is looked at and whether research watches it. Research is started here |
| **Sources**, **Machines**, **API keys** | Connected software, and triage; your machines; keys |
| **Learnings** | What agents propose to remember, on what grounds and where each holds. No session is given one |
| **Trash** | What you said no to |
| **A job** | Its order, its result with the diff, what checked it, and everything that happened |

**Reading and accepting.** A result is read on its own page, and accepted there or, to be merged,
together with others from Review & merge (*Several at once*). The page says what is
published: before you accept, nothing. It shows the diff, with the files that can run by themselves
first, and says what the diff leaves out. There is one button for each way, and a reason for each that is
missing. A second step names the commit, the branch and the machine, and lets you tick the tasks it
finishes. When anything changes in the meantime, that step closes and says so. Open pull requests can be
merged from Review & merge, one or several. Where something is wrong with a merge, a check that failed or
is still running for one, the step shows it and waits for your reason, which is recorded (*Results and
delivery*).

**Today** is one list of run requests, one row for each thing that waits for your yes: a held job, a task
of a source, an idea from the Task Lake, a task a scout proposed, a plan. A filter narrows it to what is
ready, what needs approval, what agents approved, what needs attention, or one type of work. The second
tab is what is at work, the third what agents approved. What cannot be started, and ideas and questions,
are under *More lists*. A task that was checked against the code, or sent before and came to nothing, says
so before you press. One that was found to be done already can be closed, in two presses.

**Several at once.** A page allows only its own presses on several rows: Today starts, releases and
declines, Review & merge merges open pull requests and accepts results to be merged. *Select all* leaves ideas
out. A confirmation names every row, its commit, how much it changes and each task a merge would finish, and says
that it accepts results without showing their changes. A result is accepted this way only when a list can say all
there is to know before a yes. One with files that can run by themselves, a change that was cut, a task that
changed since, something the checks hold against it, or something the last step found that is to be seen first (a CI
check not shown to pass here, an open point nobody accounted for, another task it may finish) has to be opened, and one that has a concern is left for you
to open. One merge of a plan goes through at a time. Checked work is merged only into the commit it was checked on, so
of several changes for one branch it is left as it is when another goes first, and nothing follows it in the same batch.

**A new job** is created and run, or saved on hold. The first releases it with that one press, and the
page says so if the answer to the release is lost.

**How it is kept safe:**

- The page's server holds the keys. No browser gets one, and every answer is searched for keys before it
  is passed on.
- The link works once and sets a cookie. Every call also needs a second secret that stays in that tab,
  because a browser sends cookies to every port of a machine.
- A call with another `Host` or `Origin` is refused and written to `refusals.jsonl`.
- Only calls on a list are passed on. Connectors' and workers' calls are not on it.
- What agents and tasks say is shown as text. Links and images in it are never made live, and invisible
  characters are shown.

The page cannot run commands. Where one is needed it shows it, to copy.

**The tabs of Activity.** Flow and Terminals have no line of their own in the sidebar. A row of tabs at the top
of each of the three leads from one to the others, and Activity is marked in the sidebar while any of them is open.
Each keeps its own address (`#flow`, `#terminals`, and `#terminals=` with a job for one run), so links to them and
the browser's back button work. How many runs are at work stands on the Terminals tab and on Activity's line.

**The map in Terminals.** Terminals opens on a map: a card for every session at work, under its project, with the
runs of one plan under that plan. Pressing a card opens the run's tab, or for a scout its run on Activity.
*Tabs* shows the runs one at a time. A run that ended keeps its card as long as its tab. The map fits the window
until you drag it or zoom, and *Fit* goes back. Cards that would be too small to read leave out their lines and
keep the title and the state.

| On a card | When |
|---|---|
| *Starting* | A machine took the job and has not begun |
| *Working* | Something was written in the last 3 minutes. Always for a scout, which sends nothing until it ends |
| *Quiet* | Nothing for 3 minutes |
| *May be stalled* | Nothing for 10 minutes, or for 25 while a command or a subagent has not returned |
| *Stalled* | Its machine stopped reporting |

- Silence counts from the last entry of the transcript, or from the start of the round or step when there is none
  yet. The card says what the session waits on. The times are the `map_*` values in `ui/config.json`.
- A card has at most three lines: what the agent said, the commands it ran, the files it changed and what failed.
  What it read and other output are in the tab only.
- Checks before a job, Task Lake and discussions are not on the map.

One call, `GET /v1/sessions`, answers for all of them. The service keeps the last lines of each session in memory and
reads only what was added since it was last asked. It does so only when asked, and writes nothing. The page
asks every four seconds, and only while the map or Flow is open and the window can be seen.

**Flow** is the graph of the runs as a table, with a list for each state: *Understand*, *Cross-check*, *Implement* and
*Verify*, *Finalize* and *Learn* for coding, and under them two for research. Two states share one line, and its point
shows the way. The graph
ends at what waits for you, and counts what landed in a week.

- The states, their order and the ways between them are not the page's. The service sends its own graph with every answer
  (`WAYS` in `queue_service/execution_graph.py`), and a test holds that to the code that picks the next step. A state that
  is added there has its queue on the page at once. Until the service answers, nothing is drawn.
- On the left is the line for a machine, in the order the service hands jobs out, those you sent back first, each with
  what keeps it. Over it are the jobs that are being checked, under it how many wait for you to start them.
- **Only that line waits.** A run keeps its machine from the first step to the last, so the queue of a state holds what is
  being worked on in it now. One that is handing its result in stays in the last.
- *Learn* is where a coding run comes however it ended, and says so. A run that went there early has only the states it
  went through joined in its loop. Under it stands how many learnings wait to be read, with a link, for a reader who may
  read them. A job's page says how many its run proposed, with the same link, and never their words.
- An agent is one line: its loop, with the states that are done joined and the one it is in filled, its title and its
  clock. It says which time it is there when it comes to a state again, and how it is going when that is not well.
- The ways back of coding run over the table and those of research under it. The dashed one is what you send back.
- Pressing an agent opens the way it went, how long each step took and its last lines, with links to watch it or open
  the job. Something that goes on to another queue glides there.
- What has no steps, such as a plan check, a merge repair or a scout, stands in a table of its own, *In one step*.

How an agent is going is said as on the map, from the same call, asked only while Flow is open and can be seen.

**When a press fails** the page says so and keeps it. A read the service could not answer just then is asked
once more. A write is never sent twice: where the server itself releases a job and the answer is lost, it
reads the job to see which it was. With the setting `diagnostics.explain_failures`, off unless you turn it
on, a session that has no tools also says in plain words why the press failed. It is given the kind of
press, the error's code and the job's state, never text from a task, and each call is written to
`action-diagnostics.jsonl` in your state folder before it is made. A press about a key is never explained.

The sidebar groups them, **Your move** and **Background**, and under them lists your sources with Scouts, and your
machines with the API keys. It never scrolls, and the lighthouse at its foot always shows: in a short window
the lines stand closer first, and then the lists of sources and machines are shortened, with an **N more**
link to their page. A source or machine in trouble is the last to go, and a red lamp on the link says that
one did. Only a window lower than the app allows can make it scroll, under a large zoom. On a narrow screen
it folds behind a **Menu** button. Links to the pages that Activity and Scouts replaced still open what took their place. A
job's page leads back to the page you came from. The board is read in one call, with each checked job's
review packet in short, and never two reads at a time.

**It looks like** a harbour with a lighthouse. Light and dark follow the sun, worked out from your time
zone alone. It is decoration, in `ui/web/lib/shore/`, and nothing depends on it.

**An idle page costs next to nothing.** While the page is hidden or its window has no focus, nothing on it
moves. Otherwise the scene has a few frames a second, and more only while you are doing something with it
or a bird is out over the page. With reduced motion it is a still picture. Flow rests in the same way.

| Decision | Why |
|---|---|
| Joining again without a page ends the keys that could approve from there, on the host first. | Otherwise a working key to approve would stay in a folder where nobody expects one. |
| A part that cannot be started again does not end `up`. It is said and tried again, and the worker goes on. | An old Node that was removed, a cleared log folder or a full disk must not cost a running agent. |
| `up` sends other machines the programs and the code of its own version, whatever the checkout holds now. | A `git pull` under a running `up` would otherwise mix two versions until the restart. |
| Merging is on its own page, and Today starts things only. | A press that publishes does not stand in a row of presses that start work. |
| Approving and accepting are on the page only. | It is the one place that shows what you say yes to. |
| What the map says of a session is for looking at. It ends and restarts nothing. | Nothing is printed while a model thinks or a long test runs, so silence is no proof. The limits of a run and its lease end it. |
| The map's call is for the approver only. | Its lines are the output of a run's steps, which no other key may read. |
| No build step and no packages. | What you read in the repository is what runs, and there is nothing that could be swapped on the way. |
| The keys stay in the server. | A page can be tricked. It cannot give away what it does not have. |
| The page does not decide what is allowed. The service answers `can_start`, `why_not` and `ways`. | A rule that is written twice is soon two rules. |

**Scenery.** `page.scenery` is `full`, `calm` or `off`. With it on, a coast lies behind every page and cloud
along the sidebar's edge. What waits on you stands as fog in the margins, never over words, and is gone at
zero. The lighthouse's beam rests on the first waiting row of Today and sweeps once for real news between two
reads: green for a merge, red for a failed run, amber for what newly needs you (a run, an open task, a
scout's proposal or a Task Lake idea). Nothing is news on the first read of each. An open dialog lies in haze. Flow has only a faint coast. Terminals has harbour lights,
Activity a shoreline, and an empty Needs attention a low tide. Pictures show only what the page already holds.

They are decoration only: hidden from screen readers, taking no pointer, focus or scroll, and the page works
without them. Words keep a solid ground or stay readable on the coast. One loop moves what moves, a few frames
a second, and not at all while the page is hidden or unfocused or motion is to be spared. `calm` halves the
coast and beam and keeps the fog along the foot. `off` adds nothing.

## What is not here yet

**Nobody has tried** these. The code is there, and tests cover it with stand-ins on one Mac:

- a real agent, held by a real sandbox, on Linux. The app has only been started in a container that
  forbids the sandbox, with a pretend agent;
- starting at login, on either system;
- two real machines, connected over a real network;
- delivering to the real GitHub: opening, updating and merging a pull request;
- the page, driven by a person, with real agents working behind it.

**It does not do** these. What we know about each is in the [backlog](docs/backlog.md):

- work without a host, or hand the host's role to another machine with one command;
- run agents other than Claude Code;
- run on Windows;
- let a scout run a repository's tests, or look up known security holes.

**It is not made for** several people who share one installation, for work other than code, or for
changing its own prompts from what it learns: [learnings](#learnings) are given to no session. A repository with submodules, with SHA-256 objects or with
a git filter of its own cannot be worked on. Nothing helps you go back to an older version: keep a backup
of `state/` if you want that way open.

| Decision | Why |
|---|---|
| What nobody has tried is said to be untried. | A test with a stand-in shows that the code does what we meant. It does not show that we meant the right thing. |
| One person for each installation. | Sharing one needs answers to who may approve, and who may read what. There are none here. |
