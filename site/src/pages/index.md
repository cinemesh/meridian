---
title: Introduction
description: Meridian is a long-term memory for Claude Code, kept as a folder of Markdown notes on your own Windows machine.
---

:::lead
A new Claude Code session starts with a fresh context window, and [Claude Code's own memory](comparison.md#beside-claude-codes-own-memory) keeps what Claude notes for itself or you ask it to remember, one repository at a time. Meridian records each session word for word, folds what the sessions settle into curated notes once a day, and puts the few lines that answer your next prompt in front of Claude before it replies.
:::

{{diagram hero | Capture and recall make no model call. The dots mark the model calls: the extract and the fold use your Claude subscription, like your own sessions do.}}

:::cards
- [Install Meridian](installation.md) | One PowerShell script sets up the plugin, the hooks and the vault. | Start here
- [Quickstart](quickstart.md) | Open a session, see your first Episode, and watch recall work. | Ten minutes
:::

## What is Meridian?

Meridian is an upgrade of the [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f), Andrej Karpathy's idea that an LLM should build and maintain a wiki of linked Markdown files from your sources, instead of searching the raw documents again for every question. Meridian adds three things: it captures your Claude Code sessions as a source without being told to, folds them into the notes in a daily pass, and recalls a few lines from the notes before a prompt when the words match. The idea is his; he is not involved in Meridian. [How the two compare](comparison.md#beside-the-llm-wiki)

Meridian is a **Claude Code plugin** called `meridian-memory`. It is **not a model** and it is **not a cloud service**. Everything it keeps is a file on your disk.

- **A vault.** Your memory is a folder of plain Markdown notes in a fixed set of folders. You can open it in Obsidian or any editor, keep it in git, and read every word Claude is given.
- **A record that needs no saving.** Every session is kept as an Episode, a redacted transcript that a script writes without any model call.
- **Notes that stay true.** A nightly pass merges new facts into the note they belong to, records what each one replaced, and cites the Episode line it came from.
- **Recall that stays small.** Before each prompt, Meridian adds at most 800 characters, and nothing when the match is weak.

**Do you need Obsidian?** No. Obsidian reads the vault well, and a new vault comes with Bases views and templates for it, but Meridian never needs it running.

## Why a memory matters

A new session does not have yesterday's conversation. What Claude did not note for itself, such as the port a service listens on, why a library was turned down or the next step on another project, you paste back or keep in a `CLAUDE.md` file by hand. Either way, the bookkeeping is yours.

Meridian does that bookkeeping. Nothing hangs on remembering to save, old values do not pile up, and the context it adds stays short enough that you can read it.

## How Meridian works

1. **Capture.** When a session ends, a PowerShell hook appends the new part of the transcript to an Episode in `Sources/Episodes/`. No model is involved. [Episodes and capture](episodes-and-capture.md)
2. **Extract.** One Sonnet call with no tools reads each new piece of an Episode and leaves the facts, decisions and to-dos it finds in `Sources/inbox/`, each citing its Episode lines. [Extract and fold](extract-and-fold.md)
3. **Fold.** A pass that the next session starts when it is due merges the inbox into the notes in `Projects/`, `Knowledge/` and `Journal/`, and keeps a dated history of replaced values. [The passes](the-passes.md)
4. **Recall.** Before each prompt, a hook runs one keyword search of the vault, checks that the best match is a real one, and adds a short block or nothing. [Recall](recall.md)
5. **Tools.** During a session, Claude can search, read, list and edit the vault through the plugin's MCP server, and you have twelve slash commands. [MCP tools](mcp-tools.md)

## What it runs on

Meridian 0.2 is for **one Windows user and one vault**. Capture, the passes and setup are PowerShell scripts; macOS and Linux are not supported. You need Windows 10 or 11, Claude Code signed in with a Claude subscription, Git for Windows and uv.

> [!NOTE]
> **No API key.** Every model call Meridian makes is a `claude -p` session, billed the way your Claude Code is signed in. See [Cost and your subscription](cost.md).

## Licence

Meridian is released under the MIT licence. The source is at [github.com/cinemesh/meridian](https://github.com/cinemesh/meridian).

## Install it and see it work

:::cards
- [Installation](installation.md) | What you need, the setup command and what it changes. | Recommended
- [Install with an agent](install-with-an-agent.md) | Let Claude install Meridian for you, step by step. | Hands off
:::

## Where to go next

:::cards
- [Concepts overview](concepts.md) | The map: capture, extract, fold, recall and the tools.
- [Privacy](privacy.md) | Where things are kept and the full list of what leaves your machine.
- [Recall](recall.md) | What is added before a prompt, and when it stays silent.
- [All settings](settings.md) | Every setting, its default and what it does.
:::
