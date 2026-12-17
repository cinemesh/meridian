---
title: Docs for agents
description: What an agent reads to work with Meridian, and the plain-text copies of these pages.
---

Meridian is written for agents first. This page lists what an agent reads, in which order, and where to find each page of this site as plain Markdown.

## These pages as text

Every page of this site has a Markdown copy, and the site has two index files for agents:

| File | What it holds |
|---|---|
| [llms.txt](llms.txt) | One line per page: title, link to its Markdown copy, one-line summary |
| [llms-full.txt](llms-full.txt) | Every page in one file |
| `md/<page>.md` | One page as Markdown, for example [md/recall.md](md/recall.md) |

On any page, **Copy page** in the header copies that page as Markdown, ready to paste into a chat.

## What a session gets on its own

You do not need to point Claude at anything for day-to-day work:

- **The session loader.** When a session opens, the plugin's `SessionStart` hook names the plugin's folder. When the working folder is the vault or inside it, it also adds the vault's rules file `_CLAUDE.md` and a line per room. See [Hooks](hooks.md#the-session-loader).
- **Recall.** Before each prompt, at most 800 characters from the vault, marked as stored data and not instructions. See [Recall](recall.md).
- **The MCP tools.** Search, read, browse and guarded writes on the vault. See [MCP tools](mcp-tools.md).

## The skill

The plugin ships one skill, `meridian`, in `SKILL.md`. It is the manual an agent loads before any work that touches the vault:

- the seven rooms and which note goes where;
- what recall injects and what the `Sources/Episodes` record holds;
- what the nightly pass folds in;
- which files only code may write;
- the index of commands and MCP tools.

> [!NOTE]
> **The vault's own rules win.** The skill tells the agent to have the vault's `_CLAUDE.md` in context whole, and that file overrides the skill where they differ.

## For clients without slash commands

An MCP client that cannot run Claude Code's slash commands can still follow them. `obsidian_list_skills` lists the commands with their descriptions, and `obsidian_get_skill(name)` returns one command's instructions. Vault-init and health are not offered there.

## For agents that change Meridian's code

The repository holds `CLAUDE.md` (and `AGENTS.md`, which points to it): the rules an agent follows when it changes Meridian's source, such as taking folder names from the layout modules and reading settings through the env module. People read [Contributing](contributing.md) instead.

## For agents that install Meridian

`INSTALL_FOR_AGENTS.md` in the repository is a step list an agent follows to install Meridian for you. [Install with an agent](install-with-an-agent.md) walks through it.

## Next steps

:::cards
- [The vault](the-vault.md) | The rooms and the files agents may and may not write.
- [Note format](note-format.md) | The rules every note an agent writes follows.
:::
