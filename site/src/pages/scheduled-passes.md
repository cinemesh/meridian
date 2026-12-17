---
title: Scheduled passes
description: Stop a running pass, run one by hand, read its logs, and know its limits.
---

Passes start on their own when one is due; [The passes](the-passes.md) explains when. This page is for running them: stopping one, starting one, and finding out what happened.

## Stop a pass

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\run-pass.ps1" -Vault <vault> -Stop
```

This ends the running pass. It kills the pass and its agent, frees the lock and records `STOPPED` for the stage that was running.

- `STOPPED` is not a failed attempt.
- While it is dated today, no trigger starts a pass. The next day they start again.
- What the agent had written stays in the vault, not committed, until the next pass commits it.
- With nothing running it says so and exits 0. It exits 3 and kills nothing when the lock is held by something that is not a pass.

## Undo a stop for today

Either:

- run `run-pass.ps1 -Vault <vault>` by hand, which runs whatever is due at once in that window (closing the window kills it); or
- delete today's `STOPPED` line from `<vault>\.claude-runs\last-run.txt`, and the next session start launches the pass as usual.

## Run one pass by hand

`run-agent.ps1` runs one stage. Run by hand, it takes the same lock as a triggered pass: it waits up to 25 minutes, then stops as `BUSY`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\run-agent.ps1" -Mode nightly -Vault <vault>
```

`-DryRun` stops before the agent starts. Its arguments are on [Windows scripts](windows-scripts.md#run-agent).

## Logs

All in `<vault>\.claude-runs\`:

| File | Holds |
|---|---|
| `pass-<date>.log` | each pass: what was due, each stage, the lock, keep-awake |
| `scheduled-<mode>-<date>.log` | each stage's run |
| `last-run.txt` | the runner's record of every run, one line each |
| `pass.json` | present while a pass runs |

## Push the vault after a pass

Pushing is off. To turn it on, create `config.json` in the runner folder:

```json
{"push": true}
```

The pass then pushes to the vault's `origin`, if it has one. Push is off when the file is missing or says anything else.

## Known limits

- **The passes need Claude Code's sign-in on disk**, `.credentials.json` in `%USERPROFILE%\.claude\`, or in `CLAUDE_CONFIG_DIR` when it is set, written when you sign in through the CLI. If you use only the desktop app, you may need to run `claude` once to sign in. The nightly log says so when it is missing.
- **A pass starts only when a session starts or capture finishes one.** On a PC where nobody opens Claude Code, none runs.
- **A pass may run while you work.** A session opened in the vault does not start one, but a pass started from another session neither waits nor stops for it. `run-pass.ps1 -Stop` ends a pass.

## Older scheduled tasks

Older installs registered four Windows scheduled tasks ([their names](update-and-remove.md#before-the-rename)). Setup does not change them: until they are removed they keep running the old runner from its old folder, beside the passes that now start with a session. Remove them with `setup.ps1 -RemoveScheduledTasks`.

## Next steps

:::cards
- [The passes](the-passes.md) | When each stage is due, and what it leaves.
- [Troubleshooting](troubleshooting.md) | When a pass did not run.
:::
