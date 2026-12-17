---
title: Quickstart
description: Open a session, find the Episode capture wrote, and see recall add a line from your vault.
---

After the [installation](installation.md), this page takes you through one round of Meridian's loop: a session is captured, and a later prompt gets a line back from the vault. You type nothing new: Meridian works through the hooks setup added.

## Check the install

Open a **new** Claude Code session and run:

```text
/meridian-memory:world
```

You get a short, read-only status in five parts: what waits on you, the agents' next steps, active projects, recent log lines and the last three days. In a new vault most parts say "nothing". That is expected.

> [!NOTE]
> **The command is not found?** Run `claude plugin list` in PowerShell. `meridian-memory@meridian-memory` must be listed. If it is not, run setup again with `-ReinstallPlugin`.

## See your first Episode

:::steps
1. **Have a short conversation.** Work as usual. Say something worth keeping, such as the port a service listens on.
2. **Close the session.** Claude Code runs the `SessionEnd` hook, which starts a background capture worker. You do not wait for it.
3. **Open the vault's Episodes folder.** In your vault, look in `Sources\Episodes\`. You find a file named `<YYYY-MM-DD>-<id8>.md`, where `<id8>` is the first eight characters of the session id.
4. **Read it.** It holds your turns, Claude's replies, one line per tool call, and an anchor per turn (`^t1`, `^t2`, ...) that notes can cite. Secrets in known shapes show as `[REDACTED]`.
:::

A session you leave open gets its Episode after 15 minutes idle.

> [!WARNING]
> **No Episode in a git vault?** In a vault that git tracks, capture writes Episodes only while git ignores `Sources/Episodes/`. Setup adds that line. If you made the repository later, add `/Sources/Episodes/` to the vault's `.gitignore`. Your next session starts with a warning line when this happens.

## What just happened

- **Capture** copied the new part of the session's transcript into the Episode, after redaction. It made no model call.
- **Extract** then cut the new part into pieces and gave each piece to one Sonnet call with no tools. What it found landed in `Sources\inbox\` as `extract-<episode>-s<n>-p<k>.md`. An answer of `NOTHING` writes no file.
- **The nightly pass** folds the inbox into your notes when it is next due, and the morning pass folds what is left from earlier days. A session start or a finished capture starts it; there is no timer. See [The passes](the-passes.md).

## See recall at work

Recall runs before every prompt. It adds a short block when a note clearly answers the prompt, and nothing otherwise.

1. Give recall a note to find: file a fact with `/meridian-memory:save`, or wait for the nightly pass to fold your first facts into `Projects/` or `Knowledge/`.
2. In a new session, ask a question of 12 characters or more that uses a word from that note.
3. Recall adds a fenced block to Claude's context. Each line names its source, like this:

   ```text
   - [[Billing Service]] (Projects/Billing Service.md) - 2026-03-02: runs on port 8085 | deploys from main
   ```

To see what recall added for a prompt, read its log.

> [!TIP]
> **Why it said nothing.** Each prompt that gets past the silent cases adds one JSON line to `<vault>\.claude-runs\recall-<date>.jsonl`: the prompt's length (never its text), whether recall stayed silent and why, and what it added. See [Recall](recall.md).

## Try the commands

| Command | Try it to |
|---|---|
| `/meridian-memory:find <question>` | List the notes that answer a question, grouped by room. Changes nothing. |
| `/meridian-memory:save` | File what this conversation produced in the right notes now, instead of waiting for the nightly pass. |
| `/meridian-memory:daily` | Open today's Journal page. |

All twelve are on [Slash commands](slash-commands.md).

## Next steps

:::cards
- [Concepts overview](concepts.md) | How capture, extract, fold and recall fit together.
- [Keep things out](exclusions.md) | Exclude a project or a session before it is recorded.
:::
