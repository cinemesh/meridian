---
description: "Look up the vault notes that answer a question and list them by room, each with its type and a short excerpt. Changes nothing."
argument-hint: "<query>"
disable-model-invocation: true
---

# Find

Answer "where is this in my vault?" by showing the notes that hold the answer, without opening each one. The vault is not changed by this command: no note, log line or index is written.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root.

## What a finished run leaves

The owner has the notes that answer `<query>`, grouped by room (Projects, Knowledge, Journal, Tasks, Sources, Archive). Every hit shows its path, its room, its `type` from frontmatter, and one excerpt chosen to show why it matched, so the owner can judge it without opening it. The most relevant hit leads each group, and the groups are ordered by their best hit.

## Rules

Where hits come from:

- When the `obsidian_search` MCP tool is connected, call it with `query` and a `limit` of about 10.
- Otherwise run the search script from a shell. It takes no vault argument; it reads the vault from `MERIDIAN_MEM_VAULT_PATH` (before `OBSIDIAN_VAULT_PATH`), so set that to the vault for the call:

```text
MERIDIAN_MEM_VAULT_PATH="VAULT" uv run --directory "SKILL_ROOT" python scripts/vault_search.py "<query>" --limit 10
```

In PowerShell, set `$env:MERIDIAN_MEM_VAULT_PATH` to the vault first and drop the prefix.

- Pass a room as `scope` only when the tool's own description says it takes one. Never invent the parameter.

Treat a hit that lives under `Sources/Episodes` as a word-for-word record of a past session, and label it that way. Say that its text is what was actually said and that the notes in other rooms are summaries, so the owner knows which one to trust when they disagree.

When fewer than 3 hits come back, search once more with reworded terms (a synonym, a shorter phrase, the likely name of the thing) and merge the results, dropping repeats. Do not search a third time; say plainly that the vault seems to have nothing more.

Read a hit's frontmatter only as far as needed for its `type`. When a hit has no `type`, show `type: none` rather than guessing one.

Report no hits as no hits. Never fill the list with notes that merely share a common word, and never answer the question from memory as if it came from the vault. If the owner then asks the question itself, answer it from the notes found and cite their paths.
