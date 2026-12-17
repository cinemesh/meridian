---
description: "Create or update the single note for a project from this conversation: status, repo, next step, decisions. An existing match is confirmed before it is touched."
argument-hint: "<name>"
disable-model-invocation: true
---

# Project

Make sure the project called `<name>` has exactly one note in the vault, and that the note holds what this conversation established.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root. Writes follow `references/ai-first-rules.md`; rooms come from `references/folder-map.md`.

## What a finished run leaves

- One note for the project in Projects. Ideas live there too, with `status: idea`; there is no separate place for them.
- The note holds what the conversation actually established, in frontmatter and body: `status`, `repo:`, `next:`, and its decisions under `## Key Decisions`.
- `repo:` is the main checkout of the git repository this session works in, when there is one. In a git worktree the session's own root is a throwaway path, so take the parent of `git rev-parse --git-common-dir` instead. The generated Agent to-dos page reads that repo's `docs/IMPLEMENTATION.md`, so a wrong path here quietly breaks that page.
- `next:` holds the current next step, if one is known.
- Today's Journal page (`Journal/YYYY-MM-DD.md`) links the note in a bullet under its `## Sessions` section, and `log.md` has `## [YYYY-MM-DD] project | <name>: created` or `updated`.
- Running the command twice with one name never makes two notes.

## Rules

Look before writing. Search the vault for notes in Projects whose name or title is close to `<name>` (case, spacing, hyphens and short forms count as close), and check the project's aliases too. If there is a match, show it with its path and its current status, and ask the owner to confirm it is the project before changing anything. If there are several matches, list them and let the owner choose.

Create a new note only after the owner confirms that none of the matches is the project, or when there are no matches at all. Build it from `_system/Templates/Project.md` and name it for the project. Replace the template's `{{date:YYYY-MM-DD}}` placeholder with today's date, keep the rest of its frontmatter and the `## For future agent` preamble, and fill the preamble with two or three sentences on what the project is for and where it stands.

Updating an existing note is additive and careful: change `status`, `repo` or the body only where the conversation gives a clear new fact (never overwrite a `repo:` that is already set with another session's root unless the owner says to), add decisions as dated bullets under `## Key Decisions`, and leave the owner's own text alone. Mark anything unknown `TBD`; never invent a repo, rate, date or relationship.

The next step goes in through the script, never by hand-editing `next:` in the note:

```text
uv run --directory "SKILL_ROOT" python scripts/agent_next.py set --path "VAULT" --note "<project note>" --text "<next step>" --source "<this session>"
```

Skip the call when no next step is known. If the script reports that a newer step is already held, tell the owner and do not force it.

With no shell (only the `obsidian_*` MCP tools), or from a worktree, do not edit `next:` and do not call the script. Leave a deposit in `Sources/inbox` instead, written with `obsidian_save_note`: `Sources/inbox/YYYY-MM-DD-HHMM - <topic>.md`, `type: deposit`, a bullet linking the project as `[[note]]` with the marker on its own indented line beneath it (`  task: agent "<next step>"`; the task command shows the layout). The nightly pass applies it.

A worktree session puts everything in the deposit, the status, repo and decisions as well as the next step, and edits no note. Only a session with no shell, outside a worktree, may also update the note's other fields with the MCP note tools.

Link every person, tool and other project the note mentions with `[[wikilinks]]`. If today's Journal page does not exist, say so and offer to run the daily command instead of creating a page here; link the note only when the page exists.

Finish by saying whether the note was created or updated and giving its path.
