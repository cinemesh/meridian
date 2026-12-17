---
title: Keep sessions, projects and notes out
description: Four plain-text files keep whole sessions, projects, session ids or notes out of capture and recall.
---

Capture records every session unless you say otherwise. Four exclusion files say otherwise. They are plain text, one rule a line, `#` for comments. Meridian ships none of them and never writes them; with no file, nothing is excluded.

## Where the files go

All four live in the capture folder, by default `%USERPROFILE%\.claude\meridian-memory\capture`. See [Files on disk](files-on-disk.md#the-capture-folder) for how it is chosen. The files may be UTF-8 or UTF-16.

| File | Keeps out |
|---|---|
| `session-exclude-patterns.txt` | Whole sessions, from capture, recall and starting a pass |
| `capture-exclude.txt` | Project folders and repositories, from capture |
| `episode-exclude.txt` | Session ids, from Episodes |
| `recall-exclude.txt` | Notes and working folders, from recall |

> [!TIP]
> **For a single secret, you do not need a rule.** Wrap the value in `<private>` ... `</private>` and capture replaces it with `[REDACTED]`.

## Sessions

`session-exclude-patterns.txt` holds rules about whole sessions:

| Rule | Effect |
|---|---|
| `first:<regex>`, or a bare line | A session whose first real message matches is skipped whole: no Episode, no extract, no recall, no pass. A later turn that matches is dropped. |
| `agent:<regex>` | A session whose agent setting matches is skipped. |
| `keep-agent:<regex>` | A session whose agent setting matches is never skipped, and may start a pass. |
| `strip:<regex>` | Matching text is removed from every one of your turns before anything is written. |
| `env:<NAME>` | While the variable `NAME` is set, a session starts a pass only when another rule shows it is kept. |

```text
# never record journaling sessions
first:(?i)^journal mode
# drop a recurring boilerplate preamble
strip:(?m)^Context pack v[0-9]+:.*$
```

> [!WARNING]
> **A bad rule fails closed.** Regexes are limited to what .NET and Python read the same way. A rule outside that, or a file that exists but cannot be read, makes every session skipped (and captured later, once the file is fixed), recall adds nothing and no pass starts. Each match may take 200 ms.

## Projects

`capture-exclude.txt` lists projects that are never captured:

```text
# a folder and everything below it
D:\Work\client-project
# a glob
D:\Scratch\*
# any repository whose remote matches
remote:*example.com/private-org/*
```

- `%NAME%` variables and a leading `~` are expanded.
- **A rule must be a full path** (with a drive letter, `\\server\share` or a leading slash), **a glob that starts with `*`, or `remote:`.** A bare folder name such as `client-project`, or a `%NAME%` that is not set, matches nothing. Capture logs it once to `runs.jsonl` as a rule that matches nothing, and a [backfill](backfill.md) report lists it as unusable; your session start does not warn.
- A worktree of an excluded repository is excluded too. A rule on the folder that holds a repository's worktrees is the only rule that still covers a worktree after it is deleted.
- An empty `.nocapture` file in a folder, or in any folder above it, has the same effect as a rule.

An excluded session gets no Episode and no extract, and recall never adds an Episode recorded there.

## Session ids

`episode-exclude.txt` lists session ids, or id prefixes of at least eight characters, whose sessions get no Episode. Every line is an id or a prefix:

```text
0a1b2c3d
```

## Notes, for recall

`recall-exclude.txt` says what recall never puts in a prompt. Search and `/meridian-memory:find` still see everything.

| Rule | Effect |
|---|---|
| `path:<regex>`, or a bare line | Notes whose vault-relative path matches |
| `field:<key>=<regex>` | Notes whose frontmatter `key` has a matching value (any item of a list) |
| `cwd:<regex>` | No recall at all in sessions whose working folder matches |

```text
# a note whose vault-relative path (forward slashes) matches
path:^Knowledge/Personal/
# a note whose frontmatter key has a matching value
field:visibility=^private$
# a session whose working folder matches gets no recall
cwd:/sandbox(/|$)
```

Matching ignores case, and backslashes in a working folder read as forward slashes. A line that cannot be used is skipped and logged; a file that cannot be read stops all recall.

## Next steps

:::cards
- [Privacy](privacy.md) | Where things are kept and what leaves your machine.
- [Backfill old sessions](backfill.md) | Backfill honours these files too.
:::
