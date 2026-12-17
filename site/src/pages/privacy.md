---
title: Privacy and what leaves your machine
description: Where Meridian keeps things, what each model call carries, what redaction catches and misses, and the full outbound list.
---

Everything Meridian keeps is written to your own disk. Every model call goes through your own Claude Code login. Nothing reports back to anyone, and plain-text files exclude projects, sessions and notes.

## Where things are kept

| What | Where |
|---|---|
| Your notes, Episodes, inbox and library | the vault you chose at setup |
| Run logs, recall logs, the no-repeat memory, folder-note state | `<vault>\.claude-runs\` |
| Hook and pass scripts, `config.json` | the runner folder, `%USERPROFILE%\.claude\meridian-memory\` |
| Ledger, capture run log, your exclusion files | the capture folder |
| Search index and embedding model, if you use them | `%LOCALAPPDATA%\meridian-memory\` |
| Settings file | `~/.config/meridian-memory/.env` |
| The transcripts capture reads | Claude Code's own, `%USERPROFILE%\.claude\projects\`, or `projects\` under `CLAUDE_CONFIG_DIR` when it is set |

> [!WARNING]
> **Episodes are plain text.** They are word-for-word records of your sessions after redaction, and they are not encrypted. In a vault that git tracks, capture writes Episodes only while git ignores them, and setup adds the ignore line. If you move or share the vault by some other route than git, the Episodes go with it.

## What the model calls carry

- **The extract** sends redacted Episode pieces.
- **A pass** sends its prompt, the inbox files and whatever notes its session reads. The health pass also sends the scan's list of note paths and titles.
- **Folder notes** send the names and summaries of a folder's children, never a note body.
- **Ingest** sends the text of the sources you chose.

Writing an Episode and recall make no model call.

## What leaves the machine

This is the full list. There is no telemetry: Meridian reports nothing about you or your use to anyone.

| What | When | Goes to |
|---|---|---|
| Model calls (`claude -p`): extract, the passes, folder-note paragraphs, ingest | as described above | Anthropic, through your Claude Code login, like your own sessions |
| The MCP server's `mcp` package | when the MCP server first starts after an install or update and uv has no cached copy: it runs through `uv run --with "mcp<2"` | the Python package index |
| A Python 3.13 | only if none is installed: setup's vault step and the note-check hook run through `uv run --python 3.13`, which can fetch one | uv's Python download source |
| The local embedding model | once, only if you set up the optional `embed` extra and leave embeddings on | the model host the `fastembed` library downloads from |
| `git push` of the vault | after a pass, only when `config.json` in the runner folder says `"push": true` and the vault has an `origin` | your own git remote |
| Ingest fetches | only for a source you ask to ingest; private and local network addresses are refused | that address; for a video, its captions through the video site |
| Your post-write command | only if you set `MERIDIAN_MEM_POST_WRITE_CMD` | whatever that command does |

Recall and writing Episodes make no network call.

## Redaction

Capture redacts text before it reaches an Episode, and so before the extract sees it. It replaces with `[REDACTED]`:

- anything you wrap in `<private>` ... `</private>`;
- private key blocks (`-----BEGIN ... PRIVATE KEY-----`);
- values given to names that look like secrets: `password=...`, `api_key: ...`, `"token": "..."`, XML elements such as `<password>`;
- basic and token authorisation headers, subscription keys, `sig=` URL signatures, connection-string account keys, chat webhook URLs;
- passwords on common command lines: `--password`, `-Password`, `docker login -p`, `sshpass -p`, `net use ... /user:`, `ConvertTo-SecureString`, `curl -u`;
- well-known key shapes of several services, and long random-looking tokens.

### What redaction misses

Redaction is pattern matching: a safety net, not a guarantee. It misses:

- short secrets with no telling label, such as a password of a few characters on its own;
- 40-character hex strings and UUIDs, kept on purpose because they are usually commit hashes and ids;
- a secret split across lines or spelled out in prose;
- secrets inside images or files the transcript only refers to;
- anything in Claude Code's own transcript files, which Meridian reads and never changes.

> [!TIP]
> **Handling real credentials in a session?** Exclude the session or the project, or wrap the values in `<private>` tags. See [Keep sessions, projects and notes out](exclusions.md).

## Next steps

:::cards
- [Security](security.md) | Memory poisoning and unattended passes.
- [Cost and your subscription](cost.md) | How the model calls are billed.
:::
