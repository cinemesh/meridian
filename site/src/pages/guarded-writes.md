---
title: Guarded writes and protected vaults
description: What the write guard refuses, and how Meridian works out which vaults test and benchmark runs must not touch.
---

Two safety rules sit under every write Meridian makes. The **write guard** decides, for each write, whether an actor may write a path. **Protected vaults** keep test and benchmark modes away from the vault you use for real.

## The write guard

`scripts/ingest/guard.py` checks every file a write creates, changes or removes, `log.md` included and both ends of a move. Each kind of writer is an actor with its own limits:

| Actor | May write |
|---|---|
| `mcp`, the MCP server's write tools | anywhere in the vault except `Sources/Library/`, `.claude-runs/`, `.git/`, `.claude/`, `.obsidian/` and the root `.gitignore` |
| fetch, in an ingest | only new files in its own source folder |
| fold, in an ingest | only pages in its own Knowledge folder |

For every actor:

- paths are resolved first;
- `..`, absolute paths, links out of the vault and Windows device names are refused;
- when the guard cannot be loaded, every MCP write is refused and reads keep working.

The search engine also refuses MCP writes into Episodes, `Sources/Episodes/`.

:::details Why a checked path stays checked
The guard judges a path at one moment, and a folder can be swapped for a link after that. So each temporary file a write makes is checked once it exists, by asking its open handle where it really is. If it is anywhere but the folder the guard passed, it is removed and the write is refused. Folder names are compared without case for ASCII letters only, so a look-alike character cannot stand in for a protected folder.
:::

## What the passes may write

The passes are not behind the guard. A pass runs with the file tools `Read`, `Write`, `Edit`, `Glob` and `Grep`, and nothing in those flags keeps writes inside the vault. The prompts tell it where to work; the flags do not enforce it.

What the runner does enforce: after the pass, it compares the vault's `.git/hooks`, `.git/config` and `.claude` with their state before. When any of them changed, it commits nothing, pushes nothing and leaves the vault for you to inspect.

> [!WARNING]
> **Run the passes only on a vault you could restore** from a backup or from git. See [Security](security.md#unattended-passes).

## Protected vaults

Some modes exist only for tests and benchmarks: an isolated pass and a capture run against a file. They refuse to touch a vault you use for real. Meridian works out which vaults those are from your own settings, not from a fixed list:

1. `MERIDIAN_MEM_PROTECTED_VAULTS` in the process environment, `;`-separated;
2. the same list and the vault-path setting in your user-level environment;
3. the vault each Claude Code profile's `settings.json` names: `%USERPROFILE%`, the profile folder Windows reports, and the folders in `MERIDIAN_MEM_EXTRA_PROFILES`.

Folders are compared by identity, so a junction, a substituted drive, a short 8.3 name or a network-path spelling of a protected folder is still recognised. A path that cannot be resolved counts as protected. When the set is empty, these modes warn before they go on.

Ordinary capture, recall and passes are not affected.

To protect your vault on a machine, set the user-level variable once:

```powershell
[Environment]::SetEnvironmentVariable('MERIDIAN_MEM_PROTECTED_VAULTS', '<your vault>', 'User')
```

## Related

:::cards
- [MCP tools](mcp-tools.md) | The five write tools the guard checks.
- [Security](security.md) | What an unattended pass can and cannot do.
:::
