# Meridian

Meridian is a long-term memory for Claude Code, kept as a folder of Markdown notes on your own Windows
machine. It records each session word for word, folds what the sessions settle into curated notes once
a day, and puts the few lines that answer your next prompt in front of Claude before it replies.

Meridian is an upgrade of the [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f),
Andrej Karpathy's idea that an LLM should build and maintain a wiki of linked Markdown files from your
sources, instead of searching the raw documents again for every question. Meridian adds three things: it
captures your Claude Code sessions as a source without being told to, folds them into the notes in a daily
pass, and recalls a few lines from the notes before a prompt when the words match. The idea is his; he is
not involved in Meridian.

## Why

A new Claude Code session starts with a fresh context window. It gets your `CLAUDE.md` files and, with
[Claude Code's own memory](docs/comparison.md#beside-claude-codes-own-memory), the notes Claude chose to
write for that repository. The rest of what you settled yesterday, such as why a library was turned down
or the next step on another project, you paste back or keep in a file by hand. Meridian does that
bookkeeping:

- nothing hangs on remembering to save: every session is kept as an Episode, a redacted transcript that
  a script writes without any model call;
- the notes stay true instead of piling up: a nightly pass merges new facts into the note they belong
  to, records what each one replaced, and cites the Episode line it came from;
- recall stays small and quiet: at most 800 characters per prompt, and nothing when the match is weak.

The vault is plain Markdown in a fixed set of folders, so you can open it in Obsidian or any editor,
keep it in git, and read every word Claude is given.

## How it works

1. **Capture.** When a session ends, and on a catch-up sweep when one starts, a PowerShell hook appends
   the new part of the transcript to `Sources/Episodes/<date>-<id8>.md` in your vault: your turns,
   Claude's replies and one line per tool call, with secrets redacted. No model is involved.
2. **Extract.** One Sonnet call with no tools reads each new piece of an Episode and leaves the facts,
   decisions and to-dos it finds in `Sources/inbox/`, each citing its Episode lines.
3. **Fold.** A pass that the next session starts when it is due merges the inbox into the notes in
   `Projects/`, `Knowledge/` and `Journal/`, keeps a dated history of replaced values, and refreshes
   the folder notes. A value nobody checked keeps a `(stated)` or `(unverified)` marker.
4. **Recall.** Before each prompt, a hook runs one keyword search of the vault, checks that the best
   match is a real one, and adds a short block (at most 2 search hits and 800 characters, marked as
   data and not instructions) or nothing. It makes no model call.
5. **Tools.** During a session Claude can search, read, list and edit the vault through the plugin's
   MCP server, and you have the plugin's slash commands.

[docs/architecture.md](docs/architecture.md) has the whole picture.

## Quick start

You need Windows 10 or 11 and, before you run setup:

- the Claude Code command line (native or npm install), signed in with a Claude subscription. Start
  `claude` once and get past the theme screen, so that `%USERPROFILE%\.claude\settings.json` exists;
  `claude --version` alone does not create it;
- Git for Windows;
- [uv](https://docs.astral.sh/uv/), and Python 3.13 through it: `uv python install 3.13`.

Setup checks that all of these are there (not that you are signed in) before it changes anything, and stops
with a `STOP:` line when one is missing.
[docs/install.md](docs/install.md#before-you-start) has a check for each. After installing any of them,
open a new terminal, so that it is on `PATH`. Then, in PowerShell:

```powershell
git clone --branch v0.2.0 -c advice.detachedHead=false https://github.com/cinemesh/meridian.git $env:USERPROFILE\meridian
powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath $env:USERPROFILE\Notes
```

Keep the clone where it is: it is the plugin's marketplace, and Claude Code loads the plugin from it.
If `settings.json` already names a vault and you want a new one at another path, add `-NewVault`;
without it setup stops rather than switch you to a second, empty vault.

Setup installs the plugin `meridian-memory@meridian-memory` from your clone, creates the vault if the
folder does not exist, and copies the hook and pass scripts to `%USERPROFILE%\.claude\meridian-memory\`.
In `settings.json`, after saving a copy of it, it adds the recall and capture hooks, `env` entries for
the vault path, recall and whole-word search, and `cleanupPeriodDays` 365 unless you have set it
(capture reads Claude Code's transcripts, which Claude Code deletes after 30 days by default). Capture
starts from setup: what your transcripts already hold is not captured. Open a new Claude Code session
and try `/meridian-memory:world`. [docs/install.md](docs/install.md#what-setup-changes) lists every
change.

The first session you open outside the vault also starts the vault passes in the background: on a new vault
none has run yet, so all four (nightly, morning, weekly, health) are due and run one after another. They use
your Claude Code usage like any other session ([Cost](#cost)).

[docs/install.md](docs/install.md) covers every switch, updates and removal. An agent installing
Meridian for someone should read [INSTALL_FOR_AGENTS.md](INSTALL_FOR_AGENTS.md).

## Cost

- **Money:** Meridian's model calls are `claude -p` sessions, so they are billed the way your Claude
  Code is signed in. Signed in with a Claude subscription, they count against its usage. Meridian
  removes `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_BASE_URL` from the sessions it
  starts, but an API key, key helper or cloud-provider setting in your Claude Code settings still
  applies to capture and the passes; only the ingest and folder-note launcher checks and refuses.
  [How to check](docs/capture-and-privacy.md#model-calls-and-your-subscription).
- **Usage:** the extract (one short Sonnet call per new piece of an Episode), the nightly and morning
  passes (daily), the weekly review and the health pass (weekly), folder notes (a Sonnet call per
  changed folder) and any ingest you start all count like other Claude Code use. Writing Episodes and
  recall make no model call.
- **Machine:** no server and no service. The MCP server runs only while a session is open.

## Privacy

**Where things are kept.** On your machine: the vault folder you choose, a runner folder under
`%USERPROFILE%\.claude\meridian-memory\`, and, if you turn it on, a search index under
`%LOCALAPPDATA%\meridian-memory\`. Episodes are word-for-word records of your sessions after redaction,
and redaction catches common secret shapes, not all of them. In a vault that git tracks, capture writes
Episodes only while git ignores them. Setup adds the ignore line when the vault is a git repository at the
time it runs; if you make the vault one later, run setup again, because until then capture writes no
Episodes. Plain-text exclusion files keep
whole projects, sessions or notes out. See [docs/capture-and-privacy.md](docs/capture-and-privacy.md).

**What leaves the machine.** Model calls go to Anthropic through your Claude Code login, like your own
sessions. They carry redacted Episode pieces (the extract), the inbox and the notes a pass reads (the
passes), folder listings with their summaries (folder notes) and the text of the sources you ingest.
Besides those: `uv` downloads Python packages, an optional embedding model downloads once if
you set it up, the vault is pushed to git only if you turn that on, and ingest fetches only the sources
you give it. There is no telemetry. The full list is in
[docs/capture-and-privacy.md](docs/capture-and-privacy.md#what-leaves-the-machine).

## Status

Version 0.2, for one Windows user and one vault. Capture, the passes and setup are PowerShell scripts;
macOS and Linux are not supported. Search is keyword search as installed; local embeddings, for the
search tools only, need a change to the plugin's server command
([how](docs/configuration.md#turning-on-embeddings)). [docs/faq.md](docs/faq.md) lists the known limits.

## Documentation

The documentation site is <https://cinemesh.github.io/meridian/>. In this repository:

| Page | What it covers |
|---|---|
| [docs/install.md](docs/install.md) | Setup and its switches, what setup changes, updating, removing |
| [docs/configuration.md](docs/configuration.md) | Every setting, its default, and the config file |
| [docs/architecture.md](docs/architecture.md) | The parts, how data moves, the files on disk, what runs when |
| [docs/how-recall-works.md](docs/how-recall-works.md) | What recall adds, when it stays silent, and its limits |
| [docs/capture-and-privacy.md](docs/capture-and-privacy.md) | Episodes, extract and fold, redaction, exclusions, network |
| [docs/benchmarks.md](docs/benchmarks.md) | How Meridian is measured, and the results |
| [docs/faq.md](docs/faq.md) | Common questions and known limits |
| [docs/comparison.md](docs/comparison.md) | How Meridian differs from the LLM Wiki and from other ways to give Claude a memory |
| [docs/AGENT-NEXT.md](docs/AGENT-NEXT.md) | The `next:` field, the agents' to-do page and Waiting on you |
| [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) | How to set up, test and send a change |
| [windows/README.md](windows/README.md) | The Windows scripts in detail |
| [references/ai-first-rules.md](references/ai-first-rules.md) | The rules every note in the vault follows |

## Licence

MIT; see [LICENSE](LICENSE).
