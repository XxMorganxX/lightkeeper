# A tour of the code

Where to start reading, one task followed from the program that sends it to the branch it becomes, and
the parts to be careful with. [SPEC.md](../SPEC.md) says what the parts are and why. This page says where
they are. For ready-made steps, see [common changes](common-changes.md).

[The parts](#the-parts) · [where to start](#where-to-start-reading) · [one task, end to
end](#one-task-end-to-end) · [what holds a session in](#what-holds-a-session-in) · [the other kinds of
work](#the-other-kinds-of-work) · [trying the service](#trying-the-service-by-hand) · [crashes and
restarts](#crashes-and-restarts) · [`up` and the other machines](#up-and-the-other-machines) · [the
page](#the-page) · [the tests](#the-tests) · [the delicate parts](#the-delicate-parts)

## The parts

| Part | Runs | Does |
|---|---|---|
| [`queue_service/`](../queue_service/README.md) | On the host, once | Holds the queue and the record, decides who may do what, answers the HTTP API |
| [`worker/`](../worker/README.md) | On every machine | Asks for work, runs agents, keeps results, delivers what was accepted |
| [`ui/`](../ui/README.md) | On the host, and on machines that joined | A small local server with the page. On the host also two passes, each a process of its own: triage and the research proposer |
| `lightkeeper/control/` | When you type `lightkeeper` | Sets a machine up, starts and watches the other three, reaches other machines |

They talk over the HTTP API only, and none imports another. What they share is in `lightkeeper/common/`
and `lightkeeper/settings/`. `tests/test_parts_stay_apart.py` holds them to it.

Nothing ever calls a worker. It asks, on a timer, whether there is something for it. So a machine needs
no open port, and one that sleeps misses nothing.

## Where to start reading

1. [`queue_service/api.py`](../queue_service/api.py): `ROUTES`. Every call and who may make it.
2. [`queue_service/task_sources/service.py`](../queue_service/task_sources/service.py): `approve`. One
   gate, in one transaction.
3. [`worker/loop.py`](../worker/loop.py): its opening comment, then `Worker.run_once` and
   `Worker.process`.
4. [`queue_service/execution_graph.py`](../queue_service/execution_graph.py): `route`. What comes after
   what in a coding job.
5. [`worker/graph_runner.py`](../worker/graph_runner.py): `GraphRunner._drive` and `execute`. How one
   step is run.
6. [`worker/run_settings.py`](../worker/run_settings.py): `build_settings`. What holds an agent in.
7. [`queue_service/deliveries.py`](../queue_service/deliveries.py): `accept`. The other gate.

Most files begin with a comment on what they are for. Tests are named after behaviour, so `grep "def
test_"` on a test file sums up the code it covers.

## One task, end to end

### 1. A program sends it

- `TaskSources.sync` in [`task_sources/service.py`](../queue_service/task_sources/service.py) takes a
  list. `TaskShape.task` in `shape.py` checks each task, and `_offer` keeps it.
- **Hands on:** a task with a `revision`, the digest of exactly what an agent would be given of it
  (`revision` in `order.py`).
- **Surprise:** one bad task never stops the others, and the same list sent again writes nothing.

A job that you write yourself skips this and the next step. `JobService.add_job` in
[`jobs.py`](../queue_service/jobs.py) makes it `held`, and `release` lets it go.

### 2. You approve it

- The press is `approveTask` in [`ui/web/work/task_acts.js`](../ui/web/work/task_acts.js). It goes to the
  page's own server, `forwardApi` in [`ui/server.js`](../ui/server.js). That looks the call up in the
  list of what a browser may do (`resolveApiRoute` in `server/route_allowlist.js`) and adds the key.
- The service answers with `TaskSources.approve`: it makes the job, with the whole order as its text, and
  says in the same transaction that the task may start.
- **Hands on:** a job, `queued`.
- **Surprise:** the page sends the `revision` that was on the screen. If the task has changed since, the
  press is refused.

### 3. A machine takes it, after a first look

- `Worker.run_once` calls `POST /v1/claims`, which is `JobService.claim`. `places.py` says whether the
  machine has room, and `_better_placed_machine_takes_it` whether another should have it.
- The first answer is not the job but a look at it. `evaluate` in
  [`worker/preflight.py`](../worker/preflight.py) runs a session that can only read, and the next claim
  brings what it found. `finish` in `queue_service/preflight.py` decides.
- **Hands on:** the job, `claimed`, with a lease, or `held` again with the reason.
- **Surprise:** a job that you added yourself gets this look while it still waits for you, so that you
  can read the finding first. That is a session before any press.

### 4. It gets a copy of its own

- `Worker.process` calls `prepare_new_run`. The worker has its own clone of each repository,
  `HeldRepos.clone` in [`held_repos.py`](../worker/held_repos.py), and makes one from that for this run
  alone (`Git.own_clone`, `create_worktree` in [`git_workspace.py`](../worker/git_workspace.py)).
- **Hands on:** a worktree on the branch `lightkeeper/<job>-<attempt>`, and a run folder that no session
  can read (`run_folder.py`).
- **Surprise:** your own folder is only read. The one thing ever written there is the branch in step 8.

### 5. Step by step

- The service says what the next step is, and the worker does it: `GraphRunner._drive` asks, `execute`
  runs, `advance` in `execution_graph.py` checks the answer, and `route` picks the next.

| Step | The session may | It answers |
|---|---|---|
| `understand` | Read | Is the problem still there? The cause, the approach, and the points that would prove it fixed |
| `cross_check` | Read | Tries to disprove both |
| `implement` | Work, in the copy | What it did, and what is left |
| `verify` | Work, in another fresh copy of the commit | For each point: met, not met or not known |
| `finalize` | Work, in one more fresh copy, whose edits are dropped | Which CI checks ran, what became of each open point, follow-ups, other tasks it resolves. `assess` in `finalize.py` holds it to the run. A check that failed is run again on the base commit by a second session (`on_base` in `graph_runner.py`) |
| `learn` | Read | At most three things learned from the whole run. It changes nothing: the ending decided before it is passed on. Left out when `learnings.collect` is off |

- **Hands on:** `deliver`, which here means "ready to be read", or an ending without a result: `parked`,
  `partial` or `no_change`.
- **Surprise:** the model never picks the next step, and what it says is not enough. `verify` counts only
  when the transcript shows that a command ran and worked. A point that is not met sends it back to
  `implement`, twice at most, and so does a CI check that `finalize` ran and saw fail.

### 6. The work becomes one commit

- After `implement`, `freeze` in [`results.py`](../worker/results.py) makes one commit of everything that
  changed, and `bundles.write` keeps it as a file in the run folder.
- **Hands on:** one exact commit. From here on only that counts.
- **Surprise:** the agent's own commits and their messages are dropped. Only what you are shown may
  leave. Anything that would steer the worker's git is looked for first (`check_workspace`), and a change
  to a CI file ends the run (`check_ci_paths`).

### 7. You read it

- `Worker.hand_in` sends the change to the service (`results.put`) and then reports the run
  (`JobService.report`).
- The page shows it with [`lib/lantern.js`](../ui/web/lib/lantern.js) and the files in `lib/lantern/`.
  `queue_service/review_gate.py` works out what stands in the way of accepting it, from the record and
  not from what the agent recommends.
- **Hands on:** a job, `in_review`.
- **Surprise:** the service has the diff but not the commit. That is in one place, on the machine that
  made it, until you decide.

### 8. You accept it, and it goes out

- `accept` in `queue_service/deliveries.py` wants the commit that was on the screen and what should
  become of it. The job is `delivering`.
- On the machine, `Deliveries.run_one` in [`worker/delivery.py`](../worker/delivery.py) comes for it, in
  a thread of its own. `deliver` opens the kept bundle in a new repository and makes the branch
  (`_as_branch`), or pushes it and opens the pull request (`_push`, `_open`).
- **Hands on:** `delivered` for a branch, `pr_open`, or `merged`. If it fails, the job goes back to
  `in_review` with the reason.
- **Surprise:** this is the only way out there is. It works on a machine whose isolation check failed,
  because no agent runs. Doing it again after an answer was lost finds what is already there.

### 9. The program hears of it

- `_finish_tasks` in `jobs.py` marks the tasks you ticked, and the program reads it with `news.read` in
  `task_sources/news.py`.
- A pull request that you merge on GitHub itself comes to the same place: `notice_merges` in `jobs.py`
  asks about the open ones every five minutes.
- **Surprise:** news is not stored. It is read out of the trace, so it cannot say something else than
  what happened.

## What holds a session in

| Piece, in [`worker/`](../worker/) | What it does |
|---|---|
| [`isolation.json`](../worker/isolation.json) | Every limit: tools, hosts, closed folders, blocked commands |
| `run_settings.py` | `build_settings` writes the whole Claude Code configuration of one session: sandbox, permissions, hooks |
| `hook.py` | Claude Code runs it before every tool call, through `hook_entry.py`. Exit 0 allows, 2 refuses, and so does everything that goes wrong |
| `policy.py` | `decide`: the call goes in, yes or no comes out. It touches nothing |
| `claude_runner.py` | `run_turn` starts `claude` with those settings and a short list of environment variables |
| `outcome.py` | A session whose hooks never ran has failed, even when it ended with 0 |
| `isolation_check.py` | `prove` runs a real session that tries to get out. `IsolationGate` keeps a machine from working without a pass |

A pass belongs to one version of Claude Code and to a fingerprint: `isolation.json`, the files named in
`ISOLATION_CODE` in `run_settings.py`, and this machine's folders. **If you add a file that decides what
an agent may do, add its name to `ISOLATION_CODE` yourself.**

A person's settings are laid over these limits by `worker/owner_settings.py`. Two checks then refuse
anything looser: `check_not_looser` in `worker/config.py` and
[`strictness.py`](../lightkeeper/settings/strictness.py). They share no code, on purpose.

## The other kinds of work

| Kind | In the service | In the worker | Note |
|---|---|---|---|
| Scouts | `scouts.py`, `scout_events.py`, `scout_routes.py` | `scouts.py`, `snapshot.py`, `projects.py` | Read a copy without its secret files. Each quote is looked for by code before it is believed |
| Task Lake | `task_lake/` | `task_lake.py` | Sorts a text into ideas, then looks into each |
| Discussions | `discussions/` | `discussions.py` | Can read, and answers in the app |
| Learnings | `learnings/` | `learnings.py` | Asked for in every session's answer, and of one more at the end of a coding run, and taken out again. Listed for you. Given to no session; you may make a held job from one |
| Research, and the plan it makes | `research.py`, `plan_outcomes.py` | `research.py`, `plan_check.py` | Each block of an approved plan becomes a coding job, all on one machine |
| Repairing pull requests | `fixes.py`, `merge_repair.py` | `fixes.py` | A session for merges that failed. A merge you asked for is handed over by the service itself |
| Finished work follows its branch | `refresh.py` | `base_looks.py`, `refresh` in `graph_runner.py` | Puts a finished change on its branch as it is now, and lets your press hold for it when it stayed the same |
| Merging once the checks pass | `merge_when_green.py` | none | A merge you asked for waits for GitHub's checks, and each look at GitHub carries it on |
| Films | `films.py` | `films.py`, `storyboard.py`, `film_slides.py` | Off as shipped |
| Triage, the research proposer | Limits in `jobs.py` | none: `ui/triage/`, `ui/research/` | Call a model without tools. Off as shipped. The second also draws plans, with the setting `page.draw_plans` |

Task Lake, discussions, learnings and task sources are modules: folders with their own tables and routes, which the
rest of the service does not name. The first lines of [`modules.py`](../queue_service/modules.py) say how
to write one.

## Trying the service by hand

It speaks HTTP on a socket. With `lightkeeper up` running:

```sh
H=${LIGHTKEEPER_HOME:-$HOME/.lightkeeper}
curl -s --unix-socket "$H/state/service/queue.sock" http://localhost/healthz
```

It answers `{"ok": true}`. Every other call needs a key. Make one that can only read, and keep it out of
the command's arguments, which other accounts can see:

```sh
lightkeeper keys create look --role reader
sed 's/^.*=/Authorization: Bearer /' "$H/state/keys/issued/look.env" |
  curl -s -H @- --unix-socket "$H/state/service/queue.sock" http://localhost/v1/whoami
```

To run only the service, with no agent and at no cost: `python3 -m queue_service serve --home DIR`.

## Crashes and restarts

- **A change and its event** are written in one transaction (`Store.transaction` and
  `JobService._record`). Neither is kept without the other. Triggers in the database refuse to change or
  delete an event.
- **The service stops:** agents go on. Events wait in `state/worker/outbox.jsonl` and reports in
  `state/worker/pending-reports/`, and both are sent when it answers.
- **The worker stops:** at its next start `recover_on_startup` ends what was left running and says which
  jobs that cut short. Some are tried again by themselves (`queue_service/recovery.py`). The others wait
  for you.
- **A machine does not come back:** its running job shows as stalled, and waits for you to start it over,
  on another machine if one has the repository. One that is back and has lost the run is noticed by
  `_lost_runs` in `jobs.py`. A finished result is not lost, but it waits for its machine. A run that is verified and only has to be checked and handed in is not given up before `graph.max_seconds`.
- **The database changes little.** Tables and indexes are made when they are missing. A column added to
  a table is named in `ADDED_COLUMNS` in `queue_service/store.py`, which adds it to an older database at
  the start. Any other change to a table has to bring its own migration.

## `up` and the other machines

`lightkeeper up` is `Supervisor.run` in [`control/supervisor.py`](../lightkeeper/control/supervisor.py).
It copies the checkout to `code/<hash>/` in Lightkeeper's folder and starts everything from there. So an
edit in the checkout changes nothing that runs, until the next start. It starts the service first and
stops it last, starts a part again when it dies, and follows your settings.

- **A machine that joined** runs its own `up` (`JoinedSupervisor`). `HostLink` in `joining.py` keeps an
  ssh connection to the host, over which its worker and its page reach the host's service.
- **A machine that was added** has a `MachineLink` in `machines.py` on the host. It sends the code, a key
  and a start over ssh. The programs it runs there are in `control/remote/`.
- **Surprise:** those programs go in on ssh's stdin and can import only the modules named in `MODULES` in
  [`remote_call.py`](../lightkeeper/control/remote_call.py), in that order. Nothing is installed there
  before them.

## The page

There is no build step. `index.html` loads [`app.js`](../ui/web/app.js), and that starts the pages listed
in [`pages/index.js`](../ui/web/pages/index.js). [ui/README.md](../ui/README.md#where-things-are) says
what each folder holds.

- `core/state.js` is all that the page holds, and `core/board.js` reads it. Live events only say when to
  read again.
- A page draws from the state, and `placeChildren` in `lib/reconcile.js` puts the new nodes over the old
  ones, so that focus and typed notes stay.
- What is in `lib/` is given what it shows. It has no state, which is why it can be tested without a
  browser.
- No text is ever turned into markup.
- Today and Review & merge are one screen: `work/today_model.js` puts what each list shows together,
  `lib/today.js` sorts it, and `pages/today.js` draws the open one. `lib/today_batch.js` says what each
  page may do to several rows at once.
- `lib/run_flow.js` puts every agent at a step of its run for the Flow page, `lib/flow_page.js`. The steps come from
  `WAYS` in `queue_service/execution_graph.py`; change it with `route`, or a test fails.
- Flow and Terminals are tabs of Activity: a page with `under` has no line in the sidebar, and `lib/page_tabs.js`
  is the row the three share.
- `work/activity.js` and `pages/activity.js` are the Activity page, and `work/research.js` starts research
  from the Scouts page. `lib/shore/` is the picture, and `lib/shore/pace.js` says how often it moves.
- `lib/side_fit.js` says what the sidebar gives up in a short window, and `lib/side_room.js` measures and applies it.
- Behind the page, `server.js` passes on only the calls in `server/`'s list, and
  `server/action_diagnostics.js` explains a failed press when that setting is on.

**The scenery** (`page.scenery`, SPEC under The page) is decoration that nothing depends on. `lib/scenery/scenery.js`
starts one part each for the coast, the seam, the fog, the lamp and the haze, and drops a part that fails.
`lib/scenery/loop.js` is the one loop they and the harbour lights move by. `lib/scenery/place.js` reads where
cards and bare words are, after a redraw, scroll or resize. The rules are pure and tested (`fog_height.js`,
`news.js`, `torn.js`); the other files draw. The page's colours and grounds with scenery on are in `scenery.css`.
A part that fails says so only at debug level in the browser's console, so look there if a picture is missing.

## The tests

```sh
python3 tests/run_shard.py                    # all of the Python, several files at once
python3 tests/run_shard.py queue_service      # the files with this in their path
python3 -m unittest tests.worker.test_policy  # one file
cd ui && node --test                          # the page
```

| Folder | What is real, and what is played |
|---|---|
| `tests/queue_service/` | A real service and database. `support.py` has a clock that stands still, and a stand-in for GitHub |
| `tests/worker/` | Real git and the real hook. `fake_claude.py` is a program that acts out a script |
| `tests/control/` | A pretend installation. A script stands in for `ssh` and runs the command here, in another home folder |
| `ui/tests/` | The page's real server against `fake_service.js`, and `tiny_dom.js` for a browser |
| `tests/end_to_end/` | The real command, service, worker and git, with a pretend `claude`. `test_whole_path.py` is the one to read. `test_ssh.py` uses a real `sshd` and skips itself unless `LIGHTKEEPER_TEST_SSHD=1` |
| `tests/test_nothing_leaves_before_accept.py` | The promise |

The pretend `claude` has no sandbox. **Green tests say nothing about whether a real agent is held in.**
Only `lightkeeper check --isolation` does.

## The delicate parts

| Part | Why | Run after touching it |
|---|---|---|
| `isolation.json`, and every file in `ISOLATION_CODE` | A mistake lets an agent out, or refuses all it does | `run_shard.py worker tests/settings`, then `lightkeeper check --isolation` |
| `git_workspace.py`, `results.py`, `bundles.py`, `delivery.py` | The worker's git runs outside the sandbox, on folders an agent could write to | `run_shard.py git_workspace delivery nothing_leaves whole_path` |
| `jobs.py`, `deliveries.py`, `review_gate.py`, `task_sources/board.py` | The gates, and two machines or two presses at once | `run_shard.py queue_service nothing_leaves` |
| `execution_graph.py`, `graph_runner.py` | They have to agree on every step | `run_shard.py graph` |
| `keys.py`, `api.py`, `server.py` | Who may do what, and from where | `run_shard.py queue_service` |
| `loop.py`, `outbox.py`, `processes.py`, `recovery.py` | Threads, crashes, and agents left running | `run_shard.py worker failures` |
| `ui/server.js`, `ui/server/` | They stand between any site you have open and your approval | `cd ui && node --test` |
| `lightkeeper/settings/` | One file is read in two languages, and must mean the same | `run_shard.py settings`, and `cd ui && node --test` |
| `control/remote/`, `remote_call.py`, `ssh.py` | They run on machines you cannot see | `run_shard.py control`, and `test_ssh` with a real `sshd` |
