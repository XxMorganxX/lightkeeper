# Lightkeeper UI

The web page of Lightkeeper (SPEC, The page). It is only a client of the queue service's HTTP API: a small
local server, a plain web page, and an optional desktop shell. There is no build step and there are no
packages; only the desktop shell needs one (Electron).

## The pages

- **Today** is where it opens: one list of run requests, with tabs for what is at work and what agents
  approved, and *More lists* for what cannot be started and for ideas and questions. Select a row to see
  its details and its actions. Rows can be ticked and decided together.
- **Needs attention** lists what failed and waits on you, each with what happened, why, and what to
  press.
- **Review & merge** (`#merges`) has the results to read and the open pull requests. A result opens its
  job. A pull request is merged here in two presses, and several rows can be ticked and merged together, results
  that wait to be read too (`acceptNeedsLook` in `web/lib/accepting.js` says which have to be opened first).
- **Activity** has one row per project: coding, research and scout runs, and what runs next. It is a view
  only. Flow and Terminals are its tabs (`under` in `web/pages/index.js`, the row in `web/lib/page_tabs.js`).
- **Flow** is a table with a list for each state of a run, between the line for a machine and what waits for you. It is a view only.
  The states and the ways between them come from the service (`WAYS` in `queue_service/execution_graph.py`), so a new one
  appears by itself; `WORDS` in `web/lib/run_flow.js` only gives it a nicer name, and `BACK` says why a run goes back. `flow_page.js` draws the graph and its
  wires, `flow_motion.js` what glides from one queue to the next.
- **Task Lake** lists the ideas found in what you dictated or typed, with what was found out
  about each.
- **Terminals** opens on a map: a card for every session at work, by project, with how it is going and the few
  lines that matter. `web/lib/session_state.js` says how a session is going, by its silence, `session_layout.js`
  places the cards and `session_map.js` draws them. `session_feed.js` reads the sessions, for Flow as well. When a session counts as quiet or as maybe stalled is in
  the `map_*` values under `page` in `config.json`.
- **Tabs**, on the same page, has one tab for each run, to watch it while it happens. A tab takes no input. When a run
  fails, its tab ends with why.
- **Trash** holds what you declined, dismissed or rejected, until you empty it.
- **Scouts** has two tabs. *Proposed tasks* (`#scouts=tasks`) lists what scouts proposed, grouped by
  project, beside the one that is open, with filters for waiting, approved and dismissed and for one
  project. *Projects* (`#scouts=projects`, or `#scouts=<level>` for one level) is a table with a search: how
  often each project is looked at, its last look, and whether research watches it. A row opens to what
  the scouts look for there. *Settings* has the scouts themselves and what each machine said about its
  code folders. Runs are on Activity. The definitions a new scout can start from are
  `page.scout_presets` in `config.json`.
- **Sources** (the heading in the sidebar) lists the software that sends tasks: how each stands, what
  triage may do with it, pausing, naming, holding to repositories and removing it. It is where triage is
  switched, and where one is connected from nothing, with the programs in `examples/`.
- **Machines** (the other heading) has a card for each: whether agents may run there and why not, the
  repositories found, the logins and what it works on. It gives commands to copy for adding or removing
  one.
- **API keys** makes, replaces and takes away the keys of your programs. A new key goes to a private file
  on this machine, and the page shows only its path (`server/routes/keys.js`).
- **A job's page** is where a result is read and accepted. It says what is published (before you accept:
  nothing) and which machine has the commit, what the checker found, and shows the diff, files that can
  run by themselves first. The buttons are the ways this repo has: a branch, a pull request, or a merge;
  a missing one says why. The parts of the page are in `web/lib/lantern/`, and the rules of what may be
  offered and sent in `web/lib/accepting.js`.
- **A source's page** opens from links and the sidebar.

While Lightkeeper is new, **Today** starts with the first steps, one at a time: a machine, your code,
something to do, your decision (`web/lib/first_run.js`). They go when a job has come back. A page with
nothing to show says what it is for (`web/lib/new_pages.js`), and every page says so when Lightkeeper
does not answer.

The page cannot run a command, so it gives them to copy. Each is written once, under `commands` in
`config.json`.

The bell beside the name opens what needs you, what agents are putting right, and the history of both. A
press in the page that fails is told to the service through it, so it stays in the history.

*Discuss with an agent* stands beside Approve, Run, Release and Dismiss, on Today, a source's page, a
scout's proposal and a held job's page. It opens a conversation with Claude about that thing; the details
you tick in it go along with the work when you start it.

The look follows the sun, worked out from the time zone alone (`web/daylight.js`). The living shore at
the foot of the sidebar is in `web/lib/shore/`.

## Where things are

| Folder | Holds |
|---|---|
| `server.js`, `server/` | The local server: what it forwards, its own routes, and its checks |
| `web/app.js` | Starts the page, and nothing else |
| `web/pages/` | One file for each page. `index.js` is the list, and says what a page is |
| `web/core/` | What the page holds, reading it, the connection, the sidebar and the address |
| `web/work/` | The presses several pages share: tasks, jobs, plans, discussions, triage, a new job |
| `web/lib/` | Words, rules and views that are given what they show, and hold no state of the page |
| `electron/`, `app/` | The desktop shell, and the installer of the Mac app |
| `triage.js`, `triage/` | The triage pass, a process of its own |
| `research.js`, `research/` | The research proposer, a process of its own |

**To add a page**, write one file in `web/pages/` and add one line to `web/pages/index.js`. It then has
its address, its line in the sidebar and an empty screen to draw in. Its icon is one line in
`web/lib/icons.js`, under its name.

**To add a call to the service**, add its route to the file of its part in `server/routes/`, and the call
to the file of the same name in `web/lib/calls/`. A route that is not listed is refused before a request
is made.

Texts and settings are in `config.json`: the server's messages, the page's intervals and error messages,
and the texts of notifications. The page's own labels stand where they are drawn. The short words of the
trace are in `web/lib/trace_words.js`.

## What the server does for safety

- It holds the credentials; the page never sees one. `POST /v1/jobs` goes out with the sender's,
  everything else with the approver's. Answers are searched for them all the same, the event stream
  included.
- It listens on this machine only, and refuses to be set to anything else.
- It needs this launch's one-time link, which sets a session cookie. Every call also needs a session key,
  because browsers send a cookie to every port on 127.0.0.1. The key travels in the part of the link that
  no browser sends to a server, and stays in that tab. A new tab opened by hand has the cookie but not
  the key, so it says that the session ended; open a fresh link. The event stream opens with a ticket
  that works once.
- It refuses a foreign `Host` or `Origin`, and a change with no `Origin`.
- What it refuses is written to `refusal_log_file`, one line of JSON each, with a limit for each minute
  and for the file. Those requests never reach the service, so the trace does not have them.
- Everything a task, a job or an agent says is shown as text. The Markdown reader (`web/lib/markdown.js`)
  never makes a link, control characters are shown as visible escapes, and a work order keeps an *Exact
  text* fold, so formatting cannot hide what a run was given.

## Sources

A source is software outside Lightkeeper that has tasks (SPEC, Sources and connectors). The service holds
the tasks of all of them, and this server only forwards the calls: `server/routes/sources.js`. It has no
key for a source and cannot reach one.

The page knows a task by its full ref, `<source>:<ref>`, because two sources may use the same ref. A
press on a task names the text you read, by its digest (`revision`), so a task that changed meanwhile is
refused and shown again. Whether a task can start, and why not, is the service's answer.

## Run

Needs Node 18.2 or later, the queue service, and two API keys in files that only you can read: `page.env`
(role approver) and `page-add.env` (role sender) in `state/keys/` of Lightkeeper's folder. Setup makes
both. The service is found in the same folder. `service`, `approver_key_file` and `sender_key_file` in
the config name others.

```sh
cd ui
npm run web        # prints a link that works once, to open in a browser
npm install        # for the desktop app only
npm start          # the desktop app
```

Each reads your settings once, when it starts ([settings.md](../docs/settings.md)), and finds the
service, its keys and the places it writes to in Lightkeeper's own folder (`LIGHTKEEPER_HOME`).
`lightkeeper up` starts the page again when a setting of it changes.

### As a Mac app (optional)

`npm run install-app` builds `Lightkeeper.app` and puts it in `/Applications`, or in `~/Applications`
when that is not writable. It replaces only its own earlier build. If another app of that name is there,
one that runs another copy of the code included, it says which and changes nothing; `sh app/install.sh
--replace` replaces it all the same.

The app runs this folder's code in place. After an update, quit it and open it again; after moving the
folder, install again. Its name is `app.name` in `config.json`, and its bundle id your setting
`page.bundle_id`.

## Triage

`triage.js` may start low-risk work by itself (SPEC, Triage). It is **off** until you turn it on, under
*Sources*, and has three modes, which the service keeps:

| Mode | On the page | What it does |
|---|---|---|
| `off` | Off | Asks no model and decides nothing. So does a mode that cannot be read |
| `shadow` | Suggest only | A model reads each new task; the page says whether triage would start it. Nothing starts |
| `act` | May start work | It approves and starts what it is sure of, up to a number of jobs a day |

It never accepts a result. Letting it act takes two presses, going back takes one. The service pauses it
when too many of the jobs it started were not worth it. It judges the tasks only of sources that you set
to `judge` or `may_start`, and starts those of the second kind. The rubric and the answer it asks for are
in `triage/config.json`; your own rules and limits are the section `triage` of your settings.

```sh
node triage.js --preview   # judge the tasks that can start; prints verdicts, writes nothing
node triage.js --once      # one pass
```

## Research proposer

`research.js` looks at the repos that are watched (started from the Scouts page). Code groups the tasks that point
at the same things; a small model with no tools says whether each group is one piece of work and gives it
a headline (`research/grouper.js`). Each group that holds together is added as a read-only research job,
once, within the service's daily limit. Its plan waits for you. Settings and prompts are in
`research/config.json`. With no source or no watched repo it does nothing.

```sh
node research.js --preview   # print what it would propose; adds nothing
node research.js --once      # one pass
```

With the setting `learnings.group` it also asks which [learnings](../SPEC.md#learnings) say the same,
contradict or replace one another (`research/learning_groups.js`). You confirm each on the page.

The same program draws an illustration for each plan that waits for you (`research/visual_reports.js`),
one model call each, when the setting `page.draw_plans` is on. It is off as shipped. The page shows a
drawing once it is there, in a browser and in the app alike, on the host only.

## Look at it without a service, and test it

```sh
node tests/dev_preview.js    # a made-up service and source, with the real server in front; prints a link
npm test                     # node --test
```

The switches of the preview (no source, no service, triage's mode, how many scouts failed) are listed at
the top of that file. Tests need no network, no browser and no packages.
