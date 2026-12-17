# Installing Meridian: steps for an agent

You are an agent asked to install Meridian for the person you work with. Follow these steps in order.
The person's own guide is [docs/install.md](docs/install.md); read it when a step here is unclear.

## Rules

- Windows only. On macOS or Linux, stop and say that Meridian 0.2 does not support that system.
- Do not set, ask for or use an API key. Meridian's calls are billed the way Claude Code is signed in,
  and it removes only three API variables from the sessions it starts. If `ANTHROPIC_API_KEY`, an
  `apiKeyHelper`, or a `CLAUDE_CODE_USE_BEDROCK`, `_VERTEX` or `_FOUNDRY` switch is set in their
  environment or Claude Code settings, tell them; do not remove it yourself. The check is in
  [docs/capture-and-privacy.md](docs/capture-and-privacy.md#model-calls-and-your-subscription).
- Do not edit `%USERPROFILE%\.claude\settings.json` by hand. Setup edits it and backs it up first.
- Ask before you choose a vault folder, and before `-NewVault` or `-RemoveOldPlugin`: each changes
  where their notes go or what is installed.
- Run setup with `-DryRun` first, and show the person its output before the real run.
- Do not create or edit the exclusion files or `config.json` unless the person asks: they are theirs.

## Steps

1. **Check the tools.** Each line must succeed.

   ```powershell
   claude --version
   git --version
   uv --version
   uv python find --system 3.13
   Test-Path "$(if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { "$env:USERPROFILE\.claude" })\settings.json"
   ```

   For a missing tool, give the person the line from
   [docs/install.md](docs/install.md#before-you-start) and wait. A tool installed just now is on `PATH`
   only in a new terminal, so a session opened before the install may still not find it. If the person has
   only the Claude desktop app, `claude --version` fails: they need the command line too. If
   `settings.json` is missing, ask them to start `claude` once, get past the theme screen and close it;
   `claude --version` and `claude -p` do not create the file.

2. **Ask for the vault folder.** An existing folder is used as it is; a missing one is created. If their
   settings already name a vault, setup keeps it unless told otherwise.

3. **Clone at the release tag.**

   ```powershell
   git clone --branch v0.2.0 -c advice.detachedHead=false https://github.com/cinemesh/meridian.git $env:USERPROFILE\meridian
   ```

   The clone must stay where it is afterwards: Claude Code loads the plugin from it.

4. **Dry run.**

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath <folder> -DryRun
   ```

   Show the output. If a line starts with `STOP:`, follow the `fix:` line under it, then repeat this
   step.

5. **Install,** once the person agrees.

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath <folder>
   ```

6. **Check.**

   ```powershell
   claude plugin list
   ```

   `meridian-memory@meridian-memory` must be listed. Ask the person to open a new Claude Code session
   and run `/meridian-memory:world`; it answers with a short status of the vault.

7. **Report** to the person: the vault folder, the backup of `settings.json` that setup named, that
   their sessions are now recorded in the vault's `Sources/Episodes/`, and that the first session outside
   the vault starts the vault passes in the background, which uses their Claude Code usage. Point them to
   [docs/capture-and-privacy.md](docs/capture-and-privacy.md) for keeping projects or sessions out.

## If something fails

- Setup stops with `STOP:` and a `fix:` line: do what the fix says, or tell the person.
- `claude plugin list` does not show the plugin: run setup again with `-ReinstallPlugin`.
- To undo: run setup with `-Uninstall`, then `claude plugin uninstall meridian-memory@meridian-memory`
  and `claude plugin marketplace remove meridian-memory`. The vault is never deleted.
