# Folder map

Where each kind of note is filed. Read this before writing a note and look up its `type:`.

- `room` is a key of `LAYOUT` in `scripts/vault_layout.py`. That module is the source of truth for
  folder names; `tests/test_folder_map.py` fails if this table drifts from it.
- `path` is the room's folder plus any fixed subfolder. Angle brackets are parts the writer fills in.
- `name` is the file name. `YYYY-MM-DD` is the note's date. Every dated note in the journal room
  starts its name with that date, so the room sorts by name into date order; the room's `folder`
  notes are the one exception.
- A `folder` note is a folder's own note: for a folder `<F>` at any depth in its room it is
  `<F>/<F>.md`. Only the projects, knowledge and journal rooms get them. A domain folder
  `Knowledge/<Domain>/` already has one: its `hub`, `<Domain>.md`, is that folder's folder note
  and keeps `type: hub`. Folder-note code then adds only its own keys and the `## Map` block.
- The root files (`_CLAUDE.md`, `index.md`, `log.md`, `Home.md`) are in no room, so they have no
  row. `_CLAUDE.md` carries `type: schema`; `vault-schema.md` describes all four.

| type | room | path | name | written by |
|---|---|---|---|---|
| `project` | `projects` | `Projects` | `<Project>.md` | any session; the agents' current step lives in its `next:` key |
| `idea` | `projects` | `Projects` | `<Idea>.md` | any session; it carries `status: idea` until it becomes a project |
| `person` | `knowledge` | `Knowledge` | `<Full Name>.md` | any session |
| `entity` | `knowledge` | `Knowledge` | `<Name>.md` | any session; a tool, a company or a system |
| `knowledge` | `knowledge` | `Knowledge` | `<Title>.md` | any session; a lesson learned or a reference |
| `research` | `knowledge` | `Knowledge/Research` | `<Title>.md` | any session that writes up a research question |
| `adr` | `knowledge` | `Knowledge` | `ADR-YYYY-MM-DD - <Title>.md` | any session recording a decision |
| `hub` | `knowledge` | `Knowledge/<Domain>` | `<Domain>.md` | the ingest fold, one per domain; folder-note code adds its keys and `## Map` |
| `topic` | `knowledge` | `Knowledge/<Domain>` | `<Topic>.md` | the ingest fold only |
| `skill` | `knowledge` | `Knowledge/Skills/<name>` | `SKILL.md` | the owner, by hand; no agent writes one |
| `folder` | `projects` | `Projects` | `<F>/<F>.md` | folder-note code only, never a session |
| `folder` | `knowledge` | `Knowledge` | `<F>/<F>.md` | folder-note code only, never a session |
| `folder` | `journal` | `Journal` | `<F>/<F>.md` | folder-note code only, never a session |
| `daily` | `journal` | `Journal` | `YYYY-MM-DD.md` | the daily command and the scheduled passes |
| `dev-log` | `journal` | `Journal` | `YYYY-MM-DD - <Title>.md` | any session, for the work it did |
| `meeting` | `journal` | `Journal` | `YYYY-MM-DD - <Title>.md` | any session |
| `review` | `journal` | `Journal` | `YYYY-MM-DD - Weekly Review.md` | the weekly pass |
| `health` | `journal` | `Journal` | `YYYY-MM-DD - Vault Health.md` | the health pass |
| `task` | `tasks_human` | `Tasks/Human` | `<Project> - <first words>.md` | `agent_next.py waiting` only; one Waiting-on-you item per file; once closed it may move to `Tasks/Archive`, still `type: task` |
| `generated` | `tasks` | `Tasks` | `Agent to-dos.md` | `agent_next.py page` only; rebuilt, never edited |
| `deposit` | `sources_inbox` | `Sources/inbox` | `<Title>.md` | any session may add one; see the rules below |
| `extract` | `sources_inbox` | `Sources/inbox` | `extract-YYYY-MM-DD-<id8>-s<n>-p<k>.md` | capture's extract step only; once the nightly absorbs it, the runner deletes it if the vault's git snapshot holds it and archives it to `Sources/Sessions` if not |
| `inbox` | `sources_inbox` | `Sources/inbox` | `auto-YYYY-MM-DD-<session8>.md` | capture only |
| `session` | `sources_sessions` | `Sources/Sessions` | `YYYY-MM-DD - <Title>.md` | the runner's archive step only |
| `episode` | `sources_episodes` | `Sources/Episodes` | `YYYY-MM-DD-<session8>.md` | capture only |
| `source` | `sources_library` | `Sources/Library/<domain>/<slug>` | `source.md` | fetch only; one fetched copy |
| `source-part` | `sources_library` | `Sources/Library/<domain>/<slug>` | `<chapter>/<part>.md` | fetch only; a part of a long copy, beside its `source.md` |
| `archived` | `archive` | `Archive` | the note's own name | nobody writes here; a note is moved in and keeps its own `type:` |

## Rules

1. A command never makes up a folder. If the table has no path for what it is writing, it does
   not create one.
2. A type with no row is asked about, not guessed. Ask the owner where it belongs; do not file it
   under the nearest-looking room.
3. Rows in a `sources_*` room other than `sources_inbox` are never written by a live session. A
   live session may add a new `deposit` to `Sources/inbox` (the save and task commands do this) but
   never edits, moves or deletes one. Once the nightly absorbs an inbox file, the runner deletes it
   if it is an `extract` that the vault's git snapshot holds, and archives it to `Sources/Sessions`
   otherwise (any other file, or an extract in a vault without git).
