# For coding agents working on this repository

Lightkeeper is an autonomous agent management system. Its goal is to maintain codebase health and create a
system for self-healing software, distributed across multiple AI subscriptions and multiple developer
machines. You may be one of its agents, now changing the code that isolates agents. Read [CONTRIBUTING.md](CONTRIBUTING.md) before you
change anything, and [docs/code-tour.md](docs/code-tour.md) to find your way. In a new clone, run this
first:

```sh
python3 tools/boundary.py install     # checks every commit and push for private things
```

## Are you in somebody's private copy?

A folder `private/` with `private-copy.json` in it means yes: this is one person's private copy of the
public repository ([what that is](docs/public-and-private.md#a-private-copy-of-this-repository)). Read
`private/AGENTS.md` if there is one. Then:

- The rest of `private/` is their settings folder. Do not change it unless they ask.
- Nothing from `private/` goes into a file, a test or a commit message outside it.
- Do not change anything outside `private/` here. Shared code is changed in a public clone and merged into
  the copy. Never push or merge from the copy to the public repository.

Without that folder you are in a public clone, and it never gets one.

## Public and private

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

The whole text, with examples: [docs/public-and-private.md](docs/public-and-private.md). It binds you,
whoever you work for. When something is not for here, it has another place:

| You were asked for | Put it |
|---|---|
| Another value: a name, folder, address, time or limit | In the person's `settings.json`: give them the lines, see [Never](#never). If there is no setting for it, [add one](docs/common-changes.md#add-a-setting) here, with the default a stranger needs |
| Something that needs a service, a tool or an account of theirs | In a [connector](docs/common-changes.md#add-a-connector-without-touching-the-app), a program of its own outside this checkout. One for a public product that anybody can sign up for, such as Jira, GitHub or Linear, goes in `examples/`, with every value in its settings. What everybody can use of it goes here, [behind a connection](docs/common-changes.md#a-feature-that-needs-a-private-service) |
| Their own rules or style for agents | In their settings, under [`prompts`](docs/settings.md#prompts): give them the lines |
| A limit on what agents may do, for them only | In their settings, under [`isolation`](docs/settings.md#isolation): give them the lines |
| A bug that shows in their logs | A test here with invented data. The logs stay with them |
| A key, a login, a log, a transcript, a database | Nowhere. No repository, public or private |

## Never

- **Push,** tag, release, deploy or open a pull request, unless the person asked for exactly that in this
  session. Commit, then stop.
- **Use an approver key,** or approve, accept, release or withdraw anything. Those acts are the person's.
- **Touch the person's own install.** Do not read, change, stop or restart it, and never open a state
  folder. Their settings folder is part of the install, `private/` of a private copy too. To suggest a settings entry, show the exact lines
  for `settings.json`, or the `lightkeeper` command that writes them, say what they do, and let the person
  put them in. You need not see what is there now: say which section the lines go in. To try something, use a home folder and ports of its own, as in [common
  changes](docs/common-changes.md#before-any-of-them), with a folder from `mktemp -d /tmp/lk.XXXX`: no
  agent can start from there. Stop what you started with `./bin/lightkeeper down`. If their own
  Lightkeeper is started from this checkout, work in another clone, because its next start takes your
  edits.
- **Weaken the isolation or the trace** to make something work. Stop and say so instead.
- Put anything of the person you work for in a file here: a name, host, path, repository, schedule or
  rule. Not as an example, and not in a commit message. Use `octo/demo`, `buildbox`, `~/code` and
  `you@example.com`.
- Go round the check with `--no-verify`, or add to `tools/boundary-allow.txt` or loosen
  `tools/boundary.json` without telling the person. Never put a private
  name in either to have it let through.
- Add a dependency, a build step, or syntax newer than Python 3.9.
- Import one part (`queue_service`, `worker`, `ui`, `lightkeeper/control`) from another.

## Always

- Change [SPEC.md](SPEC.md) in the same commit when the design changes.
- Keep prompts, limits and messages in each part's config, not in code.
- Look for a recipe in [docs/common-changes.md](docs/common-changes.md) before you start. It names the
  files and the tests.
- Run the tests of what you touched while you work, and all of them before you finish:

  ```sh
  python3 tests/run_shard.py          # or with a word, such as: python3 tests/run_shard.py queue_service
  cd ui && node --test
  ```

- To do what GitHub would do, without GitHub: `python3 tools/ci.py`, or with `--all` for everything.
- After a change to the isolation, ask the person to run `lightkeeper check --isolation`. It starts a
  real session on their account, and the tests cannot replace it.

## Before each commit

Run these, and commit only when both pass:

```sh
python3 tests/run_shard.py PART     # part of the path of the tests you need; for the page: cd ui && node --test
python3 tools/boundary.py           # nothing private; the hook also reads your commit message
```

Then go through this for every line you add. Stop at the first that fits.

1. Is it a key, a login, a log, a transcript or a record of a real run? **It goes in no repository.**
   Take it out. `private/` of a private copy is no exception.
2. Would only the person you work for need it? **It is not for here.** It belongs in their settings folder
   or in a connector: give them the lines, and do not write there yourself.
3. Would a stranger need it with another value? **The code stays, the value goes:** make it a setting
   with a default for strangers.
4. Is it an example, a test, a picture or a message? **Every name in it must be invented.**
5. Would a stranger need exactly this? **Commit it.** The hook checks it once more. If it stops you,
   start again at 1.
6. You cannot tell? **Ask the person,** and leave it out until they answer.

You are done when the tests and `python3 tools/boundary.py` pass and the work is committed. Then say what
you did, and stop.
