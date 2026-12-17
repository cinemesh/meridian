# Vault schema

What the vault is made of and what its keys mean. Where a note goes is in `folder-map.md`; how a
note is written is in `ai-first-rules.md`. Folder names here come from `LAYOUT` in
`scripts/vault_layout.py`.

## Three layers

| Layer | Holds | Who changes it |
|---|---|---|
| Raw | `Sources/`: what came in from outside or from sessions | nobody edits it; new material is only added |
| Wiki | `Projects/`, `Knowledge/`, `Journal/` | agents, keeping it current |
| Schema | `_CLAUDE.md`, `index.md`, `log.md` at the vault root | `_CLAUDE.md` by init; the other two as below |

Agents read the raw layer, maintain the wiki from it, and follow the schema while they do.

## Rooms

- `Projects/`: work that has an end, and ideas that may become such work.
- `Knowledge/`: what is true for a while: people, tools, companies, systems, lessons,
  references, research, decisions, and the domain hubs and topics the ingest fold writes.
- `Journal/`: everything with a date: daily notes, session work, meetings, weekly reviews,
  health reports.
- `Tasks/`: the generated `Agent to-dos.md`; `Tasks/Human/` holds the items that wait on the owner;
  `Tasks/Archive/` holds closed ones.
- `Sources/`: the raw layer. `Sources/inbox/` takes new deposits; `Sources/Sessions/`,
  `Sources/Episodes/` and `Sources/Library/` are described under "Sources" below.
- `Archive/`: notes taken out of use, moved whole.
- `_system/`: machinery the owner does not browse.

## Root files

- `log.md` is the vault's one operations log. Each entry is a heading line of the form
  `## [YYYY-MM-DD] <action> | <text>`, so a grep for a date or an action finds it. Entries are only
  ever appended, never edited or reordered. Recall never injects `log.md` into a session.
- `index.md` is a catalog: one line per Projects and Knowledge note (its link and one sentence
  from its preamble). Journal and Sources are listed by month, not note by note.
- `Home.md` is the owner's front page. The owner writes it; no command or pass rewrites it.
- `_system/` holds `Bases/` (the vault's Bases views), `Templates/` (note templates) and
  `schemas/`: one YAML file for each typed note kind (`project`, `person`, `entity`, `knowledge`
  and `topic`). Each names where such a note goes and how a pass may change each of its keys and
  sections. After the nightly pass, `scripts/fold_check.py` lists every key marked `immutable`
  that changed, and every typed note that was renamed or deleted.

## Keys

Every note:

- `type`: the kind of note; its row in `folder-map.md` says where it lives.
- `date`: `YYYY-MM-DD`, the day the note is about or was made.
- `tags`: a lowercase list.
- `ai-first`: `true` on every note an agent writes.

Typed notes, in addition (their schemas say which keys each kind carries):

- `summary`: one sentence on what the note is; its line in its folder note's map shows it after the link.
- `aliases`: other names the note is found by. Names are added, never taken out.

Project notes, in addition:

- `status`: where the project stands (`idea` for an idea not yet started).
- `repo`: the path or URL of the project's code, if it has any.
- `next`: the agents' one current next step, overwritten as work moves on. The nightly pass sets it
  from an inbox item's `task: agent` line, and `agent_next.py` from a session; the newer source
  date wins.
- `next_updated`: the date of the source that last set `next`.
- `next_source`: what set it, such as a session id.

Person notes, in addition:

- `role`: what the person does.

Entity notes (a tool, a company or a system), in addition:

- `status`: whether it is in use, for example `active`, `evaluating` or `retired`.

Topic pages, written by the ingest fold, in addition:

- `domain`: the slug of the domain hub the page sits under; it never changes.
- `applies-to`: the software and version the page's claims hold for.
- `sources`: how many distinct sources the page cites.
- On a topic page `date` is the day the page last changed.

A Waiting-on-you item in `Tasks/Human/` (written by `agent_next.py waiting`, never by hand):

- `owner`: always `human`.
- `status`: `open`, or `done` once code closes it.
- `project`: a link to the project note, or `none`.
- `waiting`: the item itself, the one thing only the owner can do.
- `key`: the item's stable id, `<project note stem>|<slug of the item's first words>`, so the
  same request raised twice maps to the same item.
- `source`: the session or pass that raised it.
- then either `requested`, the owner's own words when they asked for it, or `reason: blocked`
  when an agent's work cannot go on without them.

The vault's own git repository ignores these three paths:

```
/Sources/Episodes/
/Sources/Library/
.claude-runs/
```

Episodes and Library copies stay out of history because of their size and what they may contain;
`.claude-runs/` is run state and logs.

## Sources

Nothing under `Sources/` is edited once it is there.

- `Sources/Episodes/` is the only word-for-word layer: each file is one session's turns as
  spoken, with secrets redacted. Everything else in the vault is someone's summary.
- `Sources/Sessions/` holds digests a model wrote of sessions. When Episode-first capture lands no
  new digest is written and the folder is frozen as it stands. Other deposits the nightly pass
  has absorbed from `Sources/inbox/` keep being archived here, because they have no Episode
  behind them.
- `Sources/Library/` holds fetched copies of outside material (`type: source`, with
  `type: source-part` files for the parts of a long one). A copy is never changed and never
  injected into a session; notes cite it instead.
- `Sources/inbox/` is where new material waits: deposits a session adds and the files capture
  drops (`type: inbox`). A session may add a file; only the pass that absorbs it moves it.
