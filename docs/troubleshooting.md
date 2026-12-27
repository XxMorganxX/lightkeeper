# Troubleshooting

By what you see. Start with `lightkeeper check`, which says what a machine lacks, and `lightkeeper
status`, which says what runs and what takes no work, and why.

On Linux, Lightkeeper has only run in containers, with a pretend agent: no real agent or sandbox has run
there. Nobody has tried it between two real machines. What is said about both here comes from that, from
the code and from tests.

## `check` says something stops it, or is lacking

Put it right, then run `lightkeeper restart`.

| It says | Do this |
|---|---|
| `git is not installed, or does not run.` | Install git. On a Mac, `git` can be there and do nothing but offer to install itself: let it. |
| `Claude Code is not installed: the command claude was not found.` | Install it. If you have it, name it in your settings: `"programs": {"claude": "/whole/path/claude"}` for this machine. |
| `Claude Code … is too old` | Run `claude update`, or use what you installed it with. |
| `Claude Code is not signed in.` | Run `claude` and sign in. A key in `ANTHROPIC_API_KEY` does not count. |
| `Node … is needed for the page` | Install it. Without it there is no page, no triage and no research proposer. |
| `The code folder … and Lightkeeper's folder … must be apart` | Neither may hold the other. So `init ~` is refused: name the folder your code is in. |
| `The worker on this machine has not started, so there is nothing to test.` | Put right what `check` marks with `stops it`, then run `lightkeeper restart`. |
| `… cannot be closed to agents, because its path holds one of …` | Use a folder without those characters in its path. |
| `Only … is free; 2.0 GB is wanted.` | Free some disk space. Each run has its own copy. |

## The machine takes no work

`lightkeeper status` gives the reason after "takes no work".

A machine gets no work until it has proved that an agent there cannot get out. After a failure it tries
again by itself, after a while. To try now, run `lightkeeper check --isolation`, which costs one small
session. It says `passed: an agent on desk cannot get out`, or `FAILED` with each attempt that got
through. If something got through on a system that should hold, [report it privately](../SECURITY.md),
and do not work around it.

It also takes no work while it is short of memory or disk (by default, under 10 GB free:
[`limits.disk_free_gb`](settings.md#limits)), while its processors have far more to do than
they can, or while your Claude plan is used up. That passes by itself.

## A repository is not there, or no job runs in it

`lightkeeper status` names every repository it found that no job can run in, and says why. One that it
does not name at all was not found:

- It must be in one of the machine's code folders, at most three folders deep, and not in a folder that
  you skip. Hidden folders and ones such as `node_modules` are not looked in. `lightkeeper init FOLDER`
  adds a folder.
- It is found within five minutes after you cloned it. `lightkeeper restart` looks at once.
- An extra worktree and a submodule are parts of another repository, not ones of their own.

| It says | Do this |
|---|---|
| `It has no commits yet` | Make a first commit. |
| `It is a shallow clone` | Run `git fetch --unshallow` in it. |
| `It is a partial clone` | Clone it again without `--filter`. |
| `It is another copy of the repo in …` | Nothing: the other one is used, and gets the branches you accept. To use this one, skip the other. |
| `It has submodules`, `It uses SHA-256`, `… defines a filter` | Nothing helps yet. Scouts can still read it. |

A repository that is on GitHub needs no clean folder here: work starts from what GitHub has. One that is
not on GitHub starts from your own `main`, so what you have not committed is not part of it.

## Linux: `bubblewrap cannot start a sandbox`

The system may forbid the user namespaces that bubblewrap needs. Ubuntu can do this through AppArmor,
and Docker does it to a container by default.
Claude Code's documentation has [the check and the
fix](https://code.claude.com/docs/en/sandbox-troubleshooting).

## The page

- **The link does not work:** a link works once, and only until Lightkeeper restarts. Run `lightkeeper
  open` for a new one.
- **`The page is not running`:** start it with `lightkeeper up`. If it is up, look in `page.log`: another
  program may have its port. You can choose another port in [your settings](settings.md#page).
- **`Lightkeeper is already running here.`:** another terminal has it, or it was started at your login.
  Run `lightkeeper open` for the page, or `lightkeeper down` to stop it.

## `Your settings are not right`

Every mistake is listed, each with its place in the file. Nothing was changed or started. While
Lightkeeper runs, a file that is wrong changes nothing: it goes on with the settings it had, and the page
says so under *Needs attention*.

**`has two "//" comments side by side`:** a command that edits the file would lose one of them. Put them
into one.

## `restart` says that it restarts later

It lets the agents finish what they are doing, and starts nothing new until then. `lightkeeper restart
--now` ends them. Their jobs then show as failed, and you can run them again.

## Starting at login

- **`There is no systemd here to start it at login`:** containers and some systems have none. Have your
  own system run the command that the message names.
- **macOS did not load it:** from an ssh session it never does. Run `lightkeeper autostart on` in the
  Mac's own Terminal.
- **Linux: it ends when you log out:** run `loginctl enable-linger`.
- **A machine cannot be reached, but only since it starts at login:** an ssh key with a passphrase needs
  an agent that runs at login too.

## The path is too long for a socket

A socket's path may have 103 bytes. Set `LIGHTKEEPER_HOME` to a shorter folder inside your home folder,
such as `~/.lk`, or give an added machine a shorter `lightkeeper_dir` in your settings.

## Other machines

| It says | Do this |
|---|---|
| `ssh does not know this host's key yet.` | Run `ssh buildbox` once, compare the key and accept it. Lightkeeper never does that for you. |
| `The host key of … is not the one ssh knows.` | Find out why before you change anything. The machine was reinstalled, or something else answers. |
| `ssh was not let in.` | Load your key with `ssh-add`. This must work without a question: `ssh -o BatchMode=yes buildbox` |
| `… did not let ssh forward a socket to it.` | Its `sshd` must allow `AllowStreamLocalForwarding` and `AllowTcpForwarding`. |
| `ssh was not tried, because the "ssh_check" in your settings … did not succeed.` | That is your own command. Often you have to sign in at a gateway again. |
| `… there belongs to another Lightkeeper …` | Another installation uses that folder. Remove the machine and add it again with `--lightkeeper-dir '~/.lightkeeper-2'`. |
| `Lightkeeper is not running on the host.` | Run `lightkeeper up` there. What runs here goes on, and reports later. |
| `This machine's key no longer works …` | Somebody revoked it. If you want the machine back, run `lightkeeper join` again. |
| `its key was revoked, so nothing new runs there.` | On the host: `lightkeeper machine remove buildbox`, then add it again. |
| `… holds work that is nowhere else yet` | Decide on those results on the page first. `--anyway` loses them. |
| `Another machine is called … there.` | Choose a name with `--name`. |

## Where to look

All of it is in `~/.lightkeeper`, or in `LIGHTKEEPER_HOME` if you set it:

| What | Where |
|---|---|
| Logs | `state/logs/`: `service.log`, `page.log`, `worker.log`. An added machine has its own `worker.log`. |
| What happened to a job | `lightkeeper job trace JOB`, or the page |
| What an agent did | `lightkeeper job transcript JOB`, or the page |
| Requests the page refused | `state/page/refusals.jsonl` |

They can hold your code, and names from your machine: read them before you share them. Never share
`state/keys/`.

## Start over

This deletes everything Lightkeeper knows, for good: results you have not accepted, jobs, the record, the
transcripts and, if they are in there, your settings. Your repositories stay as they are.

```sh
lightkeeper job list                       # what you would lose, while it still runs
lightkeeper machine remove buildbox        # for each machine you added; then delete ~/.lightkeeper on it
lightkeeper autostart off
lightkeeper down
rm -rf ~/.lightkeeper
```

Claude Code keeps its own transcripts in `~/.claude/projects`.
