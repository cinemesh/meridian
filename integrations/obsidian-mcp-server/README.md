# The vault MCP server

This folder holds the MCP server that lets a Claude session work with the Obsidian vault: look things
up, read a note in full, browse the folders, and make small, safe edits. Recall (the hook) pushes a
few notes into a prompt on its own; this server is what Claude calls when it wants more.

## How it starts

The plugin manifest declares it as the server `vault`. Claude Code launches it over stdio with:

```
uv run --directory ${CLAUDE_PLUGIN_ROOT} --no-project --python 3.13 --with "mcp<2" python ${CLAUDE_PLUGIN_ROOT}/integrations/obsidian-mcp-server/server.py
```

The vault is the folder in `MERIDIAN_MEM_VAULT_PATH` (the old `OBSIDIAN_VAULT_PATH` is still read), or the value the plugin's settings file gives. With
`MERIDIAN_MEM_INDEX=1` search goes through the local SQLite index (`meridian_index.py`), which also covers
Episodes; otherwise the engine scans the notes directly and never reads an Episode.

The server is not a standalone package. It runs from inside the plugin and imports from the plugin's
`scripts/` folder: `meridian_env` for settings and `scripts/ingest/guard.py` for writes.

## Files

| File | Role |
|---|---|
| `server.py` | The tool definitions. Each checks its arguments, makes one call and returns JSON text. |
| `vault_ops.py` | The engine: search, read, write, validate, backlinks, health, skills. |
| `vault_nav.py` | Folder walking for `brain_ls`, `brain_tree` and `brain_overview`. Read only. |
| `meridian_index.py`, `meridian_embed.py`, `meridian_redact.py` | The optional local index and its helpers. |
| `vault_layout.py` | The folder names, kept equal to `scripts/vault_layout.py` by a test. |

## Tools

Every tool returns a JSON string. Problems come back as `{"error": "..."}`, never as an exception.

| Tool | What it does |
|---|---|
| `obsidian_search(query, limit=6, scope=None, tags=None)` | Ranked hits. `scope` is a list of vault folders a hit must sit under; `tags` is a list of `key=value` or bare `key` tests on the frontmatter. Both apply before `limit`. A folder note hit has `kind: "folder"`. |
| `obsidian_read_note(path, offset=0, limit=20000)` | A slice of one note's text, with `next_offset` for the rest. |
| `obsidian_save_note(title, content, type="note", tags=None, path=None, summary=None)` | A new note with AI-first frontmatter. No `path`: the capture inbox. Never overwrites. |
| `obsidian_capture(text, tags=None)` | A quick idea as its own note in `Sources/inbox/`. |
| `obsidian_update_note(path, append=None, heading=None, set_fields=None)` | Set single-value frontmatter fields and/or append text, optionally under a heading. |
| `obsidian_replace_text(path, old_text, new_text)` | Swap one passage that occurs exactly once. |
| `obsidian_move_note(source, destination)` | Move or rename a note inside the vault, without overwriting. |
| `obsidian_validate_note(path)` | Frontmatter and wikilink check for one note. |
| `obsidian_backlinks(target)` | Notes that link to a name or path. |
| `obsidian_vault_health()` | Orphans, wanted notes and notes without frontmatter, as counts with samples. |
| `obsidian_list_skills()` | The plugin's commands with their descriptions. |
| `obsidian_get_skill(name)` | One command's instructions. |
| `brain_ls(path="", limit=200)` | One folder's children, folders first, with summaries and note counts. |
| `brain_tree(path="", depth=3, limit=200)` | Names and kinds breadth first; depth is capped at 3. |
| `brain_overview(path)` | A folder's abstract and map from its folder note `<F>/<F>.md`, or a map built from its children. |

The five write tools are `obsidian_save_note`, `obsidian_capture`, `obsidian_update_note`,
`obsidian_replace_text` and `obsidian_move_note`. Each successful write also adds one line to
`log.md`.

## What the server will not touch

Every file a write creates, changes or removes, `log.md` included and both ends of a move, is first
checked by `scripts/ingest/guard.py` with the actor `mcp`. It refuses:

- `Sources/Library/**`, the raw source copies;
- `.claude-runs/**` and `.git/**`;
- `.claude/**`, `.obsidian/**` and the root `.gitignore`;
- any path with `..`, a drive or leading slash, a NUL, a reserved device name, or a link on the way.

The engine also refuses writes into Episodes (`Sources/Episodes/`, and the old top-level `Episodes/`)
and into the machine-owned folders search skips. If the guard cannot be imported, all five write
tools refuse and the read tools keep working.

The guard judges a path at one moment, and a folder can be swapped for a link after that. So each
temp file a write makes is checked once it exists, by asking its open handle where it really is.
If it is anywhere but the folder the guard passed, it is removed and the write is refused. The
rename that puts it in place names that checked folder on both sides, so a later swap can only make
it fail. A move removes its source (and, when it is cancelled, its copy) only through a handle
found to be in the folder the guard passed and to hold the note's bytes. Folder names are compared
without case for ASCII letters only; any other character must match exactly, so a look-alike such
as a long s cannot stand in for a protected folder. `log.md` gets no line while it has a second
name (a hard link).

## Episodes

Episodes are the word-for-word session records. With the index on, search can return them, and
`obsidian_read_note` reads one by its path so a hit can be followed up. Listings never name them:
`brain_ls`, `brain_tree` and `brain_overview` show an Episodes folder only as a count, and read no
folder note inside one. A copy of an Episode outside those folders (a note whose frontmatter says
`type: episode`) is left out of listings, as search leaves it out.

## Listings

`brain_ls`, `brain_tree` and `brain_overview` only read. They skip the same folders search does (dot
folders, template folders and the names in `scripts/vault_scan.py`, `BASE_EXCLUDE_DIRS`) and never follow a
folder link. A folder's summary is the `abstract:` of its folder note; a note's summary is its
`summary:` field. The map in an overview is the text under the folder note's `Map` heading; with no
folder note, the map is one line per child, in listing order, and `generated` is true.
