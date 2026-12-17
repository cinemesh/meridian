---
description: "Put work where it belongs: an agent's next step in the note's next: field, or an owner item in Waiting on you when the owner asked or is the blocker."
argument-hint: "[text] [--agent-todos]"
disable-model-invocation: true
---

# Task

Keep follow-up work in the two places the vault has for it, and nowhere else. The vault has no task files to create by hand, no due dates and no cards.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root. Writes follow `references/ai-first-rules.md`.

## The two places

- **An agent's next step** lives in the `next:` field of the project note it belongs to. One step per note; a new step replaces the old one. The generated page `Tasks/Agent to-dos.md` is built from these fields and is never edited by hand.
- **An owner item** is something only the owner can do: a decision, an account or purchase, a physical step. It becomes a small file under `Tasks/Human`, listed first on the generated page under Waiting on you. Only `agent_next.py waiting` writes or closes these files. Never edit, tick or move a file under `Tasks/Human` by hand, and never edit the generated page; the owner has no list to keep.

## What a finished run leaves

The work in `[text]` (or the work this conversation left open, when no text is given) sits in the right place, once, and the vault holds no stray task file. A run that placed something through the scripts adds one line to `log.md`: `## [YYYY-MM-DD] task | <what was placed>`. A run that only shows the page, only prints a dry run, or only leaves a deposit adds no log line itself (`obsidian_save_note` keeps its own bookkeeping); the nightly pass logs what it applies.

## Rules for agent work

Set the step through the script:

```text
uv run --directory "SKILL_ROOT" python scripts/agent_next.py set --path "VAULT" --note "<project note>" --text "<next step>" --source "<this session>" --date YYYY-MM-DD
```

- `--date` is the date of the thing the step comes from, not necessarily today. A newer step already held wins over an older one, and the script tells you when it declined. Pass `--force` only when the owner's own words in this conversation say to overwrite.
- When nothing is pending any more, pass `--clear` instead of `--text`.
- Write the step as one concrete line an agent can start on. It must name the project's note, so ask when the project is unclear.

## Rules for owner items

Create an item only in one of two cases: the owner asked ("park it for me", "remind me"), or the agent's own work is blocked on the owner. Everything else is agent work, however much the owner will end up reading about it.

```text
uv run --directory "SKILL_ROOT" python scripts/agent_next.py waiting add --vault "VAULT" --project "<project note>" --text "<what waits on the owner>" --source "<this session>" --requested "<the owner's own words>"
```

For the blocked case, replace `--requested "<words>"` with `--reason blocked`. The two flags are alternatives; never pass both, and never pass neither. Never create an item to track something the owner did not ask for and that is not blocking.

## Closing an owner item

Closing goes through code too. Leave a `done: "<the item's words>"` line in a deposit (below) when the thing it waited on is finished; the nightly pass runs `waiting apply`, which matches the line to the open item and closes it with the evidence. Do not set `status:` yourself, and do not move the file.

## Without a shell, or from a worktree

A session with no shell (only the `obsidian_*` MCP tools), and a session working in a git worktree, must not write notes or call these scripts directly. It leaves one deposit in the vault's inbox instead, written with `obsidian_save_note` (or as a file) and never edited afterwards:

- path `Sources/inbox/YYYY-MM-DD-HHMM - <topic>.md`, `type: deposit`, the usual frontmatter and `## For future agent` preamble;
- one bullet per item, each linking the project note it concerns as `[[note]]`; without that link the item is filed under no project;
- a next step as a `task: agent "<step>"` line;
- an owner item as a `waiting: "<text>"` line, plus exactly one of `requested: "<the owner's own words>"` or `reason: blocked`. A `waiting:` line with neither is not allowed; the code does not check, so you must;
- a finished owner item as a `done: "<the item's words>"` line.

Lay each item out as a linked bullet with its marker lines indented beneath it. The parser reads a marker only when it starts the bullet's text or sits on its own indented line under a bullet; a marker placed after the link on the same line is ignored with no warning, and the owner's request is lost:

```text
- [[Harbour]]: ask the harbour office about the mooring permit
  waiting: "renew the mooring permit"
  requested: "remind me to renew the mooring permit"
- [[Harbour]]: wire the exporter next
  task: agent "Wire the exporter, then run the tests"
- [[Harbour]]: the permit is renewed
  done: "renew the mooring permit"
```

The nightly pass applies the deposit. Say in the reply that the item is queued, not placed.

## Other forms

- `--agent-todos` rebuilds and shows the generated page; it writes nothing else:

```text
uv run --directory "SKILL_ROOT" python scripts/agent_next.py page --path "VAULT"
```

- To move leftover files from an old agent task folder onto `next:` fields, run the migration. It is a dry run that prints a plan and writes nothing, unless the owner says to apply it:

```text
uv run --directory "SKILL_ROOT" python scripts/agent_next.py migrate --path "VAULT"
```

Add `--apply` only after the owner has read the plan and said yes to it.
