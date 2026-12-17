---
description: Keep what this conversation produced in the vault - each decision, fact, person, tool, lesson or next step filed in its room, existing notes updated before new ones are made, all linked from today's page.
argument-hint: "[what to keep, if not everything]"
---

# /meridian-memory:save

Turns the useful content of this conversation into vault notes. With an argument, keep only that; without
one, review the whole conversation.

Every note written here follows `SKILL_ROOT/references/ai-first-rules.md`. The room for each type of
note comes from `SKILL_ROOT/references/folder-map.md`; a type it does not list is asked about, not
guessed. Folder names below are the shipped ones; the vault's `_CLAUDE.md` names the rooms if they
differ.

## 1. Collect

List what is worth keeping, one item per line, each with its type:

- decisions and their reasons; facts learned about a project, a system or a tool;
- people met or discussed; lessons and references;
- progress on a project, and the next step an agent should take;
- things only the owner can do.

Drop chit-chat, dead ends that taught nothing, and anything already in the vault unchanged.

## 2. May this session edit notes?

A session that must not change the vault's notes (a worktree session, or one told not to) writes
**one** new deposit instead, and stops there:

- path: `Sources/inbox/YYYY-MM-DD-HHMM - <topic>.md`, `type: deposit`, the usual frontmatter and preamble;
- body: the collected items as bullets, each linking the note it concerns with `[[...]]`;
- next steps as `task: agent "<step>"` lines, owner items as `waiting: "<text>"` lines with
  `requested: "<owner's words>"` or `reason: blocked` (same two triggers as step 4).

The nightly pass folds the deposit in. Never edit or move a deposit once written.

## 3. File each item

For each item:

1. **Search first.** `obsidian_search` (or
   `uv run --directory "SKILL_ROOT" python scripts/vault_search.py "<terms>"`) for the person, project,
   tool or topic. Read `index.md` for the catalog.
2. **Update or create.** If a note exists, add to it in place: new facts under the right heading, a
   changed value stated as the current one. Otherwise create it in the room the folder map gives, from
   the matching template in `_system/Templates/` where there is one.
3. **Link.** Every person, project, tool and decision named gets a `[[wikilink]]`. A new note gets its
   line in `index.md`.

## 4. Next steps and owner items

- **An agent's next step** goes on the note it belongs to, as its one `next:`, through code:

  ```bash
  uv run --directory "SKILL_ROOT" python scripts/agent_next.py set --path "<vault>" --note "<note>" --text "<step>" --source "session <id>" --date <YYYY-MM-DD>
  ```

  It refuses an older or same-day step from another source; keep the held one and say so.
- **An owner item** is made only when the owner asked for it ("remind me", "park it for me") or the work
  is blocked on the owner (a decision, an account or purchase, a physical step):

  ```bash
  uv run --directory "SKILL_ROOT" python scripts/agent_next.py waiting add --vault "<vault>" --project "[[<note>]]" --text "<what>" --source "session <id>" --requested "<their words>"
  ```

  Use `--reason blocked` in place of `--requested` for the second trigger. Never write a file under
  `Tasks/Human/` by hand, and never edit the generated `Tasks/Agent to-dos.md`.

## 5. A work session also gets its dev log

If the conversation did work on a project (code, config, a document), write or update that project's
dev log for today exactly as `/meridian-memory:log` does: `Journal/YYYY-MM-DD - <Project>.md`, linked from the
project's Recent Activity.

## 6. Today's page and the log

- Open `Journal/YYYY-MM-DD.md` (create it from `_system/Templates/Daily Note.md` if missing) and add one
  bullet under `## Sessions`: what this conversation did, linking every note written or updated.
- Append one line to `log.md`:

  ```text
  ## [YYYY-MM-DD] save | <n> notes updated, <m> created: [[Note A]], [[Note B]]
  ```

## 7. Report

List each note created or updated, any `next:` set or refused, any owner item made, and anything left
out on purpose.
