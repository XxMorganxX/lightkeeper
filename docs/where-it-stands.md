# Where it stands

For whoever goes on with this: what has been tried and how, what has not, what is known to be unfinished,
and what is worth doing next. Correct this page when it stops being true, in the same change.

"Tried" means that somebody saw it work, in the way that is named. A test with a pretend agent is named
as that.

## What has been tried

All of it on one Mac with Apple silicon, with Python 3.9 (parts of it with 3.13 too), Node 24 and Claude
Code 2.1.358, except where Linux is named.

Version 0.2.0 changed much of the service, the worker and the page. With it, the tests ran on the Mac, and
real agents did again what the rows about getting out and about the worker's half of a job describe. The
other rows were seen on 0.1.0 and not since, but for those that name a later version.

| What | How |
|---|---|
| Every part, and the whole way from a program that sends a task to the branch in a repository and the news of it | The tests, with real git, real processes and a pretend `claude`. GitHub is a bare repository on the same disk and a pretend `gh` |
| The tests on Linux | Once, in a Debian 12 container (arm64) in a virtual machine on a Mac, as an ordinary user, with Python 3.9.25, Node 22.24.0, git 2.39.5, and bubblewrap, socat and lsof installed. All passed, the page's tests and the real `ssh` test among them. Again in a Debian 13 container with Python 3.13 and Node 20: all passed with the three programs, the real `ssh` test too. Without them one test failed, because it took Node for missing when it was in `/usr/bin`; it was put right and passed without them. The agent was the pretend one |
| What the two workflows run, without GitHub | Once, on the code of 0.4.0, step by step as written, as a user without a terminal, with `CI=true` and an empty home folder. The Linux jobs in one Ubuntu 24.04 container (arm64) on a Mac: `ci.yml` with its three worker parts on Python 3.9.25, `wide.yml` on Python 3.13.18, both with Node 22.24.0 and git 2.43.0, the real `ssh` test among them, without bubblewrap, socat and lsof. All passed. It needs a Python in `/usr/bin`, as GitHub's machines have: in a first try without one, four test files failed. The macOS job on macOS 15.5 with Python 3.13.11 and 3.9.6 and **Node 24.4.1, not 22**, at most four tests at once: all passed. Again on that Mac on 0.4.1, both, with Python 3.9.6 and 3.13.7 and Node 22.24.0: all passed, 1207 page tests and 143 files of Python tests. `actionlint` 1.7.12 found nothing. Not the same as GitHub: arm64 and not x86, and a bare Ubuntu, not GitHub's image. `python3 tools/ci.py` does this on your own computer |
| The same on 0.4.1 | Once more, in a Debian 12 container (arm64) with Node 22.24.0: on Python 3.9.25 and 3.13.18, the page's tests and, on 3.13, the real `ssh` test. 139 of 143 files passed at once. The four about ended processes failed on both, because that container had no init process to clear them away, and passed on both in one started with `--init`. On the Mac, `tools/ci.py --all` with Python 3.13.11 and Node 24.4.1: all passed |
| The first hour on Linux | Once, in a Debian 13 container (arm64) with Python 3.13, git 2.47 and Node 20, as an ordinary user. Without Claude Code, then with a pretend `claude`: set up, check, start, a second start, a job, a key, the connector in ten minutes, the page through its link, restart, stop. No process or listening port was left. What `check` says of a missing `bubblewrap` and `socat`, of one the container forbids to start, of a git without a name, and of one that is too old (imitated), was seen |
| Starting at login, on Linux | Only without a running systemd: `autostart on` refused and said what to run instead. The unit it writes passed `systemd-analyze --user verify` (systemd 257), also with a space, `%`, `$` and quotes in the path. No systemd has started it |
| The processes of a run, on Linux | The code that finds and ends them, against the real `/proc` of the container: a child, one that left its session, one that only held a file open, a recorded group after a worker that died. An older process and one elsewhere were left alone. A reused number and a restarted machine were imitated by changing the record |
| Two machines, on Linux | Two users of one container and a real `sshd`: `machine add`, `check`, both online on the host, `machine remove`, added again, and `join` and `leave` from the other side. Not two computers |
| That an agent cannot get out | On the code as it now runs: `init`, `up`, `check --isolation`, `status` and `down` with a home folder of its own. The check's real Claude Code session, with the settings of a coding job, got through none of the 13 things it tries, at the start and again when asked. Earlier, on older code, it was also run with the sandbox off, with reading allowed, and with the hook off, and each time the check said so; that has not been done again |
| The worker's half of a job, with real agents | Small jobs in invented Python repositories, with real Claude Code, its proof, sandbox and hook, and the settings as shipped. **The queue was a stand-in:** it chose each next step with the real rules, held no record, and said yes by itself where you would press. Every job went through all its steps to a result. The last two were on the code as it now runs: two bug fixes, one of them sent back once and made again, which then became a branch. Its tests passed. Just before the delivery, the refs of the origin and of the folder it came from, that folder's files and its worktrees were as at the start; after it, the origin still had only `main`. The two took 118 and 83 seconds and 46 and 29 cents, the round back 114 seconds and 36 cents. One command was refused, in the round back, by a permission rule: one line that ran the tests, showed the change and then began a `git add`. The job still reached its result. Seven earlier jobs, on older code, each took about 80 to 120 seconds and 27 to 47 cents. No real agent has yet written the form that the latest change to the hook's reading of commands is about, a heredoc inside `$(...)`: that has only its tests |
| A whole job, with real agents, through the real app | Once, on the Mac, on 0.2.0, in an invented repository with one fault: `init`, `up`, `job add`, the look before the press, **Release run** on the page, every step by real Claude Code, the change read under **Review & merge**, **Make a branch**, **Make the branch**. The run took 53 seconds and 30 cents, and no command was refused. Before the last press the repository had only `main`; after it, one more branch, at the commit that had been read, and its files were untouched. The new test failed on the old code and passed on the new. **An assistant pressed the buttons, in a headless Chrome,.** No person has done it by hand, and in this run nothing was sent back or rejected |
| Send back, reject and a connector's task, on 0.4.0, with real agents through the real page | Once, on the Mac, in a private copy of this repository with its `private/` as the settings folder, a home folder of its own and an invented repository: `init`, `check`, `up`, `check --isolation` (all 13 held), two jobs added by command and one task from a connector against a pretend task server. One job was released, read and made into a branch. One was sent back, made again with what the note asked for, and rejected; the repository's branches were as before. The task arrived, was approved (the server was told), ran, and became a branch that finished it, and the task then said to close it over there. About 50 cents in all. **An assistant pressed the buttons, in a headless Chrome,.** No person has done it by hand, and nothing went to GitHub |
| Installing packages while the home folder is closed | A real session, with `npm install` and `pip install` |
| The first hour | [Getting started](getting-started.md) followed from a fresh clone with an empty home folder and a pretend `claude`: set up, start, add a job, make keys, restart, stop |
| Other software | The program in [a connector in ten minutes](connections.md#a-connector-in-ten-minutes) and the folder example, against a running Lightkeeper. The GitHub example only against a pretend GitHub |
| Your settings | Changed while everything ran, on the host and on a machine that joined. Both followed |
| The link between two machines | Real `ssh` to a private `sshd` on the same Mac, in both directions |
| The page | Opened in headless Chrome, wide and narrow, by day and by night, with invented data. Against a real service too, once with a real agent behind it |

## What has not been tried

- **The newest parts of the page** have been tried with tests and the made-up preview, not on real tasks:
  merging in spite of a concern, checking a task against the code, closing one as already done, several
  rows at once, and a failed press explained in plain words. No real session has checked a task or
  explained a press. Review & merge has been used for results
  that become a branch, and the check before a run has judged real jobs, see above.
- **What came with it behind the page,** tested only with a pretend agent and a pretend GitHub: the
  further coding and checking passes of a checked run, the read of open and merged pull requests before a
  job, saving a job on hold, and one job at a time for a ticket.
- **Flow** has been seen with made-up runs only, in headless Chrome, wide and narrow, by day and by night.
- **The map in Terminals** has been seen with made-up sessions only. Whether its limits for *Quiet* and *May be stalled*
  suit real sessions is not known. It has not been tried by touch.
- **What stops a merge, read before the press,** with its presses and the `work_branch` setting: only a
  pretend GitHub in the tests, and made-up data on the page. What `gh` answers for required checks, required
  reviews and conflicts has not been seen from a real repository. A branch protected the older way does not
  name its required checks there, so such a block is shown without a reason.

Start here. Each of these should work, and nobody has seen it work. Before the first, run
`lightkeeper check --isolation` on the code you have.

1. **A whole job by a person on the page:** release, read, accept, and also send back and reject. With real
   agents all of these have been pressed, by an assistant and not by a person, see above.
   [Getting started](getting-started.md) is the way to do it. Begin with a repository you can throw away.
2. **A real agent and sandbox on Linux.** No Claude Code has run there, and `bubblewrap` has never
   started a sandbox there for Lightkeeper: the container used forbids it. Nor have the tests run on an
   x86 processor. Begin with `lightkeeper check --isolation`.
3. **Two real machines,** over a real network. Both ways, a machine that joins and one that is added.
4. **Real GitHub:** a branch that is sent there, a pull request opened, brought up to date and merged,
   one from a fork, a merge made on GitHub itself, and the example that turns issues into tasks.
5. **Starting at login.** The files for macOS and Linux are written in tests, and neither system has
   loaded one. systemd has only read its own.
6. **Scouts, Task Lake, discussions, learnings, research, drawn plans, triage and films** with real sessions.
7. **CI on GitHub.** The workflows have not run on GitHub yet. The checks are run on your own computers
   instead, with `python3 tools/ci.py`, see above.
8. **Other browsers** than Chrome, the desktop app, and a screen reader.
9. **Some ends of a run,** with a real session: one that crosses its cost limit, one whose model cannot
   fill in the answer form, and a refused command with a broken character in it. A pretend agent or a
   pretend service did each.
10. **A folder with dozens of real repositories,** and package managers other than npm and pip.

When you try one, move it to the table above with how you did it.

## Known loose ends

**Things that may surprise you**

- **A job that names no check of its own can be held before the run,** although what the check found is that
  the job can be done. Seen with `job add` and a one-line fix: the reader answered that there was no check to
  run, and that alone holds a job. Releasing it takes three presses. The page now says "An agent could not
  finish this, or could not show that it had", which has only its test. Whether a job without a check should
  be held is a question about a gate, and has not been decided.
- **Removing an added machine** leaves an unused socket file, `state/queue.sock`, in its folder. It is
  replaced when the machine is added again.
- **`check` wants less disk than a worker does.** `check` speaks up below 2 GB free. A machine takes no
  new work below 10 GB (`limits.disk_free_gb`); `status` says so.
- **A small call every hour.** Each machine that may take work asks Claude for one word with every Claude
  login it finds, to know whether the login works and how much of the plan is left. So a login that ends
  is noticed within the hour, or at the first session it stops. `limits.login_check_minutes` sets the time,
  up to a day; no setting turns it off.
- **A look before any press.** A job that you add is read by a session that cannot change anything,
  before you start it. No setting turns that off either; `models.check_before_run` chooses a cheaper
  model.
- **A finished result has one copy,** on the machine that made it, until you accept it.
- **What happens to a pull request on GitHub** is seen by a look every few minutes. One that was closed there
  is said, and is still yours to reject. Nothing is looked for while a newer result of the same job waits
  for you, or while the host has no signed-in `gh`.
- **A task that you ticked for a pull request** is told to its source as finished when the pull request
  is open, not when it is merged. Rejecting the pull request later does not take that back.
- **Drawn plans** (`page.draw_plans`) are files on the host. The page of a machine that joined does not
  have them.
- **Claude Code refuses some harmless commands by itself,** such as a long piece of Python that rewrites
  files, or going to a temporary folder and running tests there. That is not this app's rule. The agent
  goes another way, and the refusal is in the trace.
- `mktemp` without a path fails for an agent on macOS, because it ignores where temporary files should
  go.
- Agents that work at the same time appear to share Claude Code's temporary folder. The [known
  limits](../SECURITY.md#known-limits) have more of this kind.

**Things that are not there**

- **Database migrations.** Tables are made when they are missing, and an old database is not brought up
  to date. The first change to a table needs the first migration.
- **Moving the host** to another computer. See the [backlog](backlog.md#a-host-that-can-move).
- **Jobs in some repositories:** with submodules, with SHA-256, or with a git filter of their own.
  `lightkeeper status` names them with the reason.
- **Several results accepted in one press.** That is on purpose: each is to be read. Open pull requests
  can be merged together.
- A command that prints the settings as they are in force. `lightkeeper check` only says whether the file
  is right.

**Things to put right in the code**

- The prompt that draws a plan stands in `ui/research/visual_reports.js`, not in a config file as the house
  rules say.
- What you write in `owner.direction` reaches the session that chooses a scout's proposals, not the ones
  that look for one kind of problem.
- A change of `ssh_check` on a machine that joined counts only after `lightkeeper restart`.
- `tests/control` has waits of ten seconds, which can run out on a computer that is very busy. Run such a
  file again alone before you look for a fault.
- Research on a repository that is not on GitHub, and a job in one, are each tested. A whole plan carried
  out there is not.
- The lists of CI files are the well-known ones. An agent's change to another file that a build runs is
  not marked.

## Worth doing next

In this order, though it is yours to change:

1. The first four of what has not been tried, and what they show.
2. The first migration, before the first release that people update from.
3. A host that can move. It takes away much of the need for the largest item on the
   [backlog](backlog.md), machines without a host.

## Making a release

There is no package and no build. A release is a commit that people clone.

1. Run every test (`python3 tools/ci.py --all` on a Mac and on Linux, if GitHub does not), and
   `lightkeeper check --isolation` on both.
2. Bring this page up to date.
3. `python3 tools/version.py bump LEVEL "what changed"`, with the level from
   [CONTRIBUTING.md](../CONTRIBUTING.md#versions).
4. Tag that commit with `v` and the version, and push both. The tag starts the tests on every system.
