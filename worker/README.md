# Lightkeeper worker

One package runs on each machine. It pulls jobs from the queue service and runs each agent step as a
headless `claude -p` session in an isolated worktree under Claude Code's sandbox and a `PreToolUse` hook.
What a run changed stays on this machine until you accept it; then the worker delivers it. The design is
[`../SPEC.md`](../SPEC.md). It talks to the other parts only over the HTTP API.

## Run

Python 3.9 standard library only; `git` (2.38 or later) and `claude` must be installed. `gh`, signed in,
is needed only to open pull requests.

1. Copy [`machine.example.json`](machine.example.json) to `state/worker/machine.json` in Lightkeeper's
   folder. Fill in `service` (`unix:/...` or a port of this machine, nothing else), `key_file` (a `0600`
   file with one `LIGHTKEEPER_KEY=lk_...` line, made on the host by `python3 -m queue_service keys create
   buildbox-worker --role worker --machine buildbox --out FILE`), `folders`, where your repos are,
   `skip`, names of folders in there to leave alone, `repos_dir`, where the worker keeps clones of its
   own, and the worktrees dir. `lightkeeper up` writes this file itself. Optionally `git_identity`
   (`{"name": ..., "email": ...}`): who the worker's own commits of a run's leftover changes are by.
   Without it the worker asks git for `user.name` and `user.email` in your folder of the repo; with
   neither, a round that left uncommitted changes fails rather than commit under an invented identity.
   Optionally `notes_root`: the folder research runs may copy notes from. Without it a research run gets
   no note, and each note its job names is a `worker.note_refused` event.
2. From the repo root:

   ```
   python3 -m worker run --home ~/.lightkeeper
   ```

   When its key is replaced, the worker reads the file again at the first call that is refused, so a run
   goes on.

   `--once` does one loop iteration and exits.

**The owner's settings** ([docs/settings.md](../docs/settings.md), SPEC, Settings). `owner_settings.py`
asks the service for the part that every machine works by, reads this machine's own settings file for
more limits on agents, and lays both over what is shipped. It does so once, at the start. When a
heartbeat says that the host has other settings, the worker takes nothing new, finishes, and begins anew
as the same process. With settings that cannot be used it stays `blocked`, says why, and looks again
every few seconds.

**A notes server.** None by default, and nothing waits for one. To let every session search the notes of
a server you have added to Claude Code (SPEC, Sources and connectors), set `notes` in your settings to
`{"server": "notes", "tools": ["search", "read"]}`, with only tools that read. `hide_tools` and
`guidance` are optional. The worker takes the address from Claude Code's own user config. When the server
cannot be had, the run goes on without it and the trace says so once (`worker.notes_unavailable`).
`notes_server_words` in `config.json` holds the shipped guidance and the leak check's limit.

[`config.json`](config.json) holds the worker's limits and prompts, the words of each step of a checked
run included (`graph_instructions`). The form of a step's answer is in
[`graph_runner.py`](graph_runner.py). The machine name comes from the key.

## The repos

`discovery.py` finds the repos in the code folders, and only reads. `held_repos.py` gives them names,
says why no job can run in one, and makes the worker's own clone of a repo in `repos_dir` when it is
first needed. All work starts from that clone. `worker.repos.folder(slug)` is the person's folder:
`delivery.py` puts the branch of an accepted result there, and nothing else is ever written into it. A
look every five minutes costs a few file facts for each repo that did not change, and a poll costs
nothing. A clone that nothing has used for two weeks is removed, unless a run that is not over needs it
(SPEC, The worker).

## What it leaves on disk

Under the state dir: `outbox.jsonl` (events not yet acknowledged by the service), `outbox-dead.jsonl`
(events the service rejected), and `runs/<job id>-<attempt>/` with the kept results
(`result-<commit>.bundle` and `.json`), the generated `settings.json`, `policy.json` (the rules the hook
decides by), each round's `turn-N.prompt/.json/.err/.exit`, `turn-N.process` (the turn's process group
and its leader's start time, so a worker that restarts after a crash can kill a turn left running), and
`hook-events.jsonl`; and `pending-reports/` (reports sent but not yet answered). Runs cannot read any of
it.

## What keeps an agent in

Every limit is in [`isolation.json`](isolation.json), apart from the prompts and tunables of
`config.json`. A person's settings may only tighten it: `lightkeeper/settings` lays them on, and
`config.check_not_looser` and `lightkeeper/settings/strictness.py` look at what came out.

A run's shell commands cannot read the home folder. Two layers do this. The setting
`blockReadsOutsideWorkingDirectories` closes all of it but a few files. `denied_read_paths` then names
the credential stores, histories and session transcripts of both systems, in case that setting ever stops
covering the shell; the code adds Lightkeeper's own folders, your code folders, every other Claude login,
Codex's sign-in and each file your global git config takes in. Places outside the home folder, such as
`/private/tmp` and `/opt/homebrew`, stay readable. A denied path that would hold the run's own worktree
or clone fails the job with the reason, rather than leave the run unable to read its own files.

A session does not see your global git config: `GIT_CONFIG_GLOBAL` is `/dev/null`, and the files are
denied. So your aliases, signing and `insteadOf` rules do not count there. The run's own clone holds your
name and email, and nothing of your clone's config that could carry a secret. With no name and email to
be found, a job stops before a model is paid. A setup command runs outside the sandbox and keeps your git
config.

**The proof** (`isolation_check.py`). These limits rest on settings of a program we do not control. So
one small real session gets a coding run's settings and tries to break out, and the worker judges by what
it can see itself. The same script first runs outside the sandbox, where every attempt must succeed, and
an attempt that left no sign counts as a failure. A pass is kept in the state dir as `isolation.json`. It
counts for one Claude Code version, one set of limits, the code behind them and one set of folders; a
change to any of them needs a new one. The work folder must be inside a home folder, as that alone closes
one run's copy to another.

`HeadlessClaudeRunner.run_turn` is where every session with tools starts, and it asks its `proof` first
(`isolation_check.IsolationGate`). The worker asks it too, before it takes on any work, and makes the
proof when one is due. Without a pass it claims nothing and its heartbeat says `blocked` and why. A
failed proof is made again after an hour, or when something it depends on changes. A SIGHUP to the worker
makes it look again now.

**Package caches.** Your home folder is closed, and package managers keep their caches there. So a
session with a shell gets a folder of its own for them, `<worktree>.caches`, which `cache_variables` in
`isolation.json` points each tool at. No run sees another's, and it goes when the run does; that of a
checking step goes with the step. `npm install`
and `pip install` work (seen in a real session on macOS). `mktemp` without a path still fails on macOS,
as it does not heed `TMPDIR`.

**Other Claude sessions.** Claude Code gives each session an inbox, a socket in `/tmp/cc-socks`, and
tells the session's commands its address and key. A run's shell is told neither (`session_shell.sh`),
cannot see or reach that folder, and a run takes no messages (`crossSessionInbound: refuse`). The proof
tries all of it but the last.

## Execution graph

Both the continuous worker and `--once` advertise `graph_versions: [1, 2]` at claim time. The service
assigns version 2 to new jobs in the repositories `graph.repos` names. In it one session, `understand`,
says whether the problem is still there and writes the order, and a fresh one, `cross_check`, tries to
disprove both (SPEC, Checks before and during a run). This covers source and CLI jobs, consolidation
research, its implementation jobs and combined checks. A feedback round reruns the graph with the
feedback and candidate in context. A job keeps the protocol assigned when it was
queued.

The headless runner uses `-p --output-format stream-json --verbose` and a per-node `--json-schema`, and
keeps the result object as `turn-N.json`. Each agent assignment has a fresh `--session-id`, its own
allowed tools and a private `runs/<job>-<attempt>/round-<round>-node-<seq>/` folder. A restart consults
the current assignment and resends a matching local result if needed. An interrupted model turn fails
closed and preserves available evidence. The shipped round limits are two hours and $10 (`limits.run_dollars`). The worker caps
the turn timeout at the remaining time and checks reported cost between turns. One turn may exceed the
remaining cost.

Evaluation and definition use only the research tools. The worker defers repository setup until
implementation is authorized. Each verification gets a fresh detached checkout of the frozen candidate
without running setup on unreviewed code. Verification may need to report missing dependencies. Git
ignores system and global filter configuration for these checkouts. Local filter configuration blocks
delivery. The worker checks base ancestry, tree cleanliness and head identity before publishing. On
feedback the same head can be independently reverified if it already includes the current base.
Incomplete work stays in the original worktree until cleanup on cancellation, rejection or a newer
attempt.

Research assignments evaluate each original ticket, then a fresh read-only session challenges the plan.
Combined checks include shared criteria and worker-observed merge conflicts. Neither path can deliver a
branch.

A repair goes on from the candidate, and may finish with no new commit. An automatic retry's earlier spend and time
(`recovery` on the job) count against `graph_cost_limit_usd` and `graph_timeout_seconds`, and so does the setup
command. A step without a usable answer fails with `graph_evidence_missing`; a failed round reports what all its
steps cost.

## Results, and delivering them

`results.py` turns what a round changed into one commit on the base (and on what was delivered last), so
the agent's own commits stay behind. `bundles.py` keeps it as a git bundle in the run's folder, where no
run can write. The service gets the diff to show (`PUT /v1/jobs/{id}/result`), then the report `ready`.

`delivery.py` is the only file that publishes. A thread of its own asks the service for accepted results,
takes no place for them, and works from the bundle. As a branch, the commit is fetched into your clone;
your working tree and hooks are not touched. As a pull request, that one commit is pushed and the pull
request opened, or its base set and one comment made. Doing it twice is harmless. The reasons it can fail
with are `delivery_refusals` in `config.json`. SPEC, Results and delivery has the whole contract.

## Research runs

A job with `"kind": "research"` (SPEC, Research, plans and checks) is a read-only run that ends as a
report, never as a pull request. The worker:

1. Adds the job's worktree as for a coding job, but runs no setup command. Beside it it makes
   `<worktrees_dir>/<job>-<attempt>-reading/` with `repos/<owner>--<name>/` (every other repo this
   machine holds, as a detached worktree at its default branch's head; one that cannot be fetched is
   skipped with a `worker.error`) and `notes/<n>-<file>` (each of the job's `note_paths` that resolves
   inside `notes_root` with symlinks followed, ends in `.md` or `.markdown` and is under
   `research_note_max_bytes`; copied, never linked). Traced as `worker.reading_prepared`, and
   `worker.note_refused` per note not copied.
2. Runs `claude` with `--tools Read,Glob,Grep`, `research_model`, `research_turn_timeout_seconds` and
   `--json-schema` set to `research_report_schema`. The settings add the reading folder as
   `permissions.additionalDirectories`; `run.json` carries `kind` and `read_roots`, so the hook applies
   the research policy: only those three tools (and the structured answer), only paths inside the
   worktree or the reading folder, symlinks followed. `config.py` refuses limits whose `read_tools` holds
   anything else, and a config whose schema's fields differ from the service's report.
3. Uploads `structured_output` with `PUT /v1/jobs/{id}/research_report` (`worker.report_uploaded`). A
   refusal (`400 invalid_field`, `409`) fails the run with the service's reason; no answer fails it too.
   Then the transcript, then `report` with outcome `research`. The report's `verdict` is `consolidate`
   (blocks, each with a `blast_radius` level and sentence) or `decline` (no blocks, a `reason`, every
   task under `left_out`). The worker sends both the same way and does not read the verdict: the service
   decides the status (`reported` or `declined`). A declined job is done, not an error; restart recovery
   and cleanup treat it like any research job that is no longer claimed or running.
4. Removes the job's worktree and the reading folder (each detached worktree through `git worktree
   remove`, then `prune`) as soon as the job is reported, on every ending. A worker restarted mid-run
   reports the job failed, or `research` if the report was already stored, and removes them then;
   `clean_up_finished_runs` catches any left behind.

It never commits, pushes or opens a pull request for a research job, and a research job sent back for
feedback is reported failed. If the report upload cannot reach the service after `report_retry_attempts`,
the report is written into `pending-reports/` with the `research` outcome that follows it; the next
iteration (or a restarted worker) uploads it before claiming, then reports. If the service then refuses
it, the job is reported failed with its reason.

The research call relies on this behaviour of Claude Code, as of 2.1.353 (`claude -p --output-format json --model haiku`, `--tools
Read,Glob,Grep`, `--setting-sources ""`, `--permission-mode dontAsk`):

- With `--json-schema` the result object carries the answer as `structured_output` (and the same JSON as
  text in `result`); exit 0, `subtype` `success`.
- Hooks still fire: SessionStart, PreToolUse, Stop and SessionEnd. The answer itself is a tool call named
  `StructuredOutput` that goes through PreToolUse, which is why the research policy allows that one tool
  name (`answer_tool`) with no path check.
- `permissions.additionalDirectories` in the settings file lets Read reach a file in the extra folder,
  while a Read of a file outside both is refused by `blockReadsOutsideWorkingDirectories` and listed in
  `permission_denials`. `--add-dir` exists too; the settings key is used so the run's whole configuration
  stays in one file.
- Glob and Grep with a `path` in the extra folder find a note there, with no denial.
- The full `research_report_schema` from `config.json`, with `--strict-mcp-config` and `--output-format
  stream-json`, the init event lists only Glob, Grep, Read and StructuredOutput, no
  MCP server; the result carries `structured_output` with `summary`, `blocks` and `left_out`.
  Without `--strict-mcp-config` and `--setting-sources ""` the same call reaches the user's MCP servers,
  so both flags matter.
- Only the fake `claude` has been used for these: an answer with the full schema (`verdict`, `reason`,
  `blast_radius`, and `blocks` that may be empty), a hook that refuses `StructuredOutput`, a stronger model on
  the full schema, and a run against a real queue service, which needs keys that only an owner makes.

## Lanes

The worker does many things side by side (SPEC, The worker), each on a lane, which is a thread. One free
lane asks for work; when it gets some it starts the next. `lanes.py` has what they share. Whatever is
given work calls `worker.working_on(id)`: that passes the asking on and keeps the housekeeping away from
its files. `room.py` says whether the machine can take more. A run that can write a git folder works in
`<worktrees_dir>/<job>-<attempt>.clone`, made by `git.own_clone`; only the worker changes the clones in
`repos_dir`, inside `git.changing(clone)`.

## Scout runs

When it is given no job, the worker asks for a scout run (SPEC, Scouts, `scouts.py`). It finds the
projects in the scout's folder and picks the most active, then for each one makes a copy (`snapshot.py`),
holds one read-only session in it, and checks that every quote in the answer is in the files. The copy
sits in `worktrees_dir` as `scout-<run>-<n>` and is removed after the session, or at the next loop if the
worker died.

With that question it also reports, once an hour, the projects it finds in its code folders and among the
repos it holds (`projects.py`). A run that names a repo reads the worker's clone.

- **Codex** (SPEC, Films) draws films that explain a proposal, on a ChatGPT subscription. They are off
  until `films_on` in `config.json` is true: a film sends the task's text to OpenAI. Then sign in on the
  machine with `codex login` and choose ChatGPT; Machines shows whether it works. `codex_home` in
  `machine.json` names its folder when it is not `~/.codex`. Without a working sign-in, films are skipped
  and nothing else changes. `codex.py` is the only code that calls it.
- `folders` in `machine.json` lists the folders a scout may point at. Without it, the config's own
  `folders` holds, which is empty. No session may read them: it gets a copy.
- Files named like secrets never reach a session. The names are `source_secret_names` in `config.json`. A
  secret inside an ordinary file is not caught.
- Only repos with a GitHub remote are picked, and only days you committed count: "you" is `user.name` or
  `user.email` as that repo's git config gives them.

## Things a run can leave behind, and what the worker does

- **Processes.** After every turn the worker kills the turn's process group, then any process started
  during the turn that still has its cwd or an open file in the worktree (one that called `setsid()` to
  leave the group). Each is a `worker.run_killed` event. A process that left the group, moved out of the
  worktree and holds nothing open in it is not seen; it is still inside the sandbox.
- **The shared clone's git dir.** A run may write objects, refs and `info/` there. The worker's git never
  follows replace refs or grafts, and refuses to create a worktree or commit while the clone holds
  `refs/replace/*`, `info/grafts`, `info/attributes` or an `info/exclude` with patterns. The job fails
  with a `worker.error` (`git_check`); remove the file by hand, then requeue.
- **Git drivers.** `status`, `add` and `commit` in a worktree run without the user's global and system
  git config, so a filter driver (git-lfs, say) cannot be triggered by a `.gitattributes` the agent
  wrote. `fetch` keeps it for the credential helper, and a push takes over only what decides how your
  clone reaches GitHub.
- **Nested repos.** A repo the run makes inside its worktree has a config the run wrote, and `status` or
  `add` would start a child git there, outside the sandbox, that runs its filter drivers. Every worker
  git call ignores submodules and never recurses, and before touching the worktree's files the worker
  refuses one with a `.git` entry below its top (any letter case) or a gitlink in its index or HEAD. `add
  -A` reaches into a populated submodule whatever the config says, so the refusal is what stops it. A
  repo with submodules cannot be worked on for now.
- **Forks.** An accepted job with a `head_repo` is pushed to that fork, at a URL built in the form of the
  clone's origin so the same credentials apply, and its pull request is opened from `<fork
  owner>:<branch>`. Nothing is pushed to the job's own repo.
- **CI configuration.** GitHub runs workflows as soon as they are pushed, with the repo's secrets. A
  round that changes any path in `ci_protected_paths` (`.github/` and the other CI files) has no result
  (`worker.error`, step `ci_check`), and a delivery looks again. The work order tells a run whose job
  needs such a file to do the rest and give the whole file as an action for the owner.
- **Words from your notes.** The worker compares every new file, file name and the run's summary with all
  that the job's sessions read there (`notes.jsonl` in each run folder). Eight words in a row from a note
  stop the result (`notes_leak`, `worker.leak_blocked`), unless they were already in the repo or in the
  job's own text. A lookup with no recorded answer stops it too. Paraphrases, encoded text and binary
  files are not caught (`leak_check.py`).
- **Nothing to change.** A run that finds its fault fixed and tested commits nothing. It is still
  reported `failed` with `no_new_commit`, and the note carries the run's own summary of what it found.
- **Text on GitHub.** The run's summary, the prompt, the feedback and the task ref go into the pull
  request as code (fenced blocks with a fence longer than any backtick run, a code span in the table), so
  an image or link in them never loads or renders.

## Reports and the trace

Each report includes the attempt, round and original job session. Before delivery the worker writes the
full structured answer and separate text result to a private `pending-answers/` file. If both are absent,
an assistant message from this turn can be saved as a labelled fallback. A missing reply stays missing.
Upload uses bounded chunks, offsets and a digest. The worker retries unanswered uploads before reporting,
retains rejected originals locally as `.refused`, and records capture failures. Only the public summary
goes to GitHub as the agent's response. The `run` preview remains bounded.

Node transcripts and live output are keyed by attempt, round, session and sequence. Each node includes up
to 256 matched shell tool result references with the transcript digest. A tool failure flag records what
the transcript reported. When the flag is absent it stays unknown. Detailed commands and outputs remain
in the private transcript.

While a turn runs, `live_output.py` posts the session transcript's new whole lines to `POST
/v1/jobs/{id}/live` every `live_output_seconds`, so the page's Terminals can show the run as it happens.
It is for watching only: nothing it meets fails a round, and the record is still the transcript uploaded
when the round ends.

Events are flushed on the lease-renewal timer while a run goes on, and once more before `start`, before
each transcript upload and before `report`, so the lantern room follows a run live and each worker step
reaches the service ahead of the service event it leads to. Every report is first written to
`pending-reports/<job id>.json` in the state dir; if the service never answers, the next loop iteration
(and a restarted worker, before anything else) sends it again, after the transcript and the result if
those uploads failed too. A worker restarted after it had made the round's result hands that result in. A
refused tool call is traced once: the hook notes its `tool_use_id` in `hook-events.jsonl`, and the worker
skips that call when it reads the result's `permission_denials`.

## The hook

Claude Code runs `python3 -I -S worker/hook_entry.py --run-dir <run> --event <event> --deadline 20` for
`PreToolUse`, `SessionStart`, `Stop`, `StopFailure`, `Notification` and `SessionEnd`, and for
`PostToolUse` and `PostToolUseFailure` of the notes server's tools, when the session has one. `-I`
matters: the hook runs outside the sandbox with the agent's worktree as cwd, and `python3 -m worker`
would import a `worker/` package or `json.py` planted there. `-S` leaves out installed packages.

It reads the run's `policy.json` and `run.json` and nothing else, so a changed setting cannot reach a
session under way. Without either file, or with a field missing, it refuses every call. It also refuses
by itself after 20 seconds, because Claude Code lets a call through when its hook runs out of time.
`python3 -m worker hook` exists for running it by hand.

## Test

From the repo root:

```
/usr/bin/python3 -m unittest discover -s tests -t .
```

The worker's tests are in `tests/worker/`. They use temp dirs, real temporary git repos with a local bare
repo as origin, ephemeral ports on 127.0.0.1, a fake service client, a fake pull request opener and a
fake `claude` executable. Nothing calls GitHub or a real `claude`.

## Read-only pre-flight

Before a coding lease the worker can receive a pre-flight offer. It fetches the configured base branch
and reads its exact commit in a disposable detached worktree. The check runs Claude Code headlessly with
the model the service names (`preflight_model`), the pinned `head_verify2` system prompt and schema in
`head_verify2.json`, and only Read, Glob and Grep. No setup command runs. The check cannot run tests. Its
assessment of test availability is a prediction.

If the job has a premise, `premise.py` first compares it with the base commit, using git alone, and gives
the check and the run the places, the code there now and the commits since (SPEC, Checks before and
during a run).

The worker stores its private evidence under `<state_dir>/preflight/`. The cache key covers the order,
feedback, repository and branch, commit, machine, tool metadata, setup configuration, policy, prompt and
schema. A cache hit still requires a fresh fetch. A failed check is never cached. The worker checks each
cited location in the detached checkout before removing it. A valid location alone cannot establish the
meaning of the cited code. Review the full evidence through the job's pre-flight history when deciding a
hold.

A check is told of the repository's open and lately merged pull requests (`check_pull_requests`, read with `gh`).

The same check is made of a task that waits for the person and is no job yet. With nothing else to do, the worker
asks `POST /v1/task_checks/next`, holds a place while it checks and sends `{job_id, token, result}` to
`POST /v1/task_checks/result`. A service without these calls is left alone.

Every session that answers in a set form is also told `completion_prompt`: appended to its system prompt, or, for
the check before a run, whose system prompt is a fixed text, put before its order. The isolation check is not.

## A fix: one session over several pull requests

A `fix` job (SPEC, Results and delivery, `fixes.py`) holds pull requests that were to be merged and were
not, in one or more repos. Its worktree is a folder with one detached worktree per pull request, named
`<n>-<repo>`. A repo's setup command runs at the base branch before the pull request's commit is checked
out. Where a branch conflicts with its base or is behind it, the worker starts that merge and leaves the
conflicts for the session.

The session may write in those worktrees and nowhere else, and it cannot commit: their git folders are in
the clones, outside the sandbox's reach. The worker makes a new result of each pull request by itself and
keeps it with the job it belongs to; nothing is sent to GitHub before you accept it. One that cannot be
made (a CI file, conflict marks left) is reported with the reason and does not hold back the others. One
that did not get exactly one whole answer from the session is left as it was, whatever its files hold. A pull
request that goes into another branch than its job gets a result for the job's branch, and the delivery you
accept moves it there. The
folder is removed when the run ends, whatever the ending.

## Task Lake

After jobs and checks, and before scouts, an idle worker asks for Task Lake work (`task_lake.py`; SPEC,
Task Lake): sort a dump into ideas, research a small change, or survey a larger idea. Each is one
read-only session on copies. Prompts and answer shapes are in `task_lake.json`; the hash of the ones used
goes with every answer, so changing a prompt starts a new line in the record of the owner's decisions.

## Learnings

Every session that answers in a form also gets the field `learnings` (`learnings.py`; SPEC, Learnings).
`ask` adds it and its words to the turn, `take` takes it out of the answer before it is checked, kept or
reported, and `flush` sends it after the events. What cannot be sent waits in `pending-learnings/`. The
words and the form are in `learnings.json`. The first look at a job and the isolation check are not asked.

## Discussions

The owner's questions about a ticket or a project (`discussions.py`; SPEC, Discussions) are answered on a
thread of their own, so one never waits for a run. It asks for a turn every `poll_seconds`. Each turn is
a read-only session on a copy, kept in `<worktrees_dir>/discussion-<n>/` and resumed until the service
stops naming it. Prompts, the answer's shape and the timings are in `discussions.json`.
