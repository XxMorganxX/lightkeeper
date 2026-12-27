# What is public and what is yours

Lightkeeper is one public program that many people run, each in their own way. This page says what goes
in this repository, what stays with you, and how to keep the two apart. It holds for everyone: the
maintainers, contributors, and the coding agents that work for any of them.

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

On this page: [what goes where](#what-goes-where) · [a private copy](#a-private-copy-of-this-repository) ·
[a settings folder of its own](#or-keep-your-settings-in-a-repository-of-their-own) · [a feature only you
need](#a-feature-that-needs-something-only-you-have) · [moving a value
out](#move-a-value-out-of-the-code) · [what goes in no repository](#what-goes-in-no-repository) · [the
check](#the-check) · [rules for contributors](#rules-for-people-who-contribute) · [rules for coding
agents](#rules-for-coding-agents) · [if something private got in](#if-something-private-was-committed)

## What goes where

| Thing | Here, in public | Yours |
|---|---|---|
| Machines | "A machine is reached over SSH", tried in tests with `buildbox` | Settings: your machines, and how `ssh` reaches each |
| Folders and repositories | Finding git repositories in a folder it is given | Settings: which folders, and which repositories to skip |
| Schedules and limits | That a scout can run every week; a careful default | Settings: how often a scout is suggested for each project (every week or every month, not on which day), and how many runs a day. You start it on the page |
| Prompts | Text that suits any project | Settings: your direction and your own rules, added to it |
| Task sources | The connection any program can send tasks over, and small examples | Your connector, a program of your own, and its settings |
| Isolation | The limits, and the list of hosts agents may reach at most | Settings: what else to close. They can only take away, never open |
| Notes server | One optional, read-only connection. None by default | Settings: which server |
| Model choice | A default | Settings: the one you want |
| Words on the page | "you", "this machine" | Nothing. The page takes names from your settings |
| Tests and screenshots | Invented data: `octo/demo`, `buildbox`, `~/code`, `you@example.com` | Nothing. Never copy real data into a test |
| A bug you met | What happens, and a test with invented data | Your logs and transcripts. Do not paste them in an issue |
| API keys, logins, database, trace, transcripts, logs | Nothing, not even an old or revoked one | State folder |

When you hesitate, take the sentence "every user of Lightkeeper needs ..." and finish it with what you
are about to add. If that sounds wrong, it is yours.

## A private copy of this repository

A private copy is a repository that only you can see. It holds the whole public repository, file for file,
and **one folder more, `private/`,** with everything of yours. Nothing outside `private/` differs from the
public repository, so you take in updates with an ordinary `git merge`, also what others contributed, and it
never clashes with your own things. `private/` is your settings folder too: one repository, cloned on every
machine you use.

### Make one

First make an **empty** repository of your own wherever you keep them, with no README, and check that it
says *Private*. A fork will not do: a fork of a public repository is public. Then run these lines, with the
address of your repository in the two places that say `https://github.com/you/my-lightkeeper.git`:

<!-- try: make -->

```sh
git clone https://github.com/XxMorganxX/lightkeeper.git my-lightkeeper
cd my-lightkeeper
git remote rename origin public
git remote set-url --push public no-push
git remote add origin https://github.com/you/my-lightkeeper.git
mkdir private
cat > private/.gitignore <<'END'
# Takes back what the .gitignore above leaves out, so that your own things are kept in git.
!*
# And leaves out again what no repository may hold, a private one neither.
.env
.env.*
*.env
*.env.*
.envrc*
!*.env.example
*.pem
*.key
*.p12
*.pfx
*.keystore
*.jks
*.ppk
*.kdbx
*.asc
*.gpg
id_rsa*
id_dsa*
id_ecdsa*
id_ed25519*
.netrc
.npmrc
.pypirc
.git-credentials
.pgpass
.credentials.json
credentials.json
auth.json
*.sqlite
*.sqlite-*
*.sqlite3*
*.db
*.db-*
*.jsonl
*.log
*.sock
.lightkeeper/
installation
settings-folder
deployment.env
state/
keys/
tokens/
transcripts/
logs/
machine.json
identity.json
node_modules/
__pycache__/
*.py[cod]
.DS_Store
END
cat > private/private-copy.json <<'END'
{"private_copy": 1, "remote": "https://github.com/you/my-lightkeeper.git"}
END
git add private
python3 tools/boundary.py install
git commit -m "Start my private copy"
git push -u origin main
```

What they did:

- `public` is where updates come from. Its push address is `no-push`, so a push there fails at once.
- `origin` is your own repository. A plain `git push` and `git pull` use it.
- `private/private-copy.json` is **the marker.** It says that this is a private copy, and which address it
  may be pushed to. Write the address as your `git remote -v` shows it.
- `private/.gitignore` lets your own files into git and keeps keys, logins, state, databases and logs out.
- `install`, run after the marker is there, writes the hooks into `.git/`, where no checkout of a branch
  takes them away. A check of your own can run before each commit: an executable `private/hooks/pre-commit`.

A private copy brings the workflows of the public repository with it, and a private repository may pay for
their minutes. Turn them off in the settings of your repository, unless you want them.

Now put your settings there. On each machine, name the folder when you set it up:

```sh
./bin/lightkeeper init ~/code --settings "$PWD/private"
```

A machine that joins takes the same option with `lightkeeper join`. A `settings.json` that you already have
can be moved into `private/`. Your own connectors, prompts and notes can be folders in it. Add a
`private/AGENTS.md` if coding agents should know something about your copy.

Lightkeeper takes no jobs on the private copy itself, nor on any other clone of it, because it holds your
settings, and they may name commands that run outside the sandbox. To have agents change Lightkeeper, point
it at a public clone.

### Save a change of yours

Commit what changed under `private/` and push it. On your other machines, `git pull`. Then
`lightkeeper restart`.

### On another machine

<!-- try: another-machine -->

```sh
git clone https://github.com/you/my-lightkeeper.git my-lightkeeper
cd my-lightkeeper
git remote add public https://github.com/XxMorganxX/lightkeeper.git
git remote set-url --push public no-push
git fetch public
python3 tools/boundary.py install
```

### Take in updates

In your private copy:

<!-- try: update -->

```sh
git fetch public
git merge --no-edit public/main
git push
```

Then `lightkeeper restart`. When the check of your copy then finds a word of your own list in a public
file, somebody else wrote it there and nothing of yours went out. Take the word off your list, or make it
narrower, or propose another wording in the public repository. To see that your copy differs from the public repository in `private/` only, run
this. It should print nothing:

<!-- try: compare -->

```sh
git diff --name-only public/main...HEAD -- . ':(exclude)private'
```

If it lists a file, you changed shared code in the copy, and a later update can clash there. Make that
change in a public clone, as below, and put the file back with `git checkout public/main -- FILE`. Leave
`VERSION` alone in your copy for the same reason.

### Give a change back

Make it in a **public clone**, another folder, cloned from the public repository or from your fork of it, and
send it from there. Once it is merged, your private copy gets it with the next update. To try it before that,
fetch from the public clone and merge it into the copy. **Never push or merge from the private copy to the
public repository,** and do not copy files out of `private/`. The history of the copy holds all of yours, so
the check refuses every push from it except to the address in the marker.

### How the check knows

A clone is a private copy when `private/private-copy.json` is tracked by git in it and reads
`{"private_copy": 1, "remote": "..."}`. There, `private/` may hold your own things, and only what no
repository may hold is refused in it. Everything outside `private/` is checked as strictly as in a public
clone, your own words included, so that shared code stays fit for everyone. When the marker is missing or
damaged, names the public repository, or `origin` is the public repository, the clone is checked as a public
one. Once any branch of a clone has had the marker, a push from it goes to the marker's address or nowhere.

The check is a guard against mistakes, not a lock. It runs where you installed the hooks (do that in every
clone), `--no-verify` goes
round it, and it cannot tell that the address in your marker is a repository that only you can see.

## Or keep your settings in a repository of their own

Your settings are one folder with a `settings.json`, any long texts it names, and, if you like, your own
connectors. By default it is `~/.lightkeeper/settings`. It is worth keeping in git: you can undo a
change, and use the same settings on every machine. If you do not want a [private
copy](#a-private-copy-of-this-repository), make it a repository of its own, **outside this checkout**.

1. Make a folder, and a private repository from it:

   ```sh
   mkdir ~/lightkeeper-settings && cd ~/lightkeeper-settings
   git init
   printf '%s\n' '.env*' '*.env' '*.key' '*.pem' '*.sqlite3*' '*.log' 'state/' > .gitignore
   ```

2. Tell Lightkeeper where it is, on every machine that should use it: `lightkeeper init ~/code --settings
   ~/lightkeeper-settings`. A machine that joins takes the same option with `lightkeeper join`. If you contribute here, also put `export
   LIGHTKEEPER_SETTINGS=~/lightkeeper-settings` in your shell's profile: [the check](#the-check) looks for
   the names in your settings there, and says so when it finds no settings.
3. That has written a first `settings.json` there, with this machine and its code folder. Add what you
   want to change, and keep the rest. A small one is enough, because what you leave out has its default:

   ```json
   {
     "version": 1,
     "machines": {
       "desk": {"folders": ["~/code"]},
       "buildbox": {"ssh": "buildbox", "folders": ["~/src"]}
     },
     "isolation": {"deny_read": ["~/finance"]}
   }
   ```

4. Commit it, and push it to a repository that only you can see. Check that it says *Private* before the
   first push.

Good to know:

- **No keys in it, private or not.** Lightkeeper refuses a settings file that holds something that looks
  like a key. A connector reads its key from the state folder, or from your system's own store for
  passwords.
- **Treat it as code.** It may hold commands that prepare a repository for a run, and those run outside
  the sandbox. Only you should be able to change it. Agents can never read it.
- **Updating Lightkeeper never touches it,** because it is not in this checkout. After an update,
  `lightkeeper check` names any setting that is no longer known.
- Which machine this one is lives in its state folder, so one settings repository works on all of them.

## A feature that needs something only you have

Split it. Nearly every such feature has a general half and a half that is yours.

1. **Name the general half without your thing in it.** Not "show our tracker's urgent tickets", but "a
   source can say that a task is urgent, and the page shows it".
2. **Put that half here, behind a connection:** a setting, or a call of the HTTP API that any program
   with an API key can make. Test it with an invented value. It must work, and read well, for a person
   who has none.
3. **Put the rest in a connector of your own,** in your settings repository or another private one. It is
   a separate program, in any language. It uses the API with a key of its own, which can do only what you
   gave it, and never approve or accept.
4. If your half needs something the API cannot do, that is a change to propose here, and the general half
   again.

A connector for a public product that anybody can sign up for, such as Jira, GitHub or Linear, belongs in
`examples/`, with every value in its settings. One for something that only one person or company runs does
not: it stays with them.

| You want | Here | Yours |
|---|---|---|
| Tasks from your company's tracker | Sending, changing and withdrawing tasks | A connector that reads your tracker |
| A message on your phone when something waits | Reading events with a key | A script that sends them where you want |
| Agents kept out of a client's folder | The setting `isolation.deny_read` | The folder's name |
| A run every night at two | A schedule as a setting | "Every night at two" |
| Agents that follow your house style | Adding your own text to a prompt | The text |

## Move a value out of the code

You found, or wrote, a value that is one person's: an address, a folder, a name.

1. **Find what it stands for.** `~/code/shop` stands for "a folder with repositories".
2. **Add a setting for that** in `lightkeeper/settings/schema.json`, with one line that explains it, or
   use one that is there.
3. **Choose the default a stranger needs.** Often it is "nothing", and the feature is off or simply not
   shown. It is never your value.
4. **Read it in one place,** and give the error a person sees when it is wrong.
5. **Test it with an invented value,** and once with none.
6. **Put your value in your own `settings.json`.**
7. Look for it elsewhere: tests, docs, messages, file names, pictures. If it was ever committed, see
   [below](#if-something-private-was-committed).

## What goes in no repository

Not here, and not in a private one either, a private copy included. A private repository gets copied to every machine, is read
by tools and can be made public by one wrong press.

- API keys, passwords, login files, private keys, and `.env` files with real values. Also those that no
  longer work.
- The state folder: the keys, the database, the trace, transcripts, run logs, usage.
- Anything about another person, or that belongs to an employer or a client: their code, tickets, names
  or messages. A transcript holds the code an agent read.

## The check

`tools/boundary.py` looks for these things and stops them. Install it once in every clone; `git clone`
cannot do it for you:

```sh
python3 tools/boundary.py install
```

From then on it looks at every commit, every commit message and every push. It also runs in the tests and
in CI. CI on a public repository only tells you afterwards, so the hooks are the real guard.

| Rule | Finds | Write instead |
|---|---|---|
| `home-path` | A home folder with someone's name in it | `~/`, or `/Users/you` |
| `volume` | A named drive | A temporary folder, or a setting |
| `private-key`, `api-key` | Keys of Lightkeeper and of well-known services, and passwords in an address | Nothing. Tests make a key while they run |
| `email` | An address | `you@example.com` |
| `host` | A server or site that is not a well-known public one, a name on a home network, a page only you can open | `buildbox`, or a name under `example.com`, such as `your-site.example.com` |
| `ip` | An address that is not this machine's own or kept for examples, those of private networks (`10.`, `172.16.` to `172.31.`, `192.168.`) included | `203.0.113.5` |
| `file-name` | Settings, state and key files, by name, and renamed copies of them | They belong in the other two places |
| `image` | A picture, or any file a review cannot read, outside `docs/images/` and the page's own folders. Also one packed inside a notebook, an SVG or an HTML file | A picture with invented data, there |
| `size`, `link` | A file over 1 MB; a link that leaves the repository, or another repository inside it | |
| `private-word` | A word from your own list, or a name of this computer: your login, its host name, your git email, and the machines and repositories in your settings. Names under five characters are not looked for: put yours on your list | An invented name |
| `settings-folder`, `state-folder` | One of those folders inside this checkout, even when git ignores it. In a private copy, `private/` is the one settings folder it may hold | Move it out |
| `private-remote` | A push from a private copy to any address but the one in its marker | Push to your own repository. A change for everyone is made in a public clone |
| `stale-allow` | A line on the allow list that is no longer needed | Remove the line |

**In a private copy** these rules hold for everything outside `private/`. Under `private/` only keys, and
files and folders that hold logins, state, databases or logs, are refused.

**Your own words.** The check cannot know the names of your clients or projects. List them in
`~/.config/lightkeeper/private-words.txt`, one regular expression a line. The file must be outside every
checkout of this repository, because the list is private itself. `LIGHTKEEPER_PRIVATE_WORDS` can name
another file, or several with `:` between them. A link there that leads nowhere stops the check. In a private copy, `private/checks/private-words.txt` is
found without any of that. In a public clone beside it, name that file in the variable. A finding says only the
file, the line and which list, never the word. It is not used in CI, whose log is public.

**Your name on a commit.** The check looks at the name and email on each new commit too, against your own
list of words, and stops the commit when one is in them. It warns, and does not stop you, when the email is
not a noreply address of GitHub. It never shows either.

**A site where every customer has a name of their own,** such as `atlassian.net` or `slack.com`. The check
lets the bare site through and never a customer's, because that name says who somebody works for. Such
sites are listed under `customer_domains` in `tools/boundary.json`; add one there, not to `known_domains`,
which lets every name below it through.

**Your login or computer has an everyday name,** such as `studio`, that this repository already uses. When
you check everything, that is a note and not a refusal, as long as the line is on the main branch of where
you cloned from. On a line you add it is still refused. Do not add your name to a list here.

**When it is wrong.** Add a line to `tools/boundary-allow.txt` with the rule, the path, the exact text
and the reason, and say so in your pull request. An address of a private network can be allowed in `tests/`
and `docs/` only. Keys, private words, and settings and state files can
never be allowed.

**What it cannot see.** What a picture shows. A private fact in plain words, such as how many clients you
have. A quote from someone. Read what you add once with a stranger's eyes. The page can be photographed
with invented data: `node ui/tests/dev_preview.js`.

## Rules for people who contribute

1. Install the check before your first commit. Do not go round it with `--no-verify`.
2. Ask the stranger's question of every change. Put your own values in your settings, not in a default.
3. Use invented data in tests, docs, pictures, commit messages and issues.
4. Do not write code for one person, one company or one product in the app itself. Write the connection.
   A connector for a public product that anybody can sign up for goes in `examples/`. One for something
   that only one person or company runs stays with them.
5. If a coding agent did the work, you answer for it. Read what it adds before you push.
6. Your name and email in a git commit are public for good. GitHub can give you an address that hides
   yours, and the check warns when you do not use it.

## Rules for coding agents

You often know private things: you may have read the settings, the notes or the other projects of the
person you work for. None of that goes in this repository, not as an example, not in a test, not in a
comment and not in a commit message.

1. Run `python3 tools/boundary.py install` first. Before each commit, go through the list in
   [AGENTS.md](../AGENTS.md#before-each-commit).
2. When the person asks for something only they need, do not build it in here. Say so, and propose the
   split [above](#a-feature-that-needs-something-only-you-have): the general half here, theirs in their
   settings or a connector. To suggest a settings entry, show them the exact lines for `settings.json`, or
   the command, and say what they do. The person puts them in.
3. When the check stops you, fix the cause. Never use `--no-verify`, and never add to the allow list or
   loosen `tools/boundary.json` without telling the person.
4. Do not read or change the person's install: neither the settings folder nor the state folder. Do not list the words of their private list to anyone.
5. A folder `private/` with `private-copy.json` in it means you are in somebody's [private
   copy](#a-private-copy-of-this-repository): read `private/AGENTS.md` if there is one. Nothing from
   `private/` goes outside it, and a change to shared code is made in a public clone.
6. When you cannot tell whether something is private, treat it as private and ask.

An agent that Lightkeeper itself runs does not have the hooks, because a run uses none of the git hooks
it finds in a repository. Its work is held by the tests, by CI and by the person who accepts it.

## If something private was committed

**Not pushed yet.** Take it out and make the commit again: `git commit --amend` for the last one, or `git
rebase` for an older one. A later commit that removes it is not enough, because the old one would be
pushed too. The push hook looks at every commit for this reason.

**Pushed.** Take it as read by others, also when it was there for a minute only. In this order:

1. **Make it worthless.** Revoke the key, or change the password, at the service that gave it. For a key
   of Lightkeeper: `lightkeeper keys revoke NAME`. Do this before anything else; hiding the text comes
   second.
2. **Tell the maintainers privately,** as [SECURITY.md](../SECURITY.md) says. Do not open an issue that
   points to it. If it is about another person or belongs to a company, they need to know as well.
3. **Take it out of the files,** in a normal commit, so that nobody copies it further.
4. **Take it out of the history,** if it still matters after the first step. A maintainer decides, since
   it changes everybody's clone. Forks, pull requests and GitHub's caches keep the old commits, and only
   GitHub can remove those.
5. **Stop the next one.** If the check should have seen it, add a pattern to `tools/boundary.json` with a
   test, and never the value itself.
