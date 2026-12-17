---
title: Contributing
description: Set up the repository, run the same checks CI runs, and follow the rules the code relies on.
---

This page tells you how to set up, what to run before you open a pull request, and the few rules the code relies on. For a security problem, do not open an issue: use the private route on [Security](security.md#report-a-vulnerability).

## Set up

You need:

- Python 3.13 and uv;
- Ruff, for example through `uvx ruff`;
- Windows PowerShell 5.1, only for the tests under `windows/`;
- Git.

```bash
git clone https://github.com/cinemesh/meridian.git
cd meridian
uv run pytest -q
```

`uv run` builds the environment from `pyproject.toml` and `uv.lock` the first time, `mcp` (held below 2) included. The tests need no Claude account and no API key: where a test starts Claude, it starts a fake `claude`.

## Run the checks

Run these before you open a pull request. CI runs the same commands, on Windows for the tests.

:::tabs
@tab Python and lint
```bash
uv run pytest -q
uvx ruff check .
```

@tab Windows layer
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows/tests/run-all.ps1
```
:::

- `ruff check .` uses the rule set in `pyproject.toml`.
- `windows/tests/run-all.ps1` runs the capture suite and then the rest of the Windows layer. It runs only on Windows. If you work on another system, say in the pull request that you could not run it, and CI will.
- Tests never run setup against your real profile. They use scratch folders. Keep it that way.
- What a slash command does is checked by hand: run it against a test vault and read the notes it wrote.

## Rules the code relies on

- **Folder names come from the layout modules.** `scripts/vault_layout.py`, `windows/layout.ps1` and `integrations/obsidian-mcp-server/vault_layout.py` hold the names, and `tests/test_layout_parity.py` fails when the three differ. Never write a folder name as a string literal in code or in a prompt.
- **Settings go through the env module.** `scripts/meridian_env.py` knows every setting under its `MERIDIAN_MEM_` name and still reads the older names. Add a new setting there; `tests/test_env.py` fails on a name it does not know.
- **ASCII punctuation.** Plain hyphens and straight quotes in source, docs, commands and commit messages.
- **Synthetic fixtures only.** Everything under `tests/fixtures/` and `windows/capture/tests/fixtures/` is made up. The second folder is stored byte for byte because tests hash its files; do not let an editor re-save them.
- **Standard library where the code says so.** The note-check hook starts with no packages and imports `scripts/meridian_env.py`, `scripts/unspaced_text.py`, `scripts/vault_layout.py` and `scripts/vault_scan.py`, so all five use the standard library only. The MCP server adds `mcp`, plus the optional `embed` extra, and nothing else.
- **Vault output is for agents.** Notes the plugin writes follow the [note format](note-format.md).

## Issues and pull requests

- **Never paste private text.** No session transcripts, vault notes, Episode files or personal paths in an issue, a pull request or a log you attach. Describe what happens, or reproduce it with a small invented vault.
- **Give the context.** A bug report is easier to act on with your operating system, your Claude Code version and the output of `windows/setup.ps1 -DryRun`, with the paths removed.
- **One change per pull request.** Say what it changes and how you checked it.
- **Imperative commit messages**: "Skip empty sessions", not "Skipped" or "Skips".
- **Changelog.** If you change behaviour a user can see, add a line to `CHANGELOG.md` under the next version.

## Licence

By contributing you agree that your work is released under the MIT licence that covers the project.

## Next steps

:::cards
- [Architecture](architecture.md) | How the parts fit before you change one.
- [Docs for agents](docs-for-agents.md) | The files an agent reads to work on Meridian.
:::
