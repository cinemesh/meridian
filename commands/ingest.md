---
description: "Add a web page, PDF, video or local document to a Knowledge folder: price the run first, then start it only on the owner's yes."
argument-hint: "<url | file | folder | --list file> --domain <name> [--knowledge <Folder>]"
---

# Ingest

Take one or more sources into the knowledge base. A script does all the work: it copies each source into the library, has Sonnet pull claims out of it, has Opus fold them into the Knowledge folder's pages, and checks the result. This command plans the run, shows the owner what it will cost, and starts it only when the owner says yes.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root: the folder `MERIDIAN_MEM_VAULT_PATH` names, else the one the vault's `_CLAUDE.md` names. DOMAIN is the library slug, lowercase words joined by hyphens (`color-grading`). FOLDER is the Knowledge folder the pages go in; without `--knowledge` it is DOMAIN's words capitalised (`Color Grading`). TOKEN is the 32-character plan token the dry run prints.

## What a finished run leaves

The owner has seen the cost block and said yes, and a background run is under way. It leaves each source's raw copy under `Sources/Library/DOMAIN/`, new or updated pages under `Knowledge/FOLDER/`, one `log.md` line per source, and a commit for each fold. The owner knows where the result file is and that `/meridian-memory:ingest --status TOKEN` reads it. Nothing is published as a skill: that stays a separate step the owner takes by hand.

## Rules

Read the arguments. A URL (a web page, a PDF or a YouTube video) goes in as `--url`, a document as `--file`, a folder of documents as `--folder`, a text file of URLs as `--list`, and text the owner pasted as `--stdin --title "<title>"` with the text on standard input. When no domain was given, ask which one the sources belong to; never guess it. A `--status TOKEN` argument skips straight to the last step.

First, always, the dry run. It fetches into a scratch copy outside the vault, prints the estimate and the plan token, and calls no model:

```text
uv run --directory "SKILL_ROOT" python -m scripts.ingest.ingest --vault "VAULT" --domain DOMAIN --knowledge "FOLDER" --url "<url>" --dry-run
```

Show the owner the four lines of the block exactly as printed: the sources, the `claude -p` calls, the token estimate and the caps. Then show every `apply would refuse:` line, every `refused:` line and every `fetch failed:` line, and say what each needs. Never fix a refusal yourself: the `.gitignore` lines, uncommitted changes and an unset API key are the owner's to sort out.

A `private:` line means the source is the owner's own document (a file, a folder or pasted text). Ask it as a question, in these words, and wait for the answer: "This is a private document; its claims will be committed to the vault repo." Is that all right?

Only on the owner's yes, apply the plan in the background:

```text
uv run --directory "SKILL_ROOT" python -m scripts.ingest.ingest --vault "VAULT" --domain DOMAIN --plan TOKEN --background
```

When the plan has a `private:` line and the owner said yes to the private question, and only then, apply it with `--private-ok` instead. Without that yes the script refuses the plan, which is what it should do:

```text
uv run --directory "SKILL_ROOT" python -m scripts.ingest.ingest --vault "VAULT" --domain DOMAIN --plan TOKEN --private-ok --background
```

It prints `pid` and `result`. Tell the owner the result file's path and that `/meridian-memory:ingest --status TOKEN` reads it, which runs:

```text
uv run --directory "SKILL_ROOT" python -m scripts.ingest.ingest --status TOKEN
```

A plan is good for one apply within 24 hours. If the owner wants to change anything, or the plan was refused, used or expired, run the dry run again. When the estimate says `OVER`, ask whether to raise a cap, then plan again with `--max-sonnet` or `--max-opus`; the plan keeps its caps for the apply. A run that ends `done with errors` or `stopped:` is not a success: show the owner the sources that failed and the failed sessions.

When the `vault` MCP server is connected, `ingest_plan`, `ingest_apply` and `ingest_status` do the same three steps: the same rules apply, and the private question is answered with `private_ok`.

Never write a page under `Knowledge/FOLDER/`, a file under `Sources/Library/`, a `log.md` line or the ingest ledger by hand. The script and the fold own them. Never run the publish script from this command.
