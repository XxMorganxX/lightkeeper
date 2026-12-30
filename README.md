# Lightkeeper

Lightkeeper is an autonomous agent management system. Its goal is to maintain codebase health and create a
system for self-healing software, distributed across multiple AI subscriptions and multiple developer
machines.

Every task goes through one queue, and your machines take their work from it. The queue fills in two ways:
from the Lightkeeper app, where **scout agents** read your repositories and propose tasks, and from your
other data sources and apps, which push tasks to it [over an API](docs/connections.md), from the same
machine or remotely over SSH.

*Nothing an agent made is published until you accept it: no branch, no pull request, no comment. Until
then it stays on your own machines.*

![The page of Lightkeeper, with invented data. Under Review & merge is a list of finished results to read.
Beside it is the chosen one: what changed, that a second agent found every point met, and a button to read
the change.](docs/images/page.png)

> **Early version.** Tested with real agents on one Mac: the isolation check, and a few small jobs from
> start to finished branch. Not yet tested with real agents: scouts, research, triage, Linux, two real
> machines, and pull requests on GitHub. [Where it stands](docs/where-it-stands.md) has the details.

## Start on one machine

You need a Mac, or Linux if you want to be the first to try it, with git, Python 3.9 or newer, Node 18.2
or newer, and [Claude Code](https://code.claude.com/docs/en/setup), signed in. There are no packages to
install.

```sh
git clone https://github.com/XxMorganxX/lightkeeper.git lightkeeper
cd lightkeeper
./bin/lightkeeper init ~/code      # the folder you keep your code in
./bin/lightkeeper check            # says what is missing, if anything
./bin/lightkeeper up               # runs it, and gives you a link to the page
```

The page shows the next step until your first job is done. [Getting started](docs/getting-started.md) has
the same steps with everything explained, and [troubleshooting](docs/troubleshooting.md) goes by what you
see.

One machine is enough to begin. Everything of Lightkeeper's is in `~/.lightkeeper`.

## How it goes

| | What happens | Who decides |
|---|---|---|
| **Work comes in** | You write a job, note down an idea, let scouts look for problems, or connect a program that sends tasks. | |
| **First look** | A session that can only read compares the job with your code. It says so when the work is already done or cannot be done. | |
| **Start** | You read exactly what an agent will be given, and start it. | **You** |
| **Work** | Two sessions that can only read agree on what is wrong and how to tell that it is right. Then one does the work in a copy of the repository. | |
| **Check** | Another session tests that exact commit against each point. If one is not met, the work goes back, twice at most. | |
| **Accept** | You read the change and take it as a branch, a pull request or a merge, send it back with a note, or reject it. | **You** |

If you merge the pull request on GitHub yourself, that is noticed within some minutes.

There is more when you want it. **Scouts** read your repositories and propose work. **Task
Lake** sorts what you say or type into ideas and looks into each. **Research** finds tasks that belong
together and writes one plan. You can **discuss** any of it with an agent before you decide. **Triage**
may start small work without you, and is off until you turn it on. It can never accept a result.

## Multiple machines and subscriptions

You can connect any number of your machines. One is the *host*, which holds the queue and the record. The
others reach it over SSH, and each works on the repositories it has.

Each machine uses the Claude account signed in on it. When one reaches its plan's limit, it takes no new work
until the limit resets, and other machines with the same repository continue. Using several accounts on one
machine is [planned](docs/backlog.md#several-subscriptions-on-one-machine).

```sh
lightkeeper join desk --dir ~/code                                # on a computer you sit at; desk is the host
lightkeeper machine add buildbox --ssh buildbox --dir '~/src'     # on the host, for a server
```

[Another machine](docs/getting-started.md#another-machine) says which of the two you want. While the host
is off, nothing new starts.

## Connect your other software

Your task tracker, a script or a dashboard can talk to Lightkeeper over HTTP with an API key that you
make:

```sh
lightkeeper keys create home-tasks --role source --source home-tasks
```

Such a program can send tasks, change and withdraw its own, and read what became of them. It can never
approve, accept or loosen anything. It needs no change to Lightkeeper. [Connections](docs/connections.md)
has a connector in ten minutes and the whole contract, and [examples](examples/README.md) has three to
copy.

## The app is public, your instance is not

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

Your settings are one file, `~/.lightkeeper/settings/settings.json`, and you need none to begin. You can
keep that folder in a private repository of your own, or keep [a private copy of this
repository](docs/public-and-private.md#a-private-copy-of-this-repository) with your things in `private/`.
An update touches neither. [Settings](docs/settings.md) lists all of them. [What is public and what is
yours](docs/public-and-private.md) has the whole rule, with examples.

## Is it safe?

An agent works by itself, so what it may do is enforced by the system and not left to its good behaviour.

- **Closed in.** An agent can write only in its own copy and in temporary folders. Your home folder is
  closed to it, but for a few files. While it works it can reach package registries and GitHub, and no
  other site.
- **No logins.** An agent never has your GitHub, cloud or SSH logins. The commands that use them are
  refused as well.
- **Proven on each machine.** Before a machine gets any work, a real session there tries to get out. If
  anything gets through, or it cannot tell, no agent works there.
- **Only this machine.** The service and the page answer on this machine only. There is no setting to
  change that.
- **Everything is recorded.** Every change to a job and every refused tool call goes into a trace, and
  Lightkeeper has no way to change or remove an entry.

This is not perfect. Agents run as your user account, and the sandbox is Claude Code's own. Read the
[known limits](SECURITY.md#known-limits) before you point it at code you do not trust.

## What it costs

Lightkeeper is free. Its agents use the Claude account you are signed in to, with the limits of your
plan.

- A job that goes well takes five sessions, the first look included. No new step starts once a run has
  used 10 dollars, as Claude Code counts them, or two hours. `limits.run_dollars` in your settings changes
  the first.
- As it comes, three things use your plan without a press: the isolation check; the first look at each
  job you add; and a call of one word once an hour, to see whether each Claude login on the machine works
  and how much is left. Nothing is asked while the machine may take no work.
- Scouts, triage, watching a repository for research, and drawing plans start sessions by themselves.
  They are off until you turn them on.
- A merge you asked for that fails starts a session, or the job over, without another press, at most twice
  for a job. `service.repair_failed_merges` turns that off.

## What is sent where

- **To Anthropic:** what a session reads of your code and the task, as when you use Claude Code yourself.
- **To your own host, over SSH:** the change and the transcript, when another of your machines did the
  work.
- **To GitHub:** what you accept as a pull request or a merge. Before that, Lightkeeper only fetches your
  repositories.
- **To OpenAI:** nothing, unless you turn on films, which explain a task in a short video.

There is no telemetry. [SECURITY.md](SECURITY.md#the-promise) has the full list.

## Read more

| To | Read |
|---|---|
| Set it up, and do a first job | [Getting started](docs/getting-started.md) |
| Put something right | [Troubleshooting](docs/troubleshooting.md) |
| Change how it behaves for you | [Settings](docs/settings.md) |
| Connect other software | [Connections](docs/connections.md), [examples](examples/README.md) |
| Know what holds agents in, and report a hole | [SECURITY.md](SECURITY.md) |
| Know what belongs in this repository | [Public and private](docs/public-and-private.md) |
| Find your way in the code | [Code tour](docs/code-tour.md) |
| Change the code | [CONTRIBUTING.md](CONTRIBUTING.md), [common changes](docs/common-changes.md) |
| Let a coding agent change the code | [AGENTS.md](AGENTS.md) |
| Know how it is built, and why | [SPEC.md](SPEC.md) |
| Know what is tried, what is not, and what is next | [Where it stands](docs/where-it-stands.md), [backlog](docs/backlog.md) |

## License

[Apache 2.0](LICENSE). Lightkeeper is not affiliated with Anthropic.
