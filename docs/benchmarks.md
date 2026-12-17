# Benchmarks

This page is the only place the project quotes numbers about how Meridian behaves. Each number here
comes with three things, and a number without all three is quoted nowhere, the README included:

- **report:** the file that records the run and how to repeat it;
- **scope:** what was measured: the vault (its size in notes and Episodes), the prompts, the Meridian
  version and the Claude Code version;
- **noise line:** how far the number moves between two runs with nothing changed, measured the same
  way. A difference smaller than the noise line is reported as no difference.

## Results

The 0.2 results are not in yet. The table is filled from the release benchmark's reports once they are
published; until then it is empty on purpose.

| Measure | Result | Report | Scope | Noise line |
|---|---|---|---|---|
| Recall: prompts whose block held the note that answers them | pending | pending | pending | pending |
| Recall: prompts where it stayed silent | pending | pending | pending | pending |
| Recall: hook time per prompt, median and 95th percentile | pending | pending | pending | pending |
| Recall: characters added per prompt | pending | pending | pending | pending |
| Capture: model calls and tokens per captured session | pending | pending | pending | pending |
| Nightly pass: time and tokens | pending | pending | pending | pending |
| Folder notes: tokens per changed folder | pending | pending | pending | pending |

Limits that are settings rather than measurements (800 characters per block, 2 search hits, a 3-second
deadline, 9,500 bytes at session start) are described in [how-recall-works.md](how-recall-works.md) and
are not results.

## How recall is measured

Recall is measured by replaying real prompts against a copy of a vault, with no live session. The tool
is `scripts/eval/recall_replay.py`:

| Step | Does |
|---|---|
| `collect` | Reads your turns from past Claude Code transcripts, keeps the sessions your session rules keep, applies your `strip:` rules and your recall `cwd:` rules, and writes one line per prompt |
| `run` | Sends each prompt, in time order, through the recall hook against the vault copy, and records what was added, its size, whether recall stayed silent and why, and the time it took |
| `trace` | Runs the same prompts again with the search wrapped, to record every candidate and why it was or was not used |
| `compare` | Puts two runs side by side and sorts every prompt whose result changed |

Two runs are compared on the same vault copy with the same settings, the no-repeat memory cleared
before each, and each prompt carrying its own session's id. With `--asof`, an Episode enters the copy
only once its session has ended, and never for its own session's prompts, so a run cannot see ahead.

The prompts and the vault are the measurer's own and are not published. A report gives counts, rates
and times, never prompt text or note text.

## How cost is measured

Every model call Meridian makes is a `claude -p` child process whose token counts come back in a
`usage` field: capture and the pass runner start it with `--output-format json`, and the launcher for
ingest and folder notes with `--output-format stream-json`. Each reads the counts from there. A cost figure is the sum over a stated period and vault.

## Repeating a measurement

A report gives the Meridian commit, the Claude Code version, the exact commands, the vault's size and
the number of prompts. Run the same commands twice on the same input to get your own noise line before
you compare anything.
