# Getting started

From a fresh clone to a running Lightkeeper on one machine. That is the normal case, and it is all you
need. Other machines come later, if you want them.

On Linux it has only run in containers, with a pretend agent, and nobody has tried it between two real machines. When something goes wrong, look in
[troubleshooting](troubleshooting.md).

## 1. Install what it needs

| | macOS | Debian or Ubuntu |
|---|---|---|
| git, 2.38 or newer | `xcode-select --install` | `sudo apt-get install git`. Ubuntu 22.04 has an older one |
| Python, 3.9 or newer | comes with the command above | your system's own `python3` |
| Claude Code, 2.1.314 or newer | [its setup page](https://code.claude.com/docs/en/setup) | the same page |
| Node, 18.2 or newer, for the page | [nodejs.org](https://nodejs.org) | the same page |
| The sandbox's tools | nothing to install | `sudo apt-get install bubblewrap socat` |
| Optional: `gh`, for pull requests | [cli.github.com](https://cli.github.com) | the same page |

There is nothing else to install: no packages, no build. The machine needs a Python outside your home
folder, because agents cannot read what is in it.

Run `claude` once and sign in. An API key in your environment is not enough, because Lightkeeper does not
pass it on. If you installed `gh`, run `gh auth login` too.

What an agent makes is committed under your git name, and a job stops when git has none. These two must
each print something. If not, set them, with your own in place of these:

```sh
git config --global user.name      # git config --global user.name "You"
git config --global user.email     # git config --global user.email you@example.com
```

## 2. Set up this machine

From the folder you cloned Lightkeeper into, name the folder you keep your code in:

```sh
./bin/lightkeeper init ~/code
```

This makes the machine your *host*: the one that holds the queue and the record. With one machine there
is nothing to choose. With several, take the one that is on the most, because nothing new starts while
the host is off.

It makes one folder, `~/.lightkeeper`, with everything of Lightkeeper's in it, and says what the machine
lacks:

- `stops it`: no agent runs here until you put it right.
- `lacks`: Lightkeeper runs, but something in it will not work.
- `note`: good to know.

`./bin/lightkeeper check` says the same again at any time. `init` is safe to repeat, and with another
folder it adds that one.

To type `lightkeeper` without `./bin/`, put a link to it in a folder on your `PATH`:

```sh
mkdir -p ~/.local/bin && ln -s "$PWD/bin/lightkeeper" ~/.local/bin/lightkeeper
```

The rest of this page says `lightkeeper`. If your shell does not find it, that folder is not on your
`PATH`: add it, or go on with `./bin/lightkeeper`.

## 3. Start it

```sh
lightkeeper up
```

It runs until Ctrl-C, and gives you a link to the page. A link works once; `lightkeeper open` gives
another. On a Mac the page opens by itself.

**The first isolation check.** Before any agent works here, the machine has to prove that an agent cannot
get out. One small real session tries to, on your Claude plan. On the one Mac it was tried on, it took a
few seconds and cost less than a cent. Until it has passed, the machine takes no work, and `lightkeeper
status` says why. To see the check itself, run `lightkeeper check --isolation`.

After that, one more thing uses your plan by itself: a call of one word once an hour, to see whether your
Claude login still works and how much of the plan is left.

**Your repositories** are found by themselves, up to three folders deep in the folder you named.
Lightkeeper looks again every five minutes, so one that you clone later needs nothing else. It only reads
your folders: agents work in copies of its own. The one thing it ever writes there is the branch of a
result that you accepted.

- A repository on GitHub goes by its name there, such as `octo/demo`.
- Any other goes by its machine and folder, such as `local.desk/notes`. It works the same way, but a
  result can only become a branch, not a pull request.
- `lightkeeper status` lists them by name, and says why it cannot use one. To leave a folder alone, put
  its name in [`skip`](settings.md#machines).

## 4. Add a job

To try it on something you can throw away, make this repository in your code folder first. Its docstring
promises what the code does not do:

```sh
mkdir ~/code/prices && cd ~/code/prices && git init -b main
cat > prices.py <<'END'
def average(prices):
    """The average price, or 0 when there are no prices."""
    return sum(prices) / len(prices)
END
git add . && git commit -m "Average price"
```

Within five minutes `lightkeeper status` names it. This machine is called `desk` here, so it is
`local.desk/prices`; take the name that you see. Then write the job. Either use this command, or **New job** on
the page and press **Save on hold**. Its other button, **Create and run**, starts an agent in the same press.

```sh
lightkeeper job add --repo local.desk/prices --title "Average of no prices" \
  --prompt "average([]) must return 0, as its docstring says. Add a test for it."
```

The job waits for you on the page. In the meantime one session that can only read compares it with the
code, and says so when the work is already done or cannot be done. Nothing else happens until you start
it there. No command can do that for you, on purpose: the page shows what you say yes to.

```sh
lightkeeper status                     # what runs, your machines, how many jobs
lightkeeper job list                   # the jobs
lightkeeper job show jb_0123456789ab   # one of them
lightkeeper job trace jb_0123456789ab  # everything that happened to it
```

## 5. Start it, read it, take it

One job with real agents has gone this way to a branch, with an assistant pressing the buttons. No person
has gone through it by hand yet, so tell us where these words and the page disagree.

1. On the page, under **Today**, choose the job under **Run requests**. Read it, then press **Release run**.
   If it says **Review hold** instead, the check before the run has a doubt. A job whose text names nothing that
   shows it is done, such as the one above, can be held for that alone. Read what the check found, then press
   **Review hold**, **Release** and **Acknowledge and release**, or cancel the job and add it again with a line
   such as `Done when the tests pass.`
2. **In progress** says how far it is, and **Terminals** shows what the agent does while it does it: press
   its card.
3. When it is done, it is under **Review & merge**. Open it and read the change. You see what the agent says it
   did, what the second agent found on each point, and the change itself. Files that can run by
   themselves come first. Under **Review & merge** you can also tick several results and accept and merge them at once.
4. Decide:

| Button | What it does |
|---|---|
| **Make a branch** | Puts the commit into your repository as a new branch. Your files are not touched, and nothing is sent anywhere. The page then shows the commands to look at the branch and to merge it. |
| **Open a pull request** | Sends the branch to GitHub and opens a pull request. Needs a repository on GitHub, and `gh` signed in. |
| **Accept and merge** | The same, and merges it at once. |
| **Send back** | The agent goes on from this result with your note, and you get a new one to read. |
| **Reject** | Throws the work away. What you read stays in the record. |

A button that is missing says why. Each one asks once more before it does anything.

You can merge an open pull request on the page or on GitHub itself. The second is noticed within some
minutes, as long as `gh` is signed in on the host.

A run can also stop without a result: when it finds that there is nothing to do, or cannot prove that the
work is right. Its job says so then, with the reason. A run that failed is under **Needs
attention**, with what to press.

## 6. Every day

| | |
|---|---|
| `lightkeeper autostart on` | Starts it at your login. `off` ends that. |
| `lightkeeper down` | Stops it, and ends the agents that run. |
| `lightkeeper restart` | Starts it again with the code as it is now, once the agents have finished. `--now` ends them instead. |

**To update,** run `git pull` in the clone, then `lightkeeper restart`. What runs is a copy, so a `git
pull` alone changes nothing. In a [private copy](public-and-private.md#a-private-copy-of-this-repository),
[take in updates](public-and-private.md#take-in-updates) with a merge instead.

**Your settings** are in `~/.lightkeeper/settings/settings.json`. Every setting is in
[settings.md](settings.md), and [examples/settings](../examples/settings/settings.example.json) is a
whole folder of an invented person. Save the file and what it concerns starts again by itself; a worker
finishes what it is doing first. To keep them in git, in a private copy of Lightkeeper or in a repository of
their own, see [public and private](public-and-private.md).

**API keys** for your other software: on the page, or `lightkeeper keys --help` on the host. What a
program can do with one is in [connections](connections.md).

## Another machine

There are two ways. Both go over ssh, and `ssh HOST` must work without asking you anything.

**A machine you sit at joins the host.** Run this on that machine, with the host's name as you would type
it after `ssh`:

```sh
lightkeeper join desk --dir ~/code
lightkeeper up
```

It works for the host and has a page of its own, on which you can approve. Add `--no-page` if nobody
should be able to do that there. Joining again with `--no-page` ends the keys that could approve from
there. `lightkeeper leave` undoes it.

**A server is added by the host.** Run this on the host:

```sh
lightkeeper machine add buildbox --ssh buildbox --dir '~/src'
lightkeeper check buildbox
```

Nothing has to be installed there but what the table above lists; it needs no Node. A running
`lightkeeper up` connects it. It has no page and no key that can approve. `lightkeeper machine remove
buildbox` ends its key, stops its worker and takes it off the list of your machines. It is refused while
that machine holds work that is nowhere else.

**Let a Mac join, do not add it.** Claude Code's login is in the Mac's login keychain, which nothing
started over ssh can open.

The host decides the version: the other machines run the code that the host runs.
