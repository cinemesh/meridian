---
title: Install with an agent
description: Hand the install to Claude, and know which steps it should stop and ask you about.
---

You can ask a Claude Code session to install Meridian for you. The repository ships a page written for that agent, `INSTALL_FOR_AGENTS.md`. This page tells you what the agent will do, so you can follow along and answer its questions.

## Ask for it

Open a Claude Code session in any folder and say something like:

```text
Install Meridian for me. Follow INSTALL_FOR_AGENTS.md from github.com/cinemesh/meridian.
```

## The rules the agent follows

- **Windows only.** On macOS or Linux it stops and says that Meridian 0.2 does not support that system.
- **No API key.** It does not set, ask for or use one. If `ANTHROPIC_API_KEY`, an `apiKeyHelper`, or a `CLAUDE_CODE_USE_BEDROCK`, `_VERTEX` or `_FOUNDRY` switch is set, it tells you, and leaves the removal to you.
- **No hand edits to `settings.json`.** Setup edits it and backs it up first.
- **It asks before choosing.** It asks you for the vault folder, and before using `-NewVault` or `-RemoveOldPlugin`: each changes where your notes go or what is installed.
- **Dry run first.** It runs setup with `-DryRun` and shows you the output before the real run.
- **Your files stay yours.** It does not create or edit the exclusion files or `config.json` unless you ask.

## The steps

:::steps
1. **Check the tools.** Each line must succeed.

   ```powershell
   claude --version
   git --version
   uv --version
   uv python find --system 3.13
   Test-Path $(if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { "$env:USERPROFILE\.claude" })\settings.json
   ```

   For a missing tool, the agent gives you the install line from [Installation](installation.md#before-you-start) and waits. A tool installed just now is on `PATH` only in a new terminal, so a session opened before the install may still not find it. If you have only the Claude desktop app, `claude --version` fails: you need the command line too. If `settings.json` is missing, it asks you to start `claude` once, get past the theme screen and close it; `claude --version` and `claude -p` do not create the file.

2. **Ask for the vault folder.** An existing folder is used as it is; a missing one is created. If your settings already name a vault, setup keeps it unless told otherwise.

3. **Clone at the release tag.**

   ```powershell
   git clone --branch v0.2.0 -c advice.detachedHead=false https://github.com/cinemesh/meridian.git $env:USERPROFILE\meridian
   ```

4. **Dry run.** It shows you the output. A line that starts with `STOP:` has a `fix:` line under it; the agent follows it and repeats the dry run.

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath <folder> -DryRun
   ```

5. **Install,** once you agree.

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath <folder>
   ```

6. **Check.** `claude plugin list` must show `meridian-memory@meridian-memory`. It then asks you to open a new session and run `/meridian-memory:world`.

7. **Report.** It tells you the vault folder, the backup of `settings.json` that setup named, that your sessions are now recorded in the vault's `Sources/Episodes/`, and that the first session outside the vault starts the vault passes in the background, which uses your Claude Code usage.
:::

## If something fails

- **Setup stops with `STOP:` and a `fix:` line.** The agent does what the fix says, or tells you.
- **`claude plugin list` does not show the plugin.** It runs setup again with `-ReinstallPlugin`.
- **You want it undone.** It runs setup with `-Uninstall`, then `claude plugin uninstall meridian-memory@meridian-memory` and `claude plugin marketplace remove meridian-memory`. The vault is never deleted.

## Next steps

:::cards
- [Quickstart](quickstart.md) | What to look for after the install.
- [Docs for agents](docs-for-agents.md) | The skill and the plain-text pages an agent can read.
:::
