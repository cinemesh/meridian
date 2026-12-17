---
description: "A short read-only status of the vault: what waits on the owner, the agents' next steps, active projects, recent log lines and the last three days."
disable-model-invocation: true
---

# World

Give the owner a quick picture of where things stand, in at most 15 lines. This command only reads. It creates no note, appends no log line and runs no script that writes.

Terms: VAULT is the vault root.

## What a finished run leaves

The owner has a short status with five parts, in this order, and the vault is exactly as it was:

- What waits on the owner: the open items under Waiting on you.
- The agents' next steps: the projects that have a `next:`, one line each, with the ones the page marks STALE flagged.
- Active projects: the notes in Projects whose `status` is active.
- Recent log lines: the last few lines of `log.md`.
- The last three days: what the Journal pages for those days record.

## Rules

Take the owner items and the next steps from `Tasks/Agent to-dos.md`. That page is generated, so use it as it stands; if it is missing or looks old, say so and suggest the task command's `--agent-todos` option instead of rebuilding it here.

Take the project list from frontmatter only (`type: project`, `status: active`). Do not open project bodies to decide what is active, and do not guess a status from the text.

For recent log lines, read the end of `log.md` and show about five of its newest lines unchanged. For the last three days, read the day pages (`Journal/YYYY-MM-DD.md`, `type: daily`) for the three latest dates and give one short line per day, not a summary of every bullet. Ignore session logs, meetings and health reports that share those days; the day page links them.

Keep each part to a few lines and say "nothing" for a part that is empty rather than dropping its heading. If the total would pass 15 lines, cut the oldest items first and end with a line saying how many were left out. Do not suggest actions beyond naming the single most urgent owner item, when there is one.
