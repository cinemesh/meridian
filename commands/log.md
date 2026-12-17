---
description: Record a work session as the project's dev log for the day, one Journal page per project per day that later sessions extend, linked from the project note and from today's page.
argument-hint: "[project]"
---

# /meridian-memory:log

Writes down what a work session did on one project. Use the argument as the project; without one, take
the project this conversation worked on, and ask if that is unclear or there were several.

Notes follow `SKILL_ROOT/references/ai-first-rules.md`. Folder names here are the shipped ones; the
vault's `_CLAUDE.md` names the rooms if they differ.

## Steps

1. **The project note.** Find it under `Projects/` (`obsidian_search`, or
   `uv run --directory "SKILL_ROOT" python scripts/vault_search.py "<project>"`). If there is none, ask
   before creating one from `_system/Templates/Project.md`.

2. **Today's dev log.** The page is `Journal/YYYY-MM-DD - <Project>.md`, one per project per day.
   - Missing: create it from `_system/Templates/Dev Log.md` with `type: dev-log`, today's `date`,
     `project: "[[<Project>]]"`, and the usual tags and preamble.
   - Present (an earlier session today): open it and add a new block below the last one. Do not
     rewrite earlier blocks.

   Each block, under `## Sessions`, starts with `### HH:MM` and holds short bullets:
   - **Done:** what changed, with file paths, commands, commit ids or links;
   - **Decided:** each decision and why, linking a decision note if one was written;
   - **Open:** what is unfinished or blocked;
   - **Next:** the next concrete step.

3. **The next step.** Put the block's Next on the project note through code, so the agent page shows it:

   ```bash
   uv run --directory "SKILL_ROOT" python scripts/agent_next.py set --path "<vault>" --note "<Project>" --text "<step>" --source "dev log YYYY-MM-DD" --date <YYYY-MM-DD>
   ```

   If it refuses because a newer step is held, leave that step and say so.

4. **Links.**
   - In the project note, under `## Recent Activity`, add `- YYYY-MM-DD: [[YYYY-MM-DD - <Project>]] - <one line>`
     at the top, unless today's line is already there.
   - In today's page `Journal/YYYY-MM-DD.md` (create it from `_system/Templates/Daily Note.md` if
     missing), add the dev log's link under `## Sessions` if it is not there yet.

5. **The log.** Append one line to `log.md`:

   ```text
   ## [YYYY-MM-DD] log | [[YYYY-MM-DD - <Project>]] <created|extended>
   ```

6. Report the dev log's path, whether it was new, and the `next:` result.
