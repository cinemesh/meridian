# Changelog

All notable changes to Meridian are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## 0.2.0 (2026-12-17)

### Changed

- The README, the comparison page and the site say where the idea comes from: Andrej Karpathy's LLM Wiki.
- The comparison page, the FAQ and the site say how Meridian stands beside Claude Code's own auto memory.
- What an install from before the rename needs is under Updating in `docs/install.md`. The config folder of such an
  install is no longer read; its `.env` goes in `~/.config/meridian-memory`.
- Search and recall weigh notes by rules of their own, with the reasons in `docs/how-recall-works.md`. What a note
  is comes from the note-type table: every type of the journal room counts as a journal page, and `person` and
  `entity` are raised, with `company`, `tool` and `system` read as `entity`, and `log`, `devlog` and `worklog` as
  `dev-log`. Only the frontmatter is read, keys in any case. A paused, parked or on-hold note no longer fades; a
  migrated, retired or deprecated one now does, and so does an archived one written `Archived`. A journal page fades
  only when `superseded_by:` names its successor. The defaults moved: `MERIDIAN_MEM_SEARCH_LOG_WEIGHT` 0.75 to 1.0,
  so a journal page counts like any other note, `MERIDIAN_MEM_SEARCH_ENTITY_BOOST` 1.5 to 1.25,
  `MERIDIAN_MEM_SEARCH_STATUS_FADE` 0.6 to 0.5 and `MERIDIAN_MEM_SEARCH_DEWEIGHT` 0.15 to 0.2.
- A note gets one score and is placed by it. The plain scan scores with BM25, as the index does, and age and a newer
  note that names this one in `supersedes:` count in that score, whether or not the newer note is a hit; there is no
  second sorting of the top hits. On the invented test vaults the index puts the right note first for 17 of 18
  questions and the scan for 16; it was 14 for both. On questions made of words from a real vault's notes the index
  has the right note first a little more often than 0.1.1 and the scan nearly three times as often. With the index,
  task notes come first a little less often.
- The local index rebuilds itself once for this version, on the next search. A prompt sent meanwhile waits no longer
  than recall's own deadline.
- Search leaves out the words of a prompt that are only grammar or courtesy, by word class, and reads `doesn't` as
  its verb.
- The line of text a search hit shows comes from the place where the most words of the query meet, starts at a
  line or a word, and is at most 300 characters long. Text without spaces between words and very long links are cut
  between characters.
- Search, recall and the local index find text in Thai, Lao, Khmer, Burmese and their neighbours, and the local index
  now finds Chinese, Japanese and Korean, alone or written against English words. Before, only the plain scan did.
- The sentence above a recall block is new: it names the lines as stored data matched by word, to be checked in
  the note they come from.
- No tool reads or writes inside any folder whose name starts with a dot; the note check and the local index now
  follow that rule too, instead of a list of names.

### Fixed

- A changed score factor (`MERIDIAN_MEM_SEARCH_LOG_WEIGHT`, `_ENTITY_BOOST`, `_STATUS_FADE`, `_DEWEIGHT`) reaches a
  local index that is already built: the index keeps the factors it was built with and rebuilds itself when they
  differ. Before, it went on with the old ones.
- The pages on Meridian's scheduled tasks from before the rename no longer say that they run the new runner. They
  keep running the old one until `setup.ps1 -RemoveScheduledTasks` removes them.

## 0.1.1 (2026-12-15)

### Changed

- Setup checks every prerequisite, Python 3.13 and `settings.json` included, before it installs the plugin or
  makes the vault. A run that stops for one leaves nothing behind.
- The session-start lines about capture say `Meridian capture:` instead of `brain-capture:`, and when Claude Code
  is signed out they say so and what to do, not only `exit-1`. The copy of `settings.json` the capture installer
  keeps is now named `settings.json.bak-meridian-capture-<time>`.
- The install pages clone the release tag in one step, say that the command line is needed beside the desktop
  app, that a new terminal is needed after installing a tool, and that the first session starts the vault passes.

### Fixed

- Setup, capture and the passes find a Claude Code installed with npm (`claude.cmd`), not only `claude.exe`.
- With `CLAUDE_CONFIG_DIR` set, setup, the recall hook, capture and the passes read and write that folder, where
  `claude plugin install` puts the plugin, instead of `%USERPROFILE%\.claude`. If you installed 0.1.0 with it
  set, the old hooks are still in `%USERPROFILE%\.claude\settings.json`; remove them there by hand.
- `setup.ps1 -DryRun` on a new machine no longer warns that the vault path is missing from `settings.json`.
- No program is taken from the vault or the current folder any more. A `node.cmd`, `git.exe`, `uv.exe` or `.venv`
  there could run in place of the real one: in a pass or an ingest whose Claude Code is an older npm install, in the
  session hooks (the search for a Python at session start included), in the MCP server and in the migration. `PATH`
  entries that are relative or inside the vault are skipped, so a tool installed in the vault is no longer found.
  Not covered: a `PATH` entry that reaches the vault through a link, a short (8.3) name or a network name for its
  drive; at session start, a vault named only in the config folder from before the rename, an entry that spells the
  vault as `/proc/cygdrive/c/...`, and, when a bash shell starts the hook, one with `//` or `/./` inside it; and
  `uv` and `powershell.exe` where Claude Code itself starts them for a hook or the MCP server.
- The capture test suite needs no `python` on `PATH`; it uses Python 3.13 through uv like the rest.
- The scheduled runner now keeps the absolute folders on its own PATH that the User and Machine PATH lack,
  after the registry ones. A run started from a shell, by hand or in a CI job, whose uv or Python sat on that
  PATH only lost them, and its waiting apply, fold check and folder notes step failed. Scheduled runs and the
  passes the session hooks start already had the registry PATH and are unchanged.

## 0.1.0 (2026-12-12)

First release. Meridian is a Claude Code plugin, `meridian-memory`, that keeps a vault of plain markdown notes
as memory for your sessions. It runs on Windows.

### Added

- Recall: a prompt hook that finds the few notes that fit your prompt and puts a short, labelled brief in front
  of Claude. It is lexical, makes no model call and must pass a confidence gate before it writes anything.
  Curated Projects and Knowledge notes that clear the gate lead the brief, so Episodes cannot push them out. It
  adds at most 2 notes and 800 characters, stays silent when nothing fits, does not repeat what it showed in the
  session's last few prompts, and never injects the index, the rules note, the log, Home, the capture inbox,
  fetched library copies or run folders.
- Capture: session end and session start hooks that write each session word for word, redacted and with no
  model call, into `Sources/Episodes/`. Extraction into notes is a separate step whose lines cite the turns they
  came from. Rules you write yourself exclude sessions and projects from capture and recall.
- Confidence markers: a value that nothing checked ends with `(stated)` or `(unverified)` in its note, and only
  a later capture extract can clear the marker.
- The nightly fold: typed page schemas, a fold report, a check for folded claims, and a run guard
  that commits and pushes nothing when a pass changed the vault's git hooks, git config or `.claude` folder.
- Protected vaults are worked out from your own settings, not from a fixed list.
- Every model call runs on your Claude subscription. The code that starts one removes the API-key variables, and
  nothing is sent to report on Meridian's use.
- An MCP server for the vault: lexical search, navigation tools, and a write guard that checks every change it
  makes.
- An optional local search index, with optional local embeddings that only the search tools use. On the
  vector side a note's weight only nudges the order: a document ranks on its cosine times its weight to the
  power 0.25.
- Ingest: fetching outside material into `Sources/Library`, with a ledger, a confined launcher for the model
  steps, extraction with citations, a fold into Knowledge pages, a lint for ingest pages and a publish step. The
  `ingest` command and its MCP tools print the expected number of model calls and a token estimate, with a fixed
  overhead for each call and each fold session, before any call, and `--dry-run` stops there.
- Folder notes: one note per wiki folder, with a paragraph on what it holds, a map of its children built by
  code, and a `vocabulary:` line of its children's most-used link targets and tags, built by code and refreshed
  on every run.
- Agent to-dos: one `next:` step per project note and a generated page that lists them.
- A compaction pointer: after Claude Code compacts a session, the session loader writes its Episode up to that
  point and names the file, so the early turns stay reachable.
- A note-check hook, written in Python, that reports vault notes that break the writing rules after a write or
  edit. It only reports.
- A fixed vault layout, kept in one module per language and checked for agreement by a test, with a migrator that
  can apply, reverse and recover a move.
- A folder map, a vault schema and a rules note template; vault pages written by code (Home, the Bases, a rules
  file and an inbox README).
- A skill, `meridian`, and twelve slash commands.
- `run-agent.ps1 -Isolated`, for benchmarks: it reads nothing under `~\.claude` (no plugin registry, runner
  config, `settings.json` or sign-in file), so a run's token count is its own. It is handed its vault, a plugin
  root and a protected list, refuses a vault that is a drive root or holds a protected vault, and writes each
  pass's token usage to `runs.jsonl` in the vault's run folder.
- Every setting readable under a `MERIDIAN_MEM_` name, with the older name still read as a fallback.
- A recall replay tool that runs recorded prompts against a copy of a vault and compares two builds of the hook.
- Windows setup with `-DryRun`, scheduled passes and capture, each with its own test suite.
- Continuous integration for the Python tests, the lint and the Windows suites, on Windows; a security policy, a
  code of conduct and a contributing guide.

### Changed

- Search needs no network service. Embeddings are optional and local.
- Runner prompts and capture take folder names from the layout modules instead of writing them into the text.
- The runner and capture skip their work while a layout migration is in progress.
- Capture keeps its data in `.claude\meridian-memory\capture` under your profile. An install that already has
  the older capture folder keeps using it.
