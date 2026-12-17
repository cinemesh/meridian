---
title: Episodes and capture
description: How each session becomes a word-for-word, redacted record in your vault, written by a script with no model.
---

Capture's first job is a faithful record, made with no model. Nothing waits on you remembering to save: every session you do not exclude is kept as an Episode.

## Where capture fits

- **Use Episodes** to see what was actually said, when, and in which session.
- **Notes cite Episodes.** A fact in a curated note points to the Episode turn it came from, so you can check it.
- **Extract reads Episodes.** The facts, decisions and to-dos in your notes start here.

{{diagram capture | Capture writes the Episode with plain code. Only the extract, one Sonnet call per piece, makes a model call.}}

## What happens under the hood

1. **Trigger.** When a session ends, Claude Code runs the `SessionEnd` hook, which starts a background worker for that session. When a session starts, the `SessionStart` hook starts a sweep that catches up on sessions whose end hook never ran.
2. **Read.** Both read Claude Code's own transcript files, under `%USERPROFILE%\.claude\projects\` (or `projects` in `CLAUDE_CONFIG_DIR` when it is set). Meridian reads them and never changes them.
3. **Redact.** Text is redacted before it reaches the Episode. See [Redaction](privacy.md#redaction).
4. **Append.** The worker appends the new part of the transcript to the session's Episode. A ledger in the capture folder records how far each transcript has been written, so nothing is written twice.
5. **Extract.** The new part goes to the extract. See [Extract and fold](extract-and-fold.md).

The capture script is `windows/capture/brain-capture.ps1`, which setup copies to the runner folder.

## What an Episode holds

```text
<vault>\Sources\Episodes\<YYYY-MM-DD>-<id8>.md
```

`<id8>` is the first eight characters of the session id, and the date is the day of the first turn. An Episode holds:

- your turns and Claude's replies, word for word, with no length cap;
- one line per tool call: the command or path, at most 200 characters. Never the tool's output;
- an anchor per turn (`^t1`, `^t2`, ...) that notes can cite.

It is written when you close the session, or after 15 minutes idle for one you leave open. A session resumed later gets a new section in the same file.

> [!WARNING]
> **Episodes in a git vault.** In a vault that git tracks, capture writes Episodes only when git ignores `Sources/Episodes/`. Otherwise the next commit, and any push, would publish every word. Setup adds the ignore line. When git cannot answer (a broken repository, git missing), capture takes that as "not ignored" and writes no Episode. The session's run log then has a `skipped:not-ignored` line, and your next session starts with a warning line.

## After compaction

When Claude Code compacts a session, the session loader asks capture to bring that session's Episode up to date, then adds one short line naming the Episode file. The full record of the early turns can still be read. Excluded sessions get no call and no line.

## What capture skips

- **Sessions you exclude.** Four plain-text files keep whole sessions, projects, session ids or notes out. See [Keep sessions, projects and notes out](exclusions.md).
- **Sessions Meridian starts itself.** They are marked, so capture never records them.
- **Everything during a layout migration.** Capture skips its work while a migration is in progress.

## Details

:::details The run log
`runs.jsonl` in the capture folder, one line per session. A failed capture also shows a line at your next session start.
:::

:::details Where the capture folder is
The capture folder is `MERIDIAN_MEM_CAPTURE_HOME` when that is set in the process environment. Otherwise it is whichever of `%USERPROFILE%\.claude\meridian-memory\capture` and `%USERPROFILE%\.claude\brain-capture` holds a `ledger` folder, the first one first; else the second one if it exists, so an install from before the rename keeps its ledger; else the first one. Nothing is moved between them.
:::

:::details Sessions from before you installed
On the first install, setup marks every existing transcript as read up to its current size, so capture starts with new work only. To write Episodes for older sessions, see [Backfill old sessions](backfill.md).
:::

:::details Claude Code deletes its transcripts
Claude Code deletes its transcript files after 30 days by default. Capture reads them, so setup sets `cleanupPeriodDays` to 365 when you have not set it.
:::

## Related

:::cards
- [Extract and fold](extract-and-fold.md) | How Episode pieces become inbox items, then notes.
- [Privacy](privacy.md) | Redaction, and what it misses.
:::
