# Settings

<!-- Made by tools/settings_doc.py from lightkeeper/settings/schema.json. Change that, not this. -->

You need no settings file. Without one, everything here has its default. `lightkeeper init` writes a first one, with your
code folder in it.

Your settings are one file, `settings.json`, in a folder of yours. You may keep that folder in a private git repository, or use `private/` of [a private copy](public-and-private.md#a-private-copy-of-this-repository).
It holds no keys: those stay in Lightkeeper's state folder.

What people change first:

```json
{
  "version": 1,
  "machines": {"desk": {"folders": ["~/code"], "skip": ["old-stuff"], "sessions_at_once": 1}},
  "models": {"coding": "opus"},
  "isolation": {"deny_read": ["~/finance"]}
}
```

`desk` is what `lightkeeper status` calls your machine. Then run `lightkeeper check`: it reads the file and says what is
wrong with it.

On this page: [where the folder is](#where-the-folder-is) · [how the file is read](#how-the-file-is-read) · [when a change
counts](#when-a-change-counts) · [what a value does](#what-a-value-does-to-the-apps-own) · [more than one
machine](#more-than-one-machine) · [every setting](#every-setting) · [all in one file](#a-file-with-everything-in-it)

## Where the folder is

The first of these that names one:

1. the folder after `--settings` on the command line;
2. the folder in the variable `LIGHTKEEPER_SETTINGS`;
3. the folder that `state/settings-folder` in Lightkeeper's own folder names;
4. `settings/` in Lightkeeper's own folder, which is `~/.lightkeeper` unless `LIGHTKEEPER_HOME` says otherwise.
   Agents work only when that lies inside your home folder, or on a disk under `/Volumes`, `/mnt` or `/media`: `lightkeeper check` says so.

When you name a folder (1 to 3) and there is no `settings.json` in it, nothing starts. Going on without it would drop the
limits you put on agents without a word.

## How the file is read

- `lightkeeper check` reads the whole file, says everything that is wrong with it at once, and starts nothing.
- A name that is not on this page is refused, and so is a value of the wrong kind. Nothing is guessed.
- JSON has no comments, so a name `"//"` is left out wherever it stands. Write your reasons there.
- A longer text may be in a file of its own in the same folder: `{"file": "prompts/direction.md"}`. Only `.md` and `.txt`
  files inside the folder are read, at most 64 KB each, and no links that lead out of it.
- The file must be yours, and nobody else may be able to change it: it can name commands that Lightkeeper runs.
- Anything that looks like a key is refused, also in a comment.
- A path is written whole, such as `/srv/code` or `~/code`. It is never `/` or `~` itself, and it holds none of
  `* ? [ ] { } ( ) ! \`, because agents could not be kept out of such a path.

## When a change counts

Save the file while Lightkeeper runs, and what the change concerns starts again with it: the service, the page or a pass
at once, and a worker once it has finished what it is doing. It takes nothing new until then. The other machines follow
the host by themselves. A file with a mistake in it changes nothing: everything goes on with the settings from before, and
the page says so until the file is right.

The trace keeps which settings were set at each start, by name. It never keeps a value.

A whole folder to start from is in [examples/settings](../examples/settings/settings.example.json).

## What a value does to the app's own

| | |
|---|---|
| Most settings | Your value takes the place of the default. |
| **Adds** | Your entries are added to the app's own list, which stays whole. |
| **Takes away** | Write the entries to keep. Each must be one that the app allows. Anything else is refused. |
| **Can only be raised**, **lowered** | A value on the other side of the app's own is refused. |
| **Comes after** | Your text goes after the app's own, under the heading "The owner's own rules". |

**Settings can only make isolation stricter.** There is no setting that opens a file, a host, a command or a tool to agents. A
second check, which does not read your file or this list, compares the result with what the app ships before any work starts.

## More than one machine

A machine that joined another gets what is marked *the host* from there. What is marked *each machine* comes from its own
settings only, because it names folders and programs: the host can never send a command to run. For isolation both count, and
the strictest wins.

## Every setting

`NAME` stands for a machine's name, `PROJECT` for a project. All examples are invented.

[owner](#owner) · [service](#service) · [page](#page) · [machine_order](#machine_order) · [machines](#machines) · [projects](#projects) · [models](#models) · [limits](#limits) · [isolation](#isolation) · [triage](#triage) · [prompts](#prompts) · [scouts](#scouts) · [verified_runs](#verified_runs) · [delivery](#delivery) · [films](#films) · [learnings](#learnings) · [notes](#notes) · [diagnostics](#diagnostics)

### owner

About you. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `owner.direction` | What your work is for and what matters most now. Scouts judge their proposals by it. Never given to an agent whose work can be published. | Text of at most 4000 characters, here or in a file | `""` | `{"file": "prompts/direction.md"}` |
| `owner.about` | How you like things explained. Used only where the answer stays in the app: discussions, films and Task Lake. | Text of at most 1000 characters, here or in a file | `"Knows software. Say what happens and why it matters, in plain words."` | `"Knows software well. Wants what happens and why, not line by line."` |

### service

The queue and the record, on the host. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `service.port` | The port on this machine where your own other software reaches Lightkeeper. null opens no port, and only Lightkeeper's own parts can reach the service. | Null, or a whole number from 1024 to 65535 | `8747` | `8750` |
| `service.merge_method` | How GitHub merges a pull request when you say merge. | One of squash, merge, rebase | `"squash"` | `"rebase"` |
| `service.repair_failed_merges` | When a merge you asked for cannot be made for a reason a session can put right, one starts by itself, and you read what it makes before it goes out. false waits for your press. | True or false | `true` | `false` |
| `service.keep_results_up_to_date` | When the branch that finished work goes into moves, the work is put on it as it is now and checked again. A merge you asked for goes on by itself if the change stayed the same. false has the work start over instead. | True or false | `true` | `false` |
| `service.merge_when_checks_pass` | When GitHub's checks are still running after you pressed Accept and merge, the merge waits and happens by itself once every check passes. false leaves the pull request open for you to press Merge. | True or false | `true` | `false` |
| `service.keep_copy_of_record_in` | A folder on another disk that gets a copy of the decision record. Nothing is written while that disk is not there. null keeps no copy. | Null, or a whole path, such as ~/code | `null` | `"/srv/backup/lightkeeper"` |

### page

The page on this machine. Set by each machine or the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `page.scenery` | The coast behind the page: full, calm (half the coast and beam, fog only along the foot) or off. | One of full, calm, off | `"full"` | `"calm"` |
| `page.port` | The port on this machine where the page is. | A whole number from 1024 to 65535 | `8748` | `8751` |
| `page.draw_plans` | Have Claude draw each research plan: a picture for each run and its text in plainer words. One model call for each plan, on your Claude sign-in. | True or false | `false` | `true` |
| `page.bundle_id` | The macOS bundle id of the desktop app, if you build one. macOS asks about notifications again when it changes. | Null, or a macOS bundle id, such as local.lightkeeper.app | the app's own | `"local.lightkeeper.app"` |

### machine_order

Which machine comes first. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `machine_order` | Which machine takes a job first when more than one can. Empty: whichever asks first. | A list of at most 50 entries, each a machine's name: small letters, digits, - and _, starting with a letter or a digit | `[]` | `["buildbox", "desk"]` |

### machines

Your machines, by the name each has in Lightkeeper. One machine needs one entry. Set by each machine.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `machines.NAME.folders` | The folders that hold your code on this machine. Lightkeeper finds the repositories in them. Agents may never look in them: each works on a copy. | A list of at most 50 entries, each a whole path, such as ~/code | `[]` | `["~/code"]` |
| `machines.NAME.skip` | Folders in there to leave alone, by name. | A list of at most 200 entries, each the name of a folder, without a / | `[]` | `["old-stuff"]` |
| `machines.NAME.sessions_at_once` | How many agents may work on this machine at the same time. | A whole number from 1 to 1000 | `2` | `4` |
| `machines.NAME.setup_commands` | For each repository, a command that makes a fresh copy ready to work in. It runs OUTSIDE the sandbox, as you. | An object with at most 200 entries, from a repository as owner/name, such as octo/demo to one line of text | `{}` | `{"octo/demo": "npm ci"}` |
| `machines.NAME.git_identity` | The name and address on commits made here. null: what git says in your own copy of the repository. | Null, or an object | `null` | `{"name": "You", "email": "you@example.com"}` |
| `machines.NAME.programs` | Where a program is, when Lightkeeper does not find it by itself. | An object | `{}` | `{"gh": "/usr/local/bin/gh"}` |
| `machines.NAME.notes_folder` | A folder of notes that a task may name a file from. Lightkeeper copies the file for that one run. | Null, or a whole path, such as ~/code | `null` | `"~/notes"` |
| `machines.NAME.ssh` | How this host reaches the machine. Leave it out for the host itself and for machines that joined by themselves. | Null, or one word that ssh understands, such as buildbox or you@buildbox.example.com (a port, a key or a jump host goes into ~/.ssh/config) | `null` | `"buildbox"` |
| `machines.NAME.ssh_check` | A command, word by word, to run before each ssh. ssh is tried only when it succeeds. | A list of at most 50 entries, each one line of text | `[]` | `["/usr/bin/true"]` |
| `machines.NAME.lightkeeper_dir` | Lightkeeper's own folder on that machine. | A whole path, such as ~/code | `"~/.lightkeeper"` | `"~/.lightkeeper-two"` |

Inside `machines.NAME.git_identity`:

- `name`: a name, on one line and without < or >.
- `email`: an email address.

Inside `machines.NAME.programs`:

- `python`, `git`, `claude`, `gh`, `codex`, `ffmpeg`, `node`: the whole path of a program. May be left out.

### projects

Your projects, as owner/name, or as a folder's name when there is no repository on GitHub. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `projects.PROJECT.fork` | Push to this repository and open the pull request from it, when you may not push to the project itself. | Null, or a repository as owner/name, such as octo/demo | `null` | `"forker/demo"` |
| `projects.PROJECT.work_branch` | The branch this project's work goes into. A task that names no branch, or one listed in `never`, is built from and merged into this one. | Null, or an object | `null` | `{"branch": "stage", "never": ["main"]}` |
| `projects.PROJECT.scouts` | What scout is suggested for this project: how often, for what, and why. `weekly` is every seven days since its last look, and also when something happens there; `monthly` is every 30 days, and after a failed run. It cannot name a day or an hour. Nothing runs until you press on the page, and a project that already has a level there keeps it. | Null, or an object | `null` | `{"level": "weekly", "intentions": ["security"], "why": "People depend on it every day."}` |

Inside `projects.PROJECT.work_branch`:

- `branch`: one line of text.
- `never`: a list of at most 20 entries, each one line of text. May be left out.

Inside `projects.PROJECT.scouts`:

- `level`: one of weekly, monthly, off.
- `intentions`: a list of at most 7 entries, each one of fault_tolerance, error_handling, security, optimization, efficiency, user_flow, aesthetic. May be left out.
- `why`: one line of text. May be left out.

### models

Which Claude model does what. A short name such as opus always means the newest one. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `models.coding` | The model for the agent that does a job. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.fix` | The model for the agent that repairs pull requests. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.plan_check` | The model for the agent that checks finished work against its plan. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.research` | The model for the agent that researches and writes a plan. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.check_before_run` | The model for the check of a job before any agent starts on it. Without this model on your Claude plan, no coding job starts. | A model that Claude Code knows, such as opus or sonnet | `"opus"` | `"sonnet"` |
| `models.triage` | The model for triage, when it is on. | A model that Claude Code knows, such as opus or sonnet | `"opus"` | `"sonnet"` |
| `models.proposer` | The model for proposing which tasks to research together. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.learning_groups` | The model that suggests which learnings go together. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.plan_page` | The model for drawing a plan as a page. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.discussion` | The model for talking about a task or a project. | A model that Claude Code knows, such as opus or sonnet | `"opus"` | `"sonnet"` |
| `models.dump_sort` | The model for finding the ideas in a brain dump. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.dump_research` | The model for looking into a small idea. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |
| `models.dump_survey` | The model for looking into a large idea. | A model that Claude Code knows, such as opus or sonnet | `"opus"` | `"sonnet"` |
| `models.explain_failures` | The model that says why a press failed, when `diagnostics.explain_failures` is on. | A model that Claude Code knows, such as opus or sonnet | `"sonnet"` | `"opus"` |

### limits

How much, and how long. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `limits.turn_minutes` | The longest one turn of a coding, fixing or checking agent may take. | A whole number from 5 to 480 | `60` | `90` |
| `limits.research_minutes` | The longest one turn of research may take. | A whole number from 5 to 480 | `40` | `60` |
| `limits.run_dollars` | No further step of a run starts once it has cost this many dollars, as Claude Code counts them. A machine that joined may set less for itself, never more. | A whole number from 1 to 1000 | `10` | `5` |
| `limits.login_check_minutes` | How long a Claude login that worked is taken to work still, before one more word is asked of it. Nothing is asked while the machine may take no work. | A whole number from 5 to 1440 | `60` | `240` |
| `limits.research_runs_per_day` | How many pieces of research may start by themselves in a day. | A whole number from 0 to 100 | `3` | `1` |
| `limits.discussion_turns_per_day` | How many answers discussions may give in a day. | A whole number from 0 to 5000 | `200` | `50` |
| `limits.dumps_per_day` | How many brain dumps may be sorted in a day. | A whole number from 0 to 1000 | `40` | `10` |
| `limits.memory_free_percent` | A machine takes no new work with less of its memory free than this. | A whole number from 5 to 90 | `20` | `30` |
| `limits.disk_free_gb` | A machine takes no new work with less disk free than this, in GB. | A whole number from 1 to 10000 | `10` | `25` |

### isolation

What agents may not do. These keys can only take away from what the app allows, never add to it. On a joined machine both its own file and the host's count, and the strictest wins. Set by the host and each machine.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `isolation.deny_read` | More files and folders that no agent may read. Adds to the app's own list. | A list of at most 200 entries, each a whole path, such as ~/code | `[]` | `["~/finance"]` |
| `isolation.allow_domains` | The only hosts an agent may reach. Each must be one the app allows; [] closes the network. null: all that the app allows. Takes away from the app's own list. | Null, or a list of at most 200 entries, each the name of a host in small letters, such as pypi.org | the app's own | `["pypi.org", "files.pythonhosted.org"]` |
| `isolation.block_commands` | More commands an agent may not run. Adds to the app's own list. | A list of at most 200 entries, each the plain name of a command in small letters, such as terraform | `[]` | `["terraform"]` |
| `isolation.block_subcommands` | For a command that agents may run, the parts of it they may not. Adds to the app's own list. | An object with at most 100 entries, from the plain name of a command in small letters, such as terraform to a list of at most 100 entries, each the words after the command in small letters, such as apply or workspace delete | `{}` | `{"npm": ["run deploy"]}` |
| `isolation.secret_names` | More file names that are secrets. Such files are never copied to where an agent can read. Adds to the app's own list. | A list of at most 200 entries, each a file name, which may have a * in it, such as *.vault | `[]` | `["*.vault"]` |
| `isolation.ci_paths` | More paths in a repository that an agent's work may not change, beside those of the usual build services. Adds to the app's own list. | A list of at most 200 entries, each a path inside a repository, such as deploy/ or Makefile | `[]` | `["deploy/"]` |
| `isolation.sandbox_tools` | The only tools a coding agent has. Read must stay. Without Bash it cannot run tests. null: all that the app gives. Takes away from the app's own list. | Null, or a list of at most 20 entries, each the name of a tool, such as Bash | the app's own | `["Read", "Edit", "Write", "Glob", "Grep"]` |

### triage

A model that judges new tasks. Off unless you turn it on, and it never accepts a result. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `triage.mode` | off calls no model. shadow says what it would start and starts nothing. Letting it start work takes your own press on the page. | One of off, shadow | `"off"` | `"shadow"` |
| `triage.starts_per_day` | How many jobs triage may start in a day, once you let it. 0 starts none. null sets no limit. | Null, or a whole number from 0 to 50 | `5` | `3` |
| `triage.checks_per_day` | How many waiting tasks are read against the code in a day, while triage shadows or acts. Each is a session on your plan. 0 checks none. | A whole number from 0 to 100 | `12` | `6` |
| `triage.min_confidence` | How sure the model must be, from 0 to 1. Can only be raised. | A number from 0 to 1 | `0.8` | `0.9` |
| `triage.sizes` | The sizes of job that triage may start. Takes away from the app's own list. | A list of 1 to 3 entries, each one of small, medium, large | `["small", "medium"]` | `["small"]` |
| `triage.rules` | Your own rules for what triage must leave to you, one line each. Comes after the app's own text. | A list of at most 50 entries, each one line of text | `[]` | `["Ask when it sends or posts a message."]` |

### prompts

Your own rules, put after the app's own words. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `prompts.coding.append` | Your own rules for agents that write code. An agent may repeat it in a commit or a pull request, so put nothing private in it. They cannot allow anything. Comes after the app's own text. | Text of at most 4000 characters, here or in a file | `""` | `{"file": "prompts/coding.md"}` |
| `prompts.research.append` | Your own rules for agents that research and write a plan. They cannot allow anything. Comes after the app's own text. | Text of at most 4000 characters, here or in a file | `""` | `"Name the two best other ways."` |
| `prompts.scouts.append` | Your own rules for scouts. They cannot allow anything. Comes after the app's own text. | Text of at most 4000 characters, here or in a file | `""` | `"Leave the look of the page alone."` |
| `prompts.discussion.append` | Your own rules for the agent you discuss a task or a project with. They cannot allow anything. Comes after the app's own text. | Text of at most 4000 characters, here or in a file | `""` | `"Short answers first."` |
| `prompts.film.append` | Your own rules for the agent that writes a film's script. They cannot allow anything. Comes after the app's own text. | Text of at most 4000 characters, here or in a file | `""` | `"No jokes."` |

### scouts

Agents that read a project and propose tasks. Set by each machine.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `scouts.presets` | Your own ready-made scouts, offered beside the app's when you add one. The same name replaces the app's. Adds to the app's own list. | A list of at most 20 entries | `[]` | `[{"name": "Docs keeper", "by_project": true, "model": "sonnet", "projects_max": 1, "active_days": 14, "tasks_max": 2, "request": "Which instructions no longer match the code?", "system_prompt": "You look for documents that are no longer true."}]` |

Inside `scouts.presets`:

- `name`: one line of text.
- `by_project`, `film`: true or false. May be left out.
- `machine`: a machine's name: small letters, digits, - and _, starting with a letter or a digit. May be left out.
- `path`: a whole path, such as ~/code. May be left out.
- `exclude`: a list of at most 40 entries, each the name of a folder, without a /. May be left out.
- `model`: a model that Claude Code knows, such as opus or sonnet. May be left out.
- `every_hours`: a whole number from 1 to 720. May be left out.
- `projects_max`, `tasks_max`: a whole number from 1 to 5. May be left out.
- `active_days`: a whole number from 1 to 90. May be left out.
- `scouts_max`: a whole number from 1 to 4. May be left out.
- `request`: text of at most 4000 characters, here or in a file.
- `system_prompt`: text of at most 8000 characters, here or in a file.

### verified_runs

Coding jobs that are checked at each step. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `verified_runs.repos` | The repositories where a coding job goes step by step and is checked at each step. ["*"] is all of them. | A list of at most 200 entries, each a repository as owner/name, such as octo/demo, or "*" for all of them | `["*"]` | `["octo/demo"]` |

### delivery

What accepting a result does by default. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `delivery.default_how` | Which button is chosen beforehand when you accept a result. You still press it. | Null, or one of branch, pull_request, merge | `null` | `"pull_request"` |
| `delivery.repos` | The same for single repositories. | An object with at most 200 entries, from a repository as owner/name, such as octo/demo to one of branch, pull_request, merge | `{}` | `{"octo/demo": "branch"}` |

### films

Short films that explain a task. Off unless you turn them on, and macOS only. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `films.on` | Make short films that explain tasks and plans. A film sends the task's text to OpenAI, through Codex, before you decide on it. | True or false | `false` | `true` |
| `films.voice` | The macOS voice that reads them. null: the system's own. | Null, or one line of text | `null` | `"Samantha"` |
| `films.never_send` | Owners on GitHub whose tasks never become a film. Adds to the app's own list. | A list of at most 100 entries, each an owner on GitHub, such as octo-corp | `[]` | `["octo-corp"]` |

### learnings

What agents propose to remember. It is listed for you, and no session is given it. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `learnings.collect` | Ask every agent session what it learned that other agents should know. A checked coding run also ends with one short session that looks back over the whole run. The answers wait on the Learnings page. No session is given them. Adds some 500 words to each session. | True or false | `true` | `false` |
| `learnings.group` | Have Claude, with no tools, suggest which learnings say the same, contradict or replace one another. You confirm each suggestion. A few model calls a day at most, and only when there are new ones. | True or false | `false` | `true` |

### notes

A notes server of your own. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `notes` | A notes server that agents may search, which you have already added to Claude Code under this name. Lightkeeper cannot prove that a tool only reads, so list only tools that do. What an agent searches for reaches that server. null: none. | Null, or an object | `null` | `{"server": "notes", "tools": ["search", "read"], "hide_tools": ["write"], "guidance": "Search for the project's name first."}` |

Inside `notes`:

- `server`: the name you gave the server in Claude Code: small letters, digits and -.
- `tools`: a list of 1 to 20 entries, each the name of one of the server's tools.
- `hide_tools`: a list of at most 100 entries, each the name of one of the server's tools. May be left out.
- `guidance`: text of at most 2000 characters, here or in a file. May be left out.

### diagnostics

Help with what went wrong on a page. Set by the host.

| Setting | What it does | Allowed | Default | Example |
|---|---|---|---|---|
| `diagnostics.explain_failures` | When a press of yours fails, a session on your plan says in plain words why. Off unless you turn it on. | True or false | `false` | `true` |

## A file with everything in it

Nobody needs all of this. Take the lines you want.

```json
{
  "version": 1,
  "owner": {
    "direction": {"file": "prompts/direction.md"},
    "about": "Knows software well. Wants what happens and why, not line by line."
  },
  "service": {
    "port": 8750,
    "merge_method": "rebase",
    "repair_failed_merges": false,
    "keep_results_up_to_date": false,
    "merge_when_checks_pass": false,
    "keep_copy_of_record_in": "/srv/backup/lightkeeper"
  },
  "page": {"scenery": "calm", "port": 8751, "draw_plans": true, "bundle_id": "local.lightkeeper.app"},
  "machine_order": ["buildbox", "desk"],
  "machines": {
    "buildbox": {
      "folders": ["~/code"],
      "skip": ["old-stuff"],
      "sessions_at_once": 4,
      "setup_commands": {"octo/demo": "npm ci"},
      "git_identity": {"name": "You", "email": "you@example.com"},
      "programs": {"gh": "/usr/local/bin/gh"},
      "notes_folder": "~/notes",
      "ssh": "buildbox",
      "ssh_check": ["/usr/bin/true"],
      "lightkeeper_dir": "~/.lightkeeper-two"
    }
  },
  "projects": {
    "octo/demo": {
      "fork": "forker/demo",
      "work_branch": {"branch": "stage", "never": ["main"]},
      "scouts": {
        "level": "weekly",
        "intentions": ["security"],
        "why": "People depend on it every day."
      }
    }
  },
  "models": {
    "coding": "opus",
    "fix": "opus",
    "plan_check": "opus",
    "research": "opus",
    "check_before_run": "sonnet",
    "triage": "sonnet",
    "proposer": "opus",
    "learning_groups": "opus",
    "plan_page": "opus",
    "discussion": "sonnet",
    "dump_sort": "opus",
    "dump_research": "opus",
    "dump_survey": "sonnet",
    "explain_failures": "opus"
  },
  "limits": {
    "turn_minutes": 90,
    "research_minutes": 60,
    "run_dollars": 5,
    "login_check_minutes": 240,
    "research_runs_per_day": 1,
    "discussion_turns_per_day": 50,
    "dumps_per_day": 10,
    "memory_free_percent": 30,
    "disk_free_gb": 25
  },
  "isolation": {
    "deny_read": ["~/finance"],
    "allow_domains": ["pypi.org", "files.pythonhosted.org"],
    "block_commands": ["terraform"],
    "block_subcommands": {"npm": ["run deploy"]},
    "secret_names": ["*.vault"],
    "ci_paths": ["deploy/"],
    "sandbox_tools": ["Read", "Edit", "Write", "Glob", "Grep"]
  },
  "triage": {
    "mode": "shadow",
    "starts_per_day": 3,
    "checks_per_day": 6,
    "min_confidence": 0.9,
    "sizes": ["small"],
    "rules": ["Ask when it sends or posts a message."]
  },
  "prompts": {
    "coding": {"append": {"file": "prompts/coding.md"}},
    "research": {"append": "Name the two best other ways."},
    "scouts": {"append": "Leave the look of the page alone."},
    "discussion": {"append": "Short answers first."},
    "film": {"append": "No jokes."}
  },
  "scouts": {
    "presets": [
      {
        "name": "Docs keeper",
        "by_project": true,
        "model": "sonnet",
        "projects_max": 1,
        "active_days": 14,
        "tasks_max": 2,
        "request": "Which instructions no longer match the code?",
        "system_prompt": "You look for documents that are no longer true."
      }
    ]
  },
  "verified_runs": {"repos": ["octo/demo"]},
  "delivery": {"default_how": "pull_request", "repos": {"octo/demo": "branch"}},
  "films": {"on": true, "voice": "Samantha", "never_send": ["octo-corp"]},
  "learnings": {"collect": false, "group": true},
  "notes": {
    "server": "notes",
    "tools": ["search", "read"],
    "hide_tools": ["write"],
    "guidance": "Search for the project's name first."
  },
  "diagnostics": {"explain_failures": true}
}
```
