# Contributing to Meridian

Thanks for looking. This page says how to set up, what to run before you open a pull request, and the few rules the
code relies on. For a security problem, do not open an issue: use the private route in [SECURITY.md](../SECURITY.md).
Everyone taking part follows the [code of conduct](../CODE_OF_CONDUCT.md).

## Set up

You need:

- Python 3.13 and [uv](https://docs.astral.sh/uv/);
- [Ruff](https://docs.astral.sh/ruff/), for example through `uvx ruff`;
- Windows PowerShell 5.1, only for the tests under `windows/`;
- Git.

```bash
git clone https://github.com/cinemesh/meridian.git
cd meridian
uv run pytest -q
```

`uv run` builds the environment from `pyproject.toml` and `uv.lock` the first time, `mcp` (held below 2)
included. The tests need no Claude account and no API key: where a test starts Claude, it starts a fake `claude`.

## Run the tests

Run these before you open a pull request. CI runs the same commands on Windows, the one system Meridian 0.2
supports.

```bash
uv run pytest -q
uvx ruff check .
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows/tests/run-all.ps1
```

- `ruff check .` uses the rule set in `pyproject.toml`; that file is the source of truth.
- `windows/tests/run-all.ps1` runs the capture suite (`windows/capture/tests/run-all.ps1`) and then the rest of
  the Windows layer. It runs only on Windows. If you work on another system, say in the pull request that you
  could not run it, and CI will.
- Tests never run setup against your real profile. They use scratch folders. Keep it that way.
- What a slash command does is checked by hand: run it against a test vault and read the notes it wrote.

## Rules the code relies on

- **Folder names come from the layout modules.** The vault's folder names live in `scripts/vault_layout.py`,
  `windows/layout.ps1` and `integrations/obsidian-mcp-server/vault_layout.py`, and `tests/test_layout_parity.py`
  fails when the three differ. Take a name from a module; do not write a folder name as a string literal in code
  or in a prompt.
- **Settings go through the env module.** `scripts/meridian_env.py` knows every setting under its
  `MERIDIAN_MEM_` name and still reads the older names. Add a new setting there; `tests/test_env.py` fails on a
  name it does not know.
- **ASCII punctuation.** Use plain hyphens and straight quotes in source, docs, commands and commit messages.
  Arrows, box-drawing characters and currency symbols are fine.
- **Synthetic fixtures only.** Everything under `tests/fixtures/` and `windows/capture/tests/fixtures/` is made
  up. The second folder is stored byte for byte (see `.gitattributes`) because tests hash its files; do not let
  an editor re-save them.
- **No program from the vault.** Windows and uv look in the current folder first, and that is often the vault. A
  script that itself starts programs calls `pin_program_search` (`scripts/program_search.py`) first; PowerShell gets
  it by loading `brain-capture.ps1`; a shipped `uv run --no-project` passes `--directory`. A new one goes on the list
  in `tests/test_program_search.py`, which fails until it does.
- **Standard library where the code says so.** The note-check hook starts under `uv run --no-project` with no
  packages and imports `scripts/meridian_env.py`, `scripts/unspaced_text.py`, `scripts/vault_layout.py` and
  `scripts/vault_scan.py`, so all five use the standard library only. The MCP server adds `mcp` (plus the optional
  `embed` extra) and nothing else.
- **Vault output is for agents.** Notes the plugin writes follow `references/ai-first-rules.md`.

## Issues and pull requests

- Do not paste session transcripts, vault notes, Episode files or personal paths into an issue, a pull request or
  a log you attach. They hold private text. Describe what happens, or reproduce it with a small invented vault.
- A bug report is easier to act on with your operating system, your Claude Code version and the output of
  `windows/setup.ps1 -DryRun` (remove the paths in it first).
- Keep a pull request to one change. Say what it changes and how you checked it.
- Write commit messages in the imperative: "Skip empty sessions", not "Skipped" or "Skips".
- If you change behaviour a user can see, add a line to [CHANGELOG.md](../CHANGELOG.md) under the next version.

## Licence

By contributing you agree that your work is released under the [MIT licence](../LICENSE) that covers the project.
