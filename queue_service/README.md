# Queue service

The trust root of Lightkeeper. It holds the jobs, decides which machine may run each one, records every
state change in an append-only trace, stores run transcripts, and is the only part that merges or closes
pull requests. Design and reasons: [`../SPEC.md`](../SPEC.md).

Python 3.9 standard library only. Nothing to install.

## Run

```sh
python3 -m queue_service serve          # Ctrl-C or SIGTERM stops it
```

It listens on a Unix socket in Lightkeeper's own folder, `state/service/queue.sock`, for the other parts
and for machines that come over SSH, and on `127.0.0.1:8747` for your own other software. `port` in
`config.json` changes the port, and `null` opens none. There is no setting for an address. Every path is
a place in that folder: `--home DIR`, else `LIGHTKEEPER_HOME`, else `~/.lightkeeper`. Only one service
runs in a folder at a time.

A call whose `Host` is not a name of this machine is refused (`421 wrong_host`) before anything else is
looked at.

## API keys

One role each (SPEC, API keys). `keys` opens the database itself, so it works while the service is
stopped.

```sh
python3 -m queue_service keys roles     # what each role can do, and what a leaked one could do
python3 -m queue_service keys create desk-worker --role worker --machine desk
python3 -m queue_service keys create home-tasks --role source --source home-tasks --repo octo/demo --expires 90d
python3 -m queue_service keys list
python3 -m queue_service keys rotate home-tasks [--overlap 10m]   # 0 after a leak
python3 -m queue_service keys revoke home-tasks
```

A reader key takes `--can results`, and may then read only jobs, what runs came to, and machines.

`create` and `rotate` write the key to `state/keys/issued/NAME.env` and print the path, so no key ends up
in a terminal's history or in the transcript of an agent that ran the command. `--out FILE` names another
file, `--out -` hands the key to the program that reads it, and `--show` prints it, on a terminal only.

What a key may do never changes: to change it, make another. A name is never used twice, so an actor in
the trace is always one holder. A source key can do only what its `--can` lists: `tasks`, `results`,
`dumps`, `signals`.

From the page, `POST /v1/keys` makes only keys of roles `source`, `sender` and `reader`, and only with a
confirmation from `POST /v1/keys/confirmations` for exactly that key (`key_routes.py`). Keys that decide
or run work are made on the host. An old key that is still in use, and calls with a key nobody holds, are
in the trace (`key.refused`, `keys.unknown`), never with any part of the key.

## Worker events

`POST /v1/events` refuses an event only for a forbidden kind, a job this machine never claimed, or a
malformed id, ts, summary type or detail type (including a non-finite number); the first two are also
traced as `access.refused`. Values that are merely too big are kept, not refused, so an event never lands
in a worker's dead-letter file for its length: a summary over `limits.event_summary_max` is cut and its
full text kept in `detail.summary_full` (`summary_truncated: true`); a detail over
`limits.event_detail_max_bytes` keeps its keys with long values cut (`detail_truncated: true`,
`detail_bytes`); a `ts` outside 0 to `received_at + limits.event_ts_max_ahead_seconds` is stored as
`received_at` with the original in `detail.ts_given`. The body limit for this one route is
`events_max_body_bytes`, and the service refuses to start if that is too small for a full batch of
`limits.events_per_request_max` events within the per-event limits.

No request body is read until the key, route and role have passed, so the transcript and events limits
are open only to workers on those routes.

Bodies are strict JSON: `NaN`, `Infinity`, a float that overflows and an integer longer than
`limits.json_int_max_digits` are refused, because a browser cannot parse them and one stored value would
break every trace page that holds it. On most routes that is `400 bad_json`; on `POST /v1/events` only
the event that carries it is `rejected`, so one bad event never holds a worker's outbox back. Half of a
surrogate pair in a text field, which SQLite cannot store, is refused the same way: `400 invalid_field`
with the field's name, or that one event. Events are
stamped with the attempt and round of the posting machine's latest claim of the job, so late outbox
events stay with the attempt they happened in.

## Slow or idle clients

Every socket read and write gives up after `request_timeout_seconds`. At most `max_connections`
connections are served at once (one thread each); the next one gets a `503 server_busy` straight away.
Event streams have their own caps, `max_event_streams` in all and `max_event_streams_per_key`, answered
with `503 too_many_streams`, so long-lived streams never take the slots short calls such as renew and
accept need. A stream sends its headers as soon as it opens, before the first event, and ends when its
key does.

## Merge concerns and task checks

`merge_concerns.py` says what is wrong with work about to be merged and requires a reason (SPEC, Results
and delivery). `task_checks.py` hands waiting orders to a machine to be read against the code while triage
shadows or acts (SPEC, Triage). Their words and limits are the `merge_concerns` and `task_checks` blocks of
`config.json`. A task check is not a job: it has an id of the same shape, and no job route answers for it.

## Pull requests

Nothing is published before `POST /v1/jobs/{id}/accept`, which names the commit and the way: `branch`,
`pull_request` or `merge` (SPEC, Results and delivery, `results.py`, `deliveries.py`). The machine that
made the result then asks for it and delivers it.

A merge takes only a same-repo pull request (`isCrossRepository` false) on the job's branch, at the
accepted commit, into the job's `base_branch` or, when that is null, the repo's default branch. Reject,
requeue and cancel close the job's open pull request with `--delete-branch` when `delete_branch_on_close`
is true, and `job.pr_closed` says whether the branch was deleted (`detail.branch_deleted`). A pull
branch with a commit that no result of the job made is never deleted. A pull
request whose head is not the job's branch, or comes from a fork, is left open and traced as
`job.pr_close_failed`. `gh` runs in the state dir with git discovery stopped there, so `--delete-branch`
never touches a local checkout.

Every `pull_request_look.every_seconds`, and soon after a delivery, a merge or a fix (`news_seconds`, never
closer than `gap_seconds`), the service reads up to `most` open pull requests (`merge_watch.py`, SPEC, Results and
delivery). It records the ones merged on GitHub, keeps what would stop the merge of the others, and writes on the
job commits that no run made. It only reads GitHub, and does nothing without a signed-in `gh`. A look older than
`stale_after_seconds` is dropped.

`base_branches` says which branch a repository's work goes into, and which it never goes into directly
(`{"octo/demo": {"branch": "stage", "never": ["main"]}}`). People set it as a project's `work_branch`.

A repo listed in `forks` (repo → fork) has its branches pushed to the fork. Accepting stamps the fork on
the job as `head_repo`, and merge and close then require the pull request to come from exactly that fork
instead of from the repo. gh skips a fork's branch on `--delete-branch`, so the service deletes the job's
branch in the fork itself (`gh api --method=DELETE`) and the merge or close event says whether it did.
Use it for a repo whose pull-request CI holds secrets: GitHub gives a pull request from a fork none.

A transcript can be uploaded by the machine that ran a session in any status, also after a requeue: the
attempt each session started in is kept in the `sessions` table and decides where the transcript is
stored.

While a round runs, its worker posts the transcript's new lines as live output. They are kept under
`live/` in the state dir, read by byte offset with `GET /v1/jobs/{id}/live`, and removed when that
round's transcript is stored. No event is written for a chunk: the copy is for watching, and the
transcript stays the record.

`GET /v1/sessions` answers how every session at work is going, for Flow and the map on the page, and which waiting jobs are being checked. `sessions.py` keeps a few lines
of each in memory (`live_digest.py` picks them) and reads only what was added since it was last asked, at most
`sessions.tail_bytes` unless one line is longer. It works only when asked, and writes nothing.

## Run outcomes

Every report leaves a row in `run_outcomes`: what the run said last, the key of its failure, the run's
own structured answer, and a status the service reads from those (`completed`, `failed`, `paused`,
`blocked`). It also says how that commit went out (`how`, `pr_url`), once it did. `GET /v1/run_outcomes`
answers the last 14 days with counts by status and by failure mode. Nothing a worker puts in a report's
`run` can refuse the report: a field that cannot be taken is dropped and named in the row's `problems`.

When `LIGHTKEEPER_RUN_OUTCOMES_EXPORT` names an absolute path, the same window is written there at start
and after every report, decision and delivery, as `lk-run-outcomes/1`, for other software to read. A
write that fails is logged and fails nothing; the next one rewrites the whole file.

## The bell

`GET /v1/notifications` is the history the app's bell shows, read out of the trace by `notifications.py`
(SPEC, Trash, bell and what needs you). To tell of another event kind, add it to `KINDS` there and its
words to `notifications.words` in `config.json`. Nothing is stored for it but how far it was read, which
is an event too.

## The decision record

Everything the owner decides leaves a row in `decisions`, written with its trace event: the gate, their
choice, what it was about at that moment, and what triage had advised (SPEC, The trace). `GET
/v1/decisions` reads it. A new event kind an approver can cause belongs in `KINDS` or `RESULTS` in
`decisions.py`, and a new approver call in the lists in `tests/queue_service/test_decisions.py`, which
fails until it is there.

When your setting `service.keep_copy_of_record_in` names a folder on another disk that is there, every
decision and the whole trace are copied there every five minutes, one JSON line each, a file a month.

## Scouts

`scouts.py` holds the registry, the schedule and every run's record (SPEC, Scouts); `scout_events.py`
what wakes a scout besides its clock, and what other lists have open; `projects.py` the project list,
which the workers fill, and where the owner placed each project; the levels and any suggested starts are
under `scouts` too; `scout_routes.py` the calls and who may make them; `scout_schema.py` the tables;
`films.py` the films of critical tasks (SPEC, Films). There is no timer: a run starts when the scout's
machine asks for work and the scout is due. Limits, the words of the work order and the most tasks that
may wait on the owner are under `scouts` in `config.json`.

## Layout

| Module | Holds |
|---|---|
| `jobs.py` | The rules: state machine, routing, leases, both gates, worker events. No HTTP. |
| `server.py` | Where the service listens, the order of the checks on every call, connections and slow clients. |
| `api.py` | The calls, the role table, body limits, the request log, the event stream. |
| `store.py` | SQLite schema (WAL), file modes, `BEGIN IMMEDIATE` transactions, the append-only triggers. |
| `trace.py` | Writing and reading events. |
| `keys.py` | API keys: the roles, what a key may be, making, replacing and taking one away, who holds one. |
| `key_watch.py` | What is counted about keys while it runs: refusals, last use, how often a source calls. |
| `key_routes.py` | The HTTP calls about keys, and the confirmation that making or replacing one needs. |
| `pull_requests.py` | `PullRequestHost` and `GhPullRequestHost`, the only code that knows `gh`. |
| `transcripts.py` | Transcript files, one per job, attempt and round, never overwritten. |
| `run_outcomes.py` | What each run came to (SPEC, The trace): the row a report leaves, the status read from it, the 14 day window, and the file written for other software. |
| `decisions.py` | The decision record (SPEC, The trace): what counts as a decision, and what is kept with it. |
| `decision_archive.py` | The copy of the record and the trace in a folder you name. |
| `live_output.py` | A running round's live output: an append-only file per attempt and round, read as whole lines. |
| `sessions.py`, `live_digest.py` | Every session at work and how it is going, for Flow and the map in Terminals. |
| `validation.py` | Checks for every caller-controlled value that reaches SQL, a path or `gh`. |
| `results.py`, `deliveries.py`, `delivery_routes.py` | Results, and what you accept: which ways there are, and what a machine is to take out (SPEC, Results and delivery). `states.py` names the states. |
| `preflight.py`, `premise.py` | The check before a run, and where a problem was seen. |
| `execution_graph.py`, `review_gate.py`, `final_reports.py`, `task_dispositions.py` | The steps of a checked run, and what you are shown to decide on. |
| `research.py`, `plan_outcomes.py`, `fixes.py` | Plans, the check of a plan as a whole, and the repair of merges that failed. |
| `places.py`, `worker_about.py` | How much a machine is doing, and what it says of itself. |
| `recovery.py`, `attention.py`, `background.py`, `notifications.py`, `trash.py` | What is tried again, what needs you, how triage and the proposer are doing, the bell, the Trash. |
| `scouts.py` and `scout_*.py`, `projects.py`, `films.py` | See [Scouts](#scouts). |
| `modules.py`, `links.py`, `task_sources/`, `task_lake/`, `discussions/`, `learnings/` | See [Adding a module](#adding-a-module). `links.py` keeps what led to what. |
| `owner_settings.py` | Your settings: what was read, what a worker may have, whether the file is still right. |
| `model_calls.py` | What triage and the proposer were given, and what they said. |
| `config.json` | Every tunable value and every message and summary template. |

## Test

From the repo root:

```sh
/usr/bin/python3 -m unittest discover -s tests -t .
```

The service tests are in `tests/queue_service/`: unit tests of the rules with a fake pull request host
and a clock they move, and HTTP tests against the real server on an ephemeral loopback port in a temp
state dir. No test calls `gh` or GitHub.

## Execution graphs and private run history

The shipped `graph.repos` setting in config.json is `["*"]`: every new job uses version 2 (SPEC, Checks
before and during a run). Name exact repositories to keep it to those, or `[]` to stop new admissions;
every other repository keeps the single-turn protocol. Combining the wildcard with other entries is
invalid. The service pins the version when it inserts a job. Children and integration checks inherit
their parent's version. A worker is given only the versions it names in `graph_versions`. The defaults
allow 7,200 seconds and $10 for all attempts at a job. When a job is made from a task of a connected source, the service
fills in the digest of the text it was made from (`source_keys`). A job goes on when its source changes
the task; the change shows when the result is reviewed, and the approver can answer it by naming the
version they have seen (`changed_tasks_seen`). A job that was not checked in steps says it in
`changed_tasks`, `{ref: revision}`, while its result waits. So does every coding job that failed, was stopped, rejected or cancelled,
because a new attempt keeps the text that was approved. A ref that belongs to no source needs no digest, because
nothing could change it. See [Sources and connectors](../SPEC.md#sources-and-connectors).

Opening the store makes the tables and indexes that are missing, and adds the few columns that came later
(`store.ADDED_COLUMNS`). It changes nothing else that is there. A job keeps the version of the graph it was made with. The ordinary outcomes window does
not expire the report archive. With outcomes export enabled and graph jobs present, `task-results.json`
beside that export carries a bounded projection per ticket. Keep the SQLite file, transcripts, backups
and worker spools private.

Routes below are relative to `/v1/jobs/{id}`. Attempt numbering starts at one and API rounds at zero.

| Role | Route | Contract |
| --- | --- | --- |
| Worker | GET `assignment`, POST `node_result` | The service returns the next node and validates the cursor, session, input digest, lease, answer and evidence. Identical retries of the same step return the receipt. |
| Worker | PUT `answers/{seq}` | Upload base64 chunks by byte offset with attempt, round, session, total and SHA-256. Use 0 for single-turn jobs. A recovery upload for a sealed round must match its recorded machine and session. It cannot promote a verdict. |
| Approver, reader | GET `final_reports`, GET `final_reports/{attempt}/{round}` | Index, then full private assessment, original responses and any separate late supplements. |
| Approver, reader | GET `plan_assessment`, GET `review_packet` | Current integration evidence and actionable decisions. An older assessment remains stored after the set of heads changes. |
| Approver | POST `accept`, POST `merge` | Supply `head_sha` and the `packet_digest` of the report you read. `refs` names the tasks it finishes. |
| Approver | POST `actions`, `disposition`, `closure_intents` | Record human decisions against a current packet. Acknowledging a blocker leaves it active. `closure_intents` marks tasks done after the work landed, and their sources read of it. |

The host must report the tested base and reviewed head before merge and confirm the same head on the
intended branches after merge. The service keeps same-repo graph branches during this confirmation.

## Reviewing a pre-flight hold

All coding orders pass through `preflight.py`, including plan blocks and feedback rounds. The service
screens the order at admission and before dispatch. Read-only research and integration jobs remain
separate. A text match puts the order in Held. Open **Review hold** to see the reason. The approver can
cancel the job, correct the source and send a new order, or acknowledge the current finding. No hold
closes the source ticket.

An idle worker can evaluate a held order before release. An order released immediately gets the same
check on its way to dispatch. In either case the worker must check the current inputs again before a
coding lease. No background process is required beyond the worker. Update workers and service together. A
worker lacking `preflight_version: 1` cannot claim coding work while the model gate is active.

* `POST /v1/claims` can return `job: null` with a `preflight` offer. The worker returns the offer's
  token, job ID, attempt, round and result as `preflight_result` on the next claim. The offer expires
  after 15 minutes. Only a returned job confers a lease.
* A coding job may carry a `premise`: where its creator saw the problem (SPEC, Checks before and during a
  run, `premise.py`). It is copied from a scout's task, or sent with the job. The check returns its state
  and the files it opened, and neither changes the decision.
* The approver can read `GET /v1/jobs/{id}/preflight` for the complete decision history, including the
  original verdict, citations, cost and acknowledgments. Use this history to audit holds. Cached answers
  repeat the original cost. Count each session only once.
* A held finding requires `preflight_digest` on the usual release request. The UI pins the digest when
  opening confirmation. Acknowledgment applies only to that evidence. An interrupted check needs a
  successful retry. A triager cannot acknowledge a hold.
* In `config.json`, `preflight_mode` controls the model check. `shadow` records findings without blocking
  dispatch and `off` skips model work. The default `enforce` holds cited blockers, disproved premises and
  already-completed orders. Uncertain findings go to the graph for independent review. Jobs without
  that graph wait for human review. Failed checks require a retry. The text rule remains active
  in both modes. Each hold is reviewed on its own.

Pre-flight evidence accompanies the sealed round report. Review of the delivered commit, its tests, open
actions and ticket closure remains a separate decision.

## A merge waits for GitHub's checks

A merge you asked for while the checks still ran happens once they pass (`merge_when_green.py`; SPEC, A merge waits
for its checks). `merge_when_green.automatic` and `merge_when_green.wait_seconds_max` govern it.

## Failed merges go to a session

A merge you asked for that fails is handed over by the service itself (`merge_repair.py`; SPEC, A merge that fails
is put right), one session for each, or, for checked work, started over. `fixes.automatic` and
`fixes.automatic_tries_max` govern it.

By hand, `POST /v1/fixes` with the job ids of merges that failed makes one `fix` job for each machine that made
them (SPEC, Results and delivery, `fixes.py`). It takes only merges this service recorded as failed at
the commit still in the open pull request, or ones its latest look found a stop on that a session can put
right, asks GitHub for the reviews, checks and conflicts behind each,
and answers with what it handed over and what it left out, with the reason. A reviewer's request for CI,
deployment, secrets or installs holds the fix, as it would any order.

While a fix is live its jobs carry `fix_job` and answer `409 being_fixed` to accept, merge, send back and
reject. Cancel the fix to have them back. Words and limits are under `fixes` in `config.json`.

## Adding a module

A module adds one kind of thing to the platform (SPEC, The trace): its own tables, calls, runs and
events, in the same trace. `task_lake/` is the first and the one to copy. A folder here holds:

| File | Holds |
|---|---|
| `__init__.py` | Its `MODULE`: name, path, ref prefix, and the functions below. |
| `schema.py` | Its tables, all named `<module>_…`, and the three reads the platform makes: which machines it keeps busy, what a run is about, and how to describe one of its refs. |
| `routes.py` | Its calls, all under its path, each with the roles allowed. |
| `service.py` | Its rules. A change and its event go in one transaction, through `jobs._record` with a `subject`. |
| `config.json` | Its settings, event summaries and messages. Event kinds start with `<module>.`. |

Then add it to `installed()` in `modules.py`. The service checks the module when it starts and refuses
one that reaches outside its name. `task_sources/` is the other kind: it runs nothing, its refs start
with the id of a source, which is a row, and it answers `modules.Tasks`, because its tasks are written
elsewhere and can change. Give each thing a ref, link what led to what with `links.add`, and `GET
/v1/trajectory?ref=` follows it from its beginning to its pull request.
