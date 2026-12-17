---
title: File notes with commands
description: Save, log, daily, decide, project and task, what each command writes, and where.
---

The nightly pass files what your sessions settled without you. These six commands file it now, while the conversation is open. Every note they write follows [the note rules](note-format.md), and each one searches for an existing note before it makes a new one.

## Which command to use

| You want to | Run |
|---|---|
| Keep everything useful from this conversation | `/meridian-memory:save` |
| Record what a work session did on one project | `/meridian-memory:log [project]` |
| Open or update today's Journal page | `/meridian-memory:daily` |
| Put the decisions reached on record | `/meridian-memory:decide [topic] [--formal]` |
| Create or update the one note for a project | `/meridian-memory:project <name>` |
| Set a next step, or an item that waits on you | `/meridian-memory:task [text]` |

## Save

`/meridian-memory:save` turns the useful content of this conversation into vault notes. With an argument, it keeps only that.

1. **Collect** - decisions and their reasons, facts, people, lessons, progress and the next step, things only you can do. Chit-chat and dead ends are dropped.
2. **File** - for each item, search first, then update the existing note or create one in the room the folder map gives. Every person, project, tool and decision named gets a `[[wikilink]]`.
3. **Next steps** - an agent's next step goes on its note through code; an item that waits on you only when you asked or are the blocker.
4. **Dev log** - if the conversation did work on a project, it also writes that project's dev log for today.
5. **Log** - one bullet on today's Journal page, one line in `log.md`, and a report of what it wrote.

## Log

`/meridian-memory:log` writes the project's dev log for the day: `Journal/YYYY-MM-DD - <Project>.md`, one page per project per day. A later session the same day adds a new block below the last one. Each block, under `### HH:MM`, holds **Done**, **Decided**, **Open** and **Next**. The Next line becomes the project note's `next:`.

## Daily

`/meridian-memory:daily` writes one page, `Journal/YYYY-MM-DD.md`, from the day template the first time and in place after. It sets one line with how many items wait on you, one line summing up last night's pass from `log.md`, and one bullet for this conversation. It leaves the `## Nightly` section to the nightly pass.

## Decide

`/meridian-memory:decide` records each decision the conversation reached, once, dated, with a short reason. A decision is something you chose; ideas and open questions are left out, and a missing reason is written `TBD`.

- **By default**, a dated bullet under `## Key Decisions` in the project's note.
- **With `--formal`**, a decision note `Knowledge/ADR-YYYY-MM-DD - <Title>.md` with Context, Decision, Alternatives and Consequences, plus a bullet in the project note that links it.

Running it again over the same conversation records nothing twice.

## Project

`/meridian-memory:project <name>` makes sure the project has exactly one note in `Projects/`, holding `status`, `repo:`, `next:` and its decisions. When a close match exists, it shows it and asks you to confirm before changing anything. Ideas live there too, with `status: idea`.

## Task

`/meridian-memory:task` puts work in one of the two places the vault has for it: a note's `next:` or an item in Waiting on you. See [Agent to-dos](agent-to-dos.md). `--agent-todos` rebuilds and shows the generated page.

## From a worktree, or without a shell

> [!NOTE]
> **A session that may not edit notes writes a deposit.** A session in a git worktree, or one with only the MCP tools, writes one new file in `Sources/inbox/` with `type: deposit` instead of editing notes. The nightly pass folds it in. Items from a deposit count as stated.

In a deposit, an agent's next step is a `task: agent "<step>"` line and an item for you is a `waiting:` line with either `requested:` or `reason: blocked`, each indented under a bullet that links the project note:

```text
- [[Harbour]]: wire the exporter next
  task: agent "Wire the exporter, then run the tests"
- [[Harbour]]: ask the harbour office about the mooring permit
  waiting: "renew the mooring permit"
  requested: "remind me to renew the mooring permit"
```

## Next steps

:::cards
- [Slash commands](slash-commands.md) | All twelve commands in one table.
- [Note format](note-format.md) | What every note these commands write looks like.
:::
