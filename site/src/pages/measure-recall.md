---
title: Measure recall on your vault
description: Replay your own past prompts through the recall hook against a copy of your vault, and compare two runs.
---

You can measure what recall would add on your own vault, with your own prompts, and see how a settings change moves it. The tool replays past prompts through the recall hook against a copy of the vault. No live session is involved and nothing is sent anywhere.

> [!WARNING]
> **Always work on a copy.** `run` clears the no-repeat memory in the vault it is given and builds an index for it. Point it at a copy of your vault, never at the live one.

## The four steps

| Step | Does |
|---|---|
| `collect` | Reads your turns from past Claude Code transcripts, keeps the sessions your session rules keep, applies your `strip:` rules and your recall `cwd:` rules, and writes one line per prompt |
| `run` | Sends each prompt, in time order, through the recall hook against the vault copy, and records what was added, its size, whether recall stayed silent and why, and the time it took |
| `trace` | Runs the same prompts again with the search wrapped, to record every candidate and why it was or was not used |
| `compare` | Puts two runs side by side and sorts every prompt whose result changed |

## Run a measurement

:::steps
1. **Collect the prompts.**

   ```powershell
   uv run --directory "$env:USERPROFILE\meridian" python scripts/eval/recall_replay.py collect --out prompts.jsonl
   ```

   It prints the session and prompt counts. `--projects` reads transcripts from another folder.

2. **Copy your vault** to a scratch folder.

3. **Replay them.**

   ```powershell
   uv run --directory "$env:USERPROFILE\meridian" python scripts/eval/recall_replay.py run --vault <copy> --index <index folder> --prompts prompts.jsonl --out before.jsonl --asof
   ```

   The settings start from your `settings.json` `env` block, with the vault and index pointed at the copy. The output's first line lists the setting names used, never their values. `--limit N` replays only the first N prompts.

4. **Change one thing** and replay again into `after.jsonl`, on the same copy.

5. **Compare.**

   ```powershell
   uv run --directory "$env:USERPROFILE\meridian" python scripts/eval/recall_replay.py compare before.jsonl after.jsonl --tolerances tolerances.json --report report.md
   ```

   Write `tolerances.json` before the runs, so the bar you hold the change to is set before you see the result.
:::

## Read the noise first

Replay the same prompts twice with nothing changed. The difference between those two runs is your noise line: a change smaller than it is no change.

> [!NOTE]
> **The output holds your prompts.** The prompt file and the runs hold your own words. Keep them private, like Episodes.

## Next steps

:::cards
- [Benchmarks](benchmarks.md) | The rules a published number follows.
- [All settings](settings.md#the-vault-and-recall) | The recall settings you can vary.
:::
