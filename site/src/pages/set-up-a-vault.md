---
title: Set up a vault
description: Create a vault in the standard layout, or add what an existing one lacks without moving a note.
---

Setup creates your vault the first time. You only need this page to point Meridian at a folder you already have, to repair a vault that is missing parts, or to understand what a new vault holds.

## The two ways

| You have | Do this |
|---|---|
| No vault yet | Run setup with `-VaultPath <folder>`. A missing folder is created with the standard layout. |
| An existing folder of notes | Run `/meridian-memory:vault-init`. It adds only what is missing. |

## What a new vault holds

- the rooms and their subfolders (see [The vault](the-vault.md#the-rooms));
- four Obsidian Bases views in `_system/Bases/`, stamped with this layout's folder names;
- note templates in `_system/Templates/` and note schemas in `_system/schemas/`;
- the root files `Home.md`, `_CLAUDE.md`, `index.md` and `log.md`;
- `.claude/CLAUDE.md`, one import line (`@../_CLAUDE.md`), so a Claude Code session started in the vault loads the rules whole;
- an inbox README and the generated agents' to-do page.

The capture and fetch folders under `Sources/` are made by the code that fills them, so their absence on a fresh vault is expected.

## Repair or adopt a vault

```text
/meridian-memory:vault-init [vault path] [--force]
```

:::steps
1. **Find the vault.** The path you give, or the vault your settings name. With neither, it asks. It asks for your name if `_CLAUDE.md` does not already give it.
2. **Read the layout** from the plugin, never from memory.
3. **`_CLAUDE.md`.** It fills the template with your name, the vault's path and today's date. With no `_CLAUDE.md`, it writes one. With one that differs, it shows you a diff and keeps yours, unless you ran it with `--force`.
4. **Add what is missing.** It runs the bootstrap script, which creates only paths that do not exist yet and prints one `made:` line per new path.
5. **Log it.** One line in `log.md`.
6. **Report.** What was added, what happened to `_CLAUDE.md`, and anything that looks like an older layout.
:::

> [!NOTE]
> **It never moves a note.** Vault-init never moves, renames or deletes a note, never rebuilds `index.md`, and never replaces an existing `_CLAUDE.md` without `--force` and a diff. `--force` covers `_CLAUDE.md` only: it is never passed to the bootstrap script, so your edited Bases and templates stay.

## The vault's rules file

`_CLAUDE.md` at the vault root holds the rules agents follow in this vault. The session loader hands it to Claude when you work in the vault, and it overrides the plugin's skill where they differ. You can edit it; vault-init only replaces it on `--force`.

## From a shell

The bootstrap script makes a new vault in one line:

```powershell
uv run --directory "$env:USERPROFILE\meridian" python scripts/bootstrap_vault.py --path <dir> --name <owner>
```

## Next steps

:::cards
- [The vault](the-vault.md) | The rooms and what each holds.
- [Check and repair vault health](vault-health.md) | Find what is out of place after you adopt a vault.
:::
