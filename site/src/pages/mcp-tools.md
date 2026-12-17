---
title: MCP tools
description: Every tool of the plugin's MCP server, vault, with its parameters and what it returns.
---

The plugin's MCP server, `vault`, lets a Claude session look things up, read a note in full, browse the folders, make small guarded edits and run an ingest. Recall pushes a few lines into a prompt on its own; these tools are what Claude calls when it wants more.

## How it runs

The plugin manifest declares the server as `vault`. Claude Code launches it over stdio while a session is open, with:

```text
uv run --directory ${CLAUDE_PLUGIN_ROOT} --no-project --python 3.13 --with "mcp<2" python ${CLAUDE_PLUGIN_ROOT}/integrations/obsidian-mcp-server/server.py
```

The vault is the folder in `MERIDIAN_MEM_VAULT_PATH`. With `MERIDIAN_MEM_INDEX=1`, search goes through the local index, which also covers Episodes; otherwise the engine scans the notes and never reads an Episode.

- **Names.** In Claude Code a tool's full name starts `mcp__plugin_meridian-memory_vault__`, for example `mcp__plugin_meridian-memory_vault__obsidian_search`.
- **Results.** Every tool returns a JSON string. Problems come back as `{"error": "..."}`, never as an exception.

## Read tools

| Tool | What it does |
|---|---|
| `obsidian_search(query, limit=6, scope=None, tags=None)` | Ranked hits, each with path, title, snippet and kind. `scope` is a list of vault folders a hit must sit under; `tags` is a list of `key=value` or bare `key` tests on the frontmatter. Both apply before `limit`. A folder note hit has `kind: "folder"`. |
| `obsidian_read_note(path, offset=0, limit=20000)` | A slice of one note's text. When `truncated` is true, call again with `next_offset`. |
| `obsidian_backlinks(target)` | The notes that link to a note name or vault-relative path. |
| `obsidian_validate_note(path)` | Checks a note: closed frontmatter with a type, and every wikilink resolving in the vault. |
| `obsidian_vault_health()` | Counts with samples: orphan notes, links to notes that do not exist, notes without frontmatter. |
| `obsidian_list_skills()` | The plugin's commands, each with its name and one-line description. |
| `obsidian_get_skill(name)` | One command's full instructions, by name. |

## Browse tools

| Tool | What it does |
|---|---|
| `brain_ls(path="", limit=200)` | A folder's direct children, folders first, with their summaries and note counts. `""` is the top. |
| `brain_tree(path="", depth=3, limit=200)` | Names and kinds under a folder, breadth first, three levels at most. `truncated` says the walk stopped early. |
| `brain_overview(path)` | A folder at a glance: the abstract and map from its folder note, or a map built from its children. |

> [!NOTE]
> **Episodes are counted, not listed.** A listing inside `Sources/Episodes/` gives a count, never file names.

## Write tools

| Tool | What it does |
|---|---|
| `obsidian_save_note(title, content, type="note", tags=None, path=None, summary=None)` | Creates a note with frontmatter (type, date, tags, ai-first, summary). Without `path` it lands, dated, in the capture inbox. Never overwrites. |
| `obsidian_capture(text, tags=None)` | Drops a quick idea into the capture inbox as its own small note. |
| `obsidian_update_note(path, append=None, heading=None, set_fields=None)` | Sets single-value frontmatter fields and appends text, under `heading` when given. List fields such as tags are left alone. |
| `obsidian_replace_text(path, old_text, new_text)` | Replaces one exact passage. Refused unless `old_text` occurs exactly once. |
| `obsidian_move_note(source, destination)` | Moves or renames a note inside the vault. Never overwrites; links to the old path are not rewritten. |

Each successful write also adds one line to `log.md`, unless `MERIDIAN_MEM_BOOKKEEPING` is `0`. Every write goes through the write guard, which refuses `Sources/Library/`, `.claude-runs/`, `.git/`, `.claude/`, `.obsidian/` and the root `.gitignore`; the engine also refuses writes into Episodes. If the guard cannot be loaded, all five write tools refuse and the read tools keep working. See [Guarded writes](guarded-writes.md).

## Ingest

| Tool | What it does |
|---|---|
| `ingest_plan(domain, inputs=None, knowledge=None, title=None, text=None, max_sonnet=None, max_opus=None)` | Plans an ingest and prices it, writing nothing to the vault. Returns the cost estimate, the private documents, the refusals and the plan `token`. |
| `ingest_apply(token, private_ok=False)` | Starts a planned ingest in the background, after you said yes. Returns the run's `pid` and the `result` file. |
| `ingest_status(token)` | The result of an ingest, or `{"status": "running"}` while it runs. |

:::details ingest_plan parameters
| Parameter | Notes |
|---|---|
| `domain` | The library slug, such as `color-grading` |
| `inputs` | http(s) URLs, or documents or folders outside the vault, given as absolute drive paths |
| `knowledge` | The Knowledge folder; default: the domain's words capitalised |
| `title`, `text` | Pasted text and its title, instead of `inputs` |
| `max_sonnet`, `max_opus` | Raise a model's token cap for the run; default 2,000,000 each. The plan keeps them for `ingest_apply`. |
:::

:::details ingest_apply and private documents
Pass `private_ok` true only when you agreed that the claims of the plan's private documents will be committed to the vault repository. Without it, a plan that holds private documents is refused. A plan is for one vault: applying it to another is refused.
:::

## Next steps

:::cards
- [Find things in your vault](find-things.md) | Searching by folder and by frontmatter.
- [Ingest outside material](ingest.md) | The same three steps, as a slash command.
:::
