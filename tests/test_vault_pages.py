"""The migration's vault pages: scripts/vault_pages.py on a synthetic old-layout vault.

The generator reads a vault in the old layout and writes the pages the migrator installs with
--pages: the new Home, two Bases, two .obsidian files, the real log.md, the rewritten _CLAUDE.md
and Sources/inbox/README.md. Each test builds a small git vault (the migrator test's seed plus an
old-style manual, inbox README and pointer log), runs the CLIs and reads the output. Nothing here
reads a real vault, and no file outside the repo changes what the pages say.
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))

import test_migrate_layout as tm  # noqa: E402  (its seed vault and CLI helpers)

SCRIPT = REPO / "scripts" / "vault_pages.py"
HEALTH = REPO / "scripts" / "vault_health.py"
TODAY = tm.TODAY

OLD_MANUAL = """\
# Pat's vault

> Start here.

---

## Section 0 - How a note is written

Frontmatter first, then a paragraph for the next session.

---

## Section 0.7 - What the nightly pass folds

Volume lives in `Daily/`, `Logs/` and `Dev Logs/`. Nightly consolidation folds signal up into
`People/`, `Entities/`, and `Projects/`. Absorbed inbox files are archived to `Knowledge/Sessions/`.

---

## Vault Identity

- **Owner:** Pat Doe (home)
- **Created:** 2026-11-10

---

## Folder Map

| Folder | Layer | Purpose | Cadence |
|---|---|---|---|
| `People/` | L1 | One note per person | monthly |
| `Daily/` | L3 | One note per day | consolidated |
| `Knowledge/Sessions/` | L1 | Archived session records. **Never edited, moved or removed**; not linked from `index.md` | runner |
| `Bases/` | - | Obsidian Bases views (Projects, People, Tasks, Daily, Board, Metrics) | rarely |

## Board plugin

`Bases/Board.base` is a kanban-style board over `Tasks/Agent` and `Tasks/Human`, rendered by the
Base Board community plugin (`base-board`).

---

## To-dos: Human and Agent lists

- `Tasks/Human/` is Pat's list. Agents create a task there ONLY when Pat explicitly asked.
- Inbox items marked `task: agent` become Agent tasks; `task: human "<words>"` become Human tasks
  with those words as `requested:`. No other source creates tasks.

## Key Files

- **Catalog:** `[[index]]` - regenerate with `/second-brain:obsidian-init`
- **Ops log pointer:** `[[log]]` - per-day entries live in `Logs/`
- **Bases:** `Bases/Projects.base`, `People.base`, `Board.base`, `Metrics.base`

---

## Active Context

| Project | Route here for | Status |
|---|---|---|
| [[Projects/Alpha]] | the main effort, a feed reader called Feedbot among its tools | active |

---

## Section 1 - ONE WRITER (concurrency rule)

- A feature-worktree session MAY create new notes: writing `Dev Logs/<date> - <project>.md`, a new
  `Tasks/` note or a new `Projects/` note is safe from anywhere.
- A feature-worktree session MAY NOT modify an existing note in `People/`, `Entities/`, or
  `Projects/`. Those edits go to `Logs/inbox/` and the nightly folds them in. `Daily/` and `Logs/`
  are L3 and may be appended to directly.

### The unattended-agent exception

Unattended agents may **append** to their own file under `Logs/inbox/`, named
`<agent-slug>-<YYYY-MM-DD>.md`. They may not edit, create, or delete anything else.

- Inbox files are a queue, not notes. See [[Logs/inbox/README]].
- **Feedbot is one such writer.** It saves the day's starred items to `Logs/inbox/feedbot-<YYYY-MM-DD>.md`
  (`source: feedbot`). It reads its feed list from `.feed-optin` at the vault root; with no such file it
  saves nothing.
- The nightly pass is still the only writer that mutates real notes.

---

## Auto-Save Rules

- Decisions made in conversation go to the project note and `Daily/`.

---

## Naming Conventions

- Daily notes: `Daily/YYYY-MM-DD.md`
- Log entries: `Logs/YYYY-MM-DD.md`, append-only

---

## Frontmatter Requirements

Every note:
```
type: <daily|project|person|entity|task|idea|log|identity|dashboard|knowledge|devlog>
date: YYYY-MM-DD
```

`Daily/<date>.md` notes may carry `top-3`, `focus` and `energy` keys, which `Bases/Metrics.base`
trends.

`Dashboard.md` carries `type: dashboard`: a single landing page.

### Write typed notes as files, not through `obsidian_save_note`

Create `Entities/`, `Projects/`, `People/`, `Tasks/`, `Ideas/` notes by writing the
file directly.

---

## Propagation table

| Event | Also update |
|---|---|
| Contradiction found | Resolve in the authoritative note; log the resolution in `Logs/` |

---

## Scheduled Agents

Four per-user Windows Scheduled Tasks run `run-agent.ps1` against this vault:

| Task | When | Limit | Mode |
|---|---|---|---|
| `SecondBrain-Nightly` | daily 04:30 | 1 h | inbox absorption first |
| `SecondBrain-Morning` | daily 07:45 | 1 h | fallback inbox drain |

- **A sleeping or switched-off PC** runs a missed pass at the next wake (`StartWhenAvailable`).
- **Commits:** before the agent, everything changed since the last commit.
- **Push is on:** the remote is the private repo of this vault.

---

## Do Not Touch

- `Home.md` - hand-owned identity.
- `.git/` - vault history

---

## Keeping `_CLAUDE.md` in step

Re-run `/second-brain:obsidian-init` after significant structural change to regenerate
`index.md` and diff this file.
"""

OLD_README = """\
---
type: reference
date: 2026-11-10
tags: [inbox]
ai-first: true
---

## For future agent

This folder is the deposit box. The nightly pass folds files into real notes and the runner
archives what was absorbed to `Knowledge/Sessions/`.

## Who writes here

- **brain-capture (automatic).** Writes `auto-<YYYY-MM-DD>-<session8>.md` with an optional
  `task: agent` /
  `task: human "<words>"` line (see [[_CLAUDE]] To-dos).
- **Unattended agents:** `<agent-slug>-<YYYY-MM-DD>.md`.
- **Feedbot (automatic, feeds).** Each morning [[Feedbot]] saves the starred items as
  `feedbot-<YYYY-MM-DD>.md`, frontmatter `source: feedbot`.
  It reads its feed list from `.feed-optin` at the vault root.

One file per writer per day.

## Who reads and clears it

`SecondBrain-Nightly` absorbs every file here first. **A dead link to an absorbed deposit is by
design.** Do not recreate the file.
"""

OLD_LOG = """\
---
type: log-pointer
date: 2026-08-31
---

## For future agent

This is a **pointer file only** - it holds no entries. Entries live per day in `Logs/`.
"""

SEED = {
    "_CLAUDE.md": OLD_MANUAL,
    "Logs/inbox/README.md": OLD_README,
    "log.md": OLD_LOG,
    "Tasks/Agent to-dos.md": tm.note("generated", "The agents' page."),
    "Tasks/Human/Steam page.md": ("---\ntype: task\nowner: human\nstatus: open\n"
                                  "project: \"[[Projects/Alpha]]\"\ndate: 2026-11-10\n---\n\nDo it.\n"),
    ".obsidian/app.json": "{}\n",
}


def build_vault(root: Path) -> Path:
    v = tm.make_vault(root)
    for rel, text in SEED.items():
        tm._w(v, rel, text)
    tm.git(v, "add", "-A")
    tm.git(v, "commit", "-q", "-m", "seed pages")
    return v


@pytest.fixture
def vault(tmp_path):
    return build_vault(tmp_path)


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.relative_to(root).parts:
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def gen(vault: Path, out: Path, *extra, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run([sys.executable, str(SCRIPT), "--vault", str(vault), "--out", str(out),
                        "--today", TODAY, *map(str, extra)],
                       capture_output=True, text=True, encoding="utf-8")
    if check:
        assert r.returncode == 0, r.stdout + r.stderr
    return r


@pytest.fixture
def pages(vault, tmp_path):
    out = tmp_path / "pages"
    gen(vault, out)
    return out


def text(pages: Path, rel: str) -> str:
    return (pages / rel).read_bytes().decode("utf-8")


def files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def sections(manual: str) -> dict[str, str]:
    """Level-2 sections by heading text."""
    out: dict[str, str] = {}
    name = None
    for line in manual.splitlines(keepends=True):
        if line.startswith("## "):
            name = line[3:].strip()
            out[name] = ""
        elif name is not None:
            out[name] += line
    return out


# ---- what is written ----------------------------------------------------------------------------

def test_the_generator_writes_the_eight_pages_and_nothing_else(pages):
    assert files(pages) == {
        "Home.md", "_CLAUDE.md", "log.md", "Sources/inbox/README.md",
        "_system/Bases/Journal.base", "_system/Bases/Knowledge.base",
        ".obsidian/daily-notes.json", ".obsidian/templates.json",
    }


def test_the_vault_is_read_never_written(vault, tmp_path):
    before = tree_hash(vault)
    head = tm.git(vault, "rev-parse", "HEAD")
    gen(vault, tmp_path / "pages")
    assert tree_hash(vault) == before
    assert tm.git(vault, "rev-parse", "HEAD") == head
    assert tm.git(vault, "status", "--porcelain") == ""


def test_a_non_empty_out_folder_is_refused(vault, tmp_path):
    out = tmp_path / "pages"
    out.mkdir()
    (out / "stray.txt").write_text("x", encoding="utf-8")
    r = gen(vault, out, check=False)
    assert r.returncode != 0
    assert "not empty" in r.stderr
    assert files(out) == {"stray.txt"}


def test_a_second_run_gives_the_same_bytes(vault, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    gen(vault, a)
    gen(vault, b)
    assert sorted(files(a)) == sorted(files(b))
    for rel in files(a):
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def test_output_is_ascii_and_has_no_bom_or_crlf(pages):
    for rel in files(pages):
        raw = (pages / rel).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), rel
        assert b"\r" not in raw, rel
        raw.decode("ascii")


# ---- .obsidian, Bases, Home ---------------------------------------------------------------------

def test_obsidian_json_holds_exactly_the_planned_values(pages):
    daily = json.loads(text(pages, ".obsidian/daily-notes.json"))
    templates = json.loads(text(pages, ".obsidian/templates.json"))
    assert daily == {"folder": "Journal", "template": "_system/Templates/Daily Note"}
    assert templates == {"folder": "_system/Templates"}


def test_the_journal_base_has_a_recent_view_over_the_journal_room(pages):
    base = text(pages, "_system/Bases/Journal.base")
    assert 'file.inFolder("Journal")' in base
    assert re.search(r"^\s+name: Recent$", base, re.M)
    assert "{{" not in base


def test_the_knowledge_base_has_a_people_view_by_type(pages):
    base = text(pages, "_system/Bases/Knowledge.base")
    assert 'file.inFolder("Knowledge")' in base
    assert re.search(r"^\s+name: People$", base, re.M)
    assert 'type == "person"' in base
    assert "{{" not in base


def test_home_embeds_the_three_views_and_names_the_rooms(pages):
    home = text(pages, "Home.md")
    embeds = re.findall(r"!\[\[([^\]]+)\]\]", home)
    assert embeds == ["_system/Bases/Projects.base#Active", "Tasks/Agent to-dos",
                      "_system/Bases/Journal.base#Recent"]
    assert re.search(r"^type: home$", home, re.M)
    assert "Rooms:" in home


def test_owner_comes_from_the_manual_or_the_flag(vault, tmp_path):
    gen(vault, tmp_path / "a")
    assert "Pat Doe" in text(tmp_path / "a", "Home.md")
    assert "(home)" not in text(tmp_path / "a", "Home.md")
    gen(vault, tmp_path / "b", "--owner", "Sam")
    assert "Sam" in text(tmp_path / "b", "Home.md")


# ---- log.md -------------------------------------------------------------------------------------

def test_the_pointer_log_becomes_the_real_log(pages):
    log = text(pages, "log.md")
    assert "pointer" not in log.lower()
    assert "log-pointer" not in log
    lines = [ln for ln in log.splitlines() if ln.strip()]
    assert all(re.match(r"## \[\d{4}-\d\d-\d\d\] [a-z-]+ \| ", ln) for ln in lines), lines
    assert f"## [{TODAY}] log | " in log
    assert "## [YYYY-MM-DD] <action> | <text>" in log


def test_entries_already_in_log_md_are_kept_in_order_before_the_new_one(vault, tmp_path):
    old = "## [2026-11-01] health | one\n## [2026-11-02] health | two\n"
    tm._w(vault, "log.md", old)
    tm.git(vault, "add", "-A")
    tm.git(vault, "commit", "-q", "-m", "real log")
    out = tmp_path / "pages"
    gen(vault, out)
    log = text(out, "log.md")
    assert log.startswith(old)
    assert log.index("] health | two") < log.index(f"## [{TODAY}] log | ")


# ---- the manual ---------------------------------------------------------------------------------

def test_every_type_in_the_folder_map_has_a_row_in_the_manual(pages):
    manual = text(pages, "_CLAUDE.md")
    fm = (REPO / "references" / "folder-map.md").read_text(encoding="utf-8")
    types = [m.group(1) for m in re.finditer(r"^\| `([a-z-]+)` \| `[a-z_]+` \|", fm, re.M)]
    assert len(set(types)) >= 25
    rows = {m.group(1) for m in re.finditer(r"^\| `([a-z-]+)` \|", manual, re.M)}
    assert set(types) <= rows, sorted(set(types) - rows)


def test_the_manual_names_every_room_of_the_layout(pages):
    import vault_layout as vl
    manual = text(pages, "_CLAUDE.md")
    for key, folder in vl.LAYOUT.items():
        if key != "log_file":
            assert f"`{folder}`" in manual or f"`{folder}/`" in manual, folder


def test_no_task_human_line_is_left_in_any_page(pages):
    for rel in files(pages):
        assert "task: human" not in text(pages, rel), rel


def test_every_writer_item_the_owner_wrote_is_kept_as_written(pages):
    # The pages drop no writer: what the owner listed stays, with its indented lines.
    manual, readme = text(pages, "_CLAUDE.md"), text(pages, "Sources/inbox/README.md")
    assert "- **Feedbot is one such writer.** It saves the day's starred items to " in manual
    assert "(`source: feedbot`). It reads its feed list from `.feed-optin` at the vault root" in manual
    assert "- **Feedbot (automatic, feeds).**" in readme
    assert "It reads its feed list from `.feed-optin` at the vault root." in readme
    assert "a feed reader called Feedbot" in manual


def test_a_file_in_the_capture_home_changes_no_page(vault, tmp_path, monkeypatch):
    plain = tmp_path / "pages-plain"
    gen(vault, plain)
    home = tmp_path / "capture-home"
    tm._w(home, "migrate-layout.txt", "drop-item: **Feedbot\n")
    for name in ("BRAIN_CAPTURE_HOME", "MERIDIAN_MEM_CAPTURE_HOME"):
        monkeypatch.setenv(name, str(home))
    other = tmp_path / "pages-home"
    gen(vault, other)
    assert files(plain) == files(other)
    for rel in files(plain):
        assert (plain / rel).read_bytes() == (other / rel).read_bytes(), rel


def test_the_pages_hold_no_item_dropper():
    import vault_pages as vp
    assert not hasattr(vp, "drop_marked_items")
    assert "load_settings" not in (REPO / "scripts" / "vault_pages.py").read_text(encoding="utf-8")


def test_the_board_section_is_dropped(pages):
    manual = text(pages, "_CLAUDE.md")
    assert "Board.base" not in manual
    assert "base-board" not in manual
    assert "## Board plugin" not in manual


def test_sessions_are_described_as_legacy_digests_and_moved_only_by_a_migration(pages):
    manual = text(pages, "_CLAUDE.md")
    assert ("`Sources/Sessions/` holds legacy capture digests (frozen: capture writes no new digest "
            "files) and the other absorbed deposits (MCP saves, worktree and manual notes), "
            "which keep landing here. Digests are model-written, not verbatim; only "
            "`Sources/Episodes/` is word for word.") in manual
    assert "moved only by a layout migration, byte-identical" in manual
    assert "Never edited, moved or removed" not in manual
    assert "never edited, moved or removed" not in manual


def test_the_manual_no_longer_says_to_rerun_obsidian_init(pages):
    manual = text(pages, "_CLAUDE.md")
    assert not re.search(r"re-?run[^\n]*(?:obsidian|vault)-init", manual, re.I)
    assert not re.search(r"regenerate[^\n]*(?:obsidian|vault)-init", manual, re.I)
    assert "layout migration" in sections(manual)["Keeping `_CLAUDE.md` up to date"]


def test_the_todos_section_says_who_writes_them(pages):
    todos = sections(text(pages, "_CLAUDE.md"))["To-dos"]
    assert "Agents write every to-do" in todos
    assert "agent_next.py waiting add" in todos
    assert "waiting apply" in todos or "code applies" in todos
    assert "Waiting on you" in todos
    assert "`waiting: " in todos and "`done: " in todos
    # The two triggers: the owner asked, or the work is blocked on the owner.
    assert re.search(r"asked", todos) and re.search(r"blocked", todos)
    assert "Tasks/Agent/" not in todos
    assert "requested:" in todos


def test_the_scheduler_section_became_sessionstart_passes(pages):
    manual = text(pages, "_CLAUDE.md")
    assert "## Scheduled Agents" not in manual
    passes = sections(manual)["SessionStart passes"]
    assert "SessionStart" in passes
    for stage in ("nightly", "morning", "weekly", "health"):
        assert stage in passes
    assert "Scheduled Task" not in manual
    assert "SecondBrain-Nightly" not in manual
    assert "StartWhenAvailable" not in manual
    # What stays true of the old section is carried over from the vault, word for word.
    assert "**Commits:** before the agent, everything changed since the last commit." in passes
    assert "**Push is on:** the remote is the private repo of this vault." in passes


def test_old_folder_names_in_kept_sections_are_remapped(pages):
    manual = text(pages, "_CLAUDE.md")
    metab = sections(manual)["Section 0.7 - What the nightly pass folds"]
    assert "`Journal/`" in metab
    assert "`Knowledge/`" in metab
    assert "`Sources/Sessions/`" in metab
    for old in ("`Daily/`", "`People/`", "`Entities/`", "`Dev Logs/`", "`Knowledge/Sessions/`"):
        assert old not in metab, old
    one_writer = sections(manual)["Section 1 - ONE WRITER (concurrency rule)"]
    assert "`Sources/inbox/`" in one_writer
    assert "[[Sources/inbox/README]]" in one_writer
    # A link into a room that did not move stays as it was.
    assert "[[Projects/Alpha]]" in manual


def test_the_old_ops_log_folder_maps_to_log_md_not_to_the_archive(pages):
    manual = text(pages, "_CLAUDE.md")
    prop = sections(manual)["Propagation table"]
    assert "log the resolution in `log.md`" in prop
    assert "Archive/Logs" not in manual.replace("`Archive/Logs/`", "")


def test_no_old_folder_name_is_left_in_the_manual_or_the_readme(vault, tmp_path):
    r = gen(vault, tmp_path / "pages")
    assert "old folder names left: 0" in r.stdout, r.stdout
    for rel in ("_CLAUDE.md", "Sources/inbox/README.md"):
        body = text(tmp_path / "pages", rel)
        for old in ("`Daily/`", "`Logs/`", "`People/`", "`Entities/`", "`Dev Logs/`",
                    "`Logs/inbox/`", "`Knowledge/Sessions/`", "[[Logs/inbox"):
            assert old not in body, (rel, old)


def test_the_summary_accounts_for_every_section(vault, tmp_path):
    r = gen(vault, tmp_path / "pages")
    m = re.search(r"manual: (\d+) sections, (\d+) kept, (\d+) replaced, (\d+) dropped", r.stdout)
    assert m, r.stdout
    total, kept, replaced, dropped = map(int, m.groups())
    assert total == len(sections(OLD_MANUAL)) + 1  # the preamble before the first heading
    assert kept + replaced + dropped == total
    assert dropped == 1  # the Board section


def test_an_unknown_section_is_kept_remapped_and_reported(vault, tmp_path):
    tm._w(vault, "_CLAUDE.md", OLD_MANUAL + "\n## Something Else\n\nSee `People/` for more.\n")
    tm.git(vault, "add", "-A")
    tm.git(vault, "commit", "-q", "-m", "extra section")
    r = gen(vault, tmp_path / "pages")
    body = text(tmp_path / "pages", "_CLAUDE.md")
    assert "## Something Else" in body
    assert "See `Knowledge/` for more." in body
    assert "unrecognised section kept: Something Else" in r.stdout


# ---- the inbox README ---------------------------------------------------------------------------

def test_readme_keeps_the_vault_wording_and_swaps_the_three_things(pages):
    readme = text(pages, "Sources/inbox/README.md")
    assert "A dead link to an absorbed deposit is by design." in " ".join(readme.split())
    assert "`Sources/Sessions/`" in readme
    assert "`task: agent`" in readme
    assert '`waiting: "<text>"`' in readme and '`done: "<text>"`' in readme
    assert "requested:" in readme and "reason: blocked" in readme


def test_readme_falls_back_to_the_shipped_guide_when_the_vault_has_none(vault, tmp_path):
    tm.git(vault, "rm", "-q", "Logs/inbox/README.md")
    tm.git(vault, "commit", "-q", "-m", "no readme")
    out = tmp_path / "pages"
    gen(vault, out)
    readme = text(out, "Sources/inbox/README.md")
    assert "deposit" in readme and "waiting:" in readme


def test_a_vault_that_is_already_migrated_reads_its_new_readme(vault, tmp_path):
    tm.git(vault, "mv", "Logs/inbox/README.md", "Logs/inbox/README.old")
    tm._w(vault, "Sources/inbox/README.md", OLD_README.replace("brain-capture", "capture-hook"))
    tm.git(vault, "add", "-A")
    tm.git(vault, "commit", "-q", "-m", "new readme")
    out = tmp_path / "pages"
    gen(vault, out)
    assert "capture-hook" in text(out, "Sources/inbox/README.md")


# ---- with the migrator --------------------------------------------------------------------------

def test_the_migrator_installs_the_pages_and_home_resolves(vault, pages):
    m = tm.apply(vault, "--pages", pages)
    rec = {p["path"]: p["existed"] for p in m["applied"]["pages"]}
    assert rec == {
        "Home.md": False,  # the old one is archived first, so the page is new
        "_CLAUDE.md": True,
        "log.md": True,
        "Sources/inbox/README.md": True,
        "_system/Bases/Journal.base": True,   # Daily.base moved here
        "_system/Bases/Knowledge.base": False,
        ".obsidian/daily-notes.json": False,
        ".obsidian/templates.json": False,
    }
    assert m["applied"]["unresolved_home_embeds"] == []
    assert (vault / "Archive/Home (Life OS, 2026-09).md").is_file()
    assert json.loads(tm._r(vault, ".obsidian/daily-notes.json")) == {
        "folder": "Journal", "template": "_system/Templates/Daily Note"}
    assert json.loads(tm._r(vault, ".obsidian/templates.json")) == {"folder": "_system/Templates"}
    assert tm._r(vault, "_CLAUDE.md") == (pages / "_CLAUDE.md").read_bytes().decode("utf-8")
    # The migrator's own entry follows the real log.
    log = tm._r(vault, "log.md")
    assert log.index(f"## [{TODAY}] log | ") < log.index(f"## [{TODAY}] migrate | ")


def dead_link_targets(vault: Path) -> set[str]:
    """The targets of the wikilinks that resolve to no file, counted where count_broken_links counts."""
    import migrate_layout as ml
    files = ml.walk(vault)
    res = ml.Resolver(files)
    raw = (*ml.RAW, "Knowledge/Sessions", "Episodes")
    out = set()
    for rel in files:
        if not rel.casefold().endswith(ml.TEXT_SUFFIXES) or any(ml.is_under(rel, r) for r in raw):
            continue
        for m in ml.WIKILINK.finditer(ml.read_text(vault, rel) or ""):
            if res.resolve(m.group(2)) is None:
                out.add(m.group(2))
    return out


def test_the_drafts_leave_no_dead_link_that_the_vault_did_not_have(vault, pages):
    # By target: a dead link the owner wrote (the README's writer item) moves with its text and
    # stays dead; a placeholder such as [[<note>]] in a command the manual shows is no link.
    before = dead_link_targets(vault)
    tm.apply(vault, "--pages", pages)
    new = {t for t in dead_link_targets(vault) - before
           if not (t.startswith("<") and t.endswith(">"))}
    assert not new, new


def test_the_health_scan_finds_no_unresolved_home_embed_after_the_pages(vault, pages):
    tm.apply(vault, "--pages", pages)
    r = subprocess.run([sys.executable, str(HEALTH), "--path", str(vault), "--json"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode in (0, 1), r.stdout + r.stderr
    flat = json.dumps(json.loads(r.stdout))
    for target in ("Projects.base", "Journal.base", "Agent to-dos"):
        assert target not in flat, target


def test_reverse_puts_every_replaced_page_back(vault, pages):
    before = {rel: tm._r(vault, rel) for rel in ("_CLAUDE.md", "Home.md", "log.md")}
    m, mf = tm.apply_with_tag(vault, "--pages", pages)
    assert tm._r(vault, "_CLAUDE.md") != before["_CLAUDE.md"]
    assert m["applied"]["pages"]
    tm.ok(vault, "--reverse", "--manifest", mf)
    assert tm._r(vault, "_CLAUDE.md") == before["_CLAUDE.md"]
    assert tm._r(vault, "Home.md") == before["Home.md"]
    assert not (vault / ".obsidian/daily-notes.json").exists()


# ---- what the reverse brings back ----------------------------------------

def test_reverse_brings_the_replaced_old_inbox_readme_back_byte_exact(vault, pages):
    """A page that replaces a moved .md (the inbox README) must not leave its new text at the old path."""
    before = tm._r(vault, "Logs/inbox/README.md")
    m, mf = tm.apply_with_tag(vault, "--pages", pages)
    recs = {p["path"]: p["existed"] for p in m["applied"]["pages"]}
    assert recs["Sources/inbox/README.md"] is True
    assert tm._r(vault, "Sources/inbox/README.md") != before
    tm.ok(vault, "--reverse", "--manifest", mf)
    assert tm._r(vault, "Logs/inbox/README.md") == before
    assert not (vault / "Sources/inbox/README.md").exists()


def test_apply_with_pages_then_reverse_leaves_every_file_identical(vault, pages):
    def snap():
        return {p.relative_to(vault).as_posix(): p.read_bytes() for p in vault.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(vault).parts}
    before = snap()
    _, mf = tm.apply_with_tag(vault, "--pages", pages)
    tm.ok(vault, "--reverse", "--manifest", mf)
    after = snap()
    assert sorted(after) == sorted(before)
    # .gitignore keeps the lines the Apply added: the migrator does that on purpose (its own reverse test).
    assert [k for k in before if after[k] != before[k] and k != ".gitignore"] == []


def test_a_second_dry_run_after_the_apply_with_pages_has_nothing_to_do(vault, pages):
    tm.apply(vault, "--pages", pages)
    r = tm.run(vault, "--manifest", tm.manifest_path(vault).with_name("second.json"), "--pages", pages)
    out = r.stdout + r.stderr
    assert "collisions: 0" in out, out[-900:]
    assert "to do: 0" in out or "0 to do" in out, out[-900:]


def test_the_new_home_is_not_archived_by_a_second_run(vault, pages):
    tm.apply(vault, "--pages", pages)
    home = tm._r(vault, "Home.md")
    r = tm.run(vault, "--manifest", tm.manifest_path(vault).with_name("second.json"), "--pages", pages)
    assert "collisions: 0" in r.stdout + r.stderr
    assert tm._r(vault, "Home.md") == home


def test_log_md_with_later_appends_is_not_replaced_by_a_second_run(vault, pages):
    tm.apply(vault, "--pages", pages)
    r = tm.run(vault, "--manifest", tm.manifest_path(vault).with_name("second.json"), "--pages", pages)
    assert "log.md (replaced)" not in r.stdout + r.stderr


def test_every_row_of_the_type_table_has_balanced_backticks(pages):
    rows = [ln for ln in text(pages, "_CLAUDE.md").splitlines()
            if re.match(r"\| `[a-z-]+` \| `", ln)]
    assert len(rows) >= 25
    bad = [ln.split("|")[1].strip() for ln in rows if ln.count("`") % 2]
    assert bad == []


def test_a_cell_keeps_the_code_span_it_starts_or_ends_with():
    sys.path.insert(0, str(REPO / "scripts"))
    import vault_pages as vp
    for r in vp.folder_map_rows():
        for cell in r.values():
            assert cell.count("`") % 2 == 0, (r["type"], cell)


def test_no_section_tells_agents_to_make_tasks_notes_by_hand(pages):
    manual = text(pages, "_CLAUDE.md")
    sec = sections(manual)
    one = next(v for k, v in sec.items() if k.lower().startswith("section 1"))
    assert "`Projects/` note" in one            # the rest of that line stays
    assert not re.search(r"new\s+`Tasks/`\s+note", one)
    fm = next(v for k, v in sec.items() if k.lower().startswith("frontmatter"))
    assert "`Knowledge/`" in fm                   # the rest of that list stays, remapped
    assert not re.search(r"`Tasks/`,", fm)
    assert "`Tasks/`" not in re.sub(r"\s+", " ", fm).split("Create", 1)[-1].split(".")[0]


# ---- the reverse and what was written after the Apply -----------------------

LATER = "## [2026-12-09] nightly | an entry a pass wrote after the Apply\n"


def snapshot(vault: Path) -> dict[str, bytes]:
    return {p.relative_to(vault).as_posix(): p.read_bytes() for p in vault.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(vault).parts}


def differs(a: dict[str, bytes], b: dict[str, bytes]) -> list[str]:
    """Paths that are not the same in both, ignoring .gitignore (the Apply's lines stay by design)."""
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k) and k != ".gitignore")


def commit_all(vault: Path, msg: str) -> None:
    tm.git(vault, "add", "-A")
    tm.git(vault, "commit", "-q", "--allow-empty", "-m", msg)


def test_reverse_keeps_the_log_entries_written_after_the_apply(vault, pages):
    before = tm._r(vault, "log.md")
    m, mf = tm.apply_with_tag(vault, "--pages", pages)
    assert {p["path"]: p["existed"] for p in m["applied"]["pages"]}["log.md"] is True
    log = vault / "log.md"
    log.write_bytes(log.read_bytes() + b"\n" + LATER.encode())
    commit_all(vault, "a pass after the Apply")
    tm.ok(vault, "--reverse", "--manifest", mf)
    now = tm._r(vault, "log.md")
    assert LATER.strip() in now
    assert now.startswith(before)


def test_a_second_reverse_changes_nothing_and_keeps_the_old_home(vault, pages):
    base = snapshot(vault)
    m, mf = tm.apply_with_tag(vault, "--pages", pages)
    tm.ok(vault, "--reverse", "--manifest", mf)
    first = snapshot(vault)
    assert differs(base, first) == []
    r = tm.run(vault, "--reverse", "--manifest", mf)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (vault / "Home.md").is_file()
    assert differs(first, snapshot(vault)) == []
    assert tm._r(vault, "Home.md") == base["Home.md"].decode("utf-8")


def test_a_second_reverse_keeps_a_log_entry_written_between_the_two(vault, pages):
    _, mf = tm.apply_with_tag(vault, "--pages", pages)
    tm.ok(vault, "--reverse", "--manifest", mf)
    log = vault / "log.md"
    log.write_bytes(log.read_bytes() + b"\n" + LATER.encode())
    commit_all(vault, "a log line after the first reverse")
    tm.ok(vault, "--reverse", "--manifest", mf)
    assert LATER.strip() in tm._r(vault, "log.md")


def test_a_re_run_after_a_kill_mid_reverse_keeps_the_old_home(vault, pages):
    """A killed reverse leaves its moves and deletions uncommitted; the wrapper snapshots them and runs
    --reverse again. The vault below is that state: the reverse's work on disk, one snapshot commit."""
    base = snapshot(vault)
    _, mf = tm.apply_with_tag(vault, "--pages", pages)
    log = vault / "log.md"
    log.write_bytes(log.read_bytes() + b"\n" + LATER.encode())
    commit_all(vault, "a pass after the Apply")
    tm.ok(vault, "--reverse", "--manifest", mf)
    tm.git(vault, "reset", "-q", "--mixed", "HEAD~1")       # the reverse's work, uncommitted
    commit_all(vault, "Pre-rollback snapshot")
    r = tm.run(vault, "--reverse", "--manifest", mf)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (vault / "Home.md").is_file()
    now = snapshot(vault)
    assert tm._r(vault, "Home.md") == base["Home.md"].decode("utf-8")
    assert LATER.strip() in now["log.md"].decode("utf-8")
    assert differs({k: v for k, v in base.items() if k != "log.md"},
                   {k: v for k, v in now.items() if k != "log.md"}) == []


def test_a_re_run_gives_back_an_old_home_that_an_earlier_run_lost(vault, pages):
    base = snapshot(vault)
    _, mf = tm.apply_with_tag(vault, "--pages", pages)
    tm.ok(vault, "--reverse", "--manifest", mf)
    (vault / "Home.md").unlink()
    commit_all(vault, "the old Home lost")
    tm.ok(vault, "--reverse", "--manifest", mf)
    assert tm._r(vault, "Home.md") == base["Home.md"].decode("utf-8")


def test_a_new_home_edited_since_the_apply_is_still_replaced_by_the_old_one(vault, pages):
    base = snapshot(vault)
    _, mf = tm.apply_with_tag(vault, "--pages", pages)
    (vault / "Home.md").write_bytes(b"---\ntype: home\n---\n\nEdited by hand after the Apply.\n")
    commit_all(vault, "an edit after the Apply")
    tm.ok(vault, "--reverse", "--manifest", mf)
    assert tm._r(vault, "Home.md") == base["Home.md"].decode("utf-8")
