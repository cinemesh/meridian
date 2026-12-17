---
title: Slash commands
description: The twelve commands the plugin adds, what each one reads and writes, and its arguments.
---

The plugin adds twelve slash commands, all under `/meridian-memory:`. Each is one Markdown file in the plugin's `commands/` folder.

## Every command

| Command | Arguments | Does | Writes |
|---|---|---|---|
| `/meridian-memory:world` | none | A short read-only status: what waits on you, the agents' next steps, active projects, recent log lines, the last three days | nothing |
| `/meridian-memory:find` | `<query>` | Finds the notes that answer a question, grouped by room | nothing |
| `/meridian-memory:save` | `[what to keep]` | Files what the conversation produced (decisions, facts, people, lessons, next steps) in its rooms | notes, today's page, `log.md` |
| `/meridian-memory:log` | `[project]` | Records the session as the project's dev log for the day | `Journal/YYYY-MM-DD - <Project>.md`, the project note, `log.md` |
| `/meridian-memory:daily` | none | Opens today's Journal page, made from the template the first time | `Journal/YYYY-MM-DD.md` only |
| `/meridian-memory:decide` | `[topic] [--formal]` | Records the decisions reached, as dated lines or, with `--formal`, a decision note | the project note or a `Knowledge/ADR-...` note, `log.md` |
| `/meridian-memory:project` | `<name>` | Creates or updates the one note for a project | the project note, `log.md` |
| `/meridian-memory:task` | `[text] [--agent-todos]` | Puts a next step on its project, or an item in Waiting on you | a `next:` field or a `Tasks/Human/` item, `log.md` |
| `/meridian-memory:health` | none | Checks the vault's structure and fixes what you approve | only approved fixes, and a `log.md` line if any |
| `/meridian-memory:ingest` | `<url, file, folder or --list file> --domain <name> [--knowledge <Folder>]` | Prices an ingest first, then runs it on your yes | library copies, Knowledge pages, `log.md` |
| `/meridian-memory:reindex` | none | Brings the local index up to date | the index only, outside the vault |
| `/meridian-memory:vault-init` | `[vault path] [--force]` | Sets up a vault, or adds what one lacks without moving a note | missing folders and files, `log.md` |

## Read-only commands

`world`, `find` and `reindex` change nothing in the vault. `world` stays within 15 lines and names only the single most urgent item that waits on you.

## Commands you start yourself

Most commands are marked so that Claude does not start them on its own: `world`, `find`, `decide`, `project`, `task`, `health`, `reindex` and `vault-init`. You type them. `save`, `log`, `daily` and `ingest` can also be started by Claude when it fits the conversation.

## Without slash commands

An MCP client without slash commands can read a command's steps with `obsidian_get_skill(name)` and list them with `obsidian_list_skills()`. See [MCP tools](mcp-tools.md).

## Guides

:::cards
- [File notes with commands](file-notes.md) | Save, log, daily, decide, project and task in detail.
- [Find things in your vault](find-things.md) | The find command and the search tools.
- [Check and repair vault health](vault-health.md) | The health command.
- [Ingest outside material](ingest.md) | The ingest command.
:::
