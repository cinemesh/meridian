---
title: Windows scripts
description: The PowerShell and Python scripts under windows\, what each one does, and the switches you may run by hand.
---

Everything Meridian does on Windows runs from the `windows\` folder of your clone. Setup copies the scripts the hooks and passes need into the runner folder, `%USERPROFILE%\.claude\meridian-memory\`, so those copies change only when setup runs again.

## The scripts

| Script | Copied to the runner folder | Does |
|---|---|---|
| `setup.ps1` | no | Installs, updates and removes Meridian. See [Setup switches](setup-switches.md). |
| `capture\install.ps1` | no | Adds or removes the two capture hooks and seeds the ledger; setup runs it. |
| `capture\brain-capture.ps1` | yes | Capture: Episodes, the extract, the catch-up sweep, the due check, and backfill. |
| `capture\prompt.md` | yes | The extract's prompt. |
| `scheduled\run-pass.ps1` | yes | One pass: every due stage in order, under the vault's lock. |
| `scheduled\run-agent.ps1` | yes | One stage, run headless against the vault. |
| `scheduled\plugin-root.ps1` | yes | Finds the plugin's folder for `run-agent.ps1`. |
| `recall-shim.py` | yes | The recall hook's fixed entry point. |
| `layout.ps1` | yes | The vault's folder names, in one place. |
| `tasks\tasks-tidy.ps1`, `tasks\tasks-lib.ps1` | yes | Archives finished and stale to-dos. |
| `migrate-layout.ps1` | no | Moves a vault from an older layout. Run it with Claude Code and Obsidian closed. |

## run-pass

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\run-pass.ps1" -Vault <vault> [-Stop]
```

| Switch | Does |
|---|---|
| `-Vault <folder>` | The vault. Default: the vault path setting. |
| `-Trigger <text>` | A label for the log, `manual` by default. The hooks set their own. |
| `-Stop` | Stops the pass running on this vault. |
| `-Isolated` | For benchmarks: each stage runs on a throwaway vault that is never pushed. |

| Exit | Means |
|---|---|
| `0` | Done, or nothing to do: another pass holds the lock, or `-Stop` found nothing running |
| `1` | `-Stop` killed the pass, but the lock is still held |
| `2` | The vault is missing, or it is refused |
| `3` | `-Stop` found the lock held by something that is not a pass, and killed nothing |

## run-agent

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\run-agent.ps1" -Mode <stage> -Vault <vault> [-DryRun]
```

| Switch | Does |
|---|---|
| `-Mode` | Required: `morning`, `nightly`, `weekly` or `health`. |
| `-Vault <folder>` | The vault. |
| `-DryRun` | Runs everything up to the agent launch (header, checks, lock, health scan, to-do tidy in its own dry-run mode), then exits 0 as `DRYRUN`. Writes nothing in the vault but the run log. |
| `-BudgetSec <n>` | What is left of the pass's 2-hour limit; `run-pass.ps1` sets it. |
| `-Isolated`, `-Today`, `-PluginRoot` | For benchmark harnesses: a throwaway vault that is never pushed, a replayed day, and the plugin folder to use. |

Run by hand, it waits up to 25 minutes for the vault's lock, then stops as `BUSY`. Every failure exits non-zero.

## brain-capture

The capture hooks run this script; you run it by hand only to backfill. See [Backfill old sessions](backfill.md).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\brain-capture.ps1" -Backfill -Vault <vault> -LedgerDir <folder> [-DryRun]
```

## Which plugin folder runs

Claude Code loads a plugin from a folder marketplace in place, while its install record can keep a path to an old cache. The recall shim and `plugin-root.ps1` therefore look for `meridian-memory@meridian-memory` first, then for the id the plugin had before the rename. For each they try the marketplace folder before the install path. Both read Claude Code's JSON files and never run `claude`. So a new checkout in your clone reaches recall at once.

## Next steps

:::cards
- [Hooks](hooks.md) | Which event runs which script.
- [Scheduled passes](scheduled-passes.md) | Stopping, starting and reading logs.
:::
