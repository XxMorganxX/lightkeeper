# Examples

## Connectors

Small programs that connect other software to Lightkeeper. Each is one file, needs only Python 3.9, and
is meant to be copied and changed. How they work, and every field they can send:
[docs/connections.md](../docs/connections.md).

| Program | Does | Key |
|---|---|---|
| [folder_connector.py](folder_connector.py) | One file in a folder is one task. When its work is accepted, the file moves to `done/` | `lightkeeper keys create folder --role source --source folder` |
| [github_issues_connector.py](github_issues_connector.py) | Open issues with the label `lightkeeper` are tasks. When the work is accepted, the issue is closed | `lightkeeper keys create github --role source --source github` |
| [send_a_brain_dump.py](send_a_brain_dump.py) | Sends one text to Task Lake | `lightkeeper keys create dumps --role source --source dumps --can dumps` |

Each reads its key from the file that `LIGHTKEEPER_KEY_FILE` names. The command that makes a key prints
that file.

The first two go on sending a task you declined, as long as its file or issue is there. That is on
purpose: a task they left out would be taken back, and you could not take it out of the Trash again.

A task for the folder, `say-why.md`:

```markdown
# Say why a sign-in failed
Repo: octo/demo

The sign-in page shows the reason in words.

## Done when
- A wrong password shows a message
- The tests pass
```

A `.json` file there may hold any field of a task.

## A settings folder

[settings/](settings/settings.example.json) is the whole settings folder of an invented person with two
machines. To start from it, copy the folder to a place of your own, rename the file to `settings.json`,
and take out what you do not need. Every setting is explained in [docs/settings.md](../docs/settings.md).

## Your own

Keep your own connector outside this checkout, for example in your settings folder. `examples/` takes
one for a public product that anybody can sign up for, such as Jira, GitHub or Linear, with every value in
its settings. One for something that only one person or company runs stays with them. See [what is public and what is
yours](../docs/public-and-private.md).
