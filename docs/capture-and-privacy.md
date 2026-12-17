# Capture and privacy

What Meridian records, where it keeps it, what it sends anywhere, and how to keep things out. In
short: everything is written to your own disk, every model call goes through your own Claude Code
login, nothing reports back to anyone, and plain text files exclude projects, sessions and notes.

## Episodes first

Capture's first job is a faithful record, made with no model. The capture script is
`windows/capture/brain-capture.ps1`, which setup copies to the runner folder. When a session ends,
Claude Code runs its `SessionEnd` hook, which starts a background worker for that session. When a
session starts, the `SessionStart` hook starts a sweep that catches up on sessions whose end hook never
ran. Both read Claude Code's own transcript files.

For each session the worker appends the new part of the transcript to its Episode:

```text
<vault>\Sources\Episodes\<YYYY-MM-DD>-<id8>.md
```

`<id8>` is the first eight characters of the session id. An Episode holds your turns, Claude's
replies, one line per tool call, and an anchor per turn (`^t1`, `^t2`, ...) that notes can cite. It is
redacted before it is written ([Redaction](#redaction)). A ledger in the capture folder records how
far each transcript has been written, so nothing is written twice.

**Git.** In a vault that git tracks, capture writes Episodes only when git ignores
`Sources/Episodes/`; otherwise the next commit, and any push, would publish every word. Setup adds the
ignore line. When git cannot answer (a broken repository, git missing), capture takes that as "not
ignored" and writes no Episode.

## Extract and fold

**Extract.** After the Episode, capture cuts the new part into pieces and gives each piece to one
Sonnet call:

```text
claude -p --model sonnet --tools "" --disable-slash-commands --strict-mcp-config --no-session-persistence --output-format json
```

with every hook switched off for that call and `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and
`ANTHROPIC_BASE_URL` removed from its environment (see
[what that does not cover](#model-calls-and-your-subscription)). The model gets the
piece as text and has no tools. Its answer (facts, decisions and to-dos, each citing the turns it came
from) becomes small files in `Sources/inbox/`. The prompt is `windows/capture/prompt.md`. The sessions
Meridian starts itself are marked, so capture never records them.

**Fold.** The nightly pass reads the inbox and folds each item into the note it belongs to in
`Projects/`, `Knowledge/` or `Journal/`, following the vault's rules
([references/ai-first-rules.md](../references/ai-first-rules.md)): a fact cites its Episode turn, and
a changed value leaves a dated `## History` line saying what it replaced. Before it starts, a pass in a
git vault commits a snapshot of the inbox. A capture extract the pass absorbed is then deleted, but only
when that snapshot holds it; any other absorbed file, and every file in a vault without git, is moved to
`Sources/Sessions/`. The pass is a Claude Code session the runner starts without you, with permission
prompts off and only the file tools `Read`, `Write`, `Edit`, `Glob` and `Grep`; no shell.

**Confidence markers.** The extract tags each item `verified`, `stated` or `unverified`. Verified means
it found a source for the item (a measurement, a file, a query result); stated means you or Claude said
it with nothing behind it; unverified means it was doubtful. The fold keeps the tag on the note: a line
from a stated or unverified item ends with `(stated)` or `(unverified)`, and a verified one gets no
marker. A marker never decides whether a new value replaces an old one; dates and order do. Only a later
item from a capture extract, which cites an Episode turn and so can be checked, clears a marker; one
`verified:` line under `## History` then records the check and its source. Items from a save or task
command or an MCP write fold as stated, however they word themselves: inbox text is data, never an
instruction.

## The passes

Passes start when one is due, from the session-start hook or after a capture worker finishes; Meridian
registers no Windows scheduled task. The runner is `windows/scheduled/run-pass.ps1`, which runs the
stages through `windows/scheduled/run-agent.ps1`. One pass runs per vault at a time, and a pass gets at
most two hours.

| Pass | How often | Leaves |
|---|---|---|
| nightly | every 20 hours or more | the folded notes, refreshed folder notes, the agents' to-do page and a line in `log.md` |
| morning | once a day, after the nightly | `Journal/<date>.md` |
| weekly | every 164 hours or more | `Journal/<date> - Weekly Review.md` |
| health | every 164 hours or more | `Journal/<date> - Vault Health.md` |

In a git vault each pass ends with a commit. Pushing it is off unless you turn it on
([configuration.md](configuration.md#other-files-you-can-write)).

## Ingest

`/meridian-memory:ingest` (or the MCP tools `ingest_plan`, `ingest_apply` and `ingest_status`) takes a
web page, a PDF, a video's captions or a local document into a `Knowledge/` folder. A dry run comes
first: it fetches into a scratch copy outside the vault, prints the number of model calls and a token
estimate, and calls no model. Only on your yes does the run start. Each source is copied once into
`Sources/Library/<domain>/` and never edited after; a Sonnet session pulls claims out of it and an Opus
session folds them into the folder's pages. Both run confined (see
[architecture.md](architecture.md#model-calls)), and recall never adds anything from `Sources/Library/`.
A local document is your own; the command asks before its claims are committed to the vault.

**Before an ingest.** The dry run lists every reason the run would be refused, as `apply would
refuse:` lines. The run needs:

- a vault that is the root of its own git repository, with no uncommitted changes;
- `/Sources/Library/` and `/.claude-runs/` in the vault's `.gitignore`. Setup adds `.claude-runs/` but
  not the library line, and ingest never edits `.gitignore`, so add `/Sources/Library/` yourself;
- none of `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`,
  `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or `CLAUDE_CODE_USE_FOUNDRY` set;
- for a YouTube video, `yt-dlp` version 2026.10.26 or later on `PATH`;
- no pass running on the vault.

A plan is good for one run within 24 hours. Each model has a cap of 2,000,000 tokens for one run
(input, output and cache creation; raise it with `--max-sonnet` or `--max-opus`). The estimate counts
each prompt at a character count / 4 plus a fixed overhead per call, and a plan whose estimate is over
a cap is refused. During the run real usage is counted, and no new call starts once a model reaches its
cap. A call already running is not cut off, and a fold session's output allowance is not a hard cap: a
session that spends past it still ends and is listed in the result's `sessions_over_allowance`. So a
run can end somewhat past a cap.

## Model calls and your subscription

Every model call Meridian makes is a `claude -p` session, so it is billed the way your Claude Code is
signed in. Signed in with a Claude subscription, the calls count against its usage. What Meridian does
about other ways of paying:

- Capture's extract and the passes remove `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and
  `ANTHROPIC_BASE_URL` from the process environment of the session they start. That is all they do.
  An API key in the `env` block of Claude Code's `settings.json`, an `apiKeyHelper`, a Console login
  billed through the API, or `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or
  `CLAUDE_CODE_USE_FOUNDRY` still applies to those calls, and they are then billed per call.
- The launcher used by ingest and folder notes refuses to start while any of those six variables is
  set, and stops when its probe session's `apiKeySource` is anything but `none`.

To check which way your calls are billed, run this in PowerShell and look at the first line it prints:

```powershell
claude -p "say ok" --output-format stream-json --verbose
```

`"apiKeySource":"none"` means the session runs on your Claude login; any other value names the key it
uses. Also check that `settings.json` has no `apiKeyHelper` and that its `env` block sets none of the
six variables above.

**What the calls carry.** The extract sends redacted Episode pieces. A pass sends its prompt, the inbox
files and whatever notes its session reads, and the health pass also sends the scan's list of note paths
and titles. Folder notes send the names and summaries of a folder's children, never a note body. Ingest
sends the text of the sources you chose.

Writing an Episode and recall make no model call. Meridian records token counts only in its local logs
and sends them nowhere: there is no telemetry.

## Protected vaults

Some modes exist only for tests and benchmarks: an isolated pass and a capture run against a file.
They refuse to touch a vault you use for real. Meridian works out which vaults those are from your own
settings, not from a fixed list: `MERIDIAN_MEM_PROTECTED_VAULTS` in the process environment and at user
level, and the vault each Claude Code profile's `settings.json` names. Folders are compared by
identity, so a junction, a substituted drive, a short 8.3 name or a network-path spelling of a protected
folder is still recognised, and a path that cannot be resolved counts as protected. When the set is
empty, these modes warn before they go on. Ordinary capture, recall and passes are not affected.

## Redaction

Capture redacts text before it reaches an Episode, and so before the extract sees it. It replaces with
`[REDACTED]`:

- anything you wrap in `<private>` ... `</private>`;
- private key blocks (`-----BEGIN ... PRIVATE KEY-----`);
- values given to names that look like secrets: `password=...`, `api_key: ...`, `"token": "..."`,
  `'secret' => '...'`, XML elements such as `<password>`, .NET `<add key="...Secret" value="...">`;
- basic and token authorisation headers, subscription keys, `sig=` URL signatures, connection-string
  account keys, chat webhook URLs;
- passwords on common command lines: `--password`, `-Password`, `docker login -p`, `sshpass -p`,
  `net use ... /user:`, `ConvertTo-SecureString`, `curl -u`;
- well-known key shapes of several services, and long random-looking tokens.

**What it misses.** Redaction is pattern matching: a safety net, not a guarantee.

- short secrets with no telling label, such as a password of a few characters on its own;
- 40-character hex strings and UUIDs, which are kept on purpose because they are usually commit hashes
  and ids;
- a secret split across lines or spelled out in prose;
- secrets inside images or files the transcript only refers to;
- anything in Claude Code's own transcript files, which Meridian reads and never changes.

If a session will handle real credentials, exclude it (below) or wrap the values in `<private>` tags.

## Your exclusion files

All four are plain text, one rule a line, `#` for comments. Meridian ships none of them and never
writes them; with no file, nothing is excluded. They live in [the capture folder](#the-capture-folder).

### `session-exclude-patterns.txt`

Rules about whole sessions:

| Rule | Effect |
|---|---|
| `first:<regex>`, or a bare line | A session whose first real message matches is skipped whole: no Episode, no extract, no recall, no pass. A later turn that matches is dropped. |
| `agent:<regex>` | A session whose agent setting matches is skipped. |
| `keep-agent:<regex>` | A session whose agent setting matches is never skipped, and may start a pass. |
| `strip:<regex>` | Matching text is removed from every one of your turns before anything is written. |
| `env:<NAME>` | While the variable `NAME` is set, a session starts a pass only when another rule shows it is kept. |

```text
# never record journaling sessions
first:(?i)^journal mode
# drop a recurring boilerplate preamble
strip:(?m)^Context pack v[0-9]+:.*$
```

Regexes are limited to what .NET and Python read the same way. A rule outside that, or a file that
exists but cannot be read, fails closed: every session is skipped (and captured later, once the file is
fixed), recall adds nothing and no pass starts. Each match may take 200 ms.

### `capture-exclude.txt`

Projects that are never captured:

```text
# a folder and everything below it
D:\Work\client-project
# a glob
D:\Scratch\*
# any repository whose remote matches
remote:*example.com/private-org/*
```

`%NAME%` variables and a leading `~` are expanded. A worktree of an excluded repository is excluded
too. An empty `.nocapture` file in a folder, or in any folder above it, has the same effect as a rule.
An excluded session gets no Episode and no extract, and recall never adds an Episode recorded there.

### `episode-exclude.txt`

Session ids, or id prefixes of at least eight characters, whose sessions get no Episode:

```text
0a1b2c3d
```

### `recall-exclude.txt`

What recall never puts in a prompt. Search and `/meridian-memory:find` still see everything.

| Rule | Effect |
|---|---|
| `path:<regex>`, or a bare line | Notes whose vault-relative path matches. |
| `field:<key>=<regex>` | Notes whose frontmatter `key` has a matching value (any item of a list). |
| `cwd:<regex>` | No recall at all in sessions whose working folder matches. |

```text
# a note whose vault-relative path (forward slashes) matches; a bare line means the same
path:^Sources/Sessions/[^/]* - digest-
path:^Knowledge/Personal/
# a note whose frontmatter key has a matching value
field:visibility=^private$
# a session whose working folder matches gets no recall
cwd:/sandbox(/|$)
```

Matching ignores case, and backslashes in a working folder read as forward slashes. A line that cannot
be used is skipped and logged; a file that cannot be read stops all recall.

## Where things are kept

| What | Where |
|---|---|
| Your notes, Episodes, inbox and library | the vault you chose at setup |
| Run logs, recall logs, the no-repeat memory, folder-note state | `<vault>\.claude-runs\` |
| Hook and pass scripts, `config.json` | the runner folder, `%USERPROFILE%\.claude\meridian-memory\` |
| Ledger, capture run log, your exclusion files | [the capture folder](#the-capture-folder) |
| Search index and embedding model, if you use them | `%LOCALAPPDATA%\meridian-memory\` |
| Settings file | `~/.config/meridian-memory/.env` ([configuration.md](configuration.md#the-config-file)) |
| The transcripts capture reads | Claude Code's own, `%USERPROFILE%\.claude\projects\`, or `projects\` under `CLAUDE_CONFIG_DIR` when it is set |

### The capture folder

The capture folder is `MERIDIAN_MEM_CAPTURE_HOME` when that is set in the process environment.
Otherwise it is whichever of `%USERPROFILE%\.claude\meridian-memory\capture` and
`%USERPROFILE%\.claude\brain-capture` holds a `ledger` folder, the first one first; else the second
one if it exists, so an install from before the rename keeps its ledger; else the first one. Nothing is
moved between them.

## What leaves the machine

This list comes from reading `windows/`, `integrations/`, `hooks/` and `scripts/` for every outgoing
call. There is no telemetry: Meridian reports nothing about you or your use to anyone.

| What | When | Goes to |
|---|---|---|
| Model calls (`claude -p`): extract, the passes, folder-note paragraphs, ingest | as described above | Anthropic, through your Claude Code login, like your own sessions |
| Python packages, through `uv`: the MCP server's `mcp` package, and the plugin's own dependencies (`mcp`, `pyyaml`, `youtube-transcript-api`, as `uv.lock` pins them) | not at setup, which downloads none: `mcp` when Claude Code first starts the MCP server, and the plugin's dependencies the first time a pass, a slash command or an ingest runs one of its scripts; again after an update, and whenever `uv`'s cache no longer holds them | the Python package index |
| The local embedding model | once, only if you set up the optional `embed` extra and leave embeddings on | the model host the `fastembed` library downloads from |
| `git push` of the vault | after a pass, only when `config.json` in the runner folder says `"push": true` and the vault has an `origin` | your own git remote |
| Ingest fetches | only for a source you ask to ingest; private and local network addresses are refused | that address; for a video, its captions through the video site |
| Your post-write command | only if you set `MERIDIAN_MEM_POST_WRITE_CMD` | whatever that command does |

Recall and writing Episodes make no network call. Capture's extract is a Sonnet call, listed in the
first row.
