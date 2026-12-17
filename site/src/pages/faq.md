---
title: FAQ and known limits
description: Short answers to the questions people ask first, and the limits of Meridian 0.2.
---

Short answers, with a link to the page that says more.

## Using it

:::details Do I need Obsidian?
No. The vault is a folder of Markdown files with YAML frontmatter. Obsidian reads it well, and a new vault comes with Bases views and templates for it, but Meridian never needs it running.
:::

:::details Claude Code has its own memory. Do I need Meridian?
Perhaps not. Its auto memory is built in, needs no set-up and may be enough for your preferences, corrections and the state of one project. Meridian adds a record of each captured session, one memory across projects, a search before each prompt, a dated history and the source of a fact. The two can run side by side. See [the comparison](comparison.md#beside-claude-codes-own-memory).
:::

:::details Do I need an API key?
No, and you should not set one. Every model call Meridian makes is a Claude Code session, billed the way Claude Code is signed in. Capture and the passes remove the API-key variables from the sessions they start, but a key in your Claude Code settings, an `apiKeyHelper` or a cloud-provider switch still applies to them. The ingest launcher refuses to start in those cases. See [Check how your calls are billed](cost.md#check-how-your-calls-are-billed).
:::

:::details Does it slow my prompts down?
Recall runs before each prompt and gives up after its 3-second deadline, adding nothing. So it holds a prompt for about 3 seconds at most; the deadline starts once Python has started. To time it on your own vault, see [Measure recall on your vault](measure-recall.md).
:::

:::details Why did recall add nothing?
It stays silent on prompts under 12 characters, on slash commands, when the best match is weak, and on a note it already showed in the session's last 5 prompts. The reason for each prompt is in `<vault>\.claude-runs\recall-<date>.jsonl`. See [Recall](recall.md).
:::

:::details Can I search the vault myself from a session?
Yes: `/meridian-memory:find <question>`, or ask Claude to use the vault tools. To narrow a search, ask for a folder (`scope`) or a frontmatter value (`tags`). See [Find things in your vault](find-things.md).
:::

:::details What if I edit notes by hand?
They are yours. The nightly pass edits the same files, so it sees your changes. In a folder note, the map is rebuilt on every run, but a paragraph or abstract you changed by hand is never rewritten. Agents never edit the files in `Tasks/Human/`. The agents' to-do page is rebuilt by code, so an edit there does not last.
:::

:::details Can Claude read my Episodes?
When it looks for them, yes: the read tool opens them, and with the local index on, search finds them. With the index on, recall can also add Episode lines, within its limits, never ahead of the curated notes that lead, and never from an excluded project. A listing of `Sources/Episodes/` through the tools gives a count, not file names.
:::

:::details How do I add a web page or a document?
`/meridian-memory:ingest <url or file> --domain <name>`. It shows the number of model calls and a token estimate first, and starts only when you say yes. See [Ingest outside material](ingest.md).
:::

## Privacy and safety

:::details What leaves my machine?
Model calls to Anthropic through your Claude Code login, package downloads, an optional one-time model download, a git push only if you turn it on, and the sources you ask it to ingest. There is no telemetry. See [Privacy](privacy.md#what-leaves-the-machine).
:::

:::details Are my secrets safe in Episodes?
Redaction removes common secret shapes, not all of them; [Privacy](privacy.md#what-redaction-misses) lists what it misses. Claude Code's own transcripts, which capture reads, keep everything either way. For sensitive work, exclude the project or the session, or wrap the values in `<private>` tags.
:::

:::details What do (stated) and (unverified) at the end of a line mean?
The line came from something nobody checked: you or Claude said it, or the extract doubted it. A line without a marker was checked against a source when it was captured. A marker goes only when a later capture extract verifies the same value; a value you save by command stays `(stated)`.
:::

:::details Could text in my vault steer Claude?
Recall marks its block as stored data, not instructions, keeps it small, and never adds the inbox, the ingest library or run folders. That lowers the risk; it does not remove it. See [Memory poisoning](security.md#memory-poisoning).
:::

:::details Can I keep the vault in git?
Yes. Setup adds ignore lines for Episodes and run logs, and capture will not write Episodes into a repository that would commit them. Each pass commits; pushing is off unless you turn it on.
:::

## Platforms and versions

:::details macOS or Linux?
Not in 0.2. Capture, the passes and setup are PowerShell scripts that rely on Windows: named mutexes, Windows paths and process start-up. The Python parts are portable, but nothing outside Windows is tested or supported.
:::

:::details More than one vault?
One vault per Windows user. The vault path is one setting, and the hooks and passes use that one.
:::

:::details Which Claude Code version?
A current one. Before the launcher starts confined work, it runs a probe session to check that the installed Claude Code still accepts its flags, and it starts nothing when the probe fails.
:::

## Known limits in 0.2

- Windows only: one user, one vault.
- Search is keyword search as installed. Local embeddings need an edit to the plugin's server command ([how](local-index.md#turn-on-embeddings)). Recall is always keyword search and never calls a model.
- The local index is off until you turn it on. Without it, search scans the notes and does not search Episodes.
- Redaction misses short and unlabelled secrets.
- The passes run without permission prompts, with the file tools over the vault.
- Capture depends on Claude Code's transcript files, which Claude Code deletes after 30 days unless `cleanupPeriodDays` is raised. Setup raises it to 365 when you have not set it.

## Next steps

:::cards
- [Troubleshooting](troubleshooting.md) | Start from what you see.
- [Community and support](community.md) | Where to ask.
:::
