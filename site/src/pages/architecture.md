---
title: Architecture
description: Meridian's two halves, the plugin and the Windows layer, how data moves between them, and what runs when.
---

Meridian has two halves. The **plugin** is what Claude Code loads: commands, two hooks and an MCP server, all working while a session is open. The **Windows layer** is a set of PowerShell scripts that setup copies beside your Claude Code settings: they run when a session starts or ends, and in background passes. Everything Meridian keeps is a file on your disk.

## How data moves

{{diagram overview | The read path (recall and the search tools) only reads. The write path keeps the raw record, and only the passes turn it into curated notes.}}

- **Write path.** At session end, and on a catch-up sweep at the next start, capture writes the Episode with no model. Extract leaves items in the inbox. The nightly pass, when due, folds them (the morning pass folds those from earlier days) into `Projects/`, `Knowledge/` and `Journal/`, and writes `log.md` and the folder notes.
- **Read path.** Before each prompt, the recall hook searches the vault and adds at most 800 characters, or nothing. During a session, the MCP server `vault` searches, reads, browses and makes guarded writes.
- **Ingest.** A URL or a file goes to `Sources/Library/`, then a Sonnet extract and an Opus fold write `Knowledge/<Folder>/`. See [Ingest outside material](ingest.md).

## What runs when

| Moment | What runs | Model call |
|---|---|---|
| A session opens | the plugin's loader; capture's `SessionStart` hook, which starts a catch-up sweep and a pass if one is due, both detached | none in the hooks; the sweep: Sonnet, up to 6 extract pieces; a due pass: per stage |
| A session is compacted | the loader asks capture to bring the Episode up to date and names it | none |
| Each prompt | recall | none |
| Claude writes a file | the note check on that file | none |
| Claude uses a vault tool | the MCP server; every write goes through the guard | none |
| A session ends | the capture worker: the Episode, then the extract | Sonnet, per piece |
| A pass is due | `run-pass.ps1`: nightly, morning, weekly or health, one at a time, two hours at most | per stage |
| Inside the nightly pass | the to-do tidy, the agents' to-do page, folder notes, then a commit in a git vault | Sonnet, per changed folder |
| You ingest a source | fetch, extract, fold, check | Sonnet, Opus |

## The plugin

| File | What it is |
|---|---|
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | The plugin and its one-plugin marketplace, both named `meridian-memory` |
| `commands/*.md` | The slash commands, one file each |
| `hooks/hooks.json` | Wires the plugin's two hooks |
| `hooks/load_vault_context.py` | The session loader |
| `hooks/validate_note.py` | The note check, after a file write |
| `hooks/obsidian-recall.py` | The recall hook. Setup wires it, not `hooks.json` |
| `integrations/obsidian-mcp-server/` | The MCP server `vault` and its search engine, index and redaction modules |
| `references/` | The note rules, the folder map, the note schemas and the Bases views |
| `SKILL.md` | The skill `meridian`: how an agent works with the vault |

## The Windows layer

| File | What it is |
|---|---|
| `windows/setup.ps1` | Installs and removes everything |
| `windows/capture/brain-capture.ps1` | Capture: Episodes, redaction, extract, your exclusion files, and starting a pass when one is due |
| `windows/capture/prompt.md` | The extract prompt |
| `windows/recall-shim.py` | The fixed path the recall hook runs from; finds the installed plugin each time |
| `windows/scheduled/run-pass.ps1` | Runs the passes that are due, one at a time, under a lock and a time limit |
| `windows/scheduled/run-agent.ps1` | One pass: the inbox snapshot, the headless session, then moving absorbed files and the commit |
| `windows/tasks/tasks-tidy.ps1` | Archives finished and stale to-do files, inside a pass |
| `windows/layout.ps1` | The folder names, for PowerShell |

The full list is on [Windows scripts](windows-scripts.md).

> [!NOTE]
> **Why recall and capture are wired by setup.** Setup writes them into `settings.json` pointing at fixed copies in the runner folder. A plugin update can then never leave a hook pointing at a folder that is gone.

## Model calls

Every model call is a `claude -p` child process, so it runs on your Claude subscription. There are three kinds:

- **Capture's extract** runs with no tools, no slash commands, an empty MCP config, every hook off and the API-key variables removed.
- **The passes** run a headless session over the vault with permission prompts off and only the tools `Read`, `Write`, `Edit`, `Glob` and `Grep`. The runner removes the API-key variables first.
- **Ingest and folder notes** go through one launcher, `scripts/ingest/launch.py`.

:::details What the launcher enforces
- It starts each configuration with fixed flags (`--restricted`, `--permission-mode dontAsk`, a settings file of its own, an empty MCP config, an explicit tool list, `--no-session-persistence`), and refuses an argument list that would bypass permissions.
- It refuses to start while `ANTHROPIC_API_KEY` or another non-subscription credential is set.
- It runs a probe session for each configuration and Claude Code version first, and starts real work only after a passing probe.
- It gives each run a fresh folder outside the vault and a minimal environment.

| Configuration | Model | Tools |
|---|---|---|
| `extract` | Sonnet | Read, Glob, Grep |
| `fold` | Opus | Read, Write, Edit, Glob, Grep, writing only in its own Knowledge folder |
| `folder-note` | Sonnet | none |
| `arm-A` to `arm-D` | Opus | Read, Glob, Grep, Skill; for benchmark runs only |
:::

## Next steps

:::cards
- [The vault](the-vault.md) | The folders Meridian writes and what each holds.
- [Files on disk](files-on-disk.md) | Every file Meridian owns, and where it lives.
:::
