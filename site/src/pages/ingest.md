---
title: Ingest outside material
description: Add a web page, a PDF, a video's captions or a local document to a Knowledge folder, priced before any model call.
---

Ingest takes outside material into your knowledge base. A script does the work: it copies each source into the library, has Sonnet pull claims out of it, has Opus fold them into the Knowledge folder's pages, and checks the result. You see the cost first, and nothing runs until you say yes.

{{diagram ingest | The dry run calls no model. The run starts only on your yes, and each model has a cap of 2,000,000 tokens for it.}}

## Before you start

The run needs:

- a vault that is the root of its own git repository, with no uncommitted changes;
- `/Sources/Library/` and `/.claude-runs/` in the vault's `.gitignore`;
- none of `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or `CLAUDE_CODE_USE_FOUNDRY` set;
- for a YouTube video, `yt-dlp` version 2026.10.26 or later on `PATH`;
- no pass running on the vault.

> [!WARNING]
> **Add the library line yourself.** Setup adds `.claude-runs/` to the vault's `.gitignore`, but not `/Sources/Library/`, and ingest never edits `.gitignore`. Add the line by hand before your first ingest.

## Run an ingest

:::steps
1. **Ask for it, with a domain.**

   ```text
   /meridian-memory:ingest https://example.com/guide --domain color-grading
   ```

   The domain is the library slug: lowercase words joined by hyphens. The pages go in the Knowledge folder named after it (`Color Grading`), unless you pass `--knowledge <Folder>`. Without a domain, the command asks which one; it never guesses.

2. **Read the dry run.** It fetches into a scratch copy outside the vault and calls no model. It shows four lines: the sources, the `claude -p` calls, the token estimate and the caps. It lists every reason the run would be refused, as `apply would refuse:` lines.

3. **Say yes, or change something.** On your yes, the run starts in the background. To change anything, or after a refusal, the dry run runs again.

4. **Read the result.** The command tells you where the result file is. `/meridian-memory:ingest --status TOKEN` reads it.
:::

## What you can ingest

| Source | How to give it |
|---|---|
| A web page, a PDF or a YouTube video | its URL |
| A local document | its path |
| A folder of documents | the folder: its top-level `.md`, `.markdown`, `.txt`, `.html`, `.htm` and `.pdf` files |
| A list of URLs | a text file, one URL a line |
| Text you paste | pasted, with a title |

> [!NOTE]
> **Your own documents are private.** A file, a folder or pasted text is yours. The dry run marks it `private:`, and the command asks before its claims are committed to the vault repository. Without that yes, the run refuses the plan.

## What a finished run leaves

- each source's raw copy under `Sources/Library/<domain>/`, copied once and never edited;
- new or updated pages under `Knowledge/<Folder>/`, written only by the fold;
- one `log.md` line per source;
- a commit for each fold.

Recall never adds anything from `Sources/Library/`, and the MCP write tools cannot write there. Publishing a domain as a skill is a separate step you take by hand.

## Cost and caps

:::details How the estimate is made
The estimate counts each prompt at its character count / 4, plus a fixed overhead per call and per fold session. A plan whose estimate is over a cap is refused.
:::

:::details What the caps stop
Each model has a cap of 2,000,000 tokens for one run: input, output and cache creation. Raise it with `--max-sonnet` or `--max-opus`. During the run real usage is counted, and no new call starts once a model reaches its cap. A call already running is not cut off, and a fold session's output allowance is not a hard cap: a session that spends past it still ends and is listed in the result's `sessions_over_allowance`. So a run can end somewhat past a cap.
:::

:::details How long a plan lasts
A plan is good for one run within 24 hours, for the same vault. The plan token is 32 characters.
:::

:::details When a run does not succeed
A run that ends `done with errors` or `stopped:` is not a success. The result lists the sources that failed and the failed sessions. A source already folded at the same content is skipped on a later run.
:::

## With the MCP tools

When the `vault` MCP server is connected, `ingest_plan`, `ingest_apply` and `ingest_status` take the same three steps, with the same rules. The private question is answered with `private_ok`. See [MCP tools](mcp-tools.md#ingest).

## Next steps

:::cards
- [Privacy](privacy.md) | What ingest fetches, and what it sends.
- [Cost and your subscription](cost.md) | What an ingest counts against.
:::
