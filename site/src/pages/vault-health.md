---
title: Check and repair vault health
description: Scan the vault's structure, read every finding in plain words, and fix only what you approve.
---

A vault that grows by hand and by passes collects dead links, orphans and notes in the wrong room. The health check finds them. You get two routes: the weekly health pass, which writes a report on its own, and the health command, which fixes what you approve.

## The weekly health pass

The health pass is due every 164 hours or more. It writes `Journal/<date> - Vault Health.md`. Its model call also sends the scan's list of note paths and titles. See [The passes](the-passes.md).

## Run the check yourself

```text
/meridian-memory:health
```

:::steps
1. **The scan.** The command runs `scripts/vault_health.py --path <vault> --json`. Its findings each have a severity, a type, a message and a path.
2. **The report.** Findings come in severity order: `error`, then `warning`, then `info`. Within a severity they are grouped by type, and each type gets one plain line saying what it means and why it matters: a link that points at no note, a note nothing links to, a tag that is not valid, a typed note outside its room.
3. **The fixes.** Fixes are offered after the report, never during it. Each needs your yes.
4. **The close.** Counts per severity, how many fixes were applied, and what is left open.
:::

## What needs your yes

| Fix | Approval |
|---|---|
| Close a frontmatter block, correct a tag, repair a link whose target is unambiguous | one yes per note, after you see the exact change |
| Move a note to another room, merge two notes, delete anything | its own explicit yes that names the change, such as "move Knowledge/x.md to Projects" |

A general "fix everything" does not cover the second row. After each fix, the command checks that the finding is gone and that no link into the changed note broke.

> [!NOTE]
> **Some places are never touched.** Anything under `Sources`, anything under `_system`, anything under `Tasks/Human`, and the generated Agent to-dos page. A finding there is reported and left alone by design.

## When one folder floods the report

When most findings sit under the same path, the command says so and names the remedy: list that folder in the vault's `.vault-config.json` under `exclude-dirs` or `exclude-paths`, then rerun. It does not edit that file unasked.

## What it writes

A run that applied at least one fix adds one line to `log.md`: `## [YYYY-MM-DD] health | <number of fixes and the main kind>`. A run that only reports writes nothing.

## With only the MCP tools

Without a shell, the command calls `obsidian_vault_health` instead. Its report is smaller and bounded: counts of orphans, dead links and notes without frontmatter, with samples, but no severity order. The same rules apply to any fix.

## Next steps

:::cards
- [Note format](note-format.md) | The rules the note check reports on.
- [The vault](the-vault.md) | Which room each type of note belongs in.
:::
