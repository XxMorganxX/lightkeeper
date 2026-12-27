# Contributing

Bug reports, fixes and new platforms are welcome. For anything that changes how Lightkeeper behaves, open
an issue first, so we agree on the change before you build it.

Report security problems privately: see [SECURITY.md](SECURITY.md).

## Two rules that outrank the rest

1. **Isolation is enforced by the system,** never left to an agent's good behaviour.
2. **Everything is traced,** in the same transaction as the change.

A change that weakens either will not be merged, however useful it is. When something cannot be checked,
refuse it.

One promise follows from them: *Nothing an agent made is published until you accept it: no branch, no
pull request, no comment. Until then it stays on your own machines.*

## What belongs here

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

A feature that needs something only you have is welcome in two halves: the general one here, behind a
connection, and yours in a connector of your own. [What is public and what is
yours](docs/public-and-private.md) shows how, and what to do if something private got in.

If you keep a [private copy](docs/public-and-private.md#a-private-copy-of-this-repository) of this
repository, contribute from a separate public clone. Nothing is pushed from the private copy to here, and a
pull request never holds a `private/` folder. A folder `private/` with `private-copy.json` in it means you
are in somebody's private copy: read `private/AGENTS.md` there.

## Before your first commit

```sh
python3 tools/boundary.py install
```

It looks at every commit, message and push of this clone, and stops one that holds a key, a home path, an
address or the like. It also looks at the name and email on your commits: a word from your own list stops
them, and an email that is not a noreply address of GitHub gets a warning. Once per clone: git does not bring hooks along. Add the names of your own projects
and clients to `~/.config/lightkeeper/private-words.txt`, which stays on your computer.

## Find your way

The [code tour](docs/code-tour.md) follows one task through the code. [Common
changes](docs/common-changes.md) has recipes, [where it stands](docs/where-it-stands.md) says what is
untried, and the [backlog](docs/backlog.md) says what is next.

| Folder | What it is |
|---|---|
| `queue_service/` | The queue, the record and the HTTP API. Runs on the host only |
| `worker/` | Runs agents, on every machine |
| `ui/` | The page, its small local server, and an optional desktop app |
| `lightkeeper/control/`, `bin/` | The `lightkeeper` command: set up, start, stop, add machines and keys |
| `lightkeeper/settings/`, `lightkeeper/common/` | Shared by the parts: reading settings, folders, talking to the service |
| `examples/` | Small connectors to start your own from |
| `tools/`, `tests/`, `docs/` | For working on Lightkeeper itself |

## Set up and test

There is nothing to install but Python 3.9 or newer, git, and Node. The page runs on 18.2 or newer; its
tests need 20.

```sh
python3 tests/run_shard.py                   # everything in Python, side by side
python3 tests/run_shard.py queue_service     # only the files with this in their path
cd ui && node --test                         # the page
node ui/tests/dev_preview.js                 # the page with invented data, from the top folder
```

Tests use a fake `claude`, so they are free and need no login. One check is run by hand, because it needs
the real thing: `lightkeeper check --isolation` starts a small real session that tries to get out. Run it
after any change to the isolation.

To try a change without touching your own install, give it a home folder and ports of its own: [before
any of them](docs/common-changes.md#before-any-of-them) has the lines to paste. What runs is a copy, so
an edit counts from the next `lightkeeper restart`. That is also true for the isolation check: restart
first, or it tests the code from before.

## House rules

- [SPEC.md](SPEC.md) comes first. If a change alters the design, change it there in the same pull
  request.
- The four parts talk over the HTTP API only. None imports another, and a test holds them to it.
- Python 3.9, standard library only. No build step and no packages for the page. Electron is there for
  the desktop app only.
- Prompts and numbers live in each part's config, not in code.
- A setting may only tighten the isolation, never loosen it.
- It must work, and read well, for a person with one machine, no task source and no settings file.
- Write the test first for a bug. Name tests after the behaviour.
- Comments say why.
- Text for people is plain, short English. "You" is the person who runs Lightkeeper.

CI runs the quick tests on every pull request, and the worker's when something they depend on changed. A
workflow never gets a secret.

Without GitHub, run the same on your own computer:

```sh
python3 tools/ci.py          # the steps of ci.yml
python3 tools/ci.py --all    # the steps of wide.yml, as before a version
```

It says what passed, what failed, and what it could not do here: the other system, another Python or Node
than GitHub uses, no `sshd`. It tries the files as they are in your folder, installs nothing, and needs
`bash`. `--jobs 4` runs less at once. In a Linux container, start it with an init process
(`docker run --init`): without one nobody clears away processes that have ended, and the tests that look for
them fail.

## Versions

Maintainers raise the version when they merge, so leave `VERSION` alone. The first line that fits
decides:

1. **Major:** something that worked stops until a person acts, or the update cannot be undone.
2. **Minor:** there is something new to do or see.
3. **Patch:** anything else that changes what runs.
4. **No change:** only docs, tests or tools.

By contributing you agree that your work is licensed under the [Apache License 2.0](LICENSE).
