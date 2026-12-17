---
description: "Check the vault's structure (dead links, orphans, bad frontmatter or tags, notes in the wrong room), explain what it found, and fix only what the owner approves."
disable-model-invocation: true
---

# Health

Scan the vault for structural trouble, tell the owner everything the scan found in plain words, and repair only what the owner agrees to.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root. Fixes follow `references/ai-first-rules.md`; rooms come from `references/folder-map.md`.

## The scan

```text
uv run --directory "SKILL_ROOT" python scripts/vault_health.py --path "VAULT" --json
```

Progress lines come first; the JSON object follows them. Its `issues` list holds the findings; each has a `severity`, a `type`, a `message` and a `path` (or a list of `files`), and `counts` gives the number per check. If the command exits with an error, show the error and stop; do not fall back to guessing. With no shell (only the `obsidian_*` MCP tools), call `obsidian_vault_health` instead and say that its report is the smaller, bounded one, with counts and samples but no severity ordering; the protected-room rule and the approval rules still apply to any fix.

## What a finished run leaves

The owner has seen every finding of the scan, each explained, and the vault differs only by fixes the owner said yes to. Nothing is hidden because it looks minor, and nothing is fixed because it looks obvious.

## Rules

Report in this order: `error` findings first, then `warning`, then `info`, then findings carrying any other severity value, under a heading of their own. Within a severity, group by `type`. Give each `type` one plain line saying what it means and why it matters (for example, a link that points at no note, a note nothing links to, a tag that is not valid, a typed note sitting outside the room its type belongs in). Then list the affected paths, shortened if there are many, with the count.

When one folder floods the report (most findings under the same path), say so and name the remedy: list that folder in `.vault-config.json` under `exclude-dirs` or `exclude-paths`, then rerun. Do not edit that file unasked.

Never touch, whatever the owner says in this command: anything under `Sources`, anything under `_system`, anything under `Tasks/Human`, and the generated Agent to-dos page. If a finding is in one of these, report it and say it is left alone by design.

Fixing:

- Offer fixes after the report, not during it.
- A safe fix, such as closing a frontmatter block, correcting a tag, or repairing a link whose target is unambiguous, needs one yes per note. Show the exact change first.
- Anything that moves a note to another room, merges two notes, or deletes anything needs its own explicit yes that names the change, such as "move Knowledge/x.md to Projects". A general "fix everything" does not cover these.
- After each approved fix, check that the finding is gone and that no link into the changed note broke.

When at least one fix was applied, add one line to `log.md`: `## [YYYY-MM-DD] health | <number of fixes and the main kind>`. A run that only reports writes nothing, including no log line.

Close with the counts per severity, how many fixes were applied, and what is left open.
