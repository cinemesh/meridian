---
title: Find things in your vault
description: Search the vault from a session, by question, by folder or by frontmatter value, without changing anything.
---

Recall adds a few lines on its own. When you want more, search the vault yourself: with a slash command, by asking Claude to use the vault tools, or from a shell.

## Ask with a command

```text
/meridian-memory:find where does the billing service deploy from?
```

You get the notes that answer the question, grouped by room (Projects, Knowledge, Journal, Tasks, Sources, Archive). Each hit shows its path, its room, its `type` from frontmatter, and one excerpt chosen to show why it matched. The vault is not changed: no note, log line or index is written.

- **Fewer than 3 hits?** The command searches once more with reworded terms and merges the results. It does not search a third time.
- **No hits** is reported as no hits. It never answers from memory as if the answer came from the vault.
- **An Episode hit** is labelled as a word-for-word record of a past session. When an Episode and a note disagree, the Episode is what was actually said; the note is a summary.

## Ask Claude to search

During a session, Claude can call the MCP tools itself. Ask in plain words: "search the vault for the exporter decision". The main tool is `obsidian_search(query, limit=6, scope=None, tags=None)`.

:::tabs
@tab By question
Leave `scope` and `tags` out. The search ranks notes and folder notes, and Episodes too with the local index on.

@tab By folder
Ask for a folder. `scope` is a list of vault folders a hit must sit under, such as `["Projects"]` or `["Knowledge/Tools"]`.

@tab By frontmatter
Ask for a value. `tags` is a list of `key=value` or bare `key` tests on the frontmatter, such as `["type=person"]` or `["status=active"]`.
:::

Both `scope` and `tags` apply before `limit`. To browse rather than search, Claude can use `brain_ls`, `brain_tree` and `brain_overview`. See [MCP tools](mcp-tools.md).

## Search from a shell

The search script prints one search as JSON. It reads the vault from `MERIDIAN_MEM_VAULT_PATH`:

```powershell
$env:MERIDIAN_MEM_VAULT_PATH = "$env:USERPROFILE\Notes"
uv run --directory "$env:USERPROFILE\meridian" python scripts/vault_search.py "billing deploy" --limit 10
```

## How search ranks

Search is keyword search as installed, over whole words. Rare words weigh more than common ones, long notes do not win on length alone, and some kinds of note are weighted:

| Kind | Factor | Setting |
|---|---|---|
| People and entity notes | 1.25 | `MERIDIAN_MEM_SEARCH_ENTITY_BOOST` |
| Journal pages | 1.0 | `MERIDIAN_MEM_SEARCH_LOG_WEIGHT` |
| Notes that have ended: their status says so (done, superseded, retired), or another note names them in `supersedes:` | 0.5 | `MERIDIAN_MEM_SEARCH_STATUS_FADE` |
| `log.md` and the ingest library | 0.2 | `MERIDIAN_MEM_SEARCH_DEWEIGHT` |

Task notes move behind the other hits, except a first task note in first or second place, unless the query is about tasks. All search settings are on [All settings](settings.md#search).

> [!NOTE]
> **Episodes need the index.** Without the local index, search scans the notes and never reads Episodes. Turn the index on to search them; see [Turn on the local index](local-index.md).

## Next steps

:::cards
- [Turn on the local index](local-index.md) | Faster search, Episodes included, and optional embeddings.
- [MCP tools](mcp-tools.md) | Every tool, its parameters and what it returns.
:::
