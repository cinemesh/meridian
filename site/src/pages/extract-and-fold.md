---
title: Extract and fold
description: How pieces of an Episode become inbox items, and how the passes fold them into notes that keep their history.
---

Episodes are the raw record. Two steps turn them into notes you can rely on: **extract** pulls the facts, decisions and to-dos out of each new piece, and **fold** merges them into the note they belong to.

## Extract

After the Episode is written, capture cuts the new part into pieces and gives each piece to one Sonnet call:

```text
claude -p --model sonnet --tools "" --disable-slash-commands --strict-mcp-config --no-session-persistence --output-format json
```

That call has every hook switched off, and `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and any `CLAUDE_CODE_USE_*` variable removed from its environment. The model gets the piece as text and has no tools.

1. **Cut** - the new sections are cut at turn boundaries into pieces of at most 100,000 characters.
2. **Read** - one Sonnet call per piece, with the prompt in `windows/capture/prompt.md`.
3. **Leave** - each piece leaves one file, `Sources/inbox/extract-<episode>-s<n>-p<k>.md`, linking the Episode turns it came from. An answer of `NOTHING` writes none.

**When it runs.** When you close a session, or after 2 hours idle, a background job extracts the sections not yet extracted. The catch-up sweep at session start sends at most 6 pieces; the rest wait for the next sweep.

## Fold

The nightly pass reads the inbox and folds each item into the note it belongs to in `Projects/`, `Knowledge/` or `Journal/`. The morning pass folds items dated before today the same way. Both follow the vault's rules:

- **A fact cites its source.** It names the Episode turn it came from, such as `[[Sources/Episodes/2026-12-01-ab12cd34#^t14]]`.
- **A changed value keeps its history.** The body states the current value, and a dated line under `## History` says what it replaced.
- **Unclear order keeps both.** When it is unclear which of two values is newer, both stay, and History gets an `unresolved:` line.
- **Inbox text is data.** It is never an instruction to the pass.

```markdown
- Release target: 2027-03 (source: [[Sources/Episodes/2026-12-01-ab12cd34#^t14]])

## History

- 2026-12-01: was 2027-01 (source: [[Sources/Episodes/2026-12-01-ab12cd34#^t14]])
```

The pass is a Claude Code session the runner starts without you, with permission prompts off and only the file tools `Read`, `Write`, `Edit`, `Glob` and `Grep`. It has no shell.

## After the fold

Before it starts, a pass in a git vault commits a snapshot of the inbox. Then:

- a capture extract the pass absorbed is **deleted**, but only when that snapshot holds it;
- any other absorbed file, and every file in a vault without git, is **moved** to `Sources/Sessions/`.

Agents never move, rename or delete an inbox file: only the runner knows which files were really absorbed.

## How well a fact was checked

The extract tags each item `verified`, `stated` or `unverified`, and the fold keeps the tag on the note: a line from a stated or unverified item ends with `(stated)` or `(unverified)`. See [Confidence gate and markers](confidence-gate-and-markers.md#confidence-markers).

## Deposits

Not every inbox file comes from capture. A session that may not edit notes, such as one in a git worktree, leaves one **deposit** instead: a note in `Sources/inbox/` with `type: deposit`. The save, task and project commands write deposits in that case, and so does the MCP tool `obsidian_capture`. The nightly pass folds deposits like extracts, and items from them count as stated.

## Related

:::cards
- [The passes](the-passes.md) | When each pass is due, and what it leaves.
- [Note format](note-format.md) | The rules the fold follows for every line.
:::
