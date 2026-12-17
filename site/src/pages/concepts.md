---
title: Concepts overview
description: The map of Meridian, capture, extract, fold, recall and the tools, with where each one is explained.
---

Meridian has a write path and a read path. On the write path, sessions become Episodes and Episodes become notes. On the read path, recall and the search tools put the right lines in front of Claude. This page names each part and points to its page.

{{diagram overview | The write path keeps the raw record and turns it into notes. The read path only reads. Only the boxes with a dot make a model call.}}

## The four operations

- **Capture** writes each session, word for word and redacted, to an Episode in `Sources/Episodes/`. It runs at session end and catches up at session start. No model. [Episodes and capture](episodes-and-capture.md)
- **Extract** reads each new piece of an Episode with one Sonnet call that has no tools, and leaves the facts, decisions and to-dos it finds in `Sources/inbox/`. [Extract and fold](extract-and-fold.md)
- **Fold** happens in the passes. The nightly merges the inbox into the notes in `Projects/`, `Knowledge/` and `Journal/`, keeps a dated history, and refreshes the folder notes; the morning pass folds items from earlier days. [The passes](the-passes.md)
- **Recall** runs before each prompt. One keyword search, a confidence gate, then at most 2 hits and 800 characters, or nothing. No model. [Recall](recall.md)

There is no separate "forget" operation. The vault is plain files: to remove something, delete or edit the note yourself.

## The words these pages use

| Word | Means |
|---|---|
| **Vault** | The folder of Markdown notes Meridian keeps. One per Windows user. [The vault](the-vault.md) |
| **Room** | One of the vault's top-level folders, such as `Projects/` or `Knowledge/`. |
| **Episode** | The word-for-word record of one session, after redaction. |
| **Inbox** | `Sources/inbox/`: extracts and deposits waiting for the next nightly or morning pass. |
| **Deposit** | A note an agent leaves in the inbox for the pass to file, when it may not edit notes itself. |
| **Pass** | A background Claude Code session over the vault: nightly, morning, weekly or health. |
| **Folder note** | One note per folder, with a map of its children built by code. [Folder notes](folder-notes.md) |
| **Marker** | `(stated)` or `(unverified)` at the end of a line nobody checked. [Confidence gate and markers](confidence-gate-and-markers.md) |
| **Runner folder** | `%USERPROFILE%\.claude\meridian-memory\`, where setup copies the hook and pass scripts. |
| **Capture folder** | Where capture keeps its ledger, run log and your exclusion files. |

## Where the model runs

Every model call is a `claude -p` child process, so it runs on your Claude subscription. Capture and recall make none.

| Step | Model call |
|---|---|
| Writing an Episode | none |
| Recall, before each prompt | none |
| Extract | Sonnet, no tools, one call per piece |
| The passes | a headless Claude Code session with only the file tools |
| Folder notes | Sonnet, no tools, one call per changed folder |
| Ingest | Sonnet to extract, Opus to fold |

See [Cost and your subscription](cost.md).

## The tools

During a session, Claude reaches the vault through the plugin's MCP server, `vault`: search, read, browse and guarded writes. You reach it through twelve slash commands. See [MCP tools](mcp-tools.md) and [Slash commands](slash-commands.md).

## Next steps

:::cards
- [Architecture](architecture.md) | The plugin, the Windows layer, and what runs when.
- [The vault](the-vault.md) | The rooms and what each one holds.
:::
