# Configuration

Meridian needs no settings beyond the ones setup writes. Everything on this page is optional.

## Where a setting is read from

Each setting has a Meridian name, starting `MERIDIAN_MEM_`, and the name it had before the rename,
which is still read. The table of both is `ENV_MAP` in `scripts/meridian_env.py`. For one setting, the
first value that is not blank wins, in this order:

1. the process environment, under the Meridian name;
2. the process environment, under the old name;
3. the config file, under the Meridian name;
4. the config file, under the old name;
5. the built-in default.

The process environment of a hook or of the MCP server includes the `env` block of Claude Code's
`settings.json`, which is where setup writes its values. A value of only spaces counts as unset.

The PowerShell side (capture and the passes) reads the process environment, in the same name order,
and never the config file; the protected-vault list is also read from your user environment. Set
capture and pass settings in `settings.json`'s `env` block or in your user environment.

## The config file

The config file is `.env` in the config folder, `~/.config/meridian-memory`.

On Windows `~` is `%USERPROFILE%`. Meridian never creates, renames or moves these folders, so an install
that already has the second one keeps reading it until you move the file yourself.
`MERIDIAN_MEM_ENV_FILE`, set in the process environment, names another file instead.

The file is read as data and never run. One `NAME=value` a line; blank lines, `#` comments, an
`export ` prefix, a UTF-8 BOM, CRLF line ends and one pair of matching quotes around a value are all
accepted. A line without `=` is skipped. Example:

```ini
# ~/.config/meridian-memory/.env
MERIDIAN_MEM_RECALL_MAX_CHARS=600
MERIDIAN_MEM_INDEX=1
```

## Other files you can write

These are yours: Meridian never ships or writes them. The four exclusion files live in the capture
folder; [capture-and-privacy.md](capture-and-privacy.md#your-exclusion-files) explains each rule.

| File | What it controls |
|---|---|
| `session-exclude-patterns.txt` | Sessions that are never captured, recalled into or allowed to start a pass |
| `capture-exclude.txt` | Project folders and repositories that are never captured |
| `episode-exclude.txt` | Session ids that get no Episode |
| `recall-exclude.txt` | Notes and working folders that recall never adds from |
| `config.json` in the runner folder | `{"push": true}` lets the passes push the vault to its git `origin`; off when the file is missing or says anything else |

## Every setting

The tables below hold every pair in `ENV_MAP`. "Meridian name" is the one to set; "Old name" is read
when the Meridian name is unset.

### The vault and recall

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_VAULT_PATH` | `OBSIDIAN_VAULT_PATH` | none; setup writes it | The vault folder |
| `MERIDIAN_MEM_RECALL_ENABLED` | `OBSIDIAN_RECALL_ENABLED` | off; setup writes `1` | Recall runs only when this is `1` |
| `MERIDIAN_MEM_RECALL_MAX_CHARS` | `OBSIDIAN_RECALL_MAX_CHARS` | `800` | Most characters recall adds to one prompt |
| `MERIDIAN_MEM_RECALL_MAX_NOTES` | `OBSIDIAN_RECALL_MAX_NOTES` | `2` | Most search hits in one block |
| `MERIDIAN_MEM_RECALL_MAX_SOURCES` | `OBSIDIAN_RECALL_MAX_SOURCES` | `4` | Hits considered after the never-add and no-repeat filters |
| `MERIDIAN_MEM_RECALL_MIN_IDF` | `OBSIDIAN_RECALL_MIN_IDF` | `0.92` | How rare the matched words must be before recall speaks, in a vault of 30 notes or more |
| `MERIDIAN_MEM_RECALL_DEADLINE_S` | `OBSIDIAN_RECALL_DEADLINE_S` | `3.0` | Seconds before recall gives up and adds nothing |
| `MERIDIAN_MEM_RECALL_CARD` | `OBSIDIAN_RECALL_CARD` | on | `0` stops recall adding the working folder's project note |
| `MERIDIAN_MEM_RECALL_CARD_FACTS` | `OBSIDIAN_RECALL_CARD_FACTS` | `4` | Most lines the project note and a named subject may add |
| `MERIDIAN_MEM_RECALL_SUBJECTS` | `OBSIDIAN_RECALL_SUBJECTS` | on | `0` stops recall adding the person, entity or project note a prompt names |
| `MERIDIAN_MEM_RECALL_HINT` | `OBSIDIAN_RECALL_HINT` | on | `0` drops the line that suggests a search when more notes matched |
| `MERIDIAN_MEM_RECALL_HINT_MIN_MORE` | `OBSIDIAN_RECALL_HINT_MIN_MORE` | `3` | Matching lines left out before that line is added |
| `MERIDIAN_MEM_RECALL_HINT_MIN_NOTES` | `OBSIDIAN_RECALL_HINT_MIN_NOTES` | `2` | Notes those lines must come from |
| `MERIDIAN_MEM_RECALL_EPISODE_FILTER` | `OBSIDIAN_RECALL_EPISODE_FILTER` | on | `0` turns off the filter that drops chatter from Episode lines |
| `MERIDIAN_MEM_RECALL_DUP` | `OBSIDIAN_RECALL_DUP` | `0.7` | Share of shared words at which a line counts as a copy of another |
| `MERIDIAN_MEM_RECALL_MATCH_SHARE` | `OBSIDIAN_RECALL_MATCH_SHARE` | `1.0` | Share of the block that matching lines fill before the project note's facts |
| `MERIDIAN_MEM_RECALL_STANDING_BONUS` | `OBSIDIAN_RECALL_STANDING_BONUS` | `0.6` | Score bonus for standing rules and preferences |
| `MERIDIAN_MEM_RECALL_FACTUAL_BONUS` | `OBSIDIAN_RECALL_FACTUAL_BONUS` | `0.15` | Score bonus for lines that state a fact |
| `MERIDIAN_MEM_RECALL_STEM` | `OBSIDIAN_RECALL_STEM` | on | `0` matches words without stemming |
| `MERIDIAN_MEM_RECALL_TASK_WORDS` | `OBSIDIAN_RECALL_TASK_WORDS` | on | `0` lets the words that frame a request (write, add, give) pick lines too |

### Search

Search serves the MCP tools, `/meridian-memory:find` and recall. The reasons for the score factors are in
[how-recall-works.md](how-recall-works.md#how-a-note-is-weighted).

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_SEARCH_WHOLEWORD` | `OBSIDIAN_SEARCH_WHOLEWORD` | on; setup also writes `1` | Match whole words only |
| `MERIDIAN_MEM_SEARCH_IDF` | `OBSIDIAN_SEARCH_IDF` | on | Weight rare words above common ones |
| `MERIDIAN_MEM_SEARCH_LENGTHNORM` | `OBSIDIAN_SEARCH_LENGTHNORM` | on | Keep long notes from winning on length alone |
| `MERIDIAN_MEM_SEARCH_TASKS_LAST` | `OBSIDIAN_SEARCH_TASKS_LAST` | on | Move task notes behind the other hits, except a first task note in first or second place, unless the query is about tasks |
| `MERIDIAN_MEM_SEARCH_LOG_WEIGHT` | `OBSIDIAN_SEARCH_LOG_WEIGHT` | `1.0` | Score factor for journal pages |
| `MERIDIAN_MEM_SEARCH_ENTITY_BOOST` | `OBSIDIAN_SEARCH_ENTITY_BOOST` | `1.25` | Score factor for people and entity notes |
| `MERIDIAN_MEM_SEARCH_STATUS_FADE` | `OBSIDIAN_SEARCH_STATUS_FADE` | `0.5` | Score factor for notes whose status says they have ended |
| `MERIDIAN_MEM_SEARCH_DEWEIGHT` | `OBSIDIAN_SEARCH_DEWEIGHT` | `0.2` | Score factor for `log.md` and the ingest library |
| `MERIDIAN_MEM_SEARCH_MAX_FILES` | `OBSIDIAN_SEARCH_MAX_FILES` | `10000` | Most notes one scan reads, newest first |
| `MERIDIAN_MEM_SCAN_CACHE_CHARS` | `OBSIDIAN_SCAN_CACHE_CHARS` | `64000000` | Size of the in-process note cache, in characters |

The local index keeps the weight of every note. When one of the four score factors changes, the next search
rebuilds the index by itself; see [the local index](#the-local-index). Sessions that run with
different values rebuild it by turns, so restart the open ones after a change.

### The local index

The index is optional and local: one SQLite full-text file per vault, kept outside the vault. With it
on, search runs over the index instead of scanning the notes, and it searches Episodes too; with it
off, search scans the notes and never reads Episodes. Setup does not turn it on.
`/meridian-memory:reindex` brings it fully up to date.

The index rebuilds itself when a new version or another score factor asks for it. A prompt never waits for
that longer than recall's deadline: recall does a share of the work at each prompt and searches what is there so
far, notes before Episodes. `/meridian-memory:reindex` does the rest in one go.

Embeddings are a further option, for the search tools only. They need the `embed` extra (`fastembed`
and `numpy`, in `pyproject.toml`) in the environment the MCP server runs in; the plugin's server command
does not add it, so as installed, search is keyword search. Recall never uses embeddings.

#### Turning on embeddings

1. Turn the index on: set `MERIDIAN_MEM_INDEX` to `1` in the `env` block of Claude Code's
   `settings.json`. Embeddings are used only inside the index search.
2. In your clone, edit `.claude-plugin/plugin.json`: in the `vault` server's `args`, after
   `"mcp<2",` add `"--with", "fastembed>=0.9", "--with", "numpy",`.
3. Run setup again with `-ReinstallPlugin`, open a new session and run `/meridian-memory:reindex`. The
   model (`MERIDIAN_MEM_EMBED_MODEL`) downloads once, on the first search that needs it.

The edit leaves the clone with a local change, and the `git checkout` of an update stops on it. Before
an update, undo it with `git -C $env:USERPROFILE\meridian checkout -- .claude-plugin/plugin.json`, and
make it again after the checkout.

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_INDEX` | `CEREBRO_INDEX` | off | `1` turns the index on |
| `MERIDIAN_MEM_INDEX_DIR` | `CEREBRO_INDEX_DIR` | `%LOCALAPPDATA%\meridian-memory\index` | Where the index files live, never inside the vault |
| `MERIDIAN_MEM_INDEX_REFRESH` | `CEREBRO_INDEX_REFRESH` | on | `0` stops a search from bringing the index up to date first |
| `MERIDIAN_MEM_REFRESH_BUDGET_S` | `CEREBRO_REFRESH_BUDGET_S` | none | Seconds one refresh may take; recall sets a third of its deadline |
| `MERIDIAN_MEM_CHUNK_CHARS` | `CEREBRO_CHUNK_CHARS` | `1200` | Characters per indexed chunk |
| `MERIDIAN_MEM_EPISODE_WEIGHT` | `CEREBRO_EPISODE_WEIGHT` | `1.0` | Score factor for Episodes |
| `MERIDIAN_MEM_EPISODE_SLOTS` | `CEREBRO_EPISODE_SLOTS` | `3` | Last places of a result list of 3 or more kept for Episodes the ranking left out |
| `MERIDIAN_MEM_SLOT_FLOOR` | `CEREBRO_SLOT_FLOOR` | `0.3` | Lowest relative score an Episode needs for such a place |
| `MERIDIAN_MEM_TIE_BAND` | `CEREBRO_TIE_BAND` | `0.9` | A note within this share of an Episode's score, with the same evidence, goes above it |
| `MERIDIAN_MEM_EPISODE_MAX_MB` | `CEREBRO_EPISODE_MAX_MB` | `64` | Most megabytes of Episodes indexed, newest first; `0` is no cap |
| `MERIDIAN_MEM_EPISODE_MAX_DAYS` | `CEREBRO_EPISODE_MAX_DAYS` | `0`, no limit | Episodes older than this many days are not indexed |
| `MERIDIAN_MEM_EMBED` | `CEREBRO_EMBED` | on when `fastembed` is installed | `0` keeps search keyword-only even then |
| `MERIDIAN_MEM_EMBED_MODEL` | `CEREBRO_EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | The local embedding model |
| `MERIDIAN_MEM_MODEL_DIR` | `CEREBRO_MODEL_DIR` | `%LOCALAPPDATA%\meridian-memory\models` | Where that model is downloaded, once |

For the two folders, an install from before the rename that has only `%LOCALAPPDATA%\cerebro\index` or
`\models` keeps using it; nothing is moved.

### Writes through the MCP server

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_BOOKKEEPING` | `OBSIDIAN_BOOKKEEPING` | on | `0` stops a write from adding its `log.md` line and running the command below |
| `MERIDIAN_MEM_POST_WRITE_CMD` | `OBSIDIAN_POST_WRITE_CMD` | none | A command run after each write, given the vault, the note and the action as its last three arguments |
| `MERIDIAN_MEM_POST_WRITE_TIMEOUT` | `OBSIDIAN_POST_WRITE_TIMEOUT` | `30` | Seconds that command may run |
| `MERIDIAN_MEM_COMMANDS_DIR` | `OBSIDIAN_COMMANDS_DIR` | the plugin's `commands` folder | Where `obsidian_list_skills` and `obsidian_get_skill` read command instructions |

### Notes and to-dos

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_SKIP_CHECKS` | `AI_FIRST_SKIP_CHECKS` | none | Comma-separated rule ids (`R1` to `R7`) the note check skips; see [the rules](../references/ai-first-rules.md) |
| `MERIDIAN_MEM_AGENT_TODOS_PAGE` | `OBSIDIAN_AGENT_TODOS_PAGE` | `Agent to-dos.md` in the tasks room | Where the agents' to-do page is written ([AGENT-NEXT.md](AGENT-NEXT.md)) |
| `MERIDIAN_MEM_AGENT_NEXT_STALE_DAYS` | `OBSIDIAN_AGENT_NEXT_STALE_DAYS` | `14` | Days after which a `next:` step is marked stale |

### Capture and the passes

Read by the PowerShell scripts, from the process environment (the protected-vault list also from your
user environment).

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_CAPTURE_HOME` | `BRAIN_CAPTURE_HOME` | see [the capture folder](capture-and-privacy.md#the-capture-folder) | The capture folder: ledger, run log, your exclusion files |
| `MERIDIAN_MEM_CAPTURE_PROJECTS` | `BRAIN_CAPTURE_PROJECTS` | `%USERPROFILE%\.claude\projects`, or `projects` under `CLAUDE_CONFIG_DIR` when it is set | Where Claude Code keeps the transcripts capture reads |
| `MERIDIAN_MEM_CAPTURE_CLAUDE` | `BRAIN_CAPTURE_CLAUDE` | found on its own | Full path of the `claude` program, when it is not found. A relative path counts as not found |
| `MERIDIAN_MEM_CAPTURE_IDLE_HOURS` | `BRAIN_CAPTURE_IDLE_HOURS` | `2` | Hours a session must be idle before the sweep extracts it |
| `MERIDIAN_MEM_CAPTURE_SWEEP_PIECES` | `BRAIN_CAPTURE_SWEEP_PIECES` | `6` | Most extract calls one sweep makes; the rest wait for the next sweep |
| `MERIDIAN_MEM_CAPTURE_CHILD` | `BRAIN_CAPTURE_CHILD` | unset | Set by Meridian on the sessions it starts, so they are never captured; do not set it yourself |
| `MERIDIAN_MEM_PROTECTED_VAULTS` | `BRAIN_PROTECTED_VAULTS` | none | `;`-separated vault folders that test and benchmark runs refuse to touch, on top of the ones Meridian finds ([protected vaults](capture-and-privacy.md#protected-vaults)) |
| `MERIDIAN_MEM_PASS_ISOLATED` | `BRAIN_PASS_ISOLATED` | off | `1` runs passes in isolated mode, on a throwaway vault that is never pushed; for benchmarks |
| `MERIDIAN_MEM_EXTRA_PROFILES` | none, new in Meridian | none | `;`-separated profile folders whose `.claude\settings.json` vault is protected too; it can only add protection |

### For tests only

These let the test suites run without touching a real profile. Leave them unset.

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_CAPTURE_TEST` | `BRAIN_CAPTURE_TEST` | off | Allows the fixed clock below |
| `MERIDIAN_MEM_CAPTURE_NOW` | `BRAIN_CAPTURE_NOW` | unset | A fixed time for capture's due checks |
| `MERIDIAN_MEM_CAPTURE_SPAWN_LOG` | `BRAIN_CAPTURE_SPAWN_LOG` | unset | Logs capture's child commands instead of starting them |
| `MERIDIAN_MEM_PASS_SPAWN_LOG` | `BRAIN_PASS_SPAWN_LOG` | unset | Logs the pass command a trigger would start |
| `MERIDIAN_MEM_TEST_REAL_PROFILE` | `BRAIN_TEST_REAL_PROFILE` | unset | The real profile the PowerShell tests must never write to |
| `MERIDIAN_MEM_TEST_ROOT` | `CEREBRO_TEST_ROOT` | unset | A sandbox folder a capture test uses |

### Recognised, not used in 0.2

These names are in the map so that an old settings file is read without surprises, but no 0.2 code acts
on them.

| Meridian name | Old name | Was |
|---|---|---|
| `MERIDIAN_MEM_FOLDERS` | `OBSIDIAN_FOLDERS` | Custom folder names; the layout is fixed in 0.2 |
| `MERIDIAN_MEM_INDEX_STALE_WARN_PCT` | `OBSIDIAN_INDEX_STALE_WARN_PCT` | A staleness warning for an earlier index |
| `MERIDIAN_MEM_BG_AGENT_ENABLED` | `OBSIDIAN_BG_AGENT_ENABLED` | A background agent; setup removes it from `settings.json`, since capture does that work |

### The config file itself

| Meridian name | Old name | Default | What it does |
|---|---|---|---|
| `MERIDIAN_MEM_ENV_FILE` | `OBSIDIAN_ENV_FILE` | `.env` in the config folder | Read this file instead |
