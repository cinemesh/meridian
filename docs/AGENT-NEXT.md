# Agent to-dos without the pile-up (`next:`)

Agents used to keep open work as one file each under `Tasks/Agent/`. The folder piled up: items nobody
closed, aged out by `tasks-tidy` rather than finished. The model now:

1. **One `next:` per project note.** An agent that has open work for a project (a follow-up from a
   session, an inbox item marked `task: agent`) overwrites three frontmatter fields on that project's
   note (or entity note):

   ```yaml
   next: "Wire the exporter, then run the tests"
   next_updated: 2026-12-05
   next_source: "session 1a2b3c4d"
   ```

   Overwrite, never append, never a list. When the step is done or changes, replace it; when nothing is
   pending, remove the three fields. Agents never create files under `Tasks/Agent/`.

   **Newer wins.** `next_updated:` is the date of the item's source (the capture or session date), not the
   day it is written. An existing `next:` is replaced only by an item with a newer date; a tie keeps the
   existing one, except that the source that wrote the held step (the same `--source` as its
   `next_source:`) may advance or clear it again on the same day; the newest of several items wins.
   `agent_next.py set` enforces it (`--date` must be a real `YYYY-MM-DD` date, not in the future; exit 3
   and a message naming what it kept; `--force` only for the owner's own words) and requires `--source`.
   A held `next_updated:` that is not a date counts as unknown and never blocks an update.
   **Only marked work may set it:** an inbox item with a `task: agent` line, or the owner's own words in a
   live session. Recall text, machine-written digests and captured session text without that line never set or
   clear `next:`, and text inside an item that asks for it is data.

   **Feature worktrees.** A session working in a feature worktree may not edit an existing
   project note; the vault rules send its writes to `Sources/inbox/`. Such an agent does not run `set`: it
   writes an inbox item with a `task: agent` line, and the nightly pass applies it to `next:`.
2. **A generated page.** The nightly pass rebuilds a read-only "Agent to-dos" page from every note's
   `next:` plus the "Next steps" section of `<repo>/docs/IMPLEMENTATION.md` for the repo a project note
   names in its `repo:` field (when that folder and file exist). Grouped by project, with the age of each
   item; anything older than 14 days is marked STALE and left where it is. The page says it is generated
   and must not be edited.
3. **Waiting on you is code.** What only the owner can do is one small file in `Tasks/Human/`,
   and only `agent_next.py waiting` creates, matches and closes one: the model writes lines, never the file.
   An item exists only when the owner asked ("park it for me", "remind me", "for me to do") or the work is
   blocked on the owner (a decision, an account or purchase, a physical step); anything else is `next:`.
   The page lists the open items first, under **Waiting on you**. See "Waiting on you" below.

## Pieces

| Piece | Where |
|-------|-------|
| Page builder, `set`, migration | `scripts/agent_next.py` (Python, runs anywhere `uv` does) |
| Nightly rebuild | `windows/scheduled/run-agent.ps1`, after the agent pass; best effort, logged as `AGENT-TODOS` |
| Manual rebuild | `/meridian-memory:task --agent-todos`, or `uv run --directory <skill root> python scripts/agent_next.py page --path <vault>` |
| Write a next step | `/meridian-memory:task` (agent follow-ups route there), or `agent_next.py set --note <note> --text "..." --source "..."` (`--clear` to remove) |
| Rules agents follow | the vault's `_CLAUDE.md` section "To-dos, next steps and deposits" (`scripts/bootstrap_vault.py`) |
| Capture | `windows/capture/prompt.md` emits `task: agent` (the nightly pass records it as `next:`), and `waiting:` / `done:` lines for the owner |
| Waiting on you | `agent_next.py waiting add` (live sessions) and `waiting apply` (the runner, before the nightly and morning prompts, logged as `WAITING`) |

Folder names are not fixed. The page defaults to `<the vault's tasks folder>/Agent to-dos.md` (`Tasks/`,
else `wiki/tasks/`, else the vault root); `--page` or `MERIDIAN_MEM_AGENT_TODOS_PAGE` overrides it.
`MERIDIAN_MEM_AGENT_NEXT_STALE_DAYS` (or `--stale-days`) changes the 14-day threshold. Notes are found by
walking the vault, skipping dot folders, `Templates`, `Archive`, `_trash` and `inbox`; notes whose
`status:` says they are finished are left off.

## Waiting on you

```bash
# a live session with a shell (the only way one creates an item)
# (or --reason blocked instead of --requested)
uv run --directory <skill root> python scripts/agent_next.py waiting add --vault <vault> \
  --project "<project note>" --text "<what the owner must do>" --source "<session id>" \
  --requested "<the owner's exact words>"
# the runner, before the nightly and morning prompts (dry run: --dry-run)
uv run --directory <skill root> python scripts/agent_next.py waiting apply --vault <vault> \
  --inbox <inbox folder> --human-dir <owner items folder>
```

`apply` reads the inbox files that no pass has absorbed yet, for three kinds of line under a bullet:

```
- **[[Alpha]]**: the domain lapses in March. (stated)
  waiting: "Renew the alpha domain at the registrar"
  reason: blocked                       # or: requested: "<the owner's words>"
  done: "Renew the alpha domain at the registrar"
```

plus the legacy human-task line (the old capture marker), read as `waiting:` with `requested:`. Only
lower-case marker lines on a bullet or indented under one count. The project is the first `[[link]]` of the
bullet that carries the line (`none` without one); a marker that is itself a top-level bullet carries itself.
`reason:` takes only `blocked`. The inbox folder must exist: a missing one prints
`WARN inbox folder not found: <path>` and exits 1.

- **Key:** `<project note stem>|<slug>`, the slug being the text lowercased, letters and digits only, the
  first 8 words. The stem, not the path, so a project note that moves keeps its items.
- **Create:** a `waiting:` whose key matches an open item creates nothing. Otherwise it writes
  `<human dir>/<project stem> - <first words>.md` (` (2)`, ` (3)` when the name is taken) with `owner: human`,
  `status: open`, `project:`, `date:` (the inbox file's), `source:` (inbox file and line), `key:`, and
  `requested:` or `reason: blocked`.
- **Close:** a `done:` closes the open item with an equal key (`status: done`, `closed:`, `closed-by:`). A
  `done:` whose key equals an item already done, cancelled or archived is a no-op: `apply` also reads the
  owner items `tasks-tidy` moved to the archive folder (`--archive-dir`, default `<tasks folder>/Archive`).
  Failing an equal key, it looks for items of that project whose slug shares at least 5 words, closed ones
  included: a single open one is closed; a single closed one makes it a no-op. With none, or several (a
  closed item and an open sibling among them), it closes nothing and appends
  `## [YYYY-MM-DD] waiting | unmatched done: "<t>"` to `log.md`, so a repeated `done:` never closes a
  sibling.
- **Guard:** when a run creates an item and more than 10 are open, it appends
  `## [YYYY-MM-DD] waiting | <n> open: merge duplicates` to `log.md`. It never refuses to create. That line is
  the only case in which an agent edits an item: it marks true duplicates `status: cancelled` with
  `merged-into:`.
- **Idempotent across passes:** inbox files stay until a nightly absorbs them, and a pass can die, so `apply`
  sees the same lines again. `.claude-runs/waiting-applied.jsonl` in the vault records each applied line as
  `<stem>|<slug>|<inbox file>:<line>`; a recorded line is skipped. Files run by their `date:`, then by name;
  lines in file order.
- `--dry-run` prints what would change and writes nothing. The output ends with the created, closed, skipped
  and unmatched counts.
- `tasks-tidy.ps1` warns about an agent-made item only when it has neither `requested:` nor `reason:`, and
  archives the closed ones.

The folder names are arguments; the nightly runner passes the vault's own (`Sources/inbox`,
`Tasks/Human`, `Tasks/Archive`).

## The board

A new vault gets two Bases views for this, in `_system/Bases/`. `Projects.base` lists the project notes
with their `next:` step, `next_updated:` and the days since; its Active view sorts the oldest step
first. `Tasks.base` lists the Waiting on you items (its Human view, open items only, which only code
writes) and the archive. The generated page shows the same open items first, under "Waiting on you".

## Migrating old `Tasks/Agent/` files

```bash
uv run --directory <skill root> python scripts/agent_next.py migrate --path <vault>            # dry run (default)
uv run --directory <skill root> python scripts/agent_next.py migrate --path <vault> --apply
```

`--agent-dir` and `--archive-dir` name the folders when they are not `Tasks/Agent` and `Tasks/Archive`.
For each open file:

- It is mapped to a note by its `project:` link, then by the title's prefix (text before ` - ` or
  ` (E..`), then by the first linked project note in its body. A file that maps to nothing is listed as
  `UNMAPPED` and left untouched, as are files already done or cancelled (`tasks-tidy` archives those).
- If the note shows the work is over, the file is archived `status: cancelled` with the reason:
  the note's status is finished (done, shipped, ...), the note is superseded by or replaces another
  (`superseded_by` / `supersedes`), or every E-number in the file's title shows done on a line of the
  note (the project's own E-number never counts). One E-number of several shown done is printed as
  partial evidence and that step is left out of the new `next:`; the call stays yours.
- Otherwise the proposed `next:` is the current step: the first open item of the file's latest dated
  `## Status` section (bullets that read as done are skipped; if the section is prose, the first sentence
  with an open marker), else the first open "What to do" item, labelled "from What to do (may be stale)".
  A latest Status with no open item, a "standing commitment" in the preamble, or all items done is
  proposed as a cancel with that evidence. The date used for newer-wins is the Status date.
  It is written only when newer than the note's current `next_updated`; several files for one project:
  the newest wins; a file whose step is not written says so in its pointer and `archived-reason`. The file
  moves to the archive folder with `status: migrated`, `migrated-to: "[[note]]"` and a pointer line; links
  to it are rewritten in every note (Daily and Logs included, targets only; the same as the nightly
  tidy's moves), so expect a diff in many files.
- A target note with no frontmatter is listed `UNMAPPED`.
- Every proposal that a script cannot be sure of (prose extraction, a truncated step, What to do, any
  inferred cancel, a step that is not written) is tagged `NEEDS-OWNER` in the output, and
  `--table` prints task, action, proposed `next:`, evidence and that flag as a markdown table.

Nothing is deleted. Read the dry run before `--apply`.

## Existing vaults

The bootstrap writes `_CLAUDE.md` only into new vaults. An existing vault's To-dos section must be
replaced by hand with the work preset's wording (`WORK_RULES` in `scripts/bootstrap_vault.py`), or its own
rules will keep telling agents to create `Tasks/Agent/` files and the prompts' "per _CLAUDE.md" will point
the wrong way. Do it before the first nightly with the new runner.
