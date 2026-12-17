# How recall works

Recall is the part of Meridian that runs before each prompt you send. It looks for vault lines that
answer the prompt and, when it finds good ones, adds them to Claude's context as a short block; when it
does not, it adds nothing. A second hook runs when a session opens. This page describes both as they
behave in 0.2. The code is `hooks/obsidian-recall.py` and `hooks/load_vault_context.py`.

Recall is plain on purpose: it matches words against words, a confidence gate decides whether it
speaks at all, it adds at most 2 search hits and 800 characters, and it never calls a model.

## Before each prompt

Claude Code runs the recall hook on every prompt (`UserPromptSubmit`). Setup puts it in
`settings.json` through a small shim in the runner folder, `windows/recall-shim.py`, which finds the
installed plugin and runs the hook from there. The hook reads the prompt, the session id, the
transcript path and the working folder. It always exits cleanly: a failure inside it never blocks a
prompt.

### When recall stays silent

Recall adds nothing, and does not search, when:

- it is off (`MERIDIAN_MEM_RECALL_ENABLED` is not `1`) or no vault folder is configured;
- its input cannot be read;
- your session rules exclude the session, or your recall rules exclude the working folder (see
  [capture-and-privacy.md](capture-and-privacy.md#your-exclusion-files));
- the prompt starts with `/` or is shorter than 12 characters;
- `recall-exclude.txt` exists but cannot be read (it fails closed and logs why).

It also gives up, adding nothing, when it has not finished within `MERIDIAN_MEM_RECALL_DEADLINE_S`
(3 seconds). Up to a third of that may go to bringing the local index up to date, when the index is on.

### What it searches

One search of the vault, lexical only: embeddings are switched off for it even where they are set up.
Recall reads the top 6 hits of that search. Without the local index, search scans the notes and never
reads Episodes. With the index on (`MERIDIAN_MEM_INDEX=1`), Episodes are searched too, and the last 3 places of the results are kept for the best-matching Episodes the ranking
left out (`MERIDIAN_MEM_EPISODE_SLOTS`). A note that scores within 0.9 of an Episode and carries the
same evidence is put above it. See [configuration.md](configuration.md#the-local-index).

**Notes first.** Episodes must not cost a note the place it would have in a vault without them. So with
the index on, recall also reads the notes that Episodes pushed below the top 6 hits, up to 6 of them,
and keeps two lists: the hits as ranked, and the notes alone (the first 6 hits that are not Episodes).
Recall never adds more Episodes than the top of the ranking held. Without Episodes the two lists are the
same, and recall behaves exactly as it would without this rule.

Recall takes at most 4 hits that are left after the two filters below (`MERIDIAN_MEM_RECALL_MAX_SOURCES`).

### How a note is weighted

A note gets one score: how well its words match, times what the note is, times how things stand with it. The match
is BM25, the usual formula for this, in the scan and in the index: a rare word counts more than a common one, each
further mention counts less than the one before, and a long note needs more mentions than a short one. A hit in
the title counts as five in the text. The weights are the same in both; the first four are settings, described in
[configuration.md](configuration.md#search).

| The note | Weight | Why |
|---|---|---|
| A person or an entity | 1.25 | It is the one page on its subject, and questions name the subject. A title match already counts far more than one in the text, so a quarter more is enough to put this page before one that mentions the name as often. |
| A journal page | 1.0 | Much of what happened is written down only there, so it counts like any other note. |
| A note that has ended | 0.5 | Its status is one that ends a note (done, cancelled, superseded, retired, archived and the like), or it names its successor in `superseded_by:`. It needs twice the match of a live note. A paused or parked note has not ended. No status ends a journal page, because what happened stays so; only `superseded_by:` does. |
| A note that another note names in `supersedes:` | 0.5 | That note took its place. A note that also says itself that it has ended does not fade twice. |
| `log.md` and the ingest library | 0.2 | Raw text repeats its words. Each repeat counts less than the one before, so at a fifth a page full of them stays behind one mention in a note of ordinary length. |
| A note a year old | 0.95 | Age only settles near ties. |
| The same, when the prompt asks how things stand now | 0.5 | A page nobody touched for a year answers "what is the current port" no better than one that has ended. |

What a note is comes from its `type:` and the table in `references/ai-first-rules.md`: every type of the
journal room is a journal page. For a type that is not in the table, the place decides: the journal room, or a
file named by a day. Such a name is only a hint, so outside the journal room it does not keep a note from ending.
Some other words are read as a type of the table: `company`, `tool` and `system` as `entity`, which is what an
entity note is about, and `log`, `devlog` and `worklog` as `dev-log`. Age runs from `updated:`, then `date:`, then the file's own time, and counts by ratio, not
by difference: a week against two months says a lot, five years against six almost nothing. Words such as now,
current, latest, still, recent and "as of" are what makes a prompt ask for the state now.

The words of a prompt that are only grammar (pronouns, prepositions, auxiliary verbs, question words and their
like) or courtesy (please, thanks) are not searched for, unless nothing else is left. How much a common word
such as "project" counts is left to how many of your notes hold it.

Chinese, Japanese, Korean, Thai, Lao, Khmer and Burmese do not set every word apart with a space. Text in these
scripts is searched by overlapping pieces instead: two characters where a character is about a syllable or a
word, three where it is a letter or a vowel sign. The index keeps the same pieces in a column of its own. Pieces
are shorter than words, so in these languages recall adds a note on a weaker match than it does in English.

The weights were set by these reasons, not fitted to a set of questions. The journal weight was also measured: on
questions drawn from a real vault, 0.9 put the right note first less often than 1.0.

### What it never adds

Search still finds these, and the MCP tools still read them, but recall never puts them in a prompt:

- the vault's catalogue and rules files: `index.md`, `_CLAUDE.md`, `log.md`, `Home.md`;
- the capture inbox, `Sources/inbox/`, whose files are unreviewed extracts;
- the ingest library, `Sources/Library/`, raw copies of web pages, documents and video captions;
- skill files, `SKILL.md` under `Knowledge/Skills/`;
- hub notes (`type: hub`), which match almost every query in their area;
- the run folder `.claude-runs/`;
- Episodes recorded in a project your `capture-exclude.txt` excludes;
- notes your `recall-exclude.txt` excludes, by path or by a frontmatter value.

A folder note (`type: folder`) is not on the list: it can be added like any other note.

### No repeats within a session

A note recall added is skipped for the same session's next 5 prompts that reach the search, so the
next-best note gets its turn. If nothing is left after that, recall adds nothing for that prompt. What
was added is kept in one small file per session under `<vault>\.claude-runs\recall-seen\`, removed after
7 days. Without a session id the rule does not apply.

### The confidence gate

Before it writes anything, recall checks that the best remaining hit is a real match:

- in a vault of 30 notes or more, the prompt words it matched must be rare enough across the vault:
  their combined weight must reach `MERIDIAN_MEM_RECALL_MIN_IDF` (0.92) of what one word found in a
  single note would give;
- in a smaller vault, its title or snippet must share at least one real word with the prompt.

It then asks the same gate a second time, of the best remaining note that is not an Episode, with word
rarity counted over notes alone, so that a backfill of Episodes cannot lower a note's confidence. Which
rule applies (rarity or a shared word) still depends on the size of the whole index.

- When the notes' gate clears, the curated notes, those in `Projects/` or `Knowledge/`, among the first
  4 remaining notes lead: they take their places first, and the other hits fill what is left, in rank
  order.
- When only the first gate clears, the hits go in as ranked.
- When only the notes' gate clears, the notes go in and the Episodes are dropped.
- When neither clears, the search hits are dropped. The only thing recall may still add then is the
project card: the note in `Projects/` that matches the working folder (`MERIDIAN_MEM_RECALL_CARD`).
With no card either, it adds nothing and logs why.

### What it writes

A fenced block under a header that tells Claude the lines are stored data, not instructions, and should
be checked before it relies on them. Each line names its source:

```text
- [[Billing Service]] (Projects/Billing Service.md) - 2026-03-02: runs on port 8085 | deploys from main
```

Lines are scored by how rare the prompt words they match are, times how useful the line looks: a
standing rule or a stated fact ranks above chatter, and a line scoring under half the best line is
left out. The lead notes' lines come first: they are scored by word rarity over notes alone and held to
half the best line of any source that is not an Episode, and no Episode line goes ahead of them. The
other lines, Episode lines included, follow on the shared score. A line that mostly repeats one already
picked is dropped. Lines from Episodes pass an extra filter that removes acknowledgements and remarks about the
answer itself. Text from the vault cannot open a tag or speak as a role inside the block.

Besides the search hits, two kinds of source may add their standing facts into the room that is left:
the project card, and the person, entity or project note the prompt names by its title
(`MERIDIAN_MEM_RECALL_SUBJECTS`). Together they add at most 4 lines (`MERIDIAN_MEM_RECALL_CARD_FACTS`).

| Limit | Value | Setting |
|---|---|---|
| Characters in the whole block | 800 | `MERIDIAN_MEM_RECALL_MAX_CHARS` |
| Search hits shown in one block | 2 | `MERIDIAN_MEM_RECALL_MAX_NOTES` |
| Hits considered after the filters | 4 | `MERIDIAN_MEM_RECALL_MAX_SOURCES` |
| Lines per hit | 3 | fixed |
| Characters per line | 220, cut around the first match | fixed |

When at least 3 matching lines in 2 or more other notes were left out, one line after the block
suggests a search with `obsidian_search` (in Claude Code,
`mcp__plugin_meridian-memory_vault__obsidian_search`) and the words to search for.

### Confidence markers

A line in a note can end with `(stated)` or `(unverified)`: the nightly pass keeps the extract's
judgement on what it folds. A line from an item the extract checked against a source (a measurement, a
file it read, a query result) has no marker. A marker stays until a later capture extract verifies the
same value; then the pass removes it and adds one `## History` line that records the check and its
source. Only a capture extract can do that: a deposit from a save or task command, or from an MCP
write, counts as stated whatever it says about itself. Recall copies note lines as they are, so a
marker on a line it picks is shown with it.

### What it logs

Each prompt that gets past the silent cases adds one JSON line to
`<vault>\.claude-runs\recall-<date>.jsonl`: the prompt's length (never its text), whether recall
abstained and why, the gate value and, when it spoke, the notes it used and the size of the block. This
is where to look when recall said nothing.

## When a session opens

The plugin's `SessionStart` hook adds at most 9,500 bytes:

1. **Always**, one line naming the plugin's folder, which the slash commands use to find their scripts.
2. **When the working folder is the vault or inside it:** the vault's root and main folders, then the
   vault's rules file `_CLAUDE.md` in full. When it does not fit, a pointer to it instead, never a cut
   copy.
3. **Inside the vault,** one line per room whose own folder note (`<Room>/<Room>.md`) has an
   `abstract:`.

When the whole would pass 9,500 bytes, room lines go first, from the last room back, then the rules
file becomes its pointer. The plugin line always stays.

**After compaction.** When Claude Code compacts a session, the hook first asks capture to bring the
session's Episode up to date, then adds one short line naming that Episode file, so the full record of
the early turns can still be read. Excluded sessions get no call and no line.

## Folder notes

Each folder below `Projects/`, `Knowledge/` and `Journal/` gets a folder note, except
`Knowledge/Skills`, dot folders and folders reached through a link;
`<Folder>/<Folder>.md`, kept by `scripts/folder_notes.py` in the nightly pass:

- a `## Map` of the folder's notes, each with its one-line `summary:`, and of its subfolders, each
  with its `abstract:`, rebuilt by code on every run;
- a `vocabulary:` key with the most common link targets and tags among the children, also built by
  code on every run, so a broad query can land on the folder even before its paragraph is rewritten;
- a short paragraph and an `abstract:` of at most 256 characters, written by one Sonnet call with no
  tools, only for a folder whose children changed. A paragraph or abstract you edit by hand, or a note
  marked `maintenance: manual`, is never rewritten.

With the index on, search stores each folder note as a record of kind `folder`. In the MCP tools,
`brain_ls`, `brain_tree` and `brain_overview` walk the same folders, and `obsidian_search` takes `scope`
(a list of folders) and `tags` (a list of `key=value` frontmatter tests) to narrow a search.

## Tuning

Each limit above that has a setting can be changed; see
[configuration.md](configuration.md#the-vault-and-recall). To switch recall off without removing
anything, set `MERIDIAN_MEM_RECALL_ENABLED` to `0`.
