---
title: Benchmarks
description: How Meridian's behaviour and cost are measured, and the rules any quoted number must follow.
---

This page tells you how Meridian's behaviour and cost are measured, and the rules a number must follow before the project quotes it. You can take the same measurements on your own vault.

## The rules for a number

Every number comes with three things. A number without all three is quoted nowhere.

- **Report.** The file that records the run and how to repeat it.
- **Scope.** What was measured: the vault (its size in notes and Episodes), the prompts, the Meridian version and the Claude Code version.
- **Noise line.** How far the number moves between two runs with nothing changed, measured the same way. A difference smaller than the noise line counts as no difference.

## Results

Meridian 0.2 publishes no measured results. Limits that are settings rather than measurements, such as 800 characters per block, 2 search hits, a 3-second deadline and 9,500 bytes at session start, are described on [Recall](recall.md) and [Hooks](hooks.md#the-session-loader). They are not results.

## How recall is measured

Recall is measured by replaying real prompts against a copy of a vault, with no live session. The tool is `scripts/eval/recall_replay.py`; [Measure recall on your vault](measure-recall.md) walks through it.

Two runs are compared on the same vault copy with the same settings, the no-repeat memory cleared before each, and each prompt carrying its own session's id. With `--asof`, an Episode enters the copy only once its session has ended, and never for its own session's prompts, so a run cannot see ahead.

The prompts and the vault are the measurer's own and are not published. A report gives counts, rates and times, never prompt text or note text.

## How cost is measured

Every model call Meridian makes is a `claude -p` child process whose token counts come back in a `usage` field. Capture and the pass runner start it with `--output-format json`, and the launcher for ingest and folder notes with `--output-format stream-json`. A cost figure is the sum over a stated period and vault.

## Repeat a measurement

A report gives the Meridian commit, the Claude Code version, the exact commands, the vault's size and the number of prompts. Run the same commands twice on the same input to get your own noise line before you compare anything.

## Next steps

:::cards
- [Measure recall on your vault](measure-recall.md) | Replay your own prompts.
- [Cost and your subscription](cost.md) | Where token counts are recorded.
:::
