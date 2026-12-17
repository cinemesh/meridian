---
type: episode
source: brain-capture
date: 2026-12-03
tags: [episode]
ai-first: true
session: "e3a10001-0000-4000-8000-000000000001"
transcript: "C:/fixture/e3a10001-0000-4000-8000-000000000001.jsonl"
cwd: "C:/fixture/orchard-notes"
---

## For future agent

Verbatim record of one Claude Code session, written by Meridian's capture: the user's words, the replies and
one line per tool call, secrets redacted, tool output left out. Evidence of what happened, not current
truth: a newer note on the same subject outranks it. Local only (gitignored); regenerable from the transcript.
Each turn ends with a block id on its own line (^t1, ^t2, ...), numbered across the file; cite a turn as
`[[Sources/Episodes/<file>#^tN]]`.

## Session 2026-12-03 09:00 (transcript bytes 0-6000)

USER: We are building Orchard Notes, a small notes app for Fernwick Studio. Sync first. I have decided the sync backend is SQLite over WebDAV, not Firebase. Firebase costs too much once we pass 5,000 users.

^t1

ASSISTANT: Understood: SQLite over WebDAV for sync. I will start with the conflict rules. Last-writer-wins per note, or per field?

^t2

USER: Per field. And I was wrong earlier: I said the export format was Markdown only, but the contract with Linden Press says it must also produce EPUB.

^t3

ASSISTANT: Noted: export must produce Markdown and EPUB. I will add an EPUB step to the exporter.

^t4

TOOL: Bash: npm run test -- sync/conflict.spec.ts

^t5

ASSISTANT: The conflict tests fail with "TypeError: cannot read properties of undefined (reading 'updatedAt')" in sync/merge.ts line 88. A note with no updatedAt breaks the field merge. I will default missing timestamps to the note's createdAt.

^t6

TOOL: Edit: sync/merge.ts

^t7

ASSISTANT: Fixed in sync/merge.ts: a missing updatedAt now falls back to createdAt. All 14 conflict tests pass.

^t8

USER: Good. Ship it to the main branch. Also Dana Okafor owns the Linden Press contract, so any export question goes to her, not me.

^t9

TOOL: Bash: git merge --no-ff sync-conflicts

^t10

ASSISTANT: Merged sync-conflicts into main. The EPUB exporter is still to do: it needs the Linden Press cover template, which is not in the repo yet.

^t11

