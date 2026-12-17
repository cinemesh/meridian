---
type: episode
source: brain-capture
date: 2026-12-02
tags: [episode]
ai-first: true
session: "e3a10003-0000-4000-8000-000000000003"
transcript: "C:/fixture/e3a10003-0000-4000-8000-000000000003.jsonl"
cwd: "C:/fixture/orchard-notes"
---

## For future agent

Verbatim record of one Claude Code session, written by Meridian's capture: the user's words, the replies and
one line per tool call, secrets redacted, tool output left out. Evidence of what happened, not current
truth: a newer note on the same subject outranks it. Local only (gitignored); regenerable from the transcript.
Each turn ends with a block id on its own line (^t1, ^t2, ...), numbered across the file; cite a turn as
`[[Sources/Episodes/<file>#^tN]]`.

## Session 2026-12-02 10:00 (transcript bytes 0-1000)

USER: Start the Orchard Notes search feature for Fernwick Studio. Use SQLite FTS5.

^t1

ASSISTANT: Starting with an FTS5 table over note titles and bodies.

^t2

USER: Keep the index in a separate file from the notes database.

^t3

ASSISTANT: The index will live in search.db next to notes.db.

^t4

TOOL: Write: search/schema.sql

^t5

ASSISTANT: Schema written. Rebuild on startup is still to do.

^t6

## Session 2026-12-04 16:30 (transcript bytes 1000-5000)

USER: I emailed Dana Okafor and she sent the Linden Press cover template. It is in assets/linden-cover.svg now. That item is done.

^t7

ASSISTANT: Thanks. I will wire assets/linden-cover.svg into the EPUB exporter.

^t8

TOOL: Edit: export/epub.ts

^t9

ASSISTANT: The exporter now uses the cover. The EPUB passes epubcheck with 0 errors and 2 warnings about the missing language tag.

^t10

USER: Add the language tag. And for search: I changed my mind about the separate index file. Put the FTS5 table inside notes.db after all, one file is easier to back up.

^t11

ASSISTANT: Moving the FTS5 table into notes.db and dropping the separate search.db. The language tag is set to en in export/epub.ts.

^t12

TOOL: Edit: search/schema.sql

^t13

ASSISTANT: Search index now lives in notes.db. I still need to write the startup rebuild, which I will do next.

^t14

USER: Fine. Which of the two sync conflict rules did we pick, per note or per field? I forget.

^t15

ASSISTANT: Per field, decided in the earlier sync session.

^t16

