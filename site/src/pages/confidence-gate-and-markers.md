---
title: Confidence gate and markers
description: Why recall stays silent on a weak match, and what (stated) and (unverified) at the end of a line mean.
---

Two mechanisms keep Meridian honest about what it knows. The **confidence gate** stops recall from adding lines that only look related. **Confidence markers** tell you, on the note itself, which values nobody checked.

## The confidence gate

Recall checks that the best remaining hit is a real match before it writes anything:

- **In a vault of 30 notes or more**, the prompt words it matched must be rare enough across the vault: their combined weight must reach `MERIDIAN_MEM_RECALL_MIN_IDF` (0.92) of what one word found in a single note would give.
- **In a smaller vault**, its title or snippet must share at least one real word with the prompt.

### Asked twice

Recall asks the same gate a second time, of the best remaining note that is not an Episode, with word rarity counted over notes alone. A backfill of Episodes therefore cannot lower a note's confidence. Which rule applies, rarity or a shared word, still depends on the size of the whole index.

| First gate (all hits) | Second gate (notes alone) | What goes in |
|---|---|---|
| clears | clears | The curated notes, those in `Projects/` or `Knowledge/`, among the first 4 remaining notes lead. The other hits fill what is left, in rank order. |
| clears | fails | The hits, as ranked. |
| fails | clears | The notes. The Episodes are dropped. |
| fails | fails | No search hits. Only the project card may still be added: the note in `Projects/` that matches the working folder. With no card either, recall adds nothing and logs why. |

> [!NOTE]
> **Silence is a result.** A recall that adds nothing costs you nothing. A recall that adds a weak match costs you attention and can steer Claude wrong. The gate is set to prefer silence.

## Confidence markers

A line in a note can end with `(stated)` or `(unverified)`. The marker records how well the value was checked when it was captured.

| On the note | Means |
|---|---|
| no marker | The extract checked it against a source: a measurement, a file it read, a query result. |
| `(stated)` | You or Claude said it, with nothing behind it. |
| `(unverified)` | The extract doubted it. |

```markdown
- Pole height: 6 m (source: [[Sources/Episodes/2026-12-01-ab12cd34#^t14]]) (unverified)
```

### How a marker clears

A marker stays until a **later capture extract** verifies the same value. Then the pass removes it and adds one line under `## History` that records the check and its source:

```markdown
- 2026-12-02: verified: 6 m (was unverified) (source: ...)
```

Only a capture extract can do that, because it cites an Episode turn and so can be checked. A deposit from a save or task command, or from an MCP write, counts as stated whatever it says about itself. A value you save by command stays `(stated)`.

### What a marker does not do

- **It never decides which value wins.** Dates and order do.
- **It is not a defence.** It is a hint for a reader. Someone who controls what a session says controls what capture sees. See [Security](security.md#memory-poisoning).

Recall copies note lines as they are, so a marker on a line it picks is shown with it.

## Related

:::cards
- [Recall](recall.md) | The whole path from prompt to block.
- [Note format](note-format.md) | History lines and the other note rules.
:::
