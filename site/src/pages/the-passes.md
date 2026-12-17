---
title: The passes
description: Nightly, morning, weekly and health, when each is due, what starts it, and what each one leaves in your vault.
---

A pass is a Claude Code session that the runner starts without you, over your vault. Passes are where your notes are folded and your Journal pages are written. They start when one is due, from a session start or after capture finishes a session; Meridian registers no Windows scheduled task.

{{diagram passes | The four stages and what each leaves. The dot marks a model call: each stage is a headless Claude Code session, and folder notes add one Sonnet call per changed folder.}}

:::aslist The diagram as a list
- **What starts a pass:** a session start (capture's start hook), or capture finishing a closed session. Each runs the due check against `last-run.txt`; there is no timer and no scheduled task.
- **run-pass.ps1** runs: one pass per vault (a lock), 2 hours for the whole sequence, keeps the PC awake, detached with no window.
- **nightly** - due 20 hours or more after the last good nightly. Leaves folded notes, a `## Nightly` section in the day's Journal page, folder notes, the agents' to-do page, a line in `log.md` and, in a git vault, a commit.
- **morning** - once a calendar day, after the nightly. Folds inbox items dated before today and leaves `Journal/<date>.md` with its waiting-on-you section.
- **weekly** - due 164 hours or more after the last good one. Leaves `Journal/<date> - Weekly Review.md`.
- **health** - due 164 hours or more after the last good one. Leaves `Journal/<date> - Vault Health.md`.
- Stages run one at a time, in this order. A failed stage is tried again 60 minutes later at the earliest, at most twice a day.
:::

## The four stages

| Pass | How often | Leaves |
|---|---|---|
| nightly | every 20 hours or more | the folded notes, a `## Nightly` section in `Journal/<date>.md`, refreshed folder notes, the agents' to-do page and a line in `log.md` |
| morning | once a day, after the nightly | inbox items dated before today folded, and `Journal/<date>.md` with a "Waiting on you" section and a line in `log.md` |
| weekly | every 164 hours or more | `Journal/<date> - Weekly Review.md` |
| health | every 164 hours or more | `Journal/<date> - Vault Health.md` |

The 20 hours for the nightly is on purpose shorter than a day, so a nightly that ran late one day is not pushed later every day after. In a git vault each pass ends with a commit. Pushing it is off unless you turn it on.

Folding is not the nightly's alone. The morning pass folds every inbox item dated before today under the same rules, so a day without a nightly still gets its inbox folded. It leaves an item dated today where it is, since a live session may still be adding to it. The nightly folds the whole inbox, and in the day's Journal page it writes a `## Nightly` section: what the pass changed, and each inbox file it left, with the reason.

## What starts a pass

- **A session starts.** Capture's start hook reads `<vault>\.claude-runs\last-run.txt`, the runner's record of every run. If a stage is due and no pass is running, it starts `run-pass.ps1` in the background and returns.
- **Capture finishes a closed session.** It runs the same check.

A pass starts detached, outside Claude Code's process tree, and hidden. Closing the session does not stop it.

> [!WARNING]
> **On a PC where nobody opens Claude Code, no pass runs.** There is no timer.

## Inside a nightly pass

1. **Commit what changed since the last commit** - in a git vault, your own edits since then get a commit of their own, so the pass's changes are a diff of their own.
2. **Tidy** - the to-do tidy archives finished and stale to-do files, and code applies the inbox's waiting-on-you lines.
3. **Snapshot** - in a git vault, a commit of the inbox before the pass.
4. **Fold** - the headless session reads the inbox and the notes, with only `Read`, `Write`, `Edit`, `Glob` and `Grep`, folds the inbox and writes the day note's `## Nightly` section.
5. **Guard check** - the runner compares the vault's `.git/hooks`, `.git/config` and `.claude` with their state before the pass. If any of them changed, it commits nothing, pushes nothing and leaves the vault for you to inspect.
6. **Clear the inbox** - absorbed files are deleted or moved to `Sources/Sessions/`. See [Extract and fold](extract-and-fold.md#after-the-fold).
7. **Fold check** - in a git vault, code lists every typed note whose identity fields the pass changed, deleted or renamed, against the commit taken before the pass. It reports and changes nothing.
8. **Rebuild** - the agents' to-do page, then the folder notes.
9. **Commit** - in a git vault; a push only when you turned it on.

A morning pass runs the same steps without the to-do tidy and step 8: it folds the older inbox items, then writes the day's Journal page.

## Limits that keep passes in check

- **One at a time.** A pass holds a lock named after the vault, a Windows mutex that Windows releases if the pass dies. A second trigger while a pass runs starts nothing.
- **Two hours.** The whole sequence gets 2 hours. A due stage that would start with less than 10 minutes left gets a `BUDGET` record and runs at the next trigger.
- **Retries.** A failed stage is not tried again in the same pass. A later trigger tries it again at least 60 minutes after the failure, at most 2 failed attempts a stage a day.
- **Kept awake.** The pass keeps the PC from sleeping while it runs.
- **Not from an excluded session**, and **not from a session open in the vault.** The pass's agent writes into the vault, so a session whose working folder is the vault, or inside it, never starts one.

## Session-start warnings

A session start stays quiet while the passes are fine. It prints a warning line only when something needs you:

| Line | When |
|---|---|
| `Meridian: last OK nightly was N h ago`, with a reason | the last good nightly is more than 30 hours old |
| `Meridian: previous <stage> died at <time>` | a stage's newest run ended with no end line |
| `Meridian: <stage> gave up for today after N failed attempts` | the stage failed twice today |
| `Meridian: <stage> could not run: the 2-hour pass limit ran out before it` | the limit ran out before the stage started |
| `Meridian: a pass has held the lock since <time>, past the 2-hour limit` | a pass still holds the lock 15 minutes after its limit |

The reason on the nightly line is one of: a pass starting now, one running since a given time, the next try, given up for today, the 2-hour limit, a session your rules bar, a session open in the vault, a hidden launch that was refused, or stopped by you.

> [!NOTE]
> **A recent failure shows no line yet.** A nightly that failed this morning leaves the last good one under 30 hours old, so nothing is printed, and with no good nightly at all there is nothing to measure from. To see what happened, read `<vault>\.claude-runs\last-run.txt` and that day's `pass-<date>.log`.

## Related

:::cards
- [Scheduled passes](scheduled-passes.md) | Stop a pass, read its logs, run one by hand.
- [Cost and your subscription](cost.md) | What the passes cost in usage.
:::
