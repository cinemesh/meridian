# Meridian on Windows

The Windows scripts in detail: what setup installs, how the passes start and stop, what capture
writes, and the entry points a benchmark harness can drive. The steps to install, update and remove
Meridian are in [docs/install.md](../docs/install.md); this page does not repeat them.

## Setup

`windows\setup.ps1` runs from a clone of the repository; the clone is the plugin's marketplace, so
Claude Code loads whatever is checked out there. The switches, what each step changes and how to undo
it are in [docs/install.md](../docs/install.md#setup-switches). In short, setup:

1. checks for Claude Code, Git for Windows and uv, and stops with a `STOP:` line and the fix when one is
   missing;
2. adds the clone as a marketplace and installs `meridian-memory@meridian-memory`, unless that version
   is installed already (`-ReinstallPlugin` forces it, `-SkipPlugin` skips it). With
   `-RemoveOldPlugin`, once the new plugin is in, it uninstalls the plugin under its id from before the
   rename and removes that marketplace;
3. creates the vault when the folder is missing (`-VaultPath`, default `%USERPROFILE%\Brain`, or the
   vault `settings.json` already names; a different one needs `-NewVault`). In a git vault it adds
   `.claude-runs/` and the Episodes folders to `.gitignore` when git does not ignore them yet;
4. copies the recall shim, the folder-name file, the to-do tidy and the pass scripts to the runner
   folder `%USERPROFILE%\.claude\meridian-memory\` (`-Target`);
5. sets the vault path, recall on and whole-word search in `settings.json`'s `env`, and the recall
   hook, which runs the Python 3.13 that `uv python find --system 3.13` names directly, because it fires
   on every prompt. After you reinstall or upgrade Python, run setup again;
6. runs `capture\install.ps1`: the two capture hooks, `cleanupPeriodDays` 365 when unset, and on the
   first install a ledger that marks every existing transcript as read.

Setup writes `settings.json` only when something in it changes, keeps every other key with its order
and spelling, and saves a `settings.json.bak-<tag>-<time>` copy first. It registers no scheduled task.
Running it again is safe. `-DryRun` prints each change as a `would ...` line, the `settings.json` lines it
would remove and add included, and changes nothing.

### Older installs

A setup from before the rename used another runner folder beside this one. A rerun points the hooks at
the new folder and leaves the old folder, the old capture folder and the old index folder as they are;
nothing moves, renames or deletes them. Older installs also registered four Windows scheduled tasks
([their names](../docs/install.md#from-an-install-before-the-rename)). Setup names them while they are there; run it
with `-RemoveScheduledTasks` to remove them. It removes only those four, by exact name in the root
folder, only once the session-start hook that replaces them is installed, and only a task whose action
runs `run-agent.ps1` from the runner folder or the older one beside it. Setup does not change them:
until they are removed they keep running the old runner from its old folder, beside the passes that now start
with a session.

## How the passes start

There is no timer and no scheduled task. A pass starts when one is due:

- **At session start.** The capture hook that runs at every Claude Code session start (new, resumed,
  and after a compaction) reads `<vault>\.claude-runs\last-run.txt`, the runner's record of every run.
  If a stage is due and no pass is running, it starts `run-pass.ps1` from the runner folder in the
  background and returns.
- **After capture.** When capture finishes a closed session, it runs the same check.
- **Due means:** nightly, when the last good nightly is 20 hours old or more; morning, once a calendar
  day, after the nightly; weekly and health, when their last good run is 164 hours old or more.
- **Retries:** a failed stage is not tried again in the same pass. A later trigger tries it again at
  least 60 minutes after the failure, at most 2 failed attempts a stage a day. After the second, the
  stage has given up for the day and the session-start line says so.
- **One at a time.** A pass holds a lock named after the vault (a Windows mutex, which Windows releases
  if the pass dies). A second trigger while a pass runs starts nothing. `run-agent.ps1` run by hand takes
  the same lock: it waits up to 25 minutes, then stops as `BUSY`.
- **Kept awake, limited.** The pass keeps the PC from sleeping while it runs, and the whole sequence
  gets 2 hours. A due stage that would start with less than 10 minutes left gets a `BUDGET` record and
  runs at the next trigger. The limit is per pass: the pass's own session is captured when it ends,
  which runs the due check again, so a stage the limit cut can start a new pass at once.
- **No window.** The pass starts detached, outside Claude Code's process tree, so closing the session
  does not stop it, and hidden from the start.
- **Not from an excluded session.** A session your session rules exclude starts no pass. While a
  variable named by an `env:` rule is set, a session starts a pass only once a `keep-agent:` rule shows it
  is kept.
- **Not from a session open in the vault.** A session whose working folder is the vault, a protected
  vault or a folder inside one never starts a pass, because the pass's agent writes into the vault. The
  session-start line says so. A pass started from another session still runs while you work there.

The session-start line `Meridian: last OK nightly was N h ago` gives the reason the nightly has not run:
a pass starting now, one running since a given time, the next try, given up for today, the 2-hour limit,
a session your rules bar, a session open in the vault, or stopped by you.

### Stopping a pass

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\run-pass.ps1" -Vault <vault> -Stop
```

This ends the running pass: it kills the pass and its agent, frees the lock and records `STOPPED` for
the stage that was running. `STOPPED` is not a failed attempt, and while it is dated today no trigger
starts a pass; the next day they start again. What the agent had written stays in the vault, not
committed, until the next pass commits it. With nothing running it says so and exits 0; it exits 3 and
kills nothing when the lock is held by something that is not a pass.

To undo a stop for today, either run `run-pass.ps1 -Vault <vault>` by hand, which runs whatever is due
at once in that window (closing the window kills it), or delete today's `STOPPED` line from
`<vault>\.claude-runs\last-run.txt`, and the next session start launches the pass as usual.

### Logs

In `<vault>\.claude-runs\`: `pass-<date>.log` (each pass: what was due, each stage, the lock, keep-awake),
`scheduled-<mode>-<date>.log` (each stage's run), `last-run.txt`, and `pass.json` while a pass runs.

## What capture writes

- **The Episode:** the whole session, word for word, in `Sources/Episodes/<first-turn day>-<id8>.md`,
  with no model call and no length cap: your words, the replies and one line per tool call (the command
  or path, at most 200 characters), never tool output, with secrets redacted. It is written when you
  close the session, or after 15 minutes idle for one left open. A session resumed later gets a new
  section in the same file.
- **The extract:** when you close the session, or after 2 hours idle, a background job sends the
  sections not yet extracted to Sonnet, cut at turn boundaries into pieces of at most 100,000
  characters. Each piece leaves one file, `Sources/inbox/extract-<episode>-s<n>-p<k>.md`, linking the
  Episode turns it came from; an answer of `NOTHING` writes none. The catch-up sweep at session start
  sends at most 6 pieces (`MERIDIAN_MEM_CAPTURE_SWEEP_PIECES`); the rest wait for the next sweep.
- **No Episode means no extract.** In a git vault an Episode is written only when git ignores
  `Sources/Episodes/`. Otherwise the session gets nothing, the run log has a `skipped:not-ignored` line,
  and your next session starts with a warning line. The same warning shows when an extract finds no
  Episode section to read (`skipped:no-episode`).
- **The run log** is `runs.jsonl` in the capture folder, one line per session.

The exclusion files (`session-exclude-patterns.txt`, `capture-exclude.txt`, `episode-exclude.txt` and
`recall-exclude.txt`) and where the capture folder is are described in
[docs/capture-and-privacy.md](../docs/capture-and-privacy.md#your-exclusion-files). Two details that
matter on Windows: the files may be UTF-8 or UTF-16, and in `capture-exclude.txt` a rule on the folder
that holds a repository's worktrees is the only rule that still covers a worktree after it is deleted.

### Backfill

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\brain-capture.ps1" -Backfill -Vault <vault> -LedgerDir <folder> -DryRun
```

Backfill writes, with no model call, the Episodes live capture never wrote: sessions from before capture
wrote Episodes, and parts it passed over (for example while the vault did not ignore
`Sources/Episodes/`). It honours the exclusion files, refuses while git does not ignore Episodes, while
a layout migration runs, and when `-LedgerDir` or its backup would sit inside the vault, and leaves
running sessions and queued extracts to live capture. Each backfilled session's ledger moves to the end
of its transcript before its sections are written, so no extract follows. Before writing, it keeps a
backup in a `backfill-<time>` folder next to `-LedgerDir`: those sessions' ledger files, a copy of each
Episode file it appends to, and a `manifest.json` of the files it writes. To roll back, delete the files
the manifest marks new, put back the appended ones from the backup's `episodes` folder, and restore the
ledger files of the manifest's sessions only, deleting the ledger of a session that had none. Never
restore the whole ledger folder: live capture keeps moving the other sessions' ledgers. With `-DryRun`
it lists the exclusion files read and each session it would write, and writes nothing. A second run
writes nothing.

## Which plugin folder runs

Claude Code loads a plugin from a folder-source marketplace in place (`claude plugin list --json` shows
`readFromFolder`), while `installed_plugins.json` can keep an `installPath` that points at an old cache.
The recall shim and `scheduled\plugin-root.ps1` therefore look for `meridian-memory@meridian-memory`
first, then for the id the plugin had before the rename, and for each they try the
marketplace folder in `known_marketplaces.json` (a `directory` source that holds the plugin) before
`installPath`. Both read the JSON files and never run `claude`. So a new checkout in the clone reaches
recall at once; the copies in the runner folder change only when setup runs again.

If recall or the health pass seems to run old code, check that `known_marketplaces.json` lists
`meridian-memory` with `"source": "directory"`, and that the folder exists and holds
`hooks\obsidian-recall.py` and `scripts\vault_health.py`.

## Driving the real paths from a benchmark harness

Two entry points run the real capture and nightly code against a throwaway vault, with no Claude Code
session, no ledger and no hook state. Both use your Claude login with the three API variables removed
(see [what that covers](../docs/capture-and-privacy.md#model-calls-and-your-subscription)), and refuse a
[protected vault](#protected-vaults) however its path is spelled. The vault must exist already, made by
`scripts\bootstrap_vault.py`. The commands run the installed copies in the runner folder.

```powershell
# 1. One session's Episode, with no model call. Exit 0: written; 1: not.
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\brain-capture.ps1" -TranscriptFile <session.txt> -Vault <vault> -Date <yyyy-mm-dd> [-SessionId <id>]
# 1b. The extract of that Episode, as live capture runs it. Exit 0: extracted or nothing; 1: failed.
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\brain-capture.ps1" -ExtractEpisode <episode file> -Vault <vault>
# 2. The nightly pass over that vault's inbox; the lock, the log and the commits stay in the vault.
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\run-agent.ps1" -Mode nightly -Vault <vault> -Isolated [-Today <yyyy-mm-dd>]
```

- **Transcripts.** Plain text goes into the Episode as written, after redaction: a header line with the
  session date, then one `Name: text` line per turn. A file that starts with `{` is read as Claude Code
  JSON lines, as the hooks read it. `-Date` sets the Episode's file name and `date:`; `-SessionId`
  defaults to the file name, or the session id inside the JSON lines.
- **Capture in file mode** reads and writes nothing in the capture folder and applies no session rules.
  Two runs with the same `-Date` and `-SessionId` append a second section to the same file.
- **`-Isolated`** keeps push off whatever `config.json` says, runs `git init` in a vault with no
  repository, takes that vault's own lock and logs inside it. `run-pass.ps1 -Vault <vault> -Isolated`
  runs a throwaway vault's due stages the same way, and `MERIDIAN_MEM_PASS_ISOLATED=1` makes the
  session-start trigger add it. `run-agent.ps1 -DryRun` stops before the agent starts. The agent's own
  settings pin the vault path to the throwaway vault and mark it as a Meridian child session, so neither
  your `env` block nor your capture hooks reach your real vault.
- **`run-agent.ps1 -Isolated` also reads nothing under `~\.claude`**, so a benchmark's token count is its own. It needs `-Vault`
  (it never takes the vault `MERIDIAN_MEM_VAULT_PATH` names), a plugin root (`-PluginRoot <folder>`, else
  `MERIDIAN_MEM_PLUGIN_ROOT`; the plugin registry is not read) and a protected list in the environment (no
  `settings.json` is read, so an empty list refuses the run). It skips the sign-in check, leaving it to the
  agent, and passes `--isolated` to the folder-notes step so the launcher's probe does not open your `CLAUDE.md`
  or memory files. Each pass adds one line to `<vault>\.claude-runs\runs.jsonl` with the mode, the outcome, `exit`,
  `ts`, the seconds and the four token counts. Without `-Isolated` nothing changes. `run-pass.ps1 -Isolated` is not covered by
  this: it still reads each profile's `settings.json` for its own vault check (which can only add refusals), and it
  falls back to `MERIDIAN_MEM_VAULT_PATH` when given no `-Vault`; the `run-agent.ps1 -Isolated` stages it starts follow
  the rules above. Use `run-agent.ps1` directly when a count must be free of `~\.claude`.
- **`-Today`** (with `-Isolated` only) is the replayed day: the prompt uses it for every "today", and the
  to-do tidy ages items against it.

### Protected vaults

No vault is written into the code. The protected set is worked out each time from:

1. `MERIDIAN_MEM_PROTECTED_VAULTS` in the process environment (`;`-separated, under either of its names);
2. the user-level environment (the registry's `HKCU\Environment`, which a redirected `USERPROFILE`
   cannot move): the same list, and the vault its vault-path setting names;
3. the vault each profile's `.claude\settings.json` names, for every profile: `%USERPROFILE%`, the
   profile folder Windows itself reports, and the folders in `MERIDIAN_MEM_EXTRA_PROFILES`
   (`;`-separated; it can only add protection), and the `settings.json` in `CLAUDE_CONFIG_DIR` when it is
   set.

Folders are compared by identity, so case, a trailing slash, quotes, junctions, substituted drives and
8.3 short names all reach the same folder; a path that cannot be resolved counts as protected. Write
entries as absolute paths. The harness entry points also refuse a `-Vault` that is a folder holding a
protected vault, and a drive or share root; a relative `-Vault` is resolved to an absolute path first. With
nothing configured no vault is protected: a run that reads `settings.json` says so in its warning stream and
log, then runs. `run-agent.ps1 -Isolated` and capture's file mode read no `settings.json` (source 3 is
dropped), so with no list in the environment they refuse to run (`failed:no-protected-list` in file mode).
Ordinary passes and capture still run in the vault `settings.json` names; a protected vault is refused only
by `-Isolated` runs, capture's file mode, a `-LedgerDir` inside it, and a session open inside it. To protect
your vault on a machine, set the user-level variable once:

```powershell
[Environment]::SetEnvironmentVariable('MERIDIAN_MEM_PROTECTED_VAULTS', '<your vault>', 'User')
```

The launcher for ingest and test arms (`scripts\ingest\launch.py`) works out the same set, and also
counts the vault the parent process's environment names. With `MERIDIAN_MEM_ISOLATED=1` it drops source 3
the same way, and an arm launch with no list then refuses.

## Known limits

- The passes need Claude Code's sign-in on disk (`.credentials.json` in `%USERPROFILE%\.claude\`, or in
  `CLAUDE_CONFIG_DIR` when it is set, written when you sign in through the CLI). A desktop-app-only user may need to run `claude` once to sign in;
  the nightly log says so when it is missing.
- A pass starts only when a Claude Code session starts or capture finishes one: on a PC where nobody
  opens Claude Code, none runs.
- A pass may run while you work. A session opened in the vault does not start one, but a pass started
  from another session neither waits nor stops for it. `run-pass.ps1 -Stop` ends a pass.

## Tests

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\tests\run-all.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File windows\capture\tests\run-all.ps1
```
