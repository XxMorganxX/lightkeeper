# Security

## Reporting a problem

Please report privately, with GitHub's **Security → Report a vulnerability** on this repository. Do not
open a public issue. Say what an attacker controls, what they gain, and how to reproduce it. Never
include real API keys, transcripts or files from your state folder.

These matter most:

- an agent reading, writing or reaching something the isolation says it cannot
- a tool call that goes through when the hook fails, times out or cannot read it
- work starting without an approval, or anything published without being accepted
- an API key doing more than it was given, or a source changing another source's tasks
- the service or the page answering anything but this machine
- a settings file that loosens the isolation
- an event that can be changed or removed from the trace

Only the latest version is supported.

If you found something private of a person in this repository, report it the same way: see [what to
do](docs/public-and-private.md#if-something-private-was-committed).

## The promise

*Nothing an agent made is published until you accept it: no branch, no pull request, no comment. Until
then it stays on your own machines.*

What does travel before that:

| What | Where to | When |
|---|---|---|
| What a session reads: code, the task, command output | Anthropic, through Claude Code | In every session. The first look at a job you added is one, before you start it |
| One word, to see whether a login works | Anthropic, through Claude Code | Once an hour for each Claude login on the machine, every five minutes while one does not work, and never while the machine may take no work |
| Diffs, results and transcripts | Your own host, over SSH | When a joined machine did the work |
| What an agent asks for or sends | Package registries and code download hosts | In a coding session. This list is the most it can reach, and your settings can shorten it |
| The text of a film | OpenAI | Only if you turn films on. They are off by default |
| The words of a failed press, and what it was about | Anthropic, through Claude Code | Only if you turn on `diagnostics.explain_failures`. It is off by default |
| Searches | The notes server you name | Only if you name one. There is none by default |

Lightkeeper has no telemetry.

## What is trusted

| Trusted | Not trusted |
|---|---|
| You, your user account, and programs you run as it | What agents write and say |
| The code of Lightkeeper | Everything inside a repository: code, docs, file names, commit messages |
| Claude Code and its sandbox, once proven on that machine | Packages an agent installs |
| The machines you own and add | Other accounts on those machines, and other web pages in your browser |
| Your settings folder, which can only tighten the isolation | Task sources, and the text of every task they send |

A **machine** that you add or join has a worker key. That key can see and change only the work the machine
was given, and cannot approve or accept anything.

A machine that you **join** also gets keys for a page of its own, so that you can approve and accept from
there. Whoever controls that computer can then approve as you. Join it with `--no-page` when nobody should
be able to do that there, and if it is lost, take its keys away on the host: `lightkeeper machine remove`.

A **source** is a program of yours, or of somebody else, that sends tasks with a key of its own. The key
reaches only what you gave it: its own tasks, and results or history if you said so. It can never
approve, accept, or loosen anything. If a task changes after you approved it and before an agent begins,
you are asked again. If it changes later, a failed run is not started again by itself, and the page tells
you before you accept the result, or start the job over on the old text.

The service listens on a socket in your state folder and on `127.0.0.1`. It cannot be set to listen on a
network address. Other machines reach it over SSH.

## API keys

- Give each program a key of its own, with the least it needs. `lightkeeper keys` lists them, with when
  each was last used.
- **If one may have leaked:** `lightkeeper keys revoke NAME`, or `lightkeeper keys rotate NAME --overlap
  0` to put another in its place. The old one stops working at once. Then look in the trace at what it
  did.
- `lightkeeper keys roles` says what somebody could do with a leaked key of each role. One that decides
  can do all that you can, but it cannot make another such key or replace one to lock you out: that takes
  the host.
- **A database you bring back from a backup brings its old keys back too.** List them and take away what
  you had already taken away.
- Keys live in files only you can read, in the state folder. Keep that folder out of every repository,
  backup you share and support request.
- The approver key belongs to the page. Never give it to a script, a connector or an agent.

## Known limits

These are choices or gaps, not surprises.

- **The isolation has been tried on macOS only.** A real session has tried to get out on one Mac, with
  Claude Code 2.1.358, and never on Linux. Each machine still has to pass the check itself before it gets
  work.
- **Agents run as your user account.** The sandbox confines them. A separate account, container or
  virtual machine is stronger; use one for code you do not trust.
- **The command blocklist can be got round.** It catches mistakes and obvious attempts. The sandbox and
  the missing credentials are what holds.
- **The sandbox is Claude Code's, and Anthropic does not call it a security boundary** against a
  malicious repository: see [their page](https://code.claude.com/docs/en/sandboxing). Lightkeeper turns
  off the way round it that they name, which is to run a command again outside it, and lets a machine
  work only after a real session there has tried to get out and failed.
- **What lies outside your home folder can be read,** such as `/etc`, installed software, and projects in
  `/opt`.
- **A few files of Claude Code's own stay open to a session.** One is `~/.claude/shell-snapshots`, which
  can hold the functions and aliases of your shell: keep no secret in those. Another is its temporary
  folder under `/tmp`, which agents that run at the same time appear to share.
- **Until you accept it, a result is in one place:** the disk of the machine that made it. The host has
  the change to read, not the commit. If that disk is lost, so is the work.
- **Package registries and GitHub's download hosts can be reached** while an agent works. Something
  hostile in the repository or a package could send what the agent can read there. To close this, set
  `isolation.allow_domains` to `[]` in your settings. Installing dependencies then fails.
- **Agents can be misled.** Text in a repository or a task can talk an agent into a bad proposal, or a
  checker into a false verdict. That is why your decisions show you the evidence and the diff. Triage,
  which may start low-risk work without you, is off by default and never accepts a result.
- **Accepting a pull request starts whatever your CI does with one.** Changes to well-known CI files are
  refused, but the list is not complete: a `package.json`, a `Makefile` or a test can run there too.
- **Anyone who can act as your user account on the host can do what you can,** including reading the
  keys. Keys keep programs that behave apart. They are no wall against your own account.
