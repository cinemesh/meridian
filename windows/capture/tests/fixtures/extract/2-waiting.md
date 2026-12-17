---
type: episode
source: brain-capture
date: 2026-12-03
tags: [episode]
ai-first: true
session: "e3a10002-0000-4000-8000-000000000002"
transcript: "C:/fixture/e3a10002-0000-4000-8000-000000000002.jsonl"
cwd: "C:/fixture/orchard-notes"
---

## For future agent

Verbatim record of one Claude Code session, written by Meridian's capture: the user's words, the replies and
one line per tool call, secrets redacted, tool output left out. Evidence of what happened, not current
truth: a newer note on the same subject outranks it. Local only (gitignored); regenerable from the transcript.
Each turn ends with a block id on its own line (^t1, ^t2, ...), numbered across the file; cite a turn as
`[[Sources/Episodes/<file>#^tN]]`.

## Session 2026-12-03 14:00 (transcript bytes 0-5000)

USER: Orchard Notes, for Fernwick Studio. The EPUB exporter needs the Linden Press cover template. I do not have it. Dana Okafor has it.

^t1

ASSISTANT: Then the exporter is blocked on getting that file from Dana. I can stub the cover with a plain title page meanwhile.

^t2

USER: Do that. And park it for me: I need to ask Dana for the cover template, remind me on Monday.

^t3

ASSISTANT: Done: the exporter uses a plain title page for now. I have marked the cover template request as yours to do.

^t4

USER: One more thing. The app needs a code-signing certificate for the Windows installer, and only I can buy that in the studio's name. I have not decided between the 1-year and 3-year plan.

^t5

ASSISTANT: Agreed, that is a purchase in your name and a decision only you can make. The 1-year plan is 129 USD, the 3-year plan is 299 USD per the vendor page you pasted. I will leave the installer unsigned until you choose.

^t6

TOOL: Bash: npm run build:installer -- --unsigned

^t7

ASSISTANT: The unsigned installer builds. Separately, I will add a retry to the WebDAV upload so a dropped connection does not lose a note. That is mine to do next session.

^t8

