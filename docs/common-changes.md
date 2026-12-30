# Common changes

Short recipes: which files, in which order, which tests, and what to watch for. Each was followed in a
clone of its own before it was written down, but for the steps that need a real agent. To see how the
parts fit together, read the [code tour](code-tour.md). The rules for every change are in
[CONTRIBUTING.md](../CONTRIBUTING.md#house-rules).

[Move a value into the settings](#move-a-value-into-the-settings) · [add a
connector](#add-a-connector-without-touching-the-app) · [a feature that needs a private
service](#a-feature-that-needs-a-private-service) · [add a page](#add-a-page) · [add a
route](#add-a-route) · [add a setting](#add-a-setting) · [change a prompt](#change-a-prompt) · [block a
command](#block-a-command) · [add a kind of scout look](#add-a-kind-of-scout-look)

## Before any of them

Ask first whether the change belongs here at all. The list to go through is in
[AGENTS.md](../AGENTS.md#before-each-commit). Then, once in every clone:

```sh
python3 tools/boundary.py install
```

**To try a change by hand,** give it a home folder and ports of its own, so that it stays apart from the
Lightkeeper you use:

```sh
export LIGHTKEEPER_HOME=$(mktemp -d ~/.lk.XXXX)
./bin/lightkeeper init ~/code --name try
cat > "$LIGHTKEEPER_HOME/settings/settings.json" <<'END'
{"version": 1, "service": {"port": 8757}, "page": {"port": 8758}, "machines": {"try": {"folders": ["~/code"]}}}
END
./bin/lightkeeper up
```

- The folder must be inside your home folder, or no agent may work there. A coding agent that only wants
  to see the service and the page takes `mktemp -d /tmp/lk.XXXX` instead: then none can run.
- With agents, `up` uses your Claude plan, beginning with the isolation check.
- What runs is a copy, made at the start. After an edit, run `./bin/lightkeeper restart`.
- At the end: `./bin/lightkeeper down`, then delete the folder.

**To see the page only,** run `node ui/tests/dev_preview.js`. It prints a link and shows invented data.
The files of the page are read each time, so a reload shows your edit. The first lines of that file say
how to see it empty, busy or broken.

**The tests** named below are the ones that matter for the change. Before you finish, run all of them:
`python3 tests/run_shard.py`, and `cd ui && node --test`.

## Move a value into the settings

You found a value that another person would want to be different, or that is yours. The example is a time
limit that stands in the code: how long a machine has for the first look at a job.

1. **Take it out of the code** and put it in the `config.json` of its part, under a name that says what
   it is. Here `"preflight_seconds": 900` in `queue_service/config.json`, and
   `service.config["preflight_seconds"]` where the number stood in `queue_service/preflight.py`. The
   value there is what a stranger gets. For something that only one person has, that is `null` or an
   empty list, and the feature is then off or not shown.
2. **Test it with another value,** beside the tests of its subject. Here in
   `tests/queue_service/test_preflight.py`, with 60 seconds.
3. **Let a person set it:** go on with [add a setting](#add-a-setting).
4. **Put your own value** in your own `settings.json`, not in this repository.
5. **Look for it elsewhere:** `git grep` for the old value in tests, docs and messages.

- If it is a private value and was ever committed, taking it out is not enough: see [if something private
  was committed](public-and-private.md#if-something-private-was-committed).
- Not everything should be a setting. A number that nobody would change for a reason of their own stays
  in `config.json`.

## Add a connector without touching the app

A connector is a program of its own, so there is nothing to change here.

1. Make a key: `lightkeeper keys create home-tasks --role source --source home-tasks`.
2. Copy the nearest program from [examples/](../examples/README.md), or the short one in [a connector in
   ten minutes](connections.md#a-connector-in-ten-minutes), to a folder outside this checkout. Your
   settings folder is a good place.
3. Replace the part that reads the tasks. Keep the rest: it sends the whole list, reads the news from
   where it stopped, and closes a task on `finished`.
4. Run it twice. The second time nothing may be `changed`: if something is, a clock or a counter is in
   one of your texts.
5. Run it from `cron`, `launchd` or a loop.

- The answer names every refused task, its field and why. Print that, or nobody will know.
- For a public product that anybody can sign up for, such as Jira, GitHub or Linear, `examples/` is the
  place. One for something that only one person or company runs stays with them. An
  example must need only Python 3.9, and take every value from its arguments or its environment.
  Add it to the table in `examples/README.md` and to `tests/examples/test_connectors.py`, which runs the examples against a real service.

## A feature that needs a private service

You want something that needs a service only you have. Split it: the general half here, yours in a
connector.

**Often the general half is there already.** A message on your phone when something waits is a program
with a `reader` key that reads `/v1/notifications` and sends what is new. That is a connector like the
one above, and nothing changes here.

**Otherwise, add the general half to the connection.** The example: your tracker knows when a task is
due, and you want to see that on the page. What everybody can use is "a task may say when it is wanted".

1. **Name it without your service.** The field is `due`, a short text. Not `tracker_deadline`.
2. **Let a source send it:** in `queue_service/task_sources/shape.py`, add the name to `FIELDS`, and
   check its value in `task()`. It must be a field that may be left out.
3. **Describe it** in the table of fields in [connections.md](connections.md#a-task). A test fails until
   you do.
4. **Show it** where it helps. Here in `ui/web/lib/overview.js`, which the Activity page reads. A task without it
   must look as before.
5. **Test it with an invented value,** in `test_every_field_is_taken_and_kept` in
   `tests/queue_service/test_task_sources.py`.
6. Run `python3 tests/run_shard.py test_task_sources examples test_docs`, and `cd ui && node --test`.
7. **Your half,** which asks your tracker and fills in `due`, goes in your own connector.

- An agent is not given such a field. If it should be, the field belongs in
  `queue_service/task_sources/order.py`, in the order and in its `revision`, and in
  `lightkeeper/common/task_digest.js`: a person approves the exact text that an agent gets.
- What a connector can call is a promise: see [what will not
  change](connections.md#what-will-not-change). Add to it, and never take away.
- If your half would have to approve, accept or open something, the answer is no. No key you can give it
  does that.

## Add a page

For example **Landed**, a list of what went out.

1. **The page:** one file, `ui/web/pages/landed.js`. It exports an object with `name`, `address`, `nav`
   (its label, and the sidebar group it stands in) and `draw()`. Everything a page may have is in the first lines of
   [`pages/index.js`](../ui/web/pages/index.js), and [`pages/nowhere.js`](../ui/web/pages/nowhere.js) is
   the shortest one there is.
2. **The list:** import it in `ui/web/pages/index.js` and add it to `PAGES`. The order there is the order
   of the sidebar.
3. **The icon:** one line in `ui/web/lib/icons.js`, under the page's name. A test fails without it.
4. **Look at it** in the preview, also with a narrow window, and with nothing to show: say what the page
   is for and what to do next.
5. Run `cd ui && node --test`.

- `state.jobs`, `state.tasks` and `state.workers` are kept fresh for every page. Draw from them. `draw()`
  is called whenever something changed, open or not, so begin with `if (state.screen !== 'landed')
  return;`.
- Make elements with `el` from `lib/dom.js`, and put them on the page with `placeChildren` from
  `lib/reconcile.js`. That keeps the focus and what somebody is typing. Never set HTML: everything a task
  or an agent says is text.
- A button's handler takes ids, never the object it was drawn with, because an element on the page can
  live longer than that.
- What is in `ui/web/lib/` never reads the page's state. A test holds it to that.

## Add a route

For example `GET /v1/jobs/{id}/claims`, which machines took a job.

1. **Who may call it:** a line in the table of `tests/queue_service/test_route_roles.py`. Run it and see
   it fail.
2. **The route:** a line in `ROUTES` in `queue_service/api.py`, and a method `h_list_claims` beside the
   others. It only reads the request and answers.
3. **The work:** a method in the file of its subject. For jobs that is `queue_service/jobs.py`. Read
   inside `self.store.reading()`. Change inside `self.store.transaction()`, and write the event with
   `self._record` in the same one: a change without its trace is a bug.
4. **A test** beside its subject, here in `tests/queue_service/test_jobs.py`.
5. **The table** in [SPEC, "The API"](../SPEC.md#the-api), with the same roles. A test fails until it is
   there.
6. **Only if the page needs it:** the route in the file of its part in `ui/server/routes/`, with a line
   in `ui/tests/route_allowlist.test.js`, and the call in the file of the same name in
   `ui/web/lib/calls/`.
7. Run `python3 tests/run_shard.py queue_service test_spec_routes`, and `cd ui && node --test`.

- The page's server holds the key that approves. So each line in `ui/server/routes/` is something that a
  browser can do as you.
- A call that decides anything is for the role `approver`. It names what was on the screen, by commit or
  by digest, so that something newer is refused.
- A part with tables and routes of its own is a module, a folder in `queue_service/`. The first lines of
  `queue_service/modules.py` say what it needs.
- New words for errors and events go in `queue_service/config.json`.

## Add a setting

The value is in the `config.json` of a part already. If not, start at [move a
value](#move-a-value-into-the-settings). The example: how many of a scout's tasks may wait before it
stops looking.

1. **One entry** in `lightkeeper/settings/schema.json`, beside its neighbours:

   ```json
   "limits.scout_tasks_waiting": {
     "type": "whole", "from": "here", "min": 1, "max": 100,
     "to": ["service:scouts.open_tasks_max"],
     "default": 12, "example": 5,
     "help": "A scout stops looking while this many of its tasks wait for you."
   },
   ```

   `to` says where it goes: the part, a colon, and the place in its config. `from` says who may set it:
   `here` when only the host reads it, `host` when the workers need it, `own` when each machine has its
   own. The first lines of the file explain the rest.
2. **The document:** `python3 tools/settings_doc.py` writes [settings.md](settings.md) anew. Never edit
   that by hand.
3. Run `python3 tests/run_shard.py tests/settings examples owner_settings`.

- No code reads the setting. The part goes on reading its own config, with your value in it.
- `default` must be what is shipped, or a test fails. A stranger with no settings file gets exactly that.
- Read the `help` as somebody who does not know the code. It is all that the list of settings says about
  it.
- A setting under `isolation` can only add a limit or take away from what is allowed, and tests hold it
  to that. Do not look for a way round.

## Change a prompt

| Whose prompt | Where |
|---|---|
| A coding job, a repair, research, a plan's check, scouts, films | `worker/config.json`, the names that end in `_template` or `_prompt` |
| The steps of a checked job: understand, cross-check, implement, verify, finalize, learn | `worker/config.json`, under `graph_instructions` |
| Discussions, Task Lake | `worker/discussions.json`, `worker/task_lake.json` |
| What every session is asked to have learned | `worker/learnings.json` |
| Triage, the research proposer | `ui/triage/config.json`, `ui/research/config.json` |
| The drawing of a plan | `visualPrompt` in `ui/research/visual_reports.js` |
| The first look at a job | `worker/head_verify2.json`. Its exact text is pinned, see below |

1. **Is it for everybody?** Your own wishes go in your settings, under [`prompts`](settings.md#prompts),
   and need no change here.
2. **Change the text.**
3. **Run the tests of its part:** `python3 tests/run_shard.py worker/test_config test_graph_runner
   tests/settings`, and for scouts, research, discussions or Task Lake the files with that name. For
   triage and the proposer, `cd ui && node --test`. `test_graph_runner` takes some minutes.

- Names in braces, such as `{worktree}`, are filled in by the code. In the texts of `worker/config.json`,
  a real brace is written twice, but for `graph_instructions`, where nothing is filled in.
- The form of an answer is a schema beside the text, not the text itself. Change both when you ask for
  something new.
- The service takes the first look only from a worker that used its very words. After a change there,
  `PROMPT_SHA256` in `queue_service/preflight.py` must follow.
- The tests show that a prompt can be filled in, not that it is any good. That takes real runs, which
  cost money: say in your pull request what you tried.
- `{owner_about}` may stand only in prompts whose answer stays in the app. A test checks it.

## Block a command

For everybody. To block one for yourself only, use [`isolation.block_commands`](settings.md#isolation).

1. **The test first.** In `tests/worker/test_policy.py`, add forms that must be refused and one ordinary
   use that must still work. For example `pulumi up` and `cd infra && pulumi --cwd . destroy`, and
   `pulumi preview`.
2. In `worker/isolation.json`, under `bash_blocklist`, add the program to `commands`, or only what it may
   not do to `subcommands`: `"pulumi": ["up", "destroy"]`.
3. If it takes options with a value before that word, list them in `bash_global_value_options`:
   `"pulumi": ["--cwd", "-C", "--color"]`. Without that, the second form above gets through.
4. If it starts other programs, as `env` does, describe it in `bash_wrapper_commands`.
5. Run `python3 tests/run_shard.py test_policy test_hook worker/test_config test_run_settings
   test_isolation_check tests/settings`.
6. **A new proof.** Every machine must prove its isolation again after a change to this file, and does so
   by itself at the next start. Before you send the change, run `lightkeeper restart`, then `lightkeeper
   check --isolation`. It is a small real session, so a coding agent asks its person to run it.

- The list is a rule, not a wall: a command can be disguised. What holds is the sandbox, and the logins
  an agent does not have. So do not block something here and call it safe.
- Unblocking is a change to what holds agents in. Say why, and leave `git push` blocked: the proof uses
  it to see that the hook works.

## Add a kind of scout look

A scout can be told what to look for, such as errors that are swallowed, or security. This adds one for
documents that are no longer true.

1. **What it looks for:** an entry in `scouts.intentions` in `queue_service/config.json`, with a `key`, a
   `name` for the page, and `looks_for`, the text that the scout is given.
2. **The settings:** the same key, at the same place, in the `options` of `intentions` under
   `projects.*.scouts` in `lightkeeper/settings/schema.json`. Raise `max_items` there too. Then run
   `python3 tools/settings_doc.py`.
3. **The test:** the key in `KEYS` in `tests/queue_service/test_scout_intentions.py`.
4. Run `python3 tests/run_shard.py scout projects tests/settings`, and `cd ui && node --test`.

- The page needs nothing: it asks the service for the list.
- Say what counts as a problem, and where to look, not what would be nice. A scout may only read files.
  It runs nothing and has no network.
- A scout takes the looks it had longest ago first, a few at a time, so a new one comes soon.
- A scout with words of your own needs no change here: it is [`scouts.presets`](settings.md#scouts) in
  your settings.
