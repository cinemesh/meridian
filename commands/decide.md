---
description: "Record the decisions this conversation reached, as a dated line in the project note or, with --formal, an ADR note; today's Journal page links them."
argument-hint: "[topic] [--formal]"
disable-model-invocation: true
---

# Decide

Put on record what this conversation settled. Each decision ends up written down once, dated, and findable from `log.md` and from today's Journal page.

Terms: SKILL_ROOT is the plugin folder (the one that holds `scripts/`). VAULT is the vault root. Every vault write follows `references/ai-first-rules.md`; room names come from `references/folder-map.md`.

## What a finished run leaves

- Every decision the conversation reached (narrowed to `[topic]` when one is given) is recorded exactly once, with today's date and a short reason.
- `log.md` has one new line per run: `## [YYYY-MM-DD] decide | <what was recorded>`.
- Today's Journal page (`Journal/YYYY-MM-DD.md`) links the place the decision now lives, under its Sessions section.
- Nothing else in the vault changed.

## Rules

A decision is something the owner chose, with the option dropped or the reason when the conversation gave one. Ideas, open questions and things the agent proposed but the owner did not accept are not decisions; leave them out. Do not invent a reason that was never said; write `TBD` for a missing one.

Rerunning over the same conversation records nothing twice. Before writing, read the target note and skip any decision whose substance is already there, even if the wording differs. If every decision is already recorded, say so, write nothing, and add no log line.

Where it goes:

- By default, a dated bullet under `## Key Decisions` in the note of the project the decision belongs to, for example `- 2026-12-06: Use SQLite for the index, not a server (the owner wants no service to run)`. Link the people, tools and other notes it touches with `[[wikilinks]]`. When two projects fit or none does, ask the owner which one before writing; do not guess.
- With `--formal`, create `Knowledge/ADR-YYYY-MM-DD - <Title>.md` instead of only a bullet. Frontmatter: `type: adr`, `status: accepted`, `date`, `tags: [adr, decision]`, `decision:` (the one-line summary), `related-projects:` (the project as a `[[wikilink]]`) and `ai-first: true`. Several decisions make several ADRs, one note each. After the `## For future agent` preamble, give it these sections in this order: Context, Decision, Alternatives, Consequences. Then add one bullet under `## Key Decisions` in the project note that links the ADR, so the decision is reachable from the project. Before creating one, look for `Knowledge/ADR-* - <Title>.md` with any date; if that title exists, update nothing and report it.

If the project note has no `## Key Decisions` heading, add the heading rather than choosing another place. Never rewrite or reorder bullets that are already there.

The Journal page: if today's page does not exist, say so and offer to run the daily command rather than creating a page here. Add the link only when the page exists.

Finish by listing what was recorded and where, one line per decision, with the path.
