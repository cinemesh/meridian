---
description: Open today's Journal page, made from the day template the first time and updated in place after, with what this conversation is about, how many items wait on the owner, and last night's pass in one line.
---

# /meridian-memory:daily

Brings today's day page up to date for this conversation. It writes one page, `Journal/YYYY-MM-DD.md`
(today's date), and nothing else. Folder names here are the shipped ones; the vault's `_CLAUDE.md` names
the rooms if they differ.

## Steps

1. **Today's page.** If `Journal/YYYY-MM-DD.md` exists, open it and edit it in place. If not, create it
   from `_system/Templates/Daily Note.md`, putting today's date wherever the template has its date
   placeholder. Keep the template's frontmatter (`type: daily`, `date`, `tags`, `ai-first: true`) and
   its sections. Never add tracking keys or scores to it.

2. **What waits.** Count the owner's open items: the files under `Tasks/Human/` whose `status:` is
   `open`. Under `## Today`, set (or replace, if a line from an earlier run is there) one line:

   ```markdown
   - Agent to-dos: [[Tasks/Agent to-dos]] - <n> waiting on you
   ```

3. **Last night.** Read the `log.md` lines of the form `## [<date>] nightly | ...` dated yesterday or
   today. Under `## Today`, set one line that sums them up, for example
   `- Overnight: absorbed 4 deposits, updated 6 notes` or `- Overnight: no nightly pass logged`. Quote
   counts from the log; do not guess them.

4. **This conversation.** Under `## Sessions`, add one bullet saying what this conversation is working
   on, linking the projects and notes involved with `[[wikilinks]]`. If an earlier bullet already
   covers this same conversation, update it instead of adding a second.

5. Leave `## Nightly` alone: the nightly pass writes it.

## Rules

- Follow `SKILL_ROOT/references/ai-first-rules.md` for the page's frontmatter and preamble.
- Do not edit `Tasks/Agent to-dos.md` (it is generated) or any file under `Tasks/Human/`.
- Do not write to `log.md`; this command only reads it.
