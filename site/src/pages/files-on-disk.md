---
title: Files on disk
description: Every folder and file Meridian reads or writes, outside the vault and inside it.
---

This page lists where Meridian keeps things. Paths use the default locations; settings that move them are noted.

## Outside the vault

| Folder | Holds | Moved by |
|---|---|---|
| Your clone, by default `%USERPROFILE%\meridian` | the plugin itself; Claude Code loads it in place | where you cloned it |
| The runner folder, `%USERPROFILE%\.claude\meridian-memory\` | copies of the hook and pass scripts, and your `config.json` | setup's `-Target` |
| The capture folder | the ledger, the capture run log `runs.jsonl`, your four exclusion files | `MERIDIAN_MEM_CAPTURE_HOME` |
| `%LOCALAPPDATA%\meridian-memory\index` | the optional search index, one SQLite file per vault | `MERIDIAN_MEM_INDEX_DIR` |
| `%LOCALAPPDATA%\meridian-memory\models` | the optional embedding model | `MERIDIAN_MEM_MODEL_DIR` |
| `~/.config/meridian-memory/` | the optional config file `.env` | `MERIDIAN_MEM_ENV_FILE` |
| `%USERPROFILE%\.claude\projects\` (under `CLAUDE_CONFIG_DIR` when it is set) | Claude Code's own transcripts, which capture reads and never changes | `MERIDIAN_MEM_CAPTURE_PROJECTS` |
| `%USERPROFILE%\.claude\settings.json` (in `CLAUDE_CONFIG_DIR` when it is set) | the hooks and `env` values setup writes, and its `settings.json.bak-*` copies | setup's `-SettingsPath` |

## The capture folder

The capture folder is `MERIDIAN_MEM_CAPTURE_HOME` when that is set in the process environment. Otherwise it is whichever of these holds a `ledger` folder, the first one first:

1. `%USERPROFILE%\.claude\meridian-memory\capture`
2. `%USERPROFILE%\.claude\brain-capture`

With neither, it is the second one if that folder exists, so an install from before the rename keeps its ledger, else the first. Nothing is moved between them.

## Inside the vault

| Path | Holds | Written by |
|---|---|---|
| `Sources/Episodes/<YYYY-MM-DD>-<id8>.md` | the word-for-word record of each session | capture only |
| `Sources/inbox/` | session extracts and deposits waiting for the next nightly or morning pass | the extract; sessions adding a deposit |
| `Sources/Sessions/` | absorbed deposits | the runner only |
| `Sources/Library/<domain>/` | fetched copies of outside material | ingest only |
| `Projects/`, `Knowledge/` | your curated notes | you, the passes, the commands |
| `Tasks/Human/` | what waits on you | you, and agents adding a waiting item |
| `Journal/` | dated pages, the dev logs and the pass reports | the passes and the commands |
| `Tasks/Agent to-dos.md` | the generated to-do page | the generator only |
| `log.md` | one line per operation | every writer |
| `_system/` | Bases views, templates, schemas | setup and vault-init |
| `.claude-runs/` | run logs, recall logs, the no-repeat memory, pass state | the passes, recall, ingest |

The rooms are described on [The vault](the-vault.md).

## In the run folder

All in `<vault>\.claude-runs\`:

| File | Holds |
|---|---|
| `last-run.txt` | the runner's record of every run, one line each |
| `pass-<date>.log` | each pass: what was due, each stage, the lock, keep-awake |
| `scheduled-<mode>-<date>.log` | each stage's run |
| `pass.json` | present while a pass runs |
| `recall-<date>.jsonl` | one line per prompt recall saw |
| `recall-seen` | the no-repeat memory, one file per session, kept 7 days |

## Next steps

:::cards
- [Privacy](privacy.md) | What in these folders leaves your machine.
- [Update and remove](update-and-remove.md#what-stays-behind-on-purpose) | What stays after you remove Meridian.
:::
