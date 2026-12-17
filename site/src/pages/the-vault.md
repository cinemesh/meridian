---
title: The vault
description: The folder Meridian keeps as memory, its fixed rooms, and which files only code may write.
---

The vault is a folder of plain Markdown notes with YAML frontmatter. You choose where it lives at setup. You can open it in Obsidian or any editor and keep it in git. Its layout is fixed: one set of rooms, defined once in code.

## Why plain Markdown

- **You can read every word Claude is given.** Recall quotes note lines as they are.
- **No store you cannot open.** There is no database for the notes. The optional search index is a separate file outside the vault, and you can delete it.
- **Your tools work on it.** Git, grep, any editor, Obsidian with its Bases views.

## The rooms

The vault has seven top-level rooms. Their names come from `LAYOUT` in `scripts/vault_layout.py`, mirrored in `windows/layout.ps1`; no other file spells out a folder name. Folder names cannot be configured in 0.2.

| Folder | Holds |
|---|---|
| `Projects/` | one note per project, with its `next:` step; ideas too, with `status: idea` |
| `Knowledge/` | people, entities, lessons, research, decisions, ingested topics |
| `Journal/` | daily pages, dev logs, weekly reviews, health reports |
| `Tasks/` | the agents' generated to-do page; `Tasks/Human/` for what waits on you; `Tasks/Archive/` for finished to-dos |
| `Sources/` | `inbox/` (waiting for the next nightly or morning pass), `Sessions/` (inbox files the pass archived), `Episodes/` (word-for-word session records, local only), `Library/` (ingested sources, copied once and never edited) |
| `Archive/` | notes retired by hand, kept so old links still resolve |
| `_system/` | `Bases/` (Obsidian Bases views), `Templates/` (note templates), `schemas/` (one schema per note type) |

At the root sit four files: `_CLAUDE.md` (the vault's rules for agents), `index.md` (the catalogue), `log.md` (one line per operation) and `Home.md` (your front page).

## Three layers of memory

Each layer is trusted differently:

- **Curated notes** in `Projects/`, `Knowledge/` and `Journal/`: the current truth, each fact citing where it came from.
- **Episodes** in `Sources/Episodes/`: what was actually said, word for word. A note cites a turn as `[[Sources/Episodes/<file>#^tN]]`.
- **Recall**: a few matching lines added to a prompt. A hint to go and read the note, not a source to quote.

## Hands off: files only code writes

No session writes these by hand. Code, the passes or you own them:

- **Anything under `Sources/`**, with one exception: a session that may not edit notes adds one new deposit file to `Sources/inbox/`, and never edits or moves an existing one.
- **`Tasks/Human/`**: items that wait on you are made and closed only by code. See [Agent to-dos](agent-to-dos.md).
- **`Tasks/Agent to-dos.md`**: generated from the notes' `next:` fields; edits there are lost at the next build.
- **`Home.md`**: your front page.
- **`_system/`**: the Bases and templates, set up by setup and `/meridian-memory:vault-init`.

> [!NOTE]
> **Your own edits are fine.** The notes are yours. The nightly pass edits the same files, so it sees your changes. Agents never edit the files in `Tasks/Human/`.

## Typed notes and schemas

A note's `type:` decides its room. A typed note (`type: project`, `person` and the rest) follows its schema in `_system/schemas/`. A schema can mark identity keys that must not change, and `scripts/fold_check.py` lists any that a pass changed. Every note follows [the note rules](note-format.md).

## The run folder

`<vault>\.claude-runs\` holds pass logs, recall logs, the no-repeat memory and folder-note state. Setup adds it to `.gitignore` in a git vault. The MCP write tools cannot write there, and recall never adds from it.

## Next steps

:::cards
- [Set up a vault](set-up-a-vault.md) | Create a vault, or add what an existing one lacks.
- [Note format](note-format.md) | Frontmatter, the preamble, history lines and markers.
:::
