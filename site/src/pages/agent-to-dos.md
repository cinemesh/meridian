---
title: Agent to-dos
description: One next step per project note, a generated to-do page, and a short list of what waits on you.
---

Agents keep their own open work, and you never keep a list for them. Meridian holds follow-up work in two places only: an agent's next step on the project's note, and an item in Waiting on you when only you can act.

## The two places

- **An agent's next step** lives in the `next:` field of the project note it belongs to. One step per note; a new step replaces the old one.
- **An item that waits on you** is a small file under `Tasks/Human/`, made and closed only by code.

Both appear on one generated page, `Tasks/Agent to-dos.md`, with Waiting on you first.

## The next step

An agent with open work for a project overwrites three frontmatter fields on that project's note:

```yaml
next: "Wire the exporter, then run the tests"
next_updated: 2026-12-05
next_source: "session 1a2b3c4d"
```

- **Overwrite, never append.** When the step is done or changes, it is replaced. When nothing is pending, the three fields are removed.
- **Newer wins.** `next_updated:` is the date of the item's source, not the day it is written. An existing step is replaced only by an item with a newer date.
- **Only marked work may set it:** an inbox item with a `task: agent` line, or your own words in a live session. Recall text and captured session text without that line never set or clear `next:`.

The script `scripts/agent_next.py set` enforces these rules. The commands `/meridian-memory:task`, `/meridian-memory:log` and `/meridian-memory:save` call it for you.

## Waiting on you

An item exists only when you asked for one ("park it for me", "remind me") or the work is blocked on you: a decision, an account or purchase, a physical step. Everything else is an agent's next step.

- **Made by code.** `agent_next.py waiting add` creates an item in a live session. The runner applies `waiting:` and `done:` lines from the inbox before the nightly and morning prompts.
- **Closed by code.** A `done:` line closes the matching open item. A `done:` it cannot match closes nothing and writes a line to `log.md`.
- **Never edited by agents.** You can read them; agents do not edit, tick or move them.

## The generated page

The nightly pass rebuilds `Tasks/Agent to-dos.md` from every note's `next:`, grouped by project, with the age of each item. Anything older than 14 days is marked STALE and left where it is. When a project note names a repository in its `repo:` field, the page also lists the "Next steps" section of that repository's `docs/IMPLEMENTATION.md`, if that file exists.

> [!WARNING]
> **Do not edit the page.** It is rebuilt by code, so an edit there does not last. Change the note's `next:` instead.

To rebuild and show it now, run `/meridian-memory:task --agent-todos`.

## The board in Obsidian

A new vault gets two Bases views for this in `_system/Bases/`. `Projects.base` lists the project notes with their `next:` step, `next_updated:` and the days since; its Active view sorts the oldest step first. `Tasks.base` lists the Waiting on you items and the archive.

## Settings

| Setting | Default | Does |
|---|---|---|
| `MERIDIAN_MEM_AGENT_TODOS_PAGE` | `Agent to-dos.md` in the tasks room | Where the page is written |
| `MERIDIAN_MEM_AGENT_NEXT_STALE_DAYS` | `14` | Days after which a step is marked stale |

## Related

:::cards
- [File notes with commands](file-notes.md) | The task command and the others that set a next step.
- [The vault](the-vault.md) | Which files only code may write.
:::
