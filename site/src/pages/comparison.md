---
title: How Meridian compares
description: Where Meridian fits beside Claude Code's own memory, the LLM Wiki, CLAUDE.md files and memory MCP servers, and when it is the wrong choice.
---

There are several ways to give Claude Code a memory. This page tells you where Meridian fits, so you can decide whether it suits you. It describes the LLM Wiki, which Meridian builds on, and Claude Code's own memory from what their authors have written, and the other approaches by their general design, not by product.

## The approaches

| | Hand-kept `CLAUDE.md` files | Claude Code's auto memory | A memory MCP server | Meridian |
|---|---|---|---|---|
| What is stored | what you or Claude chose to write | what Claude judged worth remembering | what Claude chose to save through the server | every session word for word, plus curated notes built from them |
| Hangs on someone remembering to save | yes | no: Claude saves as it works, though not from every session | yes: Claude decides when to call the tool | no: capture runs at every session end |
| How it reaches Claude | loaded whole at session start | the start of its index at session start, other files when Claude reads them | when Claude calls a search tool | a small block before each prompt, and search tools |
| Stays current | by hand | Claude edits its files as it works | entries pile up unless pruned | the nightly pass replaces old values and keeps a dated history |
| Where it lives | Markdown in your repositories | Markdown under `~/.claude/projects/`, one folder per repository | the server's own store | Markdown in a folder you choose |
| You can read and edit it | yes | yes, with `/memory` or an editor | depends on the store | yes, in any editor or in Obsidian |
| Cost | none | not described | depends on the server | part of your Claude subscription's usage, for the extract and the passes |
| Platforms | wherever Claude Code runs | part of Claude Code | depends on the server | Windows only in 0.2 |

## Beside Claude Code's own memory {#beside-claude-codes-own-memory}

Claude Code has a memory of its own, called auto memory: notes that Claude writes for itself as it works.
What this section says about it comes from Anthropic's page
[How Claude remembers your project](https://code.claude.com/docs/en/memory), read on 2026-12-17; the page may have changed since. "Not
described" means that the page does not say, not that the answer is no.

| | Auto memory, as Anthropic's page describes it | Meridian 0.2 |
|---|---|---|
| Who writes it | Claude | a script writes the transcript, model calls turn it into notes, and you or Claude can save by command |
| What is kept | four kinds of note: about you, your corrections and the approaches you confirm, ongoing work, and where to look things up. Claude skips what it can work out from the code and what your `CLAUDE.md` files already say | each captured session as a redacted transcript, and the facts, decisions and to-dos drawn from it |
| When it is written | while Claude works, when it judges something worth remembering, or when you ask it to remember; not every session | the transcript when a session ends or has sat idle; the notes afterwards, by an extract and a daily pass |
| Scope | one folder per repository, shared by its worktrees | one vault for all your projects |
| How it reaches Claude | the first 200 lines or 25 KB of its index, `MEMORY.md`, at session start; topic files when Claude reads them | a search before each prompt that adds at most 800 characters, or nothing; search and read tools |
| When a fact changes | Claude edits its files, and is told to merge or drop stale entries when the index nears its limit. A history of old values is not described | the daily pass replaces the value and keeps the old one with its date |
| Where a fact came from | each file records its kind, and the time it was written when it has frontmatter. A pointer to the session is not described | a fact drawn from a session cites the transcript lines |
| How to look and edit | plain Markdown; `/memory` opens it, and switches it off or on | plain Markdown, in any editor or in Obsidian |
| Extra cost | not described | part of your Claude subscription's usage, for the extract and the passes |
| Platforms | part of Claude Code; the page names no operating system for it. On by default in local sessions | Windows only |
| Set-up | none where it is on by default | a PowerShell setup script, after Git for Windows, uv and Python 3.13 |

**When auto memory is enough.** It is built in, needs no set-up and comes with Claude Code. If you want Claude
to keep your preferences, your corrections and the state of the project you are working in, it may be all you
need.

**What Meridian adds:**

- a record of each captured session, not only of what was judged worth keeping;
- one memory across your projects;
- a search of that memory before each prompt;
- a dated history of replaced values;
- for a fact drawn from a session, the lines it came from.

We have not measured which of the two remembers better, and make no claim about it.

**Running both.** They work side by side. Setup does not turn auto memory on or off, and Meridian's hooks
neither read nor write its folder. The same fact can be in both, because Claude may note it in auto memory
while capture records the same session. Nothing keeps the two in step: when a value changes, Meridian's pass
updates the vault only, so an older value can stay in auto memory and reach Claude beside the new one. You can
correct or delete it through `/memory`. Meridian turns auto memory
off for the fold of an ingest and for folder notes, and sets nothing about it for its other model sessions.

## Beside the LLM Wiki

Meridian is an upgrade of the [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f), an idea file Andrej Karpathy published in April 2026. It describes a wiki of linked Markdown pages that an LLM builds from your sources and keeps current, so that knowledge adds up instead of being worked out again for each question. The idea is his; he is not involved in Meridian.

| | The LLM Wiki, as its file describes it | Meridian 0.2 |
|---|---|---|
| What it is | an idea to give to your own agent, which works out the details with you | a Claude Code plugin with the hooks, scripts and search written |
| Sources | documents you collect | your Claude Code sessions, captured without being told to, and documents you ingest |
| When the pages are updated | when you give the LLM a source, or ask a question worth filing | for sessions, in a daily pass that starts by itself when it is due; for documents, when you run an ingest |
| How a page is found | the LLM reads `index.md` first; a search tool is optional | keyword search, run before each prompt and open to Claude as a tool |
| When a fact changes | the LLM revises the page and notes the contradiction | the pass replaces the value and keeps the old one in a dated history; a value nobody checked is marked |
| Where it runs | any LLM agent | Claude Code on Windows |

## When Meridian fits

- You use Claude Code most days on Windows and keep explaining the same facts again.
- You want a record you can read: what was said, when, and which note a fact came from.
- You would rather have a vault of plain Markdown than a store you cannot open.
- You are fine with background passes using some of your subscription's usage.

## When it does not

- **You are on macOS or Linux.** 0.2 does not run there.
- **You want nothing about your sessions written to disk.** Capture is the core of Meridian; excluding everything leaves it little to do.
- **You need a memory shared by a team.** Meridian is one user, one vault, one machine.
- **You need secrets removed without fail.** Redaction is pattern matching. See [Privacy](privacy.md#redaction).

## Beside CLAUDE.md

Meridian replaces neither of Claude Code's two memories, the `CLAUDE.md` files you write and the [auto memory](#beside-claude-codes-own-memory) Claude writes. Keep project instructions in `CLAUDE.md`. The vault holds what happened and what is true now. Inside the vault, its own `_CLAUDE.md` holds the rules agents follow when they write notes, and the session loader hands it to Claude when you work in the vault.

## Next steps

:::cards
- [Introduction](index.md) | What Meridian does, in one page.
- [Installation](installation.md) | What you need, the setup command and what it changes.
:::
