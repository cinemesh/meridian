# CLAUDE.md

Guide for agents that change this repository. People read [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md); this file
holds the same rules in the form an agent needs. [AGENTS.md](AGENTS.md) points here.

Meridian (`meridian-memory`) is a Claude Code plugin. It keeps an Obsidian-style vault of markdown notes as memory
for your sessions: a recall hook, an MCP server for vault search and writes, scripts for vault health and setup, a
skill and a few slash commands, and a Windows layer for capture and scheduled passes.

If you are operating on a user's vault and not on this source, read the `_CLAUDE.md` inside that vault instead.

Rules for one machine go in `CLAUDE.local.md` beside this file, which git ignores. Read it when it is there; it adds
to these rules.

## Layout

- `commands/` - the slash commands, one `.md` each; `tests/test_command_names.py` checks every name and reference.
- `references/` - what more than one command needs: the rules for a vault note (`ai-first-rules.md`), the folder
  map and the page schemas.
- `hooks/` - `hooks.json` wires the session loader (`load_vault_context.*`) and the note check
  (`validate_note.py`). The recall hook, `obsidian-recall.py`, is not in `hooks.json`: the user-level shim
  `windows/recall-shim.py` runs it.
- `integrations/obsidian-mcp-server/` - the MCP server and its vault, navigation, search, index and redaction
  modules.
- `scripts/` - setup, health, scan, search, layout, migration and folder-note scripts, the env module, `eval/`
  (the recall replay) and `ingest/`.
- `windows/` - `setup.ps1`, `layout.ps1`, `recall-shim.py`, `capture/`, `scheduled/` and `tasks/`, with `tests/`.
- `tests/` - the Python tests. `tests/fixtures/` and `windows/capture/tests/fixtures/` hold invented data.
- `SKILL.md` - the plugin's skill; `.claude-plugin/` - the plugin and marketplace manifests.

`windows/setup.ps1` installs the plugin from the clone it runs from and points the marketplace there. A change under
`windows/` reaches the installed copies only when setup runs again.

## Run the tests

- Python: `uv run pytest -q`. `pyproject.toml` brings in `mcp` (below 2), which the MCP server tests import.
- Lint: `uvx ruff check .` (the rules are in `pyproject.toml`; that file is the source of truth).
- Windows layer and capture: `powershell -NoProfile -ExecutionPolicy Bypass -File windows/tests/run-all.ps1`. It
  runs `windows/capture/tests/run-all.ps1` first; run that file alone for capture only.
- A full Python run on Windows is slow, and can fail in bulk with `fork: Resource temporarily unavailable` when
  the machine is short of process slots. Run the files you touched first.
- Command behaviour is checked by hand: run the command against a test vault and read the notes it wrote.

## Rules

- **Folder names come from the layout modules.** The vault's folder names live in `scripts/vault_layout.py`,
  `windows/layout.ps1` and `integrations/obsidian-mcp-server/vault_layout.py`. `tests/test_layout_parity.py`
  fails when they differ. Code and prompts take a name from a module and never write a literal such as
  `Sources/Episodes`.
- **Settings go through the env module.** `scripts/meridian_env.py` answers "what is setting X?" and maps each
  older name to its `MERIDIAN_MEM_` name. Add a new setting there and read it through it. `tests/test_env.py`
  checks the table.
- **ASCII punctuation.** No em or en dashes, no curly quotes, no Unicode math, in source, docs, commands and
  commit messages. Arrows, box-drawing characters, currency symbols and private-use codepoints are allowed.
- **Nothing for an outside system.** The code holds no hook, setting or step whose only purpose is to suit another
  tool or one user's setup; a clean-up one vault needs is that user's own script, kept outside the repository.
  Docs, comments, commands and tests describe Meridian only and copy no other project's text. The one origin to
  name is the idea, Andrej Karpathy's LLM Wiki, credited in `README.md`, on the site's front page and on the
  comparison pages without suggesting that he is involved. Names from before the rename stay in the code an old
  install needs and on the update pages; `tests/test_old_names.py` fails on any other page that uses one.
- **Nothing personal.** No tracked file names a person, a private tool or a private path.
  `tests/test_no_private_names.py` fails on a user-folder path in any tracked file and, when
  `MERIDIAN_MEM_TEST_PRIVATE_TERMS` names a file of terms kept outside the repository, on any of those terms. An
  input a test needs from one machine comes from an environment variable, and the test skips without it.
- **Model calls go through the subscription.** A new model call is a `claude -p` session on the user's login, never
  an API key, and the code that starts it removes the API-key variables or refuses to start while they are set.
  Nothing reports usage anywhere.
- **Protected vaults come from settings.** Never hard-code a vault path to protect. The set is derived twice, in
  `windows/capture/brain-capture.ps1` and in `protected_vaults` in `scripts/ingest/launch.py`, and
  `tests/test_protected_vaults.py` checks that the two agree; change both together.
- **Synthetic fixtures only.** A fixture, an example or a test string is invented. Never copy a note, a session
  quote, a transcript or a path from a real vault into the repository, or into an issue or pull request.
- **Python style.** ruff with the rules pinned in `pyproject.toml`, target `py310`; line length 100 is a
  convention, not gated. The note-check hook runs under `uv run --no-project` and imports
  `scripts/meridian_env.py`, `scripts/unspaced_text.py`, `scripts/vault_layout.py` and `scripts/vault_scan.py`, so
  all five use only the standard library.
- **Markdown.** Sentence-case headers. No emoji in command files or vault output. YAML frontmatter uses
  double-quoted strings when in doubt and lowercase tags.
- **Commits.** Imperative mood, one change each.

## Vault output

The reader of a vault note is the next agent session. `references/ai-first-rules.md` is the contract: rules
R1 to R7 are checked by the note-check hook, the others by the passes or by you. For a change to a command, a
prompt or a script that writes notes:

- name the rules by id instead of restating them, so the contract stays in one file;
- write every note type with the keys its row in the type table lists, and a value the source does not give as
  `TBD`;
- run it on a test vault and let the hook check what it wrote.

A shorter or friendlier looking note is not a reason to drop the frontmatter or the opening paragraph: search,
recall and the passes read them.

## Memory and recall

Recall is lexical, gated by confidence, injects at most 2 notes and 800 characters and makes no model call. Do not
add embeddings, a model call or a new injected source to it. Embeddings belong to the optional local index and the
search tools. Notes mark unchecked values `(stated)` or `(unverified)`; only a capture extract may verify one.

## What not to do

- Do not run `windows/setup.ps1` or `windows/capture/install.ps1` from a test or against your own profile to try a
  change. They edit Claude Code's settings. Tests use a scratch profile.
- Do not write to a user's real vault or Claude Code profile folders from a task unless the task says to.
- Do not copy anything from a user's vault into this repository: no notes, eval cases or session quotes.
- Do not commit secrets, tokens or `.env` files.
- Do not push or open a pull request unless the person you work for asks.
