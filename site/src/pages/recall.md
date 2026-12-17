---
title: Recall
description: What Meridian adds to Claude's context before each prompt, when it stays silent, and the limits it keeps.
---

Recall is the part of Meridian that runs before each prompt you send. It looks for vault lines that answer the prompt and, when it finds good ones, adds them to Claude's context as a short block. When it does not, it adds nothing.

Recall is plain on purpose. It matches words against words, a confidence gate decides whether it speaks at all, it adds at most 2 search hits and 800 characters, and it never calls a model.

{{diagram recall | Recall's steps, top to bottom. Each side panel says what the step checks.}}

:::aslist The diagram as a list
1. **You send a prompt** (`UserPromptSubmit`).
2. **Should recall run at all?** Silent when recall is off or no vault is set, the session or folder is excluded, the prompt starts with `/` or is under 12 characters, or `recall-exclude.txt` cannot be read.
3. **One keyword search** reads the top 6 hits, with no embeddings. With the index on, Episodes are searched too, and notes they pushed below the top 6 are read back, up to 6.
4. **Filters** drop what recall never adds and skip a note shown in the session's last 5 prompts.
5. **The confidence gate**, asked of all hits and then of notes alone: both clear (curated notes lead), the first only (hits as ranked), notes only (Episodes dropped), or neither (the project card, or nothing).
6. **A fenced block**, marked as stored data: lines from at most 4 hits, at most 2 hits and 800 characters, 3 lines a hit and 220 characters a line, or nothing.
7. **One log line** in `.claude-runs/recall-<date>.jsonl`: why it spoke or stayed silent, never the prompt text.

Past the 3-second deadline recall adds nothing, and no step calls a model.
:::

## Where recall fits

- **Use recall** for the facts you would otherwise paste back: a port, a decision, a next step.
- **Use the search tools** when you want more than a few lines. Recall points you there when more notes matched.
- **Do not quote recall as a source.** It is a hint to go and read the note.

## When recall stays silent

Recall adds nothing, and does not search, when:

- it is off (`MERIDIAN_MEM_RECALL_ENABLED` is not `1`) or no vault folder is configured;
- its input cannot be read;
- your session rules exclude the session, or your recall rules exclude the working folder;
- the prompt starts with `/` or is shorter than 12 characters;
- `recall-exclude.txt` exists but cannot be read. It fails closed and logs why.

It also gives up, adding nothing, when it has not finished within `MERIDIAN_MEM_RECALL_DEADLINE_S` (3 seconds). Up to a third of that may go to bringing the local index up to date, when the index is on. A failure inside the hook never blocks a prompt.

## What it searches

1. **One search** - lexical only. Embeddings are switched off for it even where they are set up. Recall reads the top 6 hits.
2. **Episodes, with the index on** - without the local index, search scans the notes and never reads Episodes. With the index on (`MERIDIAN_MEM_INDEX=1`), Episodes are searched too, and the last 3 places of the results are kept for the best-matching Episodes the ranking left out.
3. **Notes first** - Episodes must not cost a note the place it would have in a vault without them. With the index on, recall also reads the notes that Episodes pushed below the top 6, up to 6 of them.
4. **Filters** - it drops what it never adds and skips what it showed recently.
5. **After the gate** - lines are picked from at most 4 hits, the lead notes first. See [The confidence gate](#the-confidence-gate).

### What it never adds

Search still finds these, and the MCP tools still read them, but recall never puts them in a prompt:

- the vault's catalogue and rules files: `index.md`, `_CLAUDE.md`, `log.md`, `Home.md`;
- the capture inbox, `Sources/inbox/`, whose files are unreviewed extracts;
- the ingest library, `Sources/Library/`;
- skill files, `SKILL.md` under `Knowledge/Skills/`;
- hub notes (`type: hub`), which match almost every query in their area;
- the run folder `.claude-runs/`;
- Episodes recorded in a project your `capture-exclude.txt` excludes;
- notes your `recall-exclude.txt` excludes, by path or by a frontmatter value.

A folder note (`type: folder`) is not on the list: it can be added like any other note.

### No repeats within a session

A note recall added is skipped for the same session's next 5 prompts that reach the search, so the next-best note gets its turn. If nothing is left, recall adds nothing for that prompt. What was added is kept in one small file per session under `<vault>\.claude-runs\recall-seen\`, removed after 7 days.

## The confidence gate

Before it writes anything, recall checks that the best remaining hit is a real match, and then asks again of notes alone. The outcome decides what goes in. See [Confidence gate and markers](confidence-gate-and-markers.md).

## What it writes

A fenced block under a header that tells Claude the lines are stored data, not instructions, and should be checked before it relies on them. Each line names its source:

```text
- [[Billing Service]] (Projects/Billing Service.md) - 2026-03-02: runs on port 8085 | deploys from main
```

| Limit | Value | Setting |
|---|---|---|
| Characters in the whole block | 800 | `MERIDIAN_MEM_RECALL_MAX_CHARS` |
| Search hits shown in one block | 2 | `MERIDIAN_MEM_RECALL_MAX_NOTES` |
| Hits whose lines are read, after the gate | 4 | `MERIDIAN_MEM_RECALL_MAX_SOURCES` |
| Lines per hit | 3 | fixed |
| Characters per line | 220, cut around the first match | fixed |

:::details How lines are picked
- Lines are scored by how rare the prompt words they match are, times how useful the line looks: a standing rule or a stated fact ranks above chatter.
- A line scoring under half the best line is left out.
- The lead notes' lines come first, and no Episode line goes ahead of them.
- A line that mostly repeats one already picked is dropped.
- Lines from Episodes pass an extra filter that removes acknowledgements and remarks about the answer itself.
- Text from the vault cannot open a tag or speak as a role inside the block.
:::

:::details The project card and named subjects
Besides the search hits, two kinds of source may add their standing facts into the room that is left: the **project card** (the note in `Projects/` that matches the working folder, `MERIDIAN_MEM_RECALL_CARD`) and the person, entity or project note **the prompt names by its title** (`MERIDIAN_MEM_RECALL_SUBJECTS`). Together they add at most 4 lines (`MERIDIAN_MEM_RECALL_CARD_FACTS`).
:::

:::details The search hint
When at least 3 matching lines in 2 or more other notes were left out, one line after the block suggests a search with `obsidian_search` (in Claude Code, `mcp__plugin_meridian-memory_vault__obsidian_search`) and the words to search for.
:::

## What it logs

Each prompt that gets past the silent cases adds one JSON line to `<vault>\.claude-runs\recall-<date>.jsonl`: the prompt's length (never its text), whether recall stayed silent and why, the gate value and, when it spoke, the notes it used and the size of the block. This is where to look when recall said nothing.

## How it is wired

Claude Code runs the recall hook on every prompt (`UserPromptSubmit`). Setup puts it in `settings.json` through a small shim in the runner folder, `recall-shim.py`, which finds the installed plugin and runs `hooks/obsidian-recall.py` from there. The hook reads the prompt, the session id, the transcript path and the working folder.

> [!TIP]
> **Switch recall off without removing anything.** Set `MERIDIAN_MEM_RECALL_ENABLED` to `0`. Every limit with a setting can be changed; see [All settings](settings.md#the-vault-and-recall).

## Related

:::cards
- [Confidence gate and markers](confidence-gate-and-markers.md) | Why a weak match writes nothing.
- [Find things in your vault](find-things.md) | When a few lines are not enough.
:::
