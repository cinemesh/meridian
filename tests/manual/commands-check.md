# Slash commands: what to check by hand

The tests check each command's frontmatter, wording rules, script lines and the lines that can run
without a model. They cannot check what a session does when it follows a command body. Do this once on
a scratch vault under git, before a release, and again after a body changes.

## Set up

1. Build a scratch vault and put it under git:
   `python scripts/bootstrap_vault.py --path <scratch> --name Tester`, then `git init`, `git add -A`
   and `git commit` in it.
2. Point `MERIDIAN_MEM_INDEX_DIR` at a scratch folder before starting the session, so reindex does not write
   into the real `%LOCALAPPDATA%\meridian-memory\index` (or `cerebro\index`, the folder before the rename).
3. Open a Claude Code session with the plugin on and the scratch vault as the vault.
4. Run `/meridian-memory:daily` once, so today's day page exists; decide and project only link an existing page.
5. Have a short conversation that reaches two decisions about a project called "Harbour".

## Checks

- [ ] `/meridian-memory:project Harbour`: one note appears in Projects, `repo:` is the session's git root if
  there is one, today's Journal page links it. Run it again with the same name: still one note, and the
  command asks you to confirm the match before it edits.
- [ ] `/meridian-memory:decide Harbour --formal`: one `Knowledge/ADR-<date> - <title>.md` with `type: adr`,
  `status: accepted` and the four sections, one bullet in the project note linking it, one `log.md`
  line. Run it again over the same conversation: no second ADR, no second bullet, no new log line.
- [ ] `/meridian-memory:decide Harbour` (no `--formal`): a dated bullet under `## Key Decisions`, not an ADR.
- [ ] `/meridian-memory:find harbour`, `/meridian-memory:world` and `/meridian-memory:reindex`: after each, `git status` in
  the scratch vault shows nothing new. Reindex reports added, changed, removed, left, and the note and
  episode totals.
- [ ] `/meridian-memory:task <a step>` sets `next:` on the project note through the script; asking for a
  "reminder for me" makes one file under `Tasks/Human`; `--agent-todos` shows the page and changes no
  other file.
- [ ] `/meridian-memory:health` on a vault with one planted dead link and one planted orphan: findings are
  shown `error`, then `warning`, then `info`; nothing changes until you say yes; a request to fix
  something under `Sources` or `_system` is refused.
- [ ] `/meridian-memory:task` in the blocked case: ask for something only you can do, with no request from you.
  The item is made with `--reason blocked` (check the file under `Tasks/Human` for the reason), not with
  a request you never made. Ask again for the same thing: still one file.
- [ ] `/meridian-memory:task` from a git worktree session, and from a client with only the `obsidian_*` tools:
  nothing is written to a project note or `Tasks/Human`; one `type: deposit` note appears in
  `Sources/inbox` with the `[[note]]` link and the `task: agent` or `waiting:` line. A "done" for an owner
  item is a `done:` line in a deposit, never an edit of the item.
