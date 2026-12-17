---
title: Security
description: What makes the vault sensitive, what Meridian does about each risk, what it does not, and how to report a problem.
---

Meridian reads your Claude Code sessions and keeps what they say in a folder of plain files. That makes the folder sensitive. A few things in how it works can hurt you if you do not know about them. This page lists them.

## Episodes are plain text

Capture writes each session word for word, after redaction, into `Sources/Episodes/`. The files are not encrypted. Setup adds the folder to the vault's `.gitignore` when the vault is a git repository, and capture refuses to write an Episode into a git vault that does not ignore it. If you move or share the vault by some other route than git, the Episodes go with it.

## Claude Code keeps its own transcripts

Capture reads the transcripts Claude Code writes under your profile. Those files hold whatever was typed, pasted or printed in the session, secrets included, whatever Meridian does afterwards. Setup raises `cleanupPeriodDays` to 365 when you have not set it, so the transcripts stay a year instead of a month. Redaction protects the vault, not those files.

## Memory poisoning

Text captured from one session can come back in a later prompt. Anyone who can get words into a session, such as a web page Claude read, a file in a repository or a pasted email, can in principle plant a line that recall later shows to Claude. Meridian **reduces** this; it does **not** defend against it:

- **Recall is lexical.** One keyword search per prompt, with no model call and no embeddings, and a confidence gate that keeps it silent unless the best match is a real one.
- **The block is capped.** At most 2 notes, 800 characters in all, 220 characters a line. Curated Projects and Knowledge notes that clear the gate lead it, so Episode lines only fill what they leave.
- **It is labelled.** Recall marks what it adds as stored data and not instructions, fences it, and rewrites role markers such as `USER:` so old text never reads as a turn of the current chat.
- **It stays quiet.** Nothing when nothing matches well enough, or when everything it found was shown in the session's last few prompts.
- **Your exclusions hold.** Excluded sessions are not recalled, nor are notes your recall rules exclude or Episodes from excluded projects.
- **Some places are never added**: the index, the rules note, the log, Home, the capture inbox, fetched library copies and run folders.

The `(stated)` and `(unverified)` markers tell you which values nobody checked. A marker is a hint for a reader, not a defence.

> [!WARNING]
> **These limits shrink the room an attacker has. They do not stop a determined one.** Read what Claude says it remembers, and do not point Meridian at a vault that holds text you do not trust.

## Unattended passes

Meridian can run Claude without you watching: the passes, the extract of session text, and ingest.

- **The pass** runs `claude -p --dangerously-skip-permissions` with only the tools `Read`, `Write`, `Edit`, `Glob` and `Grep`, and the vault as its working folder. Permission prompts are off. The tool list leaves out a shell, but nothing in these flags keeps Write and Edit inside the vault: a pass can change any file your account can write. The prompts tell it where to work; the flags do not enforce it. After the pass, the runner checks the vault's `.git/hooks`, `.git/config` and `.claude`, and when any of them changed it commits nothing, pushes nothing and leaves the vault for you to inspect.
- **The extract** runs after each session without anyone watching. It has no tools at all, loads no hooks and writes no transcript of its own.
- **Ingest** runs through a launcher with `--restricted --permission-mode dontAsk`, a fixed tool list and an empty MCP config. For the step that writes notes, a deny list covers `.git`, `.claude`, `.claude-runs`, `Sources`, the log and `_system`.

> [!DANGER]
> **Run the passes only on a vault you could restore** from a backup or from git.

## Subscription only, no telemetry

Every model call is a `claude -p` session on your own Claude Code login. The extract and the passes remove the API-key variables from the session's environment, and the ingest launcher refuses to start while any API-key or cloud-provider variable is set. Meridian sends no telemetry and makes no call to report on its own use. See [Cost and your subscription](cost.md).

## Ingest and the library

Fetched pages and documents are copied into `Sources/Library`. That folder is never added to a prompt, and the MCP server cannot write to it. Setup does not add it to the vault's `.gitignore`; add `/Sources/Library/` yourself if the vault is a git repository and you do not want copies of outside material committed.

## Report a vulnerability

Use GitHub's private vulnerability reporting on the repository: [github.com/cinemesh/meridian/security/advisories/new](https://github.com/cinemesh/meridian/security/advisories/new).

- Do not open a public issue for a security problem.
- Do not attach session transcripts or vault notes. Describe what happens, or reproduce it with a made-up vault.

You get an answer to the report, the decision taken, and credit if you want it.

## Next steps

:::cards
- [Privacy](privacy.md) | What redaction catches and misses.
- [Guarded writes and protected vaults](guarded-writes.md) | What the write guard refuses.
:::
