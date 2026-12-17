---
title: Folder notes
description: One note per folder, with a map built by code, a vocabulary line, and a short summary only rewritten when the folder changed.
---

A folder note tells an agent what a folder holds without opening every note in it. Meridian keeps one for each folder below the projects, knowledge and journal rooms, and refreshes it in the nightly pass.

## What a folder note is

The note for a folder is `<Folder>/<Folder>.md`. It holds three parts:

- **A map.** A `## Map` of the folder's notes, each with its one-line `summary:`, and of its subfolders, each with its `abstract:`. Code rebuilds it on every run.
- **A vocabulary line.** A `vocabulary:` key with the most common link targets and tags among the children, also built by code on every run. A broad query can land on the folder even before its paragraph is rewritten.
- **A summary.** A short paragraph and an `abstract:` of at most 256 characters, written by one Sonnet call with no tools, only for a folder whose children changed.

## Which folders get one

Each folder below `Projects/`, `Knowledge/` and `Journal/`, except:

- `Knowledge/Skills`;
- dot folders;
- folders reached through a link.

An ingested topic's hub page doubles as its folder's note.

## Your edits stay

> [!TIP]
> **Write the summary yourself if you like.** A paragraph or abstract you edit by hand is never rewritten. Neither is a note marked `maintenance: manual`. The map is still rebuilt on every run.

## What it costs

Folder notes send the names and summaries of a folder's children to the model, never a note body. There is one Sonnet call per changed folder, and none for a folder whose children did not change. The calls go through the same confined launcher as ingest.

## How the tools use them

- **Search.** With the index on, search stores each folder note as a record of kind `folder`. A folder note hit from `obsidian_search` has `kind: "folder"`.
- **Recall.** A folder note is not on the never-add list: recall can add it like any other note.
- **Browsing.** `brain_ls`, `brain_tree` and `brain_overview` walk the same folders. `brain_overview` returns a folder's abstract and map from its folder note, or a map built from its children.
- **The session loader.** Inside the vault, it adds one line per room whose own folder note (`<Room>/<Room>.md`) has an `abstract:`.

The script is `scripts/folder_notes.py`.

## Related

:::cards
- [The passes](the-passes.md) | The nightly pass that refreshes them.
- [Find things in your vault](find-things.md) | Search by folder and by tag.
:::
