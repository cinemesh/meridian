---
title: Setup switches and what setup changes
description: Every switch windows\setup.ps1 declares, its default, and what a run writes.
---

`windows\setup.ps1` installs and removes everything. It runs from your clone and needs no administrator rights. A switch it does not know stops it. Running it again is safe: a second run changes only what differs.

## Run it

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 [switches]
```

## Every switch

| Switch | Default | What it does |
|---|---|---|
| `-VaultPath <folder>` | the vault `settings.json` already names, else `%USERPROFILE%\Brain` | The vault folder. A missing folder is created with the standard layout; an existing one is left as it is. |
| `-NewVault` | off | Needed to create a vault at a new path while `settings.json` names another one. Without it, setup stops rather than move you to a second, empty vault. |
| `-Name <text>` | your Windows user name | The owner name a new vault's root files are written with. |
| `-SettingsPath <file>` | `settings.json` in `CLAUDE_CONFIG_DIR` when it is set, else `%USERPROFILE%\.claude\settings.json` | The Claude Code settings file to edit. |
| `-Target <folder>` | `%USERPROFILE%\.claude\meridian-memory` | The runner folder that gets copies of the hook and pass scripts. |
| `-SkipPlugin` | off | Leave the plugin alone; set up only the hooks, the runner folder and the vault. |
| `-ReinstallPlugin` | off | Install the plugin again even when the installed version equals the clone's. |
| `-DryRun` | off | Print each change setup would make, and change nothing. |
| `-RemoveOldPlugin` | off | Once `meridian-memory@meridian-memory` is installed, uninstall the plugin under its id [from before the rename](update-and-remove.md#before-the-rename) and remove that marketplace. |
| `-Uninstall` | off | Remove the hooks. See [Update and remove](update-and-remove.md#remove). |
| `-RemoveScheduledTasks` | off | Remove the four Windows scheduled tasks an [older install](update-and-remove.md#before-the-rename) registered, once the session-start hook that replaces them is in place, and only those that run the runner from `-Target` or the older runner folder beside it. |
| `-NoScheduledTasks` | off | Skip the check for those old scheduled tasks. |
| `-RegisterTasks` | off | Accepted for old scripts; does nothing. Meridian registers no scheduled task. |

## What a run does, in order

:::steps
1. **Checks the tools.** Claude Code, Git for Windows and uv. It stops with a `STOP:` line and the fix when one is missing.
2. **Installs the plugin.** It adds the clone as a marketplace and installs `meridian-memory@meridian-memory`, unless that version is installed already.
3. **Makes the vault**, when the folder is missing. In a git vault it adds `.claude-runs/` and the Episodes folders to `.gitignore` when git does not ignore them yet.
4. **Fills the runner folder** with copies of the recall shim, the folder-name file, the to-do tidy and the pass scripts.
5. **Edits `settings.json`**: the vault path, recall on and whole-word search in `env`, and the recall hook, which runs the Python 3.13 that `uv python find --system 3.13` names, directly, because it fires on every prompt.
6. **Runs the capture installer**, `capture\install.ps1`: the two capture hooks, `cleanupPeriodDays` 365 when unset, and on the first install a ledger that marks every existing transcript as read.
:::

## How it treats settings.json

- It writes the file only when something in it changes.
- It keeps every other key, with its order and spelling.
- It saves a `settings.json.bak-<tag>-<time>` copy first.
- An `env` entry that already exists under the name it had before the rename is updated under that name.
- `-DryRun` prints the `settings.json` lines it would remove and add, and changes nothing.

> [!TIP]
> **Send the dry run with a bug report.** The output of `setup.ps1 -DryRun` is the most useful thing to attach to an issue. Remove the paths in it first.

## Next steps

:::cards
- [Installation](installation.md) | The install, step by step.
- [Files on disk](files-on-disk.md) | Where everything setup writes ends up.
:::
