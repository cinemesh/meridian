---
title: Hooks
description: The five hooks Meridian runs, which event fires each one, where each is installed and what it may change.
---

Meridian does its quiet work through Claude Code hooks. Two come with the plugin. Setup writes the other three into your `settings.json`. None of them calls a model.

## At a glance

| Hook | Event | Installed by | Does |
|---|---|---|---|
| Session loader | `SessionStart` | the plugin, `hooks/hooks.json` | Tells the session where the plugin is and, in the vault, hands over the vault's rules |
| Note check | `PostToolUse` on `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `create_file` | the plugin, `hooks/hooks.json` | Reports format problems in a note Claude just wrote |
| Recall | `UserPromptSubmit` | setup, in `settings.json` | Adds a few lines from the vault before your prompt |
| Capture, session start | `SessionStart` | the capture installer, in `settings.json` | Catches up on sessions, warns, and starts a due pass |
| Capture, session end | `SessionEnd` | the capture installer, in `settings.json` | Writes the session's Episode and starts its extract |

## The session loader

`hooks/load_vault_context.sh` finds a Python that runs (it tries `python3`, `python`, `py -3`, then `uv run --no-project python`) and hands it `hooks/load_vault_context.py`. With none, it prints one notice line.

The block it gives the session:

- **always** one line naming the plugin's folder, so commands can find its scripts;
- **when the session's working folder is the vault or inside it**, a vault header with the root and the main folders, the vault's `_CLAUDE.md` in full or a pointer to it, and one line for each room that has a summary.

The block never exceeds 9,500 bytes. When it would, the room lines go first, then `_CLAUDE.md` turns into a pointer. Any failure prints the plugin line alone. It always exits 0.

> [!NOTE]
> **After a compaction.** When the session has just been compacted, the loader first runs capture once for this session, so its Episode is written up to that point. When exactly one Episode file carries the session's id, the block gains a line naming it, so Claude can read back what the summary dropped.

## The note check

`hooks/validate_note.py` runs after each file write, through `uv run --no-project --python 3.13`, with a 10-second limit. When the file is a Markdown note inside the vault, it holds the text against rules R1 to R7 and hands back one short message with a fix per line.

- **The write always stands.** It never edits or reverts the file, writes nothing and opens no network.
- **It passes over** the root pages (`_CLAUDE.md`, `index.md`, `Home.md`, `log.md`), the generated to-do page, `_system/`, `Archive/Logs/`, folders no tool reads, and notes over 2,000,000 bytes.
- **In the raw layer** it reports only R7: agents do not write there.
- **Skip a rule** with `MERIDIAN_MEM_SKIP_CHECKS`, for example `R4,R6`.

See [Note format](note-format.md) for each rule.

## Recall

Setup adds one `UserPromptSubmit` hook that runs `recall-shim.py` from the runner folder with the Python 3.13 that `uv python find --system 3.13` names. The shim finds the plugin in your clone and runs `hooks/obsidian-recall.py`. Any problem exits 0 with no output, so a broken recall never blocks a prompt. The recall hook keeps its place among your other `UserPromptSubmit` hooks.

How it chooses what to add is on [Recall](recall.md).

## Capture

`capture\install.ps1` adds a `SessionStart` and a `SessionEnd` hook, each running `brain-capture.ps1` from the runner folder with a 30-second limit. Their work happens in the background, so the session does not wait.

- **At session end**, capture writes the session's Episode and starts its extract.
- **At session start**, it catches up on sessions left idle, prints a warning line when something went wrong, and starts a pass when one is due.

See [Episodes and capture](episodes-and-capture.md) and [The passes](the-passes.md).

## Next steps

:::cards
- [Windows scripts](windows-scripts.md) | The scripts these hooks run.
- [Setup switches](setup-switches.md) | How setup installs and removes them.
:::
