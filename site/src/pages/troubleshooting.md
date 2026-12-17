---
title: Troubleshooting
description: Start from what you see, recall silent, no Episode, a pass that did not run, setup stopping, and find where to look.
---

Most problems leave a line in a log. This page starts from the symptom, names the log, and says what to do.

## Where to look

| Log | Where | Tells you |
|---|---|---|
| Recall log | `<vault>\.claude-runs\recall-<date>.jsonl` | for each prompt: whether recall spoke, and why it stayed silent |
| Pass logs | `<vault>\.claude-runs\pass-<date>.log`, `scheduled-<mode>-<date>.log` | what was due, each stage, the lock |
| Run record | `<vault>\.claude-runs\last-run.txt` | every run, one line each |
| Capture run log | `runs.jsonl` in the capture folder | one line per session |
| Session-start warnings | the first lines of a new session | only when something needs you: capture failures, a nightly over 30 hours old, a stage that died or gave up |

## Recall added nothing

:::details The prompt was short or a slash command
Recall stays silent on prompts under 12 characters and on prompts that start with `/`. Ask a longer question.
:::

:::details The match was weak
The confidence gate keeps recall silent unless the best match is a real one. In a small vault (under 30 notes), the hit must share a real word with the prompt. Read the gate value in the recall log.
:::

:::details It showed that note recently
A note recall added is skipped for the session's next 5 prompts. Search for it with `/meridian-memory:find`.
:::

:::details Recall is off, or excluded
Check that `MERIDIAN_MEM_RECALL_ENABLED` is `1` and the vault path is set in `settings.json`'s `env`. Check your session rules and the `cwd:` rules in `recall-exclude.txt`. A `recall-exclude.txt` that cannot be read stops all recall.
:::

:::details It took too long
Recall gives up after 3 seconds and adds nothing. The recall log records `deadline` as the reason.
:::

## No Episode was written

- **Git vault not ignoring Episodes.** In a git vault, capture writes Episodes only when git ignores `Sources/Episodes/`. The capture run log shows `skipped:not-ignored`, and your next session starts with a warning line. Add `/Sources/Episodes/` to the vault's `.gitignore`.
- **Claude Code is not signed in.** The next session start shows a `Meridian capture:` line saying so. Run `claude`, sign in, and the next capture retries.
- **The session was excluded.** Check your four exclusion files, and look for a `.nocapture` file in the project folder or above it.
- **The session is still open.** An open session gets its Episode after 15 minutes idle.
- **A bad session rule.** A rule in `session-exclude-patterns.txt` that .NET and Python do not read the same way makes every session skipped until the file is fixed.

## A pass did not run

:::steps
1. **Read the run record.** `<vault>\.claude-runs\last-run.txt` has one line per run, newest last, with its state: `OK`, a failure, `BUSY`, `BUDGET`, `STOPPED` or `DIED`.
2. **Read the day's pass log**, `<vault>\.claude-runs\pass-<date>.log`: what was due, each stage, the lock.
3. **Check the session-start warnings.** They appear only once the last good nightly is more than 30 hours old, or when a stage died, gave up for today or ran out of time. See [Session-start warnings](the-passes.md#session-start-warnings).
:::

The reasons you may find:

| Reason | What to do |
|---|---|
| a pass is running since a given time | wait, or stop it with `run-pass.ps1 -Stop` |
| next try at a given time | a stage failed; it is tried again 60 minutes after the failure at the earliest |
| given up for today | 2 failed attempts today; read `pass-<date>.log` |
| the 2-hour limit | the stage runs at the next trigger |
| a session your rules bar, or a session open in the vault | open a session in another folder |
| could not start a pass from this session (the hidden launch was refused) | start one by hand with `run-pass.ps1`; see [Scheduled passes](scheduled-passes.md) |
| stopped by you | see [Undo a stop for today](scheduled-passes.md#undo-a-stop-for-today) |

> [!NOTE]
> **No sign-in on disk.** The passes need `.credentials.json` in `%USERPROFILE%\.claude\` (or in `CLAUDE_CONFIG_DIR` when it is set). If you use only the desktop app, run `claude` once in a terminal to sign in. The nightly log says so when it is missing.

## Setup stopped

| Line | What to do |
|---|---|
| `STOP: Claude Code not found`, `uv not found` or `Git for Windows not found` | Install the tool, open a new terminal and run setup again. |
| `STOP: no Python 3.13 found` | Run `uv python install 3.13`, then setup again. |
| `STOP: settings.json points at the vault ...` | Leave out `-VaultPath` to keep the current vault, or add `-NewVault` to switch. |
| `STOP: no settings file at ...` | Start `claude` once, get past the theme screen, close it, and run setup again. |

## The plugin seems to run old code

If recall or the health pass seems to run old code, check that `known_marketplaces.json` lists `meridian-memory` with `"source": "directory"`, and that the folder exists and holds `hooks\obsidian-recall.py` and `scripts\vault_health.py`. If `claude plugin list` does not show `meridian-memory@meridian-memory`, run setup again with `-ReinstallPlugin`.

## An ingest was refused

The dry run lists each reason as an `apply would refuse:` line. The usual ones: uncommitted changes in the vault, `/Sources/Library/` missing from `.gitignore`, an API-key variable set, or a pass running. See [Ingest outside material](ingest.md#before-you-start).

## Still stuck?

Open an issue at [github.com/cinemesh/meridian/issues](https://github.com/cinemesh/meridian/issues) with your Windows version, your Claude Code version and the output of `setup.ps1 -DryRun` with the paths removed. Never paste transcripts, notes or Episodes.

## Next steps

:::cards
- [FAQ and known limits](faq.md) | Short answers to common questions.
- [Scheduled passes](scheduled-passes.md) | Logs, stopping and starting a pass.
:::
