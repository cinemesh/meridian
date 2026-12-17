---
description: Set up a vault in the seven-room layout, or repair one, adding only the folders, Bases, templates and files that are missing and never moving a note. Safe to run again at any time.
argument-hint: "[vault path] [--force]"
disable-model-invocation: true
---

# /meridian-memory:vault-init

Makes a vault match the shipped layout without touching what is already in it. On a new folder it
builds the whole vault; on an existing one it fills gaps and reports them. It is safe to run again.

## What it never does

- Move, rename or delete a note. A vault in an older layout is moved by the layout migrator, not here;
  an old top-level log folder, if there is one, stays where it is for the migrator.
- Rebuild `index.md` (the migrator does that) or turn `log.md` into anything other than the one
  append-only log.
- Replace an existing `_CLAUDE.md` unless it was run with `--force`, and never without showing the
  change first.
- Pass `--force` on. Init's `--force` covers `_CLAUDE.md` only: it is never passed on to the
  bootstrap script, which would then replace the Bases, templates and other files the owner may
  have edited.

## Steps

1. **Find the vault.** Use the path in the arguments if one was given (`--force` is the only flag).
   Otherwise use the vault the SessionStart note
   names (`MERIDIAN_MEM_VAULT_PATH`, or `OBSIDIAN_VAULT_PATH` on older setups). With neither, ask for
   the path. Ask for the owner's name if `_CLAUDE.md` does not already give it.

2. **Read the layout.** Folder names come from the plugin, never from memory:

   ```bash
   uv run --directory "SKILL_ROOT" python -c "import json, sys; sys.path.insert(0, 'scripts'); from vault_layout import LAYOUT; print(json.dumps(LAYOUT, indent=1))"
   ```

3. **`_CLAUDE.md`.** Read `SKILL_ROOT/references/claude-md-template.md` and fill its three
   placeholders: `{{OWNER}}` with the owner's name, `{{VAULT_PATH}}` with the vault's absolute path,
   `{{DATE}}` with today as YYYY-MM-DD.
   - No `_CLAUDE.md` in the vault: write the filled template there.
   - One exists and is the same as the filled template: keep it.
   - One exists and differs, without `--force`: show a unified diff from the current file to the
     filled template, keep it unchanged, and tell the owner to re-run `/meridian-memory:vault-init --force` to
     replace it with the template. This is what the vault's own `_CLAUDE.md` promises.
   - One exists and differs, with `--force`: show the same diff, then replace the file with the
     filled template.

4. **Add what is missing.** Run the bootstrap script on the vault. It creates only paths that do not
   exist yet: the rooms and their subfolders, the four Bases (stamped from
   `references/bases/*.base.template` with this layout's folder names), the note templates,
   `.claude/CLAUDE.md` (the `@../_CLAUDE.md` import, so Claude Code loads the rules whole), the inbox
   README, `index.md` in its empty catalog shape, and the generated agent page. Every file that is
   already there is kept.

   ```bash
   uv run --directory "SKILL_ROOT" python scripts/bootstrap_vault.py --path "<vault>" --name "<owner>"
   ```

   It prints one `made:` line per new path and a closing count. Keep that output for step 6.

5. **Log it.** Append exactly one line to the end of `log.md` (step 4 made the file if it was missing);
   never rewrite or reorder the lines already there:

   ```text
   ## [YYYY-MM-DD] init | <n> paths added: <short list or "nothing missing">; _CLAUDE.md <written|replaced|kept>
   ```

6. **Report** to the owner: the vault path, what was added (from step 4), what happened to
   `_CLAUDE.md`, and anything that looks like an older layout (for example a top-level `Bases/`,
   `Templates/` or a per-day log folder) with the note that the layout migrator handles it.

## Notes

- Bases and Templates live under the system room (`LAYOUT["bases"]`, `LAYOUT["templates"]`); init
  never writes either at the vault root.
- The capture and fetch folders under Sources are made by the code that fills them, so their absence
  on a fresh vault is expected.
- Notes written later follow `references/ai-first-rules.md`; which room a type goes to is in
  `references/folder-map.md`.
