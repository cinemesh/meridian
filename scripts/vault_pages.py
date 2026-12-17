#!/usr/bin/env python3
"""vault_pages.py - the pages the layout migration installs in a vault.

    python scripts/vault_pages.py --vault <old-layout vault> --out <empty folder> [--owner NAME]
    python scripts/migrate_layout.py --path <vault> --pages <that folder> ...

The vault is only read. The output folder holds the files at their vault paths, which is what
migrate_layout.py --pages installs in its last commit:

  Home.md                       the new front page (the old one is archived by the migrator)
  _system/Bases/Journal.base    the journal room, with a Recent view
  _system/Bases/Knowledge.base  the knowledge room, split by type
  .obsidian/daily-notes.json    new day pages go in the journal room, from the daily template
  .obsidian/templates.json      the template folder
  log.md                        the real log: the vault's own entries, then one line saying so
  _CLAUDE.md                    the vault's manual, rewritten for the five rooms
  Sources/inbox/README.md       the deposit guide, with waiting: and done: lines

The manual is the owner's text, not a template. Each section of it is kept, replaced, edited or
dropped by the table in SECTIONS; a section the table does not know is kept and reported. A kept
section has its old folder paths (in code spans and wikilinks) mapped to the new rooms by the
migrator's own rules, so this file names no old folder. The Home, the Bases and the fallback
README come from bootstrap_vault.py, the table of note types from references/folder-map.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import bootstrap_vault as bv  # noqa: E402
import migrate_layout as ml  # noqa: E402
import vault_layout as vl  # noqa: E402

REFS = SCRIPTS.parent / "references"
MANUAL = "_CLAUDE.md"
README = f"{vl.SOURCES_INBOX}/README.md"

# What each folder of the layout holds, for the manual's room table. One entry per LAYOUT key, so a
# new key cannot ship without a line (checked below).
ROOM_TEXT = {
    "projects": "work with an end, and ideas that may become work; each note carries one `next:` step",
    "knowledge": "what stays true: people, tools and systems, lessons, references, research, decisions",
    "journal": "everything dated: day pages, dev logs, meetings, reviews, health reports",
    "tasks": "the generated agent page, `Agent to-dos.md`; rebuilt, never edited",
    "tasks_human": "the items that wait on the owner; one file each, written by code only",
    "tasks_archive": "closed task files",
    "sources_inbox": "new deposits waiting for the nightly pass",
    "sources_sessions": "legacy capture digests and the other absorbed deposits",
    "sources_episodes": "word-for-word session records, kept out of git",
    "sources_library": "fetched copies of outside material; never edited, never injected",
    "archive": "retired notes and the old per-day logs, kept so their links still resolve",
    "bases": "Bases views",
    "templates": "note templates; `Daily Note` is the day-page skeleton",
    "schemas": "typed note schemas, read by fold_check; machinery",
}
assert set(ROOM_TEXT) == set(vl.LAYOUT) - {"log_file"}, "vault_layout.LAYOUT changed: describe the room"

SESSIONS_RULE = (
    f"`{vl.SOURCES_SESSIONS}/` holds legacy capture digests (frozen: capture writes no new digest "
    "files) and the other absorbed deposits (MCP saves, worktree and manual notes), which keep "
    "landing here. Digests are model-written, not verbatim; only "
    f"`{vl.SOURCES_EPISODES}/` is word for word."
)


class PagesError(RuntimeError):
    pass


# ---- old folder names -> new, by the migrator's own rules -----------------------------------------

def _dir_rules() -> list[tuple[str, str]]:
    """(old, new) for every folder rule, longest old name first."""
    rules = [(r[1], r[2]) for r in ml.RULES if r[0] == "dir"]
    rules += [(r[1], r[2]) for r in ml.RULES if r[0] == "file" and "/" in r[1]]
    return sorted(rules, key=lambda r: len(r[0]), reverse=True)


def _ops_log_old() -> str:
    """The old folder of per-day ops logs: the one the migrator archives."""
    return next(r[1] for r in ml.RULES if r[0] == "dir" and r[2] == f"{vl.ARCHIVE}/Logs")


def map_path(path: str, *, span: bool) -> str:
    """The new path for an old one, or the path itself. In a code span the old ops-log folder reads
    as the log file; a wikilink names the file where the migrator put it."""
    for old, new in _dir_rules():
        if path == old or path.startswith(old + "/"):
            if span and old == _ops_log_old():
                return vl.LOG_FILE
            return new + path[len(old):]
    return path


_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"(!?\[\[)([^\]|#^\n]+)")


def remap(text: str) -> str:
    text = _CODE.sub(lambda m: "`" + map_path(m.group(1), span=True) + "`", text)
    return _LINK.sub(lambda m: m.group(1) + map_path(m.group(2), span=False), text)


def old_names_left(text: str) -> int:
    n = 0
    for old, _ in _dir_rules():
        n += len(re.findall(r"(?<![\w/.\-])" + re.escape(old) + r"/", text))
    # "Logs/inbox/" is counted by "Logs/" too; count a path once.
    return n - len(re.findall(r"(?<![\w/.\-])" + re.escape(ml.OLD_INBOX) + r"/", text))


# ---- text helpers ---------------------------------------------------------------------------------

def norm(text: str) -> str:
    return text.lstrip("\ufeff").replace("\r\n", "\n")


def read(vault: Path, rel: str) -> str | None:
    t = ml.read_text(vault, rel)
    return None if t is None else norm(t)


def keep_list_items(text: str, starts: tuple[str, ...]) -> list[str]:
    """The `- <start>...` items of a section, each with its continuation lines, as written."""
    items, cur = [], None
    for line in text.split("\n"):
        if line.startswith("- "):
            cur = [line] if any(line.startswith(f"- {s}") for s in starts) else None
            if cur:
                items.append(cur)
        elif cur is not None and line.startswith((" ", "\t")) and line.strip():
            cur.append(line)
        else:
            cur = None
    return ["\n".join(i) for i in items]


def drop_paragraphs(text: str, pattern: str) -> str:
    paras = re.split(r"\n{2,}", text.strip("\n"))
    return "\n\n".join(p for p in paras if not re.search(pattern, p)) + "\n"


def owner_of(manual: str | None) -> str:
    m = re.search(r"^- \*\*Owner:\*\*\s*(.+?)\s*$", manual or "", re.M)
    if not m:
        return "the owner"
    return re.sub(r"\s*\([^)]*\)\s*$", "", m.group(1)).strip() or "the owner"


# ---- the generated sections -----------------------------------------------------------------------

def bare(cell: str) -> str:
    """A cell without the code span that wraps all of it; a span at one end only is left alone."""
    m = re.fullmatch(r"`([^`]*)`", cell)
    return m.group(1) if m else cell


def folder_map_rows() -> list[dict]:
    """The type table of folder-map.md, each cell as written (markdown included)."""
    rows, head = [], None
    for line in (REFS / "folder-map.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if bare(cells[0]) == "type":
            head = cells
        elif head and len(cells) == len(head) and not set(cells[0]) <= {"-"}:
            rows.append(dict(zip(head, cells)))
    if not rows:
        raise PagesError("references/folder-map.md has no type table")
    return rows


def note_types() -> list[str]:
    out: list[str] = []
    for r in folder_map_rows():
        if bare(r["type"]) not in out:
            out.append(bare(r["type"]))
    return out


def sec_folder_map(old: str, owner: str) -> str:
    rooms = "\n".join(f"| `{vl.LAYOUT[k]}/` | {ROOM_TEXT[k]} |" for k in ROOM_TEXT)
    types = "\n".join(
        f"| {r['type']} | {r['path']} | {r['name']} | {r['written by']} |" for r in folder_map_rows())
    return f"""\
## Folder map

Where each kind of note is filed. The plugin's `references/folder-map.md` is the source of the
second table; where they differ, that file is right. Never make up a folder: a type with no row
is asked about, not guessed.

| Folder | What it holds |
|---|---|
{rooms}

At the root: this file, `index.md` (the catalog), `Home.md` ({owner}'s page, hand-owned: never
auto-rewrite it) and `{vl.LOG_FILE}` (the one operations log, `## [YYYY-MM-DD] <action> | <text>`
lines, appended and never edited). The folder `_system` holds machinery.

| type | where | file name | written by |
|---|---|---|---|
{types}

{SESSIONS_RULE}

Files in `{vl.SOURCES_SESSIONS}/` and `{vl.SOURCES_EPISODES}/` are never edited or removed, and
moved only by a layout migration, byte-identical. They are not linked from `index.md`.
"""


def sec_todos(old: str, owner: str) -> str:
    carried = remap("\n".join(keep_list_items(old, ("auto-capture items",))))
    tail = f"\n{carried}\n" if carried else ""
    return f"""\
## To-dos

Agents write every to-do; {owner} does not keep a list.

- Agent work is the `next:` key of the project note: one current step, replaced as work moves on,
  with `next_updated:` and `next_source:`. The nightly pass builds `{vl.TASKS}/Agent to-dos.md` from
  those keys. Do not make a task file for it.
- Something that waits on {owner} is an item in `{vl.TASKS_HUMAN}/`, one file each. Open one for
  one of two reasons only: (1) {owner} asked for it ("park it for me", "remind me", "for me to
  do"), or (2) the work is blocked on {owner}: a decision, an account or purchase, a physical
  step. Everything else is agent work.
- A live session opens one only by calling `agent_next.py waiting add --vault <vault> --project
  "[[<note>]]" --text "<what>" --source "<where>"`, with `--requested "<{owner}'s words>"` or
  `--reason blocked`. It never writes the file by hand.
- A deposit or capture says the same in lines: `waiting: "<text>"` with a `requested:` or
  `reason: blocked` line, and `done: "<text>"` when the item is finished. Code applies those lines
  (`agent_next.py waiting apply`) before the nightly and morning passes. The model never creates,
  edits or closes a file in `{vl.TASKS_HUMAN}/` itself, apart from marking true duplicates
  `status: cancelled` with `merged-into:` when `{vl.LOG_FILE}` asks it to.
- The page `{vl.TASKS}/Agent to-dos.md` lists the open items first, under "Waiting on you", with
  their age and a "still needed?" flag after 30 days. It is generated: change a project's `next:`
  instead. Closed items go to `{vl.TASKS_ARCHIVE}/`; nothing is deleted.{tail}"""


def sec_key_files(old: str, owner: str) -> str:
    return f"""\
## Key files

- **Front page:** [[Home]], hand-owned
- **Catalog:** [[index]], one line per project and knowledge note; the layout migration builds it
- **Ops log:** [[log]], one `## [YYYY-MM-DD] <action> | <text>` line per operation, appended only
- **Agent page:** `{vl.TASKS}/Agent to-dos.md`, generated, with "Waiting on you" first
- **Bases:** `{vl.BASES}/Projects.base`, `Tasks.base`, `Journal.base`, `Knowledge.base`
"""


def sec_naming(old: str, owner: str) -> str:
    return f"""\
## Naming Conventions

- Day pages: `{vl.JOURNAL}/YYYY-MM-DD.md`; dev logs and meetings: `{vl.JOURNAL}/YYYY-MM-DD - <Title>.md`
- Reviews: `{vl.JOURNAL}/YYYY-MM-DD - Weekly Review.md`; health reports:
  `{vl.JOURNAL}/YYYY-MM-DD - Vault Health.md`
- Log entries: lines in `{vl.LOG_FILE}`, `## [YYYY-MM-DD] <action> | <text>`, append-only
- People: `{vl.KNOWLEDGE}/<Full Name>.md`; tools and systems: `{vl.KNOWLEDGE}/<Name>.md`
- Projects: `{vl.PROJECTS}/<Title>.md`, a plain descriptive title

> **Collision warning.** A day page and an old per-day log in `{vl.ARCHIVE}/Logs/` share a file
> name, so a bare link to a date is ambiguous. Always path-qualify a link to either.
"""


def sec_passes(old: str, owner: str) -> str:
    kept = keep_list_items(old, ("**Commits:**", "**Push is on:**", "Runs are pinned"))
    carried = remap("\n".join(kept))
    tail = f"\n{carried}\n" if carried else ""
    return f"""\
## SessionStart passes

No scheduled task runs the vault passes. The SessionStart hook (on start, resume and after
compaction) and a finished capture worker check which stage is due and start `run-pass.ps1`
detached and hidden. It starts none from a session open inside the vault. One pass runs per vault
(a named mutex); `run-agent.ps1` run by hand takes the same one.

| Stage | Due | What it does |
|---|---|---|
| `nightly` | daily | applies `waiting:` and `done:` lines, absorbs `{vl.SOURCES_INBOX}/` into the projects and knowledge notes, closes out the day in the day page, appends to `{vl.LOG_FILE}` |
| `morning` | daily | drains inbox files dated before today, makes today's day page, lists "Waiting on you" with the open count |
| `weekly` | every 164 hours | the weekly review, into `{vl.JOURNAL}/` |
| `health` | every 164 hours | `vault_health.py`, run by the runner; the report goes to `{vl.JOURNAL}/` and only reports |

- Due is read from the last OK run of each stage in `.claude-runs/last-run.txt`. Stages run in the
  order above. A failed stage is retried no sooner than 60 minutes later, at most twice a day. The
  whole sequence has a 2-hour limit.
- The SessionStart lines from the capture hook say why a due stage did not run. The pass logs to
  `.claude-runs/pass-<date>.log` (gitignored); `run-pass.ps1 -Stop` ends a running one.
- A pass that never starts reports nothing else: glance at `.claude-runs/last-run.txt` now and then.{tail}"""


def sec_keeping(old: str, owner: str) -> str:
    return """\
## Keeping `_CLAUDE.md` up to date

Edit this file by hand when a rule changes. `index.md` is built by the layout migration, not by
`/meridian-memory:vault-init`, and `/meridian-memory:vault-init` never overwrites this file. A process change made in one
brain is made in the other by hand (and in the plugin repo), never by copying notes across.
"""


# ---- edited sections ------------------------------------------------------------------------------

def drop_tasks_from_hand_made(body: str) -> str:
    """Tasks/ notes are made by agent_next.py waiting, never by hand. Take Tasks/ out of the
    two lists of folders a session may create notes in (the To-dos section says how to make one)."""
    body = re.sub(r",\s+a new\s+`Tasks/`\s+note(?=\s+or\b)", "", body)
    return re.sub(r"^(.*\bCreate\b[^\n]*?)(?:`Tasks/`,\s*|,\s*`Tasks/`(?=[^\n]*\bnotes\b))",
                  r"\1", body, flags=re.M)


def edit_one_writer(body: str, owner: str) -> str:
    return drop_tasks_from_hand_made(body)


def edit_frontmatter(body: str, owner: str) -> str:
    types = "|".join([*note_types(), "home", "index", "schema"])
    body = re.sub(r"^type: <[^>\n]*>$", f"type: <{types}>", body, count=1, flags=re.M)
    return drop_tasks_from_hand_made(drop_paragraphs(body, r"Metrics|Dashboard"))


def edit_do_not_touch(body: str, owner: str) -> str:
    add = [
        (f"{vl.TASKS}/Agent to-dos.md", f"- `{vl.TASKS}/Agent to-dos.md`: generated. Change a "
                                        "project's `next:` instead."),
        (f"{vl.TASKS_HUMAN}", f"- Files in `{vl.TASKS_HUMAN}/` by hand: use `agent_next.py waiting`."),
        ("Sources", f"- Anything under `Sources/`, except adding a new deposit to `{vl.SOURCES_INBOX}/`."),
    ]
    body = body.rstrip("\n") + "\n"
    for key, line in add:
        if key not in body:
            body += line + "\n"
    return body


# (heading regex, action, handler). The first match wins. A handler gets the section body (the text
# after its heading line) and returns the new body, or for "replace" the whole new section.
SECTIONS = [
    (r"folder map", "replace", sec_folder_map),
    (r"board", "drop", None),
    (r"to-dos", "replace", sec_todos),
    (r"key files", "replace", sec_key_files),
    (r"naming", "replace", sec_naming),
    (r"scheduled agents", "replace", sec_passes),
    (r"keeping .*_claude\.md", "replace", sec_keeping),
    (r"section 1\b", "edit", edit_one_writer),
    (r"frontmatter requirements", "edit", edit_frontmatter),
    (r"do not touch", "edit", edit_do_not_touch),
    (r"section 0", "keep", None),
    (r"vault identity", "keep", None),
    (r"domains", "keep", None),
    (r"active context", "keep", None),
    (r"auto-save", "keep", None),
    (r"propagation", "keep", None),
]


def split_sections(text: str) -> list[tuple[str | None, str]]:
    """(heading line or None for the preamble, text after it), in order."""
    parts: list[tuple[str | None, str]] = []
    head, buf = None, []
    for line in text.split("\n"):
        if line.startswith("## "):
            parts.append((head, "\n".join(buf)))
            head, buf = line, []
        else:
            buf.append(line)
    parts.append((head, "\n".join(buf)))
    return parts


def build_manual(old: str, owner: str) -> tuple[str, dict]:
    stats = {"total": 0, "kept": 0, "replaced": 0, "dropped": 0, "unknown": []}
    out: list[list] = []  # [text, ends_with_separator]
    for head, body in split_sections(old):
        stats["total"] += 1
        sep = bool(re.search(r"\n---\s*$", body))
        core = re.sub(r"\n+---\s*$", "\n", body) if sep else body
        name = (head or "")[3:].strip()
        action, handler = "keep", None
        if head is not None:
            for pat, act, fn in SECTIONS:
                if re.match(pat, name, re.I):
                    action, handler = act, fn
                    break
            else:
                stats["unknown"].append(name)
        if action == "drop":
            stats["dropped"] += 1
            if sep and out and not out[-1][1]:
                out[-1][1] = True
            continue
        if action == "replace":
            stats["replaced"] += 1
            text = handler(core, owner)
        else:
            stats["kept"] += 1
            text = remap((head + "\n" if head else "") + (handler(core, owner) if handler else core))
        out.append([text.rstrip("\n") + "\n", sep])
    pieces = [t + ("\n---\n" if sep else "") for t, sep in out]
    return "\n".join(pieces).rstrip("\n") + "\n", stats


# ---- the other pages ------------------------------------------------------------------------------

def build_log(old: str | None, today: str) -> str:
    entries = ""
    if old:
        m = re.search(r"^## \[\d{4}-\d\d-\d\d\][^\n]*(?:\n|$)", old, re.M)
        if m:
            entries = old[m.start():].rstrip("\n") + "\n"
    return entries + (f"## [{today}] log | {vl.LOG_FILE} is the vault's one operations log: one "
                      f"`## [YYYY-MM-DD] <action> | <text>` line per operation, appended and never "
                      f"edited; the per-day files are in {vl.ARCHIVE}/Logs/, unchanged\n")


def build_readme(vault: Path, today: str) -> str:
    text = read(vault, f"{ml.OLD_INBOX}/README.md") or read(vault, README)
    if text is None:
        text = re.sub(r"^date: \d{4}-\d\d-\d\d$", f"date: {today}", norm(bv.deposit_guide()),
                      count=1, flags=re.M)
        return text
    text = re.sub(r'`task: human "<words>"`',
                  '`waiting: "<text>"` (with `requested: "<their words>"` or `reason: blocked`) or '
                  '`done: "<text>"`', text)
    text = text.replace("task: human", "waiting:")
    return remap(text)


def obsidian_json(values: dict) -> str:
    return json.dumps(values, separators=(",", ":"))


def build_pages(vault: Path, today: str, owner: str | None) -> tuple[dict[str, str], dict]:
    old = read(vault, MANUAL)
    if old is None:
        raise PagesError(f"{vault / MANUAL} is missing or is not UTF-8")
    name = owner or owner_of(old)
    manual, stats = build_manual(old, name)
    pages = {
        "Home.md": norm(bv.home_text(name, today)),
        bv.base_file("journal"): norm(bv.fill((bv.BASE_TEMPLATES / "journal.base.template")
                                              .read_text(encoding="utf-8"))),
        bv.base_file("knowledge"): norm(bv.fill((bv.BASE_TEMPLATES / "knowledge.base.template")
                                                .read_text(encoding="utf-8"))),
        ".obsidian/daily-notes.json": obsidian_json(
            {"folder": vl.JOURNAL, "template": f"{vl.TEMPLATES}/Daily Note"}),
        ".obsidian/templates.json": obsidian_json({"folder": vl.TEMPLATES}),
        vl.LOG_FILE: build_log(read(vault, vl.LOG_FILE), today),
        MANUAL: manual,
        README: build_readme(vault, today),
    }
    for rel, text in pages.items():
        if "task: human" in text:
            raise PagesError(f"{rel} still holds a task: human line")
    stats["old_left"] = sum(old_names_left(pages[p]) for p in (MANUAL, README))
    stats["owner"] = name
    return pages, stats


def write_pages(out: Path, pages: dict[str, str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for rel, text in pages.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Draft the pages the layout migration installs "
                                             "(the vault is only read)")
    ap.add_argument("--vault", required=True, help="the vault, in its old layout")
    ap.add_argument("--out", required=True, help="an empty or new folder for the pages")
    ap.add_argument("--owner", help="the owner's name (default: from the manual's Owner line)")
    ap.add_argument("--today", default=dt.date.today().isoformat())
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    vault, out = Path(a.vault).resolve(), Path(a.out).resolve()
    try:
        if not vault.is_dir():
            raise PagesError(f"{vault} is not a folder")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise PagesError(f"{out} is not empty")
        pages, st = build_pages(vault, a.today, a.owner)
        write_pages(out, pages)
    except PagesError as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2
    print(f"pages: {len(pages)} files in {out}")
    print(f"manual: {st['total']} sections, {st['kept']} kept, {st['replaced']} replaced, "
          f"{st['dropped']} dropped")
    for name in st["unknown"]:
        print(f"  unrecognised section kept: {name}")
    print(f"old folder names left: {st['old_left']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
