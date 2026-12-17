---
title: Installation
description: Install Meridian on Windows with one PowerShell script, and see exactly what it changes.
---

By the end of this page you have the plugin installed, the recall and capture hooks in place, and a vault folder ready. Setup needs no administrator rights, and running it again is safe: a second run changes only what differs.

## Before you start

You need four things. Each has a one-line check.

- **Claude Code's command line**, signed in with a Claude subscription.
  Check: `claude --version`. Get it: `winget install Anthropic.ClaudeCode`, or `npm install -g @anthropic-ai/claude-code`. An npm install is found by its `claude.cmd`.
- **Git for Windows.**
  Check: `git --version`. Get it: `winget install --id Git.Git -e --scope user`.
- **uv.**
  Check: `uv --version`. Get it: `winget install --id=astral-sh.uv -e`.
- **Python 3.13**, through uv.
  Check: `uv python find --system 3.13`. Get it: `uv python install 3.13`.

After installing Claude Code, Git or uv, open a new terminal: one that was already open does not have the new `PATH`.

The Claude desktop app alone is not enough. Setup can find the copy of Claude Code inside it, but the app does not put `claude` on `PATH`, which the check above and the removal steps use, and the vault passes need the sign-in the command line keeps on disk. Install the command line beside the app and sign in there once.

Start `claude` once before setup and get past the theme screen, so that its `settings.json` exists: in `%USERPROFILE%\.claude\`, or in the folder `CLAUDE_CONFIG_DIR` names when you set it. `claude --version`, `claude plugin list` and `claude -p` do not create it. Setup checks for the file and for each tool above (not for the sign-in) before it changes anything, and stops with a `STOP:` line when one is missing.

> [!NOTE]
> **Ingesting YouTube videos?** Only then do you also need `yt-dlp` 2026.10.26 or later on `PATH`. Check with `yt-dlp --version`; get it with `winget install yt-dlp.yt-dlp`.

> [!WARNING]
> **Keep API keys out of Claude Code's settings.** Meridian's model calls are billed the way Claude Code is signed in. It removes the API-key variables from the process environment of the sessions it starts, but an API key, an `apiKeyHelper` or a cloud-provider switch in Claude Code's settings still applies to capture and the passes. See [Cost and your subscription](cost.md#check-how-your-calls-are-billed).

## Install

:::steps
1. **Clone the repository at the release tag.**

   ```powershell
   git clone --branch v0.2.0 -c advice.detachedHead=false https://github.com/cinemesh/meridian.git $env:USERPROFILE\meridian
   ```

2. **See what setup would do.** Add `-DryRun`: each change is printed as a `would ...` line and nothing is changed.

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath $env:USERPROFILE\Notes -DryRun
   ```

3. **Run setup.**

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath $env:USERPROFILE\Notes
   ```

   Setup prints a line per step. When something is missing it stops with a `STOP:` line and a `fix:` line.

4. **Open a new Claude Code session** and run `/meridian-memory:world`. It answers with a short status of the vault.

   `--branch` in step 1 checks out the release tag, and the `-c` setting keeps git from printing its long note about a detached HEAD, here and when you update. The first session you open outside the vault also starts the vault passes in the background: on a new vault none has run yet, so all four (nightly, morning, weekly, health) are due and run one after another. They use your Claude Code usage like any other session; see [Cost](cost.md).
:::

> [!WARNING]
> **Keep the clone where it is.** The clone is the plugin's marketplace, and Claude Code loads the plugin from it. Moving or deleting the folder breaks the install.

Leave out `-VaultPath` and setup uses the vault `settings.json` already names, or else `%USERPROFILE%\Brain`. Every switch is on [Setup switches](setup-switches.md).

## If you set CLAUDE_CONFIG_DIR

With `CLAUDE_CONFIG_DIR` set, Claude Code keeps its `settings.json`, plugins, transcripts and sign-in in that folder instead of `%USERPROFILE%\.claude`, and Meridian reads and writes them there too. Run setup in a terminal where the variable has the value your Claude Code uses: the `claude plugin install` it runs follows the same variable, and setup prints the `settings:` file it edits. The capture and passes that the hooks start in the background get the folder on their command line. Meridian's own runner and capture folders stay under `%USERPROFILE%\.claude\meridian-memory\`.

## What setup changes

On your machine, and nowhere else:

1. **The plugin.** Your clone is added as a plugin marketplace, and `meridian-memory@meridian-memory` is installed from it, unless that version is already installed.
2. **The vault.** A missing folder is created with the rooms, Bases views, templates, note schemas and the root files `Home.md`, `_CLAUDE.md`, `index.md` and `log.md`. The notes of an existing vault are not touched.
3. **The vault's `.gitignore`**, only when the vault is a git repository: a line for `.claude-runs/` (run logs) and for `/Sources/Episodes/` (Episodes stay local), and the older `/Episodes/`, for each that git does not ignore yet. A vault setup creates is not a git repository. If you make the vault one later, run setup again so the lines are added: until then capture writes no Episodes.
4. **The runner folder**, `%USERPROFILE%\.claude\meridian-memory\`: copies of the recall shim, the folder-name file, the to-do tidy scripts and the pass scripts. The capture installer adds the capture script and its prompt.
5. **`settings.json`** (the one in `CLAUDE_CONFIG_DIR` when that is set; setup prints the `settings:` file it edits), after saving a copy beside it named `settings.json.bak-<tag>-<time>`:
   - a `UserPromptSubmit` hook that runs the recall shim with Python 3.13;
   - `SessionStart` and `SessionEnd` hooks that run the capture script;
   - `env` entries for the vault path, recall switched on and whole-word search;
   - `cleanupPeriodDays` set to 365 when you have not set it, because capture reads Claude Code's transcripts and Claude Code deletes them after 30 days by default;
   - an old background-agent entry removed, since it would duplicate capture.
6. **The capture ledger.** On the first install every existing transcript is marked as read up to its current size, so capture starts with new work only.

Setup writes `settings.json` only when something in it changes, and keeps every other key with its order and spelling. It registers no scheduled task.

:::details What the plugin itself adds
While a session is open, the plugin adds:

- a `SessionStart` hook that tells Claude where the plugin lives and, inside the vault, loads the vault's rules;
- a `PostToolUse` hook that checks notes written in the vault;
- the MCP server `vault`.

See [Hooks](hooks.md) for when each one runs.
:::

:::details If setup stops
| Line | What to do |
|---|---|
| `STOP: Claude Code not found`, `uv not found` or `Git for Windows not found` | Install the tool from the table above, open a new terminal and run setup again. |
| `STOP: no Python 3.13 found` | Run `uv python install 3.13`, then setup again. |
| `STOP: settings.json points at the vault ...` | You named another vault than the one in use. Leave out `-VaultPath` to keep the current one, or add `-NewVault` to switch. |
| `STOP: no settings file at ...` | Start `claude` once, get past the theme screen, close it, and run setup again. |

More symptoms are on [Troubleshooting](troubleshooting.md).
:::

## Beside other plugins

Other projects, plugins among them, are also called Meridian. This one uses its own identifier everywhere, so it can be installed next to them:

| Where | Name |
|---|---|
| Plugin and marketplace | `meridian-memory@meridian-memory` |
| Slash commands | `/meridian-memory:<name>`, for example `/meridian-memory:find` |
| MCP tools | `mcp__plugin_meridian-memory_vault__<tool>` |
| Settings | names that start with `MERIDIAN_MEM_` |
| Folders | `meridian-memory` under `%USERPROFILE%\.claude\`, `%LOCALAPPDATA%\` and `~/.config/` |

> [!NOTE]
> **One memory plugin at a time.** Another memory plugin that also adds recall or capture hooks would write to Claude's context on each prompt as well. Run one at a time.

## Next steps

:::cards
- [Quickstart](quickstart.md) | Open a session, find your first Episode and see recall work.
- [Keep things out](exclusions.md) | Exclude projects, sessions or notes before you start real work.
:::
