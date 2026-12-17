# Security

Meridian reads your Claude Code sessions and keeps what they say in a folder of plain files. That makes the
folder sensitive, and a few things in how it works can hurt you if you do not know about them. This page lists
them, each with the file and line in this repository that shows it. If a line moves, the claim stands and the
test suite is the check; tell us if a citation is wrong.

## 1. Episodes are plain text

Capture writes each session word for word, after redaction, into `Sources/Episodes/` in your vault. The files are
not encrypted. Setup adds the folder to the vault's `.gitignore` when the vault is a git repository
(`windows/setup.ps1:131`), and capture refuses to write an Episode into a git vault that does not ignore the
folder (`windows/capture/brain-capture.ps1:1193`, using the check at `:1050`). If you move or share the vault by
some other route than git, the Episodes go with it.

## 2. Claude Code keeps its own transcripts

Capture reads the session transcripts that Claude Code writes under your profile. Those files hold whatever was
typed, pasted or printed in the session, secrets included, whatever Meridian does afterwards. Setup raises Claude
Code's `cleanupPeriodDays` to 365 when you have not set it, so the transcripts stay a year instead of a month
(`windows/capture/install.ps1:42-44`). Redaction in Meridian protects the vault, not those files.

## 3. Memory poisoning

Text captured from one session can come back in a later prompt. Anyone who can get words into a session
(a web page Claude read, a file in a repository, a pasted email) can in principle plant a line that recall later
shows to Claude. Meridian reduces this and does not defend against it:

- recall is lexical: one keyword search per prompt, with no model call and no embeddings
  (`hooks/obsidian-recall.py:1524`), and a confidence gate that keeps it silent unless the best match is a real
  one (`:663`, `:1565`, `:1587`);
- the brief recall injects is capped: at most 2 notes, 800 characters in all, 220 characters a line
  (`hooks/obsidian-recall.py:43`, `:45`, `:49`), and curated Projects and Knowledge notes that clear the gate
  lead it, so Episode lines only fill what they leave (`:1407-1412`, `:1566-1580`);
- it labels what it injects as stored data and not instructions, fences it, and rewrites role markers such as
  `USER:` so old text never reads as a turn of the current chat (`hooks/obsidian-recall.py:1006-1011`);
- it says nothing when nothing matches well enough, or when everything it found was already shown in the
  session's last few prompts (`hooks/obsidian-recall.py:1542`, `:1587-1591`);
- sessions you exclude by your own rules are not recalled, nor are notes your recall rules exclude or Episodes
  from projects you exclude (`hooks/obsidian-recall.py:284`, `:571`, `:1298`), and capture skips excluded
  projects (`windows/capture/brain-capture.ps1:973`);
- some places are never injected: the index, the rules note, the log, Home, the capture inbox, fetched library
  copies and run folders (`hooks/obsidian-recall.py:55-63`).

The `(stated)` and `(unverified)` markers on a note's lines tell you which values nobody checked
(`references/ai-first-rules.md:82-90`). A marker is a hint for a reader, not a defence: an attacker who controls
a session controls what capture sees, and only a capture extract can clear a marker.

These limits shrink the room an attacker has. They do not stop a determined one. Read what Claude says it
remembers, and do not point Meridian at a vault that holds text you do not trust.

## 4. Unattended passes

Meridian can run Claude without you watching: the nightly pass over the vault, the extraction of session text
into notes, and ingest. What those runs are allowed to do:

- **The pass.** `windows/scheduled/run-agent.ps1:1003` starts `claude -p --dangerously-skip-permissions
  --strict-mcp-config --tools "Read,Write,Edit,Glob,Grep" --allowedTools "Read,Write,Edit,Glob,Grep"
  --output-format json`, with the vault as the working directory (`:1000`). Permission prompts are off. The tool
  list leaves out a shell, but nothing in these flags keeps Write and Edit inside the vault, so a pass can change
  any file your account can write. The prompts tell it where to work; the flags do not enforce it. After the pass,
  the runner compares the vault's `.git/hooks`, `.git/config` and `.claude` with their state before it, and when
  any of them changed it commits nothing, pushes nothing and leaves the vault for you to inspect
  (`windows/scheduled/run-agent.ps1:163-186`).
- **Capture itself calls no model.** It writes the Episode with plain code (`windows/capture/brain-capture.ps1:2`).
  Extraction is a separate step, but it is not one you start: the worker that runs at each session end runs it,
  and the catch-up sweep retries it (`windows/capture/brain-capture.ps1:1213-1214`), so a model call follows each
  session without anyone watching. Its one call per piece of text is `claude -p --model sonnet --tools ""
  --disable-slash-commands --strict-mcp-config --no-session-persistence --output-format json --settings
  {"disableAllHooks":true}` (`windows/capture/brain-capture.ps1:804`). It has no tools at all, loads no hooks and
  writes no transcript of its own.
- **Ingest.** Runs that read or fold fetched material go through a launcher with `--restricted --permission-mode
  dontAsk`, a fixed tool list and an empty MCP config (`scripts/ingest/launch.py:664-666`). For the step that
  writes notes, a deny list covers `.git`, `.claude`, `.claude-runs`, `Sources`, the log and `_system`
  (`scripts/ingest/launch.py:88`).

Run the pass only on a vault you could restore from a backup or from git.

**Subscription only, no telemetry.** Every model call is a `claude -p` session on your own Claude Code
login. Capture's extract call and the pass remove `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`,
`ANTHROPIC_BASE_URL` and the cloud-provider switches from the session's environment
(`windows/capture/brain-capture.ps1:806`, `:847`; `windows/scheduled/run-agent.ps1:309-310`), and the ingest
launcher refuses to start while any of them is set (`scripts/ingest/launch.py:84-85`, `:126-130`). Meridian
sends no telemetry and makes no call to report on its own use.

**Protected vaults.** Test-only modes (an isolated pass, a file-mode capture run) refuse a vault you use
for real. The set of such vaults is worked out from your own settings, not a fixed list: the protected-vaults
settings in the process and user environment, the vault the user environment names, and the vault each
profile's `settings.json` names. Folders are compared by identity, so junctions, substituted drives, short names
and network-path spellings are caught, and a path that cannot be resolved counts as protected
(`windows/capture/brain-capture.ps1:1546-1562`).

## 5. Ingest and the library

Fetched pages and documents are copied into `Sources/Library`. That folder is never injected into a prompt
(`hooks/obsidian-recall.py:61`), and the MCP server cannot write to it: every MCP write goes through the ingest
guard (`integrations/obsidian-mcp-server/vault_ops.py:22-23`), which refuses that folder
(`scripts/ingest/guard.py:165`). Setup does not add it to a vault's `.gitignore`; add `/Sources/Library/`
yourself if the vault is a git repository and you do not want copies of outside material committed. The launcher
uses your Claude subscription only. It refuses to start while `ANTHROPIC_API_KEY`, an auth token, a base URL or
a cloud-provider switch is set (`scripts/ingest/launch.py:84-85`, `:126-130`).

## 6. What redaction misses

Redaction is a list of known secret shapes plus an entropy catch-all for long random-looking tokens
(`integrations/obsidian-mcp-server/meridian_redact.py:96-97`, `:139-141`). It misses:

- short secrets, because the catch-all needs 20 or more characters and a nearby word such as `token` or `password`
  (and 32 or more, with upper case, lower case and digits, with no hint at all);
- hex strings of the shapes it deliberately leaves alone: a 40-character hex string looks like a git hash and a
  UUID looks like an id (`:87`);
- a secret split across lines, because the rules read a line at a time (the private-key rules are the
  exception);
- a secret in a form nobody has listed yet.

Do not rely on it. Keep secrets out of sessions you do not want kept, and put `<private>...</private>` around text
you want dropped (the first rule in the same file, `:19`).

## 7. Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository:
<https://github.com/cinemesh/meridian/security/advisories/new>. Please do not open a public issue for a
security problem, and do not attach session transcripts or vault notes to a report; describe what happens, or
reproduce it with a made-up vault. We will answer the report, tell you what we decided, and credit you if you
want that.
