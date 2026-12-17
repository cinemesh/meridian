---
title: Configuration
description: Where a setting is read from, the config file, and the other files you can write.
---

Meridian needs no settings beyond the ones setup writes. Everything on this page is optional. The settings themselves, with their defaults, are on [All settings](settings.md).

## Where a setting is read from

Each setting has a Meridian name, starting `MERIDIAN_MEM_`, and the name it had before the rename, which is still read. For one setting, the first value that is not blank wins, in this order:

1. the process environment, under the Meridian name;
2. the process environment, under the old name;
3. the config file, under the Meridian name;
4. the config file, under the old name;
5. the built-in default.

The process environment of a hook or of the MCP server includes the `env` block of Claude Code's `settings.json`, which is where setup writes its values. A value of only spaces counts as unset. The table of both names is `ENV_MAP` in `scripts/meridian_env.py`.

> [!WARNING]
> **Capture and the passes never read the config file.** The PowerShell side reads the process environment, in the same name order, and the protected-vault list also from your user environment. Set capture and pass settings in `settings.json`'s `env` block or in your user environment.

## Two ways to set a value

:::tabs
@tab settings.json env block
Read by the hooks, the MCP server, capture and the passes. This is where setup writes its values.

```json
{
  "env": {
    "MERIDIAN_MEM_RECALL_MAX_CHARS": "600",
    "MERIDIAN_MEM_INDEX": "1"
  }
}
```

@tab The config file
Read by the Python side only: recall, the MCP server and the scripts.

```ini
# ~/.config/meridian-memory/.env
MERIDIAN_MEM_RECALL_MAX_CHARS=600
MERIDIAN_MEM_INDEX=1
```
:::

## The config file

The config file is `.env` in the config folder, `~/.config/meridian-memory`.

On Windows `~` is `%USERPROFILE%`. Meridian never creates, renames or moves these folders. `MERIDIAN_MEM_ENV_FILE`, set in the process environment, names another file instead.

The file is read as data and never run. One `NAME=value` a line. Blank lines, `#` comments, an `export ` prefix, a UTF-8 BOM, CRLF line ends and one pair of matching quotes around a value are all accepted. A line without `=` is skipped.

## Other files you can write

These are yours: Meridian never ships or writes them.

| File | Where | What it controls |
|---|---|---|
| `session-exclude-patterns.txt` | the capture folder | Sessions that are never captured, recalled into or allowed to start a pass |
| `capture-exclude.txt` | the capture folder | Project folders and repositories that are never captured |
| `episode-exclude.txt` | the capture folder | Session ids that get no Episode |
| `recall-exclude.txt` | the capture folder | Notes and working folders that recall never adds from |
| `config.json` | the runner folder | `{"push": true}` lets the passes push the vault to its git `origin`; off when the file is missing or says anything else |

The four exclusion files are explained on [Keep sessions, projects and notes out](exclusions.md).

## Next steps

:::cards
- [All settings](settings.md) | Every setting, its default and what it does.
- [Files on disk](files-on-disk.md) | Where the capture and runner folders are.
:::
