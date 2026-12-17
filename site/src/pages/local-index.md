---
title: Turn on the local index and embeddings
description: An optional SQLite search index that also searches Episodes, and optional local embeddings for the search tools.
---

As installed, search scans your notes each time and never reads Episodes. The local index is an option that changes both: search runs over one SQLite full-text file per vault, and it covers Episodes too. Setup does not turn it on.

## What the index changes

- **Search** runs over the index instead of scanning the notes.
- **Episodes are searched.** Recall can then add Episode lines, within its limits and never ahead of the curated notes that lead.
- **The file lives outside the vault**, by default in `%LOCALAPPDATA%\meridian-memory\index`, one SQLite file per vault.
- **It stays current on its own.** A search brings the index up to date first. Recall may spend up to a third of its 3-second deadline on that.
- **It rebuilds itself** when a new version or a changed score factor asks for it. Recall does a share of that at each prompt and searches what is there so far, notes before Episodes; `/meridian-memory:reindex` does the rest in one go.

## Turn on the index

:::steps
1. **Set the switch.** Add `MERIDIAN_MEM_INDEX` with the value `1` to the `env` block of Claude Code's `settings.json`.

   ```json
   "env": {
     "MERIDIAN_MEM_INDEX": "1"
   }
   ```

2. **Open a new session** and build the index in full:

   ```text
   /meridian-memory:reindex
   ```

   It reports how many notes and Episodes it added, changed or removed, and the totals. A first run adds everything; a second run straight after should add nothing. If `left` is above zero, the refresh did not finish; run it again.
:::

Run `/meridian-memory:reindex` again after a bulk move or import, or when search seems to miss notes that exist. It writes nothing to the vault.

## Turn on embeddings

Embeddings are a further option, **for the search tools only**. Recall never uses them. They need the `embed` extra (`fastembed` and `numpy`) in the environment the MCP server runs in, and the plugin's server command does not add it.

:::steps
1. **Turn the index on**, as above. Embeddings are used only inside the index search.
2. **Edit the plugin's server command.** In your clone, edit `.claude-plugin/plugin.json`: in the `vault` server's `args`, after `"mcp<2",` add `"--with", "fastembed>=0.9", "--with", "numpy",`.
3. **Reinstall and reindex.** Run setup again with `-ReinstallPlugin`, open a new session and run `/meridian-memory:reindex`. The model downloads once, on the first search that needs it.
:::

> [!WARNING]
> **The edit blocks updates.** It leaves the clone with a local change, and the `git checkout` of an update stops on it. Before an update, undo it with `git -C $env:USERPROFILE\meridian checkout -- .claude-plugin/plugin.json`, and make it again after the checkout.

On the vector side, a note's weight only nudges the order: a document ranks on its cosine times its weight to the power 0.25.

## Settings

| Setting | Default | Does |
|---|---|---|
| `MERIDIAN_MEM_INDEX` | off | `1` turns the index on |
| `MERIDIAN_MEM_INDEX_DIR` | `%LOCALAPPDATA%\meridian-memory\index` | Where the index files live, never inside the vault |
| `MERIDIAN_MEM_EPISODE_MAX_MB` | `64` | Most megabytes of Episodes indexed, newest first; `0` is no cap |
| `MERIDIAN_MEM_EPISODE_MAX_DAYS` | `0`, no limit | Episodes older than this many days are not indexed |
| `MERIDIAN_MEM_EMBED` | on when `fastembed` is installed | `0` keeps search keyword-only even then |
| `MERIDIAN_MEM_EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | The local embedding model |
| `MERIDIAN_MEM_MODEL_DIR` | `%LOCALAPPDATA%\meridian-memory\models` | Where that model is downloaded, once |

The rest are on [All settings](settings.md#the-local-index).

## Turn it off

Remove `MERIDIAN_MEM_INDEX` or set it to `0`. Search goes back to scanning notes. The index file stays where it was; delete the folder by hand if you want it gone.

## Next steps

:::cards
- [Recall](recall.md#what-it-searches) | How Episodes and notes share recall's places.
- [Privacy](privacy.md) | The one-time model download, and nothing else.
:::
