# Architecture

Meridian has two halves. The plugin is what Claude Code loads: commands, two hooks and an MCP server,
all working while a session is open. The Windows layer is a set of PowerShell scripts that setup copies
beside your Claude Code settings: they run when a session starts or ends, and in background passes.
Everything Meridian keeps is a file on your disk.

## How data moves

```text
 you <-> Claude Code session
            |  each prompt                         |  session end; next session start
            v                                      v
      recall hook  <----- search ------+     capture hook
      adds <= 800 chars, or nothing    |          |  no model
                                       |          v
                                       |   Sources/Episodes/<day>-<id8>.md
                                       |          |  extract: Sonnet, no tools
                                       |          v
                                       |   Sources/inbox/
                                       |          |  nightly pass, when due
                                       |          v
                                       +--- Projects/  Knowledge/  Journal/   (and log.md, folder notes)

      MCP server "vault": search, read, browse and guarded writes, during a session
      ingest: URL or file -> Sources/Library/ -> extract (Sonnet) -> fold (Opus) -> Knowledge/<Folder>/
```

The left column is the read path: recall and the search tools only read. The right column is the
write path: capture keeps the raw record, and only the passes turn it into curated notes.

## What runs when

| Moment | What runs | Model call |
|---|---|---|
| A session opens | the plugin's loader (plugin folder; the vault's rules when you are in the vault); capture's `SessionStart` hook (a catch-up sweep, then a pass if one is due), which starts both detached and returns | none in the hooks; the sweep it starts: Sonnet, up to 6 extract pieces; a due pass: per stage, as below |
| A session is compacted | the loader asks capture to bring the Episode up to date and names it | none |
| Each prompt | recall | none |
| Claude writes a file | the note check on that file | none |
| Claude uses a vault tool | the MCP server; every write goes through the guard | none |
| A session ends | the capture worker: the Episode, then the extract | Sonnet, per piece |
| A pass is due | `run-pass.ps1`: nightly, morning, weekly or health, one at a time, two hours at most | per stage |
| Inside the nightly pass | the to-do tidy, the agents' to-do page, folder notes, then a commit in a git vault | Sonnet, per changed folder |
| You ingest a source | fetch, extract, fold, check | Sonnet, Opus |

When each pass is due, and what it leaves, is in
[capture-and-privacy.md](capture-and-privacy.md#the-passes).

## The parts

### The plugin

| File | What it is |
|---|---|
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | The plugin and its one-plugin marketplace, both named `meridian-memory` |
| `commands/*.md` | The slash commands, one file each |
| `hooks/hooks.json` | Wires the plugin's two hooks |
| `hooks/load_vault_context.sh` | `SessionStart`: finds a working Python and hands it the loader |
| `hooks/load_vault_context.py` | The loader: the plugin folder line, the vault's rules and room lines, the compaction pointer ([details](how-recall-works.md#when-a-session-opens)) |
| `hooks/validate_note.py` | `PostToolUse` on file writes: checks a note written inside the vault against the note rules |
| `hooks/obsidian-recall.py` | The recall hook. Setup wires it, not `hooks.json` ([details](how-recall-works.md)) |
| `references/` | What the commands and passes follow: `ai-first-rules.md` (the note rules), `folder-map.md` (which `type:` goes in which folder), the note schemas and the Bases views |
| `SKILL.md` | The skill `meridian`: how an agent works with the vault |

### The MCP server and the search engine

| File | What it is |
|---|---|
| `integrations/obsidian-mcp-server/server.py` | The MCP server `vault`, over stdio while a session is open; the tools are listed [below](#the-mcp-tools) |
| `integrations/obsidian-mcp-server/vault_ops.py` | The engine: search, reads, and writes that change only what they were asked to |
| `integrations/obsidian-mcp-server/vault_nav.py` | Folder listings, trees and folder overviews |
| `integrations/obsidian-mcp-server/meridian_index.py` | The optional local index: SQLite full-text search over notes, folder notes and Episodes |
| `integrations/obsidian-mcp-server/meridian_embed.py` | Optional local embeddings for the index, for the search tools only |
| `integrations/obsidian-mcp-server/meridian_redact.py` | Capture's redaction rules, for the Python side |
| `integrations/obsidian-mcp-server/vault_layout.py` | The folder names, for the server when it runs on its own |

### Scripts

| File | What it is |
|---|---|
| `scripts/meridian_env.py` | Reads every setting, new name first, then the old one, then the config file ([configuration.md](configuration.md)) |
| `scripts/program_search.py` | Where a program may be found: `PATH` only, never the current folder or the vault (PowerShell twin: `Protect-ProgramSearch` in `windows/capture/brain-capture.ps1`) |
| `scripts/vault_layout.py` | The folder names, defined once |
| `scripts/unspaced_text.py` | Which scripts do not set words apart with spaces, and how search, recall and the index cut them |
| `scripts/vault_scan.py` | What a vault walk skips, frontmatter splitting, your exclusions, and which room a note type belongs in |
| `scripts/note_file.py` | Reads and writes a note's text without touching what the caller did not ask to change |
| `scripts/bootstrap_vault.py` | Builds a new vault, or adds what an existing one lacks (setup and `/meridian-memory:vault-init`) |
| `scripts/vault_pages.py` | The front page, Bases views and Obsidian settings the layout migration installs |
| `scripts/migrate_layout.py` | Moves a vault from an older folder layout into this one |
| `scripts/vault_health.py` | The structural scan behind the health pass and `/meridian-memory:health` |
| `scripts/vault_search.py` | One search from the command line, printed as JSON |
| `scripts/agent_next.py` | The `next:` field, the agents' to-do page and Waiting on you ([AGENT-NEXT.md](AGENT-NEXT.md)) |
| `scripts/fold_check.py` | Lists the identity keys a pass changed, which the schemas say must not change |
| `scripts/folder_notes.py` | Folder notes ([details](how-recall-works.md#folder-notes)) |
| `scripts/ingest/` | The ingest pipeline, its launcher and its write guard |
| `scripts/eval/recall_replay.py` | Replays prompts through recall against a copy of a vault ([benchmarks.md](benchmarks.md)) |

### The Windows layer

| File | What it is |
|---|---|
| `windows/setup.ps1` | Installs and removes everything ([install.md](install.md)) |
| `windows/capture/install.ps1` | Setup's capture step: the two capture hooks, `cleanupPeriodDays`, the first ledger |
| `windows/capture/settings-json.ps1` | Writes `settings.json` in Claude Code's own layout, with a backup, and only when something changed |
| `windows/capture/brain-capture.ps1` | Capture: Episodes, redaction, extract, your exclusion files, and starting a pass when one is due |
| `windows/capture/prompt.md` | The extract prompt |
| `windows/recall-shim.py` | The fixed path the recall hook runs from; finds the installed plugin each time |
| `windows/scheduled/run-pass.ps1` | Runs the passes that are due, one at a time, under a lock and a time limit |
| `windows/scheduled/run-agent.ps1` | One pass: the inbox snapshot, the headless session, then moving absorbed files and the commit |
| `windows/scheduled/plugin-root.ps1` | Finds the installed plugin's folder for the runner |
| `windows/tasks/tasks-tidy.ps1` | Archives finished and stale to-do files, inside a pass |
| `windows/tasks/tasks-lib.ps1` | Frontmatter and link-safe moves for the tidy |
| `windows/layout.ps1` | The folder names, for PowerShell |
| `windows/migrate-layout.ps1` | Runs the layout migration with every pass and capture held off |
| `windows/migrate-lock.ps1` | The lock that migration takes and capture checks |

Recall and capture are wired by setup, not by the plugin. Setup writes them into `settings.json`
pointing at fixed copies in the runner folder, so a plugin update can never leave a hook pointing at a
folder that is gone. `tests/test_layout_parity.py` holds the three copies of the folder names to the
same values.

## The vault

One layout, defined in `scripts/vault_layout.py` (`LAYOUT`) and mirrored in `windows/layout.ps1`. No
other file spells out a folder name.

| Key | Folder | Holds |
|---|---|---|
| `projects` | `Projects` | one note per project, with its `next:` step |
| `knowledge` | `Knowledge` | people, entities, lessons, research, decisions, ingested topics |
| `journal` | `Journal` | daily pages, dev logs, weekly reviews, health reports |
| `tasks` | `Tasks` | the agents' generated to-do page |
| `tasks_human` | `Tasks/Human` | what waits on you; agents never edit these files |
| `tasks_archive` | `Tasks/Archive` | finished to-dos |
| `sources_inbox` | `Sources/inbox` | extracts and deposits (notes an agent leaves for the pass to file) waiting for the nightly pass |
| `sources_sessions` | `Sources/Sessions` | inbox files the pass has archived |
| `sources_episodes` | `Sources/Episodes` | word-for-word session records, local only |
| `sources_library` | `Sources/Library` | ingested sources, copied once and never edited |
| `archive` | `Archive` | notes retired by hand |
| `bases` | `_system/Bases` | Obsidian Bases views |
| `templates` | `_system/Templates` | note templates |
| `schemas` | `_system/schemas` | one schema per note type |
| `log_file` | `log.md` | one line per operation |

At the root: `_CLAUDE.md` (the vault's rules for agents), `index.md`, `log.md` and `Home.md`. Every
note follows [the note rules](../references/ai-first-rules.md). A typed note (`type: project`,
`person` and the rest) follows its schema in `_system/schemas/`; a schema can mark identity keys that
must not change, and `scripts/fold_check.py` lists any that a pass changed.

Each folder below the projects, knowledge and journal rooms (except `Knowledge/Skills`, dot folders and
folders reached through a link) has a folder note, `<Folder>/<Folder>.md`,
with a map of its children rebuilt by code, a `vocabulary:` key, and a paragraph and `abstract:`
written by a model only when the children changed. An ingested topic's hub page doubles as its
folder's note.

## Model calls

Every model call is a `claude -p` child process, so it runs on your Claude subscription. Two kinds:

- **Capture's extract** runs with no tools, no slash commands, an empty MCP config, every hook off and
  the API-key variables removed ([capture-and-privacy.md](capture-and-privacy.md#extract-and-fold)).
- **The passes** run a headless session over the vault with permission prompts off and only the tools
  `Read`, `Write`, `Edit`, `Glob` and `Grep`. The runner removes the API-key variables first.

Ingest and folder notes go through one launcher, `scripts/ingest/launch.py`, which:

- starts each configuration with fixed flags (`--restricted`, `--permission-mode dontAsk`, a settings
  file of its own, an empty MCP config, an explicit tool list, `--no-session-persistence`), and refuses
  an argument list that would bypass permissions;
- refuses to start while `ANTHROPIC_API_KEY` or another non-subscription credential is set;
- runs a probe session for each configuration and Claude Code version first, and starts real work only
  after a passing probe;
- gives each run a fresh folder outside the vault and a minimal environment.

| Configuration | Model | Tools |
|---|---|---|
| `extract` | Sonnet | Read, Glob, Grep |
| `fold` | Opus | Read, Write, Edit, Glob, Grep, writing only in its own Knowledge folder |
| `folder-note` | Sonnet | none |
| `arm-A` to `arm-D` | Opus | Read, Glob, Grep, Skill; for benchmark runs only |

## Guarded writes

`scripts/ingest/guard.py` decides, for each write, whether an actor may write a path. The MCP server's
write tools are the actor `mcp`: they may write anywhere in the vault except `Sources/Library/`,
`.claude-runs/`, `.git/`, `.claude/`, `.obsidian/` and the root `.gitignore`. Fetch may only create new
files in its own source folder; fold may only write pages in its own Knowledge folder. Paths are resolved
first, and `..`, absolute paths, links out of the vault and Windows device names are refused. When the
guard cannot be loaded, every MCP write is refused and reads keep working.

## The MCP tools

Each tool returns JSON. In Claude Code their full names start `mcp__plugin_meridian-memory_vault__`.

| Tool | Does |
|---|---|
| `obsidian_search(query, limit=6, scope=None, tags=None)` | Finds notes, folder notes and, with the index on, Episodes; `scope` and `tags` narrow it |
| `obsidian_read_note(path, offset=0, limit=20000)` | Reads a note, a page at a time |
| `obsidian_backlinks(target)` | The notes that link to a note |
| `obsidian_validate_note(path)` | Checks a note's frontmatter and links |
| `obsidian_vault_health()` | Counts of orphans, dead links and notes without frontmatter, with samples |
| `obsidian_list_skills()`, `obsidian_get_skill(name)` | The commands and their instructions, for clients without slash commands |
| `brain_ls(path="", limit=200)` | A folder's children, folders first, with their summaries |
| `brain_tree(path="", depth=3, limit=200)` | A folder's tree, three levels at most |
| `brain_overview(path)` | A folder's abstract and map |
| `obsidian_save_note(title, content, ...)` | Creates a note, by default in the inbox; never overwrites |
| `obsidian_capture(text, tags=None)` | Drops a quick idea in the inbox |
| `obsidian_update_note(path, append=None, heading=None, set_fields=None)` | Appends text or sets frontmatter fields |
| `obsidian_replace_text(path, old_text, new_text)` | Replaces one exact passage |
| `obsidian_move_note(source, destination)` | Moves or renames a note; never overwrites |
| `ingest_plan(domain, inputs=None, ...)` | Plans an ingest and prices it, writing nothing to the vault |
| `ingest_apply(token, private_ok=False)` | Starts a planned ingest in the background, after you said yes |
| `ingest_status(token)` | The result of an ingest, or that it is still running |

A listing inside `Sources/Episodes/` gives a count, never file names.

## The slash commands

| Command | Does |
|---|---|
| `/meridian-memory:world` | A short read-only status: what waits on you, the agents' next steps, active projects, recent log lines |
| `/meridian-memory:find` | Finds the notes that answer a question, grouped by room; changes nothing |
| `/meridian-memory:save` | Files what the conversation produced (decisions, facts, people, lessons, next steps) in its rooms |
| `/meridian-memory:log` | Records the session as the project's dev log for the day |
| `/meridian-memory:daily` | Opens today's Journal page, made from the template the first time |
| `/meridian-memory:decide` | Records the decisions reached, as dated lines or, with `--formal`, a decision note |
| `/meridian-memory:project` | Creates or updates the one note for a project |
| `/meridian-memory:task` | Puts a next step on its project, or an item in Waiting on you |
| `/meridian-memory:health` | Checks the vault's structure and fixes what you approve |
| `/meridian-memory:ingest` | Prices an ingest first, then runs it on your yes |
| `/meridian-memory:reindex` | Brings the local index up to date |
| `/meridian-memory:vault-init` | Sets up a vault, or adds what one lacks without moving a note |

## Files on disk

| Where | What |
|---|---|
| your clone | the plugin, loaded in place by Claude Code |
| `%USERPROFILE%\.claude\settings.json`, or under `CLAUDE_CONFIG_DIR` when it is set | the recall and capture hooks and the `env` entries setup writes |
| `%USERPROFILE%\.claude\meridian-memory\` | the runner folder: copies of the hook and pass scripts, and `config.json` if you made one |
| the capture folder | the ledger, locks, the capture run log and your exclusion files ([where](capture-and-privacy.md#the-capture-folder)) |
| `%LOCALAPPDATA%\meridian-memory\` | the search index (one SQLite file per vault) and the embedding model, if you use them |
| `~/.config/meridian-memory/.env` | optional settings ([configuration.md](configuration.md#the-config-file)) |
| `<vault>\.claude-runs\` | pass logs, recall logs, the no-repeat memory, folder-note state |
| `<vault>\Sources\Episodes\` | Episodes |
