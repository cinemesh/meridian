---
title: Backfill old sessions
description: Write Episodes for sessions capture never recorded, with no model call, and roll the backfill back if you need to.
---

On the first install, setup marks every existing transcript as read, so capture starts with new work only. Backfill writes the Episodes live capture never wrote: sessions from before capture wrote Episodes, and parts it passed over, for example while the vault did not ignore `Sources/Episodes/`.

## What backfill does and does not do

- **It writes Episodes, with no model call.** It runs no extract: each backfilled session's ledger moves to the end of its transcript before its sections are written, so no extract follows.
- **It honours your exclusion files.**
- **It leaves live work alone.** Running sessions and queued extracts stay with live capture.
- **It refuses** while git does not ignore Episodes, while a layout migration runs, and when `-LedgerDir` or its backup would sit inside the vault or a protected vault.
- **A second run writes nothing.**

> [!NOTE]
> **Claude Code keeps transcripts for a limited time.** Backfill can only write what is still on disk. Claude Code deletes transcripts after 30 days by default; setup raised that to 365 days if you had not set it.

## Run it

:::steps
1. **Dry run first.** It lists the exclusion files read and each session it would write, and writes nothing.

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.claude\meridian-memory\brain-capture.ps1" -Backfill -Vault <vault> -LedgerDir <folder> -DryRun
   ```

   `-LedgerDir` is the ledger folder the backfill reads and moves on: the `ledger` folder in your capture folder, or a scratch folder for a trial run, which never touches the real ledger. The exclusion files are still read from the capture folder.

2. **Run it** without `-DryRun`. Before writing, it keeps a backup in a `backfill-<time>` folder next to `-LedgerDir`.
:::

## Roll it back

The backup holds those sessions' ledger files, a copy of each Episode file it appends to, and a `manifest.json` of the files it writes. To roll back:

1. delete the files the manifest marks new;
2. put back the appended ones from the backup's `episodes` folder;
3. restore the ledger files of the manifest's sessions only, deleting the ledger of a session that had none.

> [!DANGER]
> **Never restore the whole ledger folder.** Live capture keeps moving the other sessions' ledgers while you work.

## Next steps

:::cards
- [Episodes and capture](episodes-and-capture.md) | What an Episode holds.
- [Keep sessions, projects and notes out](exclusions.md) | Set your rules before you backfill.
:::
