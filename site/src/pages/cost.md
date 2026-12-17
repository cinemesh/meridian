---
title: Cost and your subscription
description: What counts against your Claude Code usage, what makes no model call, and how to check how your calls are billed.
---

Meridian has no bill of its own. Its model calls are `claude -p` sessions, so they are billed the way your Claude Code is signed in. Signed in with a Claude subscription, they count against its usage, like your own sessions.

## What makes a model call

| Step | How often | Model |
|---|---|---|
| Extract | one short call per new piece of an Episode | Sonnet |
| Nightly and morning passes | daily | a headless Claude Code session |
| Weekly review and health pass | weekly | a headless Claude Code session |
| Folder notes | one call per changed folder, in the nightly pass | Sonnet |
| Ingest | only when you start one, after you see the estimate | Sonnet and Opus |

## What makes none

- **Writing Episodes.** Capture is plain code.
- **Recall.** One keyword search before each prompt, no model.
- **The MCP server** and its tools.
- **The note check** after a file write.

The machine cost is small too: no server and no service. The MCP server runs only while a session is open.

## Check how your calls are billed

Run this in PowerShell and look at the first line it prints:

```powershell
claude -p "say ok" --output-format stream-json --verbose
```

`"apiKeySource":"none"` means the session runs on your Claude login. Any other value names the key it uses. Also check that `settings.json` has no `apiKeyHelper`, and that its `env` block sets none of the six variables below.

## What Meridian does about other ways of paying

> [!WARNING]
> **Capture and the passes only clean the process environment.** Capture's extract and the passes remove `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and any `CLAUDE_CODE_USE_*` variable from the process environment of the session they start. That is all they do. An API key or a `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` or `CLAUDE_CODE_USE_FOUNDRY` switch in the `env` block of Claude Code's `settings.json`, an `apiKeyHelper`, or a Console login billed through the API still applies to those calls, and they are then billed per call.

The launcher used by ingest and folder notes is stricter. It refuses to start while any of those six variables is set, and stops when its probe session's `apiKeySource` is anything but `none`.

## Keep ingest in check

An ingest prints the number of model calls and a token estimate before any call, and `--dry-run` stops there. Each model has a cap of 2,000,000 tokens for one run. See [Ingest outside material](ingest.md#cost-and-caps).

## Where token counts go

Every call returns its token counts in a `usage` field, and Meridian records them only in its local logs. It sends them nowhere: there is no telemetry.

## Next steps

:::cards
- [Privacy](privacy.md) | What each model call carries.
- [Benchmarks](benchmarks.md) | How cost is measured.
:::
