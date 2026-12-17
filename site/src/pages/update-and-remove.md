---
title: Update and remove
description: Move to a new release tag and re-run setup, or uninstall Meridian and know exactly what stays behind.
---

Updates follow release tags. Your vault, your settings and the capture state are kept through an update, and removal never deletes your vault.

## Update

:::steps
1. **Close your open Claude Code sessions.**
2. **Check out the newest release tag** and run setup again.

   ```powershell
   git -C $env:USERPROFILE\meridian fetch --tags
   $tag = git -C $env:USERPROFILE\meridian tag --list 'v*' --sort=-version:refname | Select-Object -First 1
   git -C $env:USERPROFILE\meridian checkout $tag
   powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1
   ```

3. **Reindex, if you use the local index.** Open a new session and run `/meridian-memory:reindex` once, so the index matches the new version.
:::

Setup reinstalls the plugin when the clone's version differs from the installed one; add `-ReinstallPlugin` to reinstall the same version. It also refreshes the copies in the runner folder.

> [!NOTE]
> **Why setup must run again.** The recall shim finds the plugin in your clone each time, so a new checkout reaches recall at once. But the hook and pass scripts in the runner folder are copies, and they change only when setup runs.

> [!WARNING]
> **Turned on embeddings?** The checkout stops on your edit to `.claude-plugin/plugin.json`. Undo it first, make it again after, and reindex. See [Turn on embeddings](local-index.md#turn-on-embeddings).

After you reinstall or upgrade Python, run setup again too: the recall hook runs the Python 3.13 that `uv python find --system 3.13` names, directly.

## From an install before the rename {#before-the-rename}

An install from before the project was called Meridian used other names. Run the new setup over it, then:

- **The plugin.** Add `-RemoveOldPlugin` to uninstall the old `second-brain@second-brain` plugin and its marketplace. Without the switch, setup leaves them in place.
- **Scheduled tasks.** The old install registered four Windows tasks (`SecondBrain-Morning`, `SecondBrain-Nightly`, `SecondBrain-Weekly`, `SecondBrain-Health`). Setup names the ones still there; add `-RemoveScheduledTasks` to remove them. Setup does not change them: until they are removed they keep running the old runner from its old folder, beside the passes that now start with a session.
- **Commands** start with `/meridian-memory:`. The old command names do not run, and `init` is now `vault-init`.
- **Settings** keep working under their old names. [All settings](settings.md) lists both; the new name wins.
- **Folders** are not moved. Setup points the hooks at the new runner folder and leaves the old one. If that one holds a `config.json` with the push setting, copy it to the new folder before you delete the old. The old capture and index folders are still used while there are no new ones. The old config folder is not read: if you keep settings in its `.env`, put that file in `~/.config/meridian-memory`.

## Remove (uninstall) {#remove}

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -Uninstall
claude plugin uninstall meridian-memory@meridian-memory
claude plugin marketplace remove meridian-memory
```

`-Uninstall` removes the recall hook, both capture hooks and the whole-word search entry from `settings.json`, after a backup.

### What stays behind, on purpose

- your vault, Episodes included;
- the runner folder `%USERPROFILE%\.claude\meridian-memory\` and the capture folder, with the ledger, the run log and your exclusion files;
- the search index and embedding model under `%LOCALAPPDATA%\meridian-memory\`, if you made them;
- the `env` entries for the vault path and the recall switch, and `cleanupPeriodDays`;
- the `settings.json.bak-*` copies;
- the plugin, until you run the two `claude plugin` lines above.

Delete those by hand if you want them gone.

## Next steps

:::cards
- [Changelog](changelog.md) | What changed in each release.
- [Setup switches](setup-switches.md) | Every switch setup accepts.
:::
