"""The layout migrator: scripts/migrate_layout.py on synthetic scratch vaults.

Each test builds a small git vault in the old layout (Entities, People, Daily, Dev Logs, Logs/inbox,
Knowledge/Sessions, Episodes, Bases, Templates), with no remote, and runs the migrator as a CLI: the dry
run, --apply, the clean-window check and --reverse. Nothing here reads a real vault. The migrator
handles only the plugin's own layout: no file outside the repo changes what it does.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "migrate_layout.py"
sys.path.insert(0, str(REPO / "scripts"))

TODAY = "2026-12-06"


def _w(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def _r(root: Path, rel: str) -> str:
    return (root / rel).read_bytes().decode("utf-8")


def git(vault: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True,
                       encoding="utf-8")
    if check and r.returncode != 0:
        raise AssertionError(f"git {args}: {r.stdout}{r.stderr}")
    return r.stdout


def run(vault: Path, *args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--path", str(vault), "--today", TODAY,
                           *map(str, args)], capture_output=True, text=True, encoding="utf-8")


def ok(vault: Path, *args) -> subprocess.CompletedProcess:
    r = run(vault, *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def note(kind: str, body: str, extra: str = "") -> str:
    return (f"---\ntype: {kind}\ndate: 2026-11-01\ntags: [{kind}]\nai-first: true\n{extra}---\n\n"
            f"## For future agent\n\n{body}\n")


OLD_FILES = {
    "Home.md": note("home", "Life OS page. [[Entities/Tool A]] and ![[Bases/Daily.base]]."),
    "Dashboard.md": note("dashboard", "Metrics. ![[Bases/Metrics.base]]"),
    "index.md": "# Index\n\nParagraphs about [[Projects/Alpha]].\n",
    "log.md": "# Log\n\nSee Logs/.\n",
    "_CLAUDE.md": "# Rules\n\nOld rules. [[Knowledge/Sessions/s1]]\n",
    ".feed-optin": "c:/somewhere\n",
    ".gitignore": "/Episodes/\n.claude-runs/\n",
    "Projects/Alpha.md": note(
        "project",
        "Alpha ships the thing. More text.\n\nUses [[Entities/Tool A]], with [[People/Pat Doe|Pat]].\n"
        "Day: [[Daily/2026-11-01]]. Queue: [[Logs/inbox/auto-x]]. Gone: [[Logs/inbox/gone-1]].\n"
        "Digest: [[Knowledge/Sessions/s1#Heading]]. Table cell [[Entities/Tool A\\|Tool]].\n"
        "Plain path, not a link: Logs/inbox/auto-x.md. Embed ![[Bases/Projects.base]].\n"),
    "Projects/Beta.md": note("project", "Beta waits. See [[Entities/Tool A]] and [[Dev Logs/2026-11-01 - Fix]]."),
    "Projects/.gitkeep": "",
    "Ideas/Idea One.md": note("idea", "An idea about [[Projects/Alpha]]."),
    "Inbox/Saved.md": note("note", "An MCP save.", "status: idea\n"),
    "Knowledge/Lesson.md": note("knowledge", "Lessons learned the hard way. Second sentence."),
    "Knowledge/Vault Health 2026-11-30.md": note("knowledge", "Health report. [[Entities/Tool A]]"),
    "Knowledge/Sessions/s1.md": "---\ntype: session\n---\n\nVerbatim digest: [[Entities/Tool A]]\n",
    "Knowledge/Sessions/.gitkeep": "",
    "Entities/Tool A.md": note("entity", "Tool A is a tool. Used by [[People/Pat Doe]]."),
    "Entities/.gitkeep": "",
    "People/Pat Doe.md": note("person", "Pat is a person."),
    "Daily/2026-11-01.md": note("daily", "The day. [[Dev Logs/2026-11-01 - Fix]]"),
    "Daily/.gitkeep": "",
    "Dev Logs/2026-11-01 - Fix.md": note("dev-log", "Fixed a bug in [[Projects/Alpha]]."),
    "Dev Logs/2026-11-02 - Vault maintenance.md": note("dev-log", "Nightly maintenance."),
    "Reviews/2026-W47.md": note("review", "Week 47. [[Daily/2026-11-01|Monday]]"),
    "Logs/2026-11-01.md": "---\ntype: log\n---\n\n- nightly ok\n",
    "Logs/.gitkeep": "",
    "Logs/inbox/auto-x.md": ("---\ntype: inbox\ndate: 2026-11-30\nsource: feedbot\n---\n\n"
                             "- [[Projects/Alpha]]: a fact.\n"),
    "Logs/inbox/auto-y.md": ("---\ntype: inbox\ndate: 2026-12-01\n---\n\n"
                             "- [[Projects/Beta]]: needs a call.\n  task: human \"Call the bank\"\n"),
    "Logs/inbox/.gitkeep": "",
    "Tasks/Human/Steam page.md": ("---\nowner: human\nstatus: open\nproject: \"[[Projects/Alpha]]\"\n"
                                  "date: 2026-11-10\ndue: 2026-11-10\n---\n\nDo the steam page.\n"),
    "Tasks/Human/Real due.md": ("---\nowner: human\nstatus: open\nproject: \"[[Projects/Beta]]\"\n"
                                "date: 2026-11-12\ndue: 2026-12-20\n---\n\nPay the invoice.\n"),
    "Tasks/Human/Template due.md": ("---\nowner: human\nstatus: open\ndate: 2026-11-12\n"
                                    "due: \"{{date}}\"\n---\n\nCheck the shed.\n"),
    "Tasks/Archive/old.md": note("task", "Old task."),
    "Tasks/.gitkeep": "",
    "Bases/Projects.base": 'filters:\n  and:\n    - file.inFolder("Projects")\nviews:\n  - type: table\n    name: Active\n',
    "Bases/Tasks.base": 'filters:\n  and:\n    - file.inFolder("Tasks")\nviews:\n  - type: table\n    name: All\n',
    "Bases/Daily.base": ('filters:\n  and:\n    - file.inFolder("Daily")\nviews:\n  - type: table\n'
                         '    name: Recent\n    filters:\n      and:\n        - file.inFolder("Daily")\n'),
    "Bases/People.base": 'filters:\n  and:\n    - file.inFolder("People")\n',
    "Bases/Metrics.base": 'filters:\n  and:\n    - file.inFolder("Daily")\n',
    "Bases/Board.base": 'filters:\n  or:\n    - file.inFolder("Tasks/Agent")\n    - file.inFolder("Tasks/Human")\n',
    "Bases/.gitkeep": "",
    "Templates/Daily Note.md": "---\ntype: daily\n---\n",
    "Templates/Goal.md": "---\ntype: goal\n---\n",
    "Templates/Mention.md": "---\ntype: mention\n---\n",
    "Templates/Project.md": "---\ntype: project\n---\n",
    "Archive/retired.md": note("dev-log", "Retired. [[Dev Logs/2026-11-01 - Fix]]"),
}
EPISODE = "Episodes/2026-11-01-abcd1234.md"


def make_vault(root: Path) -> Path:
    v = root / "vault"
    v.mkdir()
    git(v, "init", "-q", "-b", "main")
    git(v, "config", "user.name", "Test")
    git(v, "config", "user.email", "test@example.invalid")
    git(v, "config", "core.autocrlf", "false")
    for rel, text in OLD_FILES.items():
        _w(v, rel, text)
    _w(v, EPISODE, "verbatim words\n")
    git(v, "add", "-A")
    git(v, "commit", "-q", "-m", "seed")
    return v


@pytest.fixture
def vault(tmp_path):
    return make_vault(tmp_path)


def manifest_path(vault: Path) -> Path:
    return vault.parent / "manifest.json"


def dry(vault: Path, *extra) -> dict:
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf, *extra)
    return json.loads(mf.read_text(encoding="utf-8"))


def apply(vault: Path, *extra) -> dict:
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf, *extra)
    ok(vault, "--apply", "--manifest", mf, *extra)
    return json.loads(mf.read_text(encoding="utf-8"))


def tracked(vault: Path) -> set[str]:
    return set(git(vault, "ls-files").splitlines())


def walk_all(vault: Path) -> list[str]:
    return sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(vault).parts)


# ---- dry run ------------------------------------------------------------------------------------

def test_scratch_copy_has_no_remote(vault):
    assert git(vault, "remote").strip() == ""


def test_dry_run_writes_nothing_and_lists_what_the_operator_reads(vault):
    head = git(vault, "rev-parse", "HEAD")
    before = {p: (vault / p).read_bytes() for p in tracked(vault)}
    mf = manifest_path(vault)
    r = ok(vault, "--manifest", mf)
    assert git(vault, "rev-parse", "HEAD") == head
    assert git(vault, "status", "--porcelain").strip() == ""
    assert {p: (vault / p).read_bytes() for p in tracked(vault)} == before
    out = r.stdout
    assert "Call the bank" in out
    for name in ("Steam page", "Real due", "Template due"):
        assert name in out
    m = json.loads(mf.read_text(encoding="utf-8"))
    assert m["counts"]["moves"] == len([x for x in m["moves"] if x["kind"] != "delete"])
    assert m["counts"]["gitkeep_deleted"] == 8  # every .gitkeep (plan section 3)
    assert m["counts"]["dead_links"] == 1
    assert m["dead"][0]["link"] == "Logs/inbox/gone-1"
    assert m["counts"]["collisions"] == 0
    assert "applied" not in m


# ---- only the plugin's own layout: nothing outside it steers the migrator -----------------------

OUTSIDE_KEYS = ("machine_sources", "machine_inbox", "link_file")


def test_the_plan_names_no_outside_writer_and_no_link_file(vault):
    m = dry(vault)
    assert not [k for k in OUTSIDE_KEYS if k in m]
    out = run(vault, "--manifest", manifest_path(vault)).stdout
    assert "machine source" not in out and "link file" not in out


def test_an_inbox_file_from_another_tool_moves_like_any_other_inbox_file(vault):
    m = dry(vault)
    by_from = {x["from"]: x for x in m["moves"]}
    other, plain = by_from["Logs/inbox/auto-x.md"], by_from["Logs/inbox/auto-y.md"]
    assert other["to"] == "Sources/inbox/auto-x.md"
    assert other["kind"] == plain["kind"]


def test_a_file_in_the_capture_home_changes_nothing(vault, tmp_path, monkeypatch):
    plain = dry(vault)
    home = tmp_path / "capture-home"
    _w(home, "migrate-layout.txt", "machine-source: feedbot\nlink-file: .feed-optin\ndrop-item: **Feedbot\n")
    for name in ("BRAIN_CAPTURE_HOME", "MERIDIAN_MEM_CAPTURE_HOME"):
        monkeypatch.setenv(name, str(home))
    mf = tmp_path / "with-home.json"
    r = ok(vault, "--manifest", mf)
    assert "migrate-layout" not in r.stdout + r.stderr
    got = json.loads(mf.read_text(encoding="utf-8"))
    for key in ("moves", "rewrites", "counts", "pages", "pending_task_human"):
        assert got[key] == plain[key], key


@pytest.mark.parametrize("args", [("--settings",), ("--apply", "--c1", "0" * 40)])
def test_there_is_no_settings_mode_and_no_c1_option(vault, args):
    r = run(vault, *args)
    assert r.returncode == 2 and "unrecognized arguments" in r.stderr
    assert git(vault, "status", "--porcelain").strip() == ""


def test_a_root_file_the_layout_does_not_name_stays_through_apply_and_reverse(vault):
    _, mf = apply_with_tag(vault)
    assert ".feed-optin" in tracked(vault)
    assert _r(vault, ".feed-optin") == OLD_FILES[".feed-optin"]
    _w(vault, "Journal/2026-12-07.md", note("daily", "A pass."))
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "nightly pass")
    (vault / "Episodes").mkdir()
    (vault / "Sources/Episodes/2026-11-01-abcd1234.md").rename(vault / EPISODE)
    (vault / "Sources/Episodes").rmdir()
    r = ok(vault, "--reverse", "--manifest", mf)
    assert ".feed-optin" not in r.stdout
    assert _r(vault, ".feed-optin") == OLD_FILES[".feed-optin"]
    assert ".feed-optin" not in git(vault, "log", "--format=", "--name-only", "pre-e124..HEAD")


def test_mapping_follows_the_five_rooms_table(vault):
    m = dry(vault)
    to = {x["from"]: x["to"] for x in m["moves"] if x["kind"] != "delete"}
    assert to["Entities/Tool A.md"] == "Knowledge/Tool A.md"
    assert to["People/Pat Doe.md"] == "Knowledge/Pat Doe.md"
    assert to["Ideas/Idea One.md"] == "Projects/Idea One.md"
    assert to["Inbox/Saved.md"] == "Projects/Saved.md"
    assert to["Knowledge/Vault Health 2026-11-30.md"] == "Journal/Vault Health 2026-11-30.md"
    assert to["Knowledge/Sessions/s1.md"] == "Sources/Sessions/s1.md"
    assert to["Daily/2026-11-01.md"] == "Journal/2026-11-01.md"
    assert to["Dev Logs/2026-11-01 - Fix.md"] == "Journal/2026-11-01 - Fix.md"
    assert to["Dev Logs/2026-11-02 - Vault maintenance.md"] == "Archive/2026-11-02 - Vault maintenance.md"
    assert to["Reviews/2026-W47.md"] == "Journal/2026-W47.md"
    assert to["Logs/2026-11-01.md"] == "Archive/Logs/2026-11-01.md"
    assert to["Logs/inbox/auto-x.md"] == "Sources/inbox/auto-x.md"
    assert to[EPISODE] == "Sources/Episodes/2026-11-01-abcd1234.md"
    assert to["Home.md"] == "Archive/Home (Life OS, 2026-09).md"
    assert to["Dashboard.md"] == "Archive/Dashboard.md"
    assert to["Bases/Daily.base"] == "_system/Bases/Journal.base"
    assert to["Bases/Projects.base"] == "_system/Bases/Projects.base"
    for b in ("Metrics", "People", "Board"):
        assert to[f"Bases/{b}.base"] == f"Archive/Bases/{b}.base"
    assert to["Templates/Goal.md"] == "Archive/Templates/Goal.md"
    assert to["Templates/Daily Note.md"] == "_system/Templates/Daily Note.md"
    kinds = {x["from"]: x["kind"] for x in m["moves"]}
    assert kinds[EPISODE] == "plain"
    assert kinds["Entities/Tool A.md"] == "git"
    assert kinds["Logs/inbox/.gitkeep"] == "delete"
    assert "Projects/Alpha.md" not in to and "Tasks/Human/Steam page.md" not in to


# ---- apply --------------------------------------------------------------------------------------

def test_apply_counts_equal_the_dry_run(vault):
    planned = dry(vault)
    m = apply(vault)
    assert m["counts"] == planned["counts"]
    for x in planned["moves"]:
        if x["kind"] == "delete":
            assert not (vault / x["from"]).exists()
        else:
            assert (vault / x["to"]).is_file(), x
            assert not (vault / x["from"]).exists(), x
    for d in ("Entities", "People", "Ideas", "Inbox", "Daily", "Dev Logs", "Reviews", "Logs", "Bases",
              "Templates", "Episodes", "Knowledge/Sessions"):
        assert not (vault / d).exists(), d


def test_apply_makes_the_ignore_renames_and_links_commits(vault):
    m = apply(vault)
    subjects = git(vault, "log", "--format=%s", "-3").splitlines()
    assert subjects == ["Layout migration: links and pages", "Layout migration: five rooms (renames)",
                        "Layout migration: ignore Sources/Episodes"]
    c = m["applied"]["commits"]
    assert sorted(c) == ["base", "c2", "c3", "c4"]
    assert git(vault, "rev-parse", "HEAD").strip() == c["c4"]
    assert git(vault, "show", "--name-only", "--format=", c["c2"]).split() == [".gitignore"]
    ign = _r(vault, ".gitignore").splitlines()
    assert "/Episodes/" in ign and "/Sources/Episodes/" in ign
    assert git(vault, "status", "--porcelain").strip() == ""


def test_links_to_live_targets_are_rewritten_and_dead_ones_left(vault):
    apply(vault)
    a = _r(vault, "Projects/Alpha.md")
    assert "[[Knowledge/Tool A]]" in a
    assert "[[Knowledge/Pat Doe|Pat]]" in a
    assert "[[Journal/2026-11-01]]" in a
    assert "[[Sources/inbox/auto-x]]" in a
    assert "[[Logs/inbox/gone-1]]" in a
    assert "[[Sources/Sessions/s1#Heading]]" in a
    assert "[[Knowledge/Tool A\\|Tool]]" in a
    assert "Plain path, not a link: Logs/inbox/auto-x.md." in a
    assert "![[_system/Bases/Projects.base]]" in a
    assert "[[Journal/2026-W47]]" not in a
    assert "[[Journal/2026-11-01|Monday]]" in _r(vault, "Journal/2026-W47.md")
    assert "[[Journal/2026-11-01 - Fix]]" in _r(vault, "Archive/retired.md")
    assert "![[_system/Bases/Journal.base]]" in _r(vault, "Archive/Home (Life OS, 2026-09).md")


def test_raw_sources_are_moved_byte_identical(vault):
    before = (vault / "Knowledge/Sessions/s1.md").read_bytes()
    ep = (vault / EPISODE).read_bytes()
    apply(vault)
    assert (vault / "Sources/Sessions/s1.md").read_bytes() == before
    assert (vault / "Sources/Episodes/2026-11-01-abcd1234.md").read_bytes() == ep


def test_episodes_stay_untracked_and_ignored(vault):
    apply(vault)
    assert not any(p.startswith(("Episodes/", "Sources/Episodes/")) for p in tracked(vault))
    git(vault, "check-ignore", "-q", "Sources/Episodes/x.md")
    git(vault, "check-ignore", "-q", "Episodes/x.md")
    git(vault, "add", "-A", "--dry-run")
    assert "Episodes" not in git(vault, "add", "-A", "--dry-run")


def test_gitkeeps_are_deleted_and_empty_rooms_get_one(vault):
    apply(vault)
    files = tracked(vault)
    for old in ("Entities/.gitkeep", "Daily/.gitkeep", "Logs/inbox/.gitkeep", "Bases/.gitkeep"):
        assert old not in files
    # The inbox moved with its two files; Sources/Sessions holds s1; Tasks/Human has items: no keep file.
    assert "Sources/inbox/.gitkeep" not in files
    # Plan section 3: every .gitkeep goes, moved folder or not; Projects keeps its notes.
    assert "Projects/.gitkeep" not in files and "Tasks/.gitkeep" not in files
    assert not [f for f in walk_all(vault) if f.endswith(".gitkeep")]


def test_empty_room_gets_a_gitkeep(tmp_path):
    v = make_vault(tmp_path)
    git(v, "rm", "-q", "Logs/inbox/auto-x.md", "Logs/inbox/auto-y.md")
    git(v, "commit", "-q", "-m", "empty inbox")
    m = apply(v)
    assert (v / "Sources/inbox/.gitkeep").is_file()
    assert "Sources/inbox/.gitkeep" in tracked(v)
    assert "Sources/inbox/.gitkeep" in m["applied"]["created"]
    # The keep file of an empty room survives a second run: 0 to do.
    assert dry(v)["to_do"] == 0


def test_second_run_reports_zero_to_do(vault):
    apply(vault)
    head = git(vault, "rev-parse", "HEAD")
    mf2 = vault.parent / "manifest2.json"
    r = ok(vault, "--manifest", mf2)
    m2 = json.loads(mf2.read_text(encoding="utf-8"))
    assert "0 to do" in r.stdout
    assert m2["counts"]["moves"] == 0 and m2["counts"]["rewrites"] == 0
    assert m2["counts"]["gitkeep_deleted"] == 0
    r = ok(vault, "--apply", "--manifest", mf2)
    assert "0 to do" in r.stdout
    assert git(vault, "rev-parse", "HEAD") == head


def test_apply_refuses_when_the_vault_changed_since_the_dry_run(vault):
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    _w(vault, "Entities/Tool B.md", note("entity", "New."))
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "late")
    r = run(vault, "--apply", "--manifest", mf)
    assert r.returncode != 0
    assert "dry run" in (r.stdout + r.stderr)
    assert (vault / "Entities/Tool B.md").is_file()


def test_apply_refuses_a_dirty_tree(vault):
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    _w(vault, "Projects/Alpha.md", "changed\n")
    r = run(vault, "--apply", "--manifest", mf)
    assert r.returncode != 0
    assert (vault / "Entities/Tool A.md").is_file()


def test_stray_inbox_files_are_swept(vault):
    apply(vault)
    _w(vault, "Logs/inbox/auto-late.md", "---\ntype: inbox\ndate: 2026-12-06\n---\n\n- late\n")
    mf2 = vault.parent / "manifest2.json"
    r = ok(vault, "--manifest", mf2)
    assert "Logs/inbox/auto-late.md" in r.stdout
    ok(vault, "--apply", "--manifest", mf2)
    assert (vault / "Sources/inbox/auto-late.md").is_file()
    assert not (vault / "Logs").exists()


def test_broken_links_after_are_not_more_than_before(vault):
    import migrate_layout as ml
    before = ml.count_broken_links(vault)
    apply(vault)
    after = ml.count_broken_links(vault)
    assert before == 1  # [[Logs/inbox/gone-1]]
    assert after <= before
    # The raw digest keeps its old link byte for byte; it is outside the count.
    assert "[[Entities/Tool A]]" in _r(vault, "Sources/Sessions/s1.md")


def test_base_filters_match_the_table(vault):
    apply(vault)
    assert 'inFolder("Projects")' in _r(vault, "_system/Bases/Projects.base")
    assert 'inFolder("Tasks")' in _r(vault, "_system/Bases/Tasks.base")
    j = _r(vault, "_system/Bases/Journal.base")
    assert j.count('inFolder("Journal")') == 2 and "Daily" not in j and "type" not in j.split("views")[0]
    # Archived bases keep their bytes.
    assert _r(vault, "Archive/Bases/People.base") == OLD_FILES["Bases/People.base"]
    assert _r(vault, "Archive/Bases/Metrics.base") == OLD_FILES["Bases/Metrics.base"]
    assert _r(vault, "Archive/Bases/Board.base") == OLD_FILES["Bases/Board.base"]
    import migrate_layout as ml
    assert ml.check_bases(vault) == []


def test_ideas_become_projects_with_status_idea(vault):
    apply(vault)
    assert "status: idea" in _r(vault, "Projects/Idea One.md")
    assert _r(vault, "Projects/Saved.md").count("status:") == 1


def test_index_is_one_line_per_note_and_journal_by_month(vault):
    apply(vault)
    idx = _r(vault, "index.md")
    # The bullet format _add_index_entry writes: "- [[note]] - summary".
    assert "- [[Projects/Alpha]] - Alpha ships the thing." in idx
    assert "- [[Knowledge/Lesson]] - Lessons learned the hard way." in idx
    assert "- [[Knowledge/Tool A]] - Tool A is a tool." in idx
    assert "Paragraphs about" not in idx
    journal = idx.split("## Journal", 1)[1].split("##", 1)[0]
    assert "2026-11: 4 notes" in journal
    assert "[[Journal/" not in journal


def test_log_gets_one_migration_entry(vault):
    apply(vault)
    assert f"## [{TODAY}] migrate | layout migration to the five rooms" in _r(vault, "log.md")


PLAN_ID = __import__("re").compile(r"\b(?:E\d+|[TDMS]\d+|Gate [A-Z])\b|e124|E124")


def test_what_the_user_sees_names_no_internal_plan_id(vault):
    # The dry run, --help, the commit subjects and the pages the Apply writes reach the user.
    seen = [ok(vault).stdout, subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True,
                                             text=True, encoding="utf-8").stdout]
    apply(vault)
    seen += [git(vault, "log", "--format=%s"), _r(vault, "index.md"), _r(vault, "log.md")]
    hits = [m.group(0) for text in seen for m in PLAN_ID.finditer(text)]
    # The snapshot tag, the marker and the manifest keep their old names (vaults already hold them);
    # --help names them, so they are the only allowed hits.
    allowed = {"e124"}
    assert [h for h in hits if h not in allowed] == []


def test_pages_are_installed_and_recorded(vault, tmp_path):
    pages = tmp_path / "pages"
    _w(pages, "Home.md", note("home", "New home. ![[Tasks/Agent to-dos]] ![[_system/Bases/Journal.base#Recent]]"))
    _w(pages, "_system/Bases/Knowledge.base", 'filters:\n  and:\n    - file.inFolder("Knowledge")\n')
    _w(pages, ".obsidian/daily-notes.json", '{"folder":"Journal","template":"_system/Templates/Daily Note"}')
    m = apply(vault, "--pages", pages)
    assert "New home." in _r(vault, "Home.md")
    assert (vault / "Archive/Home (Life OS, 2026-09).md").is_file()
    rec = {p["path"]: p["existed"] for p in m["applied"]["pages"]}
    assert rec == {"Home.md": False, "_system/Bases/Knowledge.base": False, ".obsidian/daily-notes.json": False}
    # The generated to-do page is not in this vault: the check names it.
    assert m["applied"]["unresolved_home_embeds"] == ["Tasks/Agent to-dos"]


def test_a_page_over_a_tracked_file_that_moves_is_not_a_collision(vault, tmp_path):
    # Bases/Daily.base moves to _system/Bases/Journal.base and is tracked at the old path only. A page
    # at the new path replaces a tracked file, so the rollback can bring it back.
    pages = tmp_path / "pages"
    _w(pages, "_system/Bases/Journal.base", 'filters:\n  and:\n    - file.inFolder("Journal")\n')
    m = apply(vault, "--pages", pages)
    rec = {p["path"]: p["existed"] for p in m["applied"]["pages"]}
    assert rec == {"_system/Bases/Journal.base": True}
    assert 'file.inFolder("Journal")' in _r(vault, "_system/Bases/Journal.base")


def test_the_archived_old_home_keeps_its_dead_links_in_the_before_count(vault, tmp_path):
    # The old Home is archived, not overwritten: its dead links stay in the vault, so the page that
    # takes its path must not take them out of the "before" count (a real Home can have several).
    _w(vault, "Home.md", note("home", "Life OS. [[Nowhere/Gone]] and [[Elsewhere/Lost]]."))
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "home with dead links")
    pages = tmp_path / "pages"
    _w(pages, "Home.md", note("home", "New home. ![[_system/Bases/Projects.base#Active]]"))
    m = apply(vault, "--pages", pages)
    assert "Nowhere/Gone" in _r(vault, "Archive/Home (Life OS, 2026-09).md")
    assert m["applied"]["unresolved_home_embeds"] == []


def test_home_embeds_are_checked(vault, tmp_path):
    pages = tmp_path / "pages"
    _w(pages, "Home.md", note("home", "![[_system/Bases/Projects.base#Active]] ![[Nowhere/Missing]]"))
    m = apply(vault, "--pages", pages)
    assert m["applied"]["unresolved_home_embeds"] == ["Nowhere/Missing"]


def test_human_items_lose_placeholder_due_and_get_keys(vault):
    import agent_next as an
    apply(vault)
    steam = _r(vault, "Tasks/Human/Steam page.md")
    real = _r(vault, "Tasks/Human/Real due.md")
    tmpl = _r(vault, "Tasks/Human/Template due.md")
    assert "due:" not in steam and "due:" not in tmpl
    assert "due: 2026-12-20" in real
    assert 'key: "Alpha|steam-page"' in steam
    assert 'key: "Beta|real-due"' in real
    assert 'key: "none|template-due"' in tmpl
    items = an.load_waiting(vault, "Tasks/Human")
    assert {it["key"] for it in items} == {"Alpha|steam-page", "Beta|real-due", "none|template-due"}


def test_human_item_keys_match_waiting_apply(vault):
    apply(vault)
    _w(vault, "Sources/inbox/auto-done.md",
       '---\ntype: inbox\ndate: 2026-12-06\n---\n\n- [[Projects/Alpha]]: shipped.\n  done: "Steam page"\n')
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "agent_next.py"), "waiting", "apply",
                        "--vault", str(vault), "--inbox", "Sources/inbox", "--human-dir", "Tasks/Human",
                        "--today", TODAY], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "status: done" in _r(vault, "Tasks/Human/Steam page.md")
    assert "status: open" in _r(vault, "Tasks/Human/Real due.md")


# ---- rollback: the clean window and --reverse ---------------------------------------------------

def apply_with_tag(vault: Path, *extra) -> tuple[dict, Path]:
    git(vault, "tag", "pre-e124")
    m = apply(vault, *extra)
    return m, manifest_path(vault)


def test_clean_window_is_clean_right_after_the_apply(vault):
    _, mf = apply_with_tag(vault)
    r = run(vault, "--clean-window", "--manifest", mf)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "clean" in r.stdout and "not clean" not in r.stdout


def test_clean_window_says_not_clean_after_a_pass_edits_a_rewritten_note(vault):
    _, mf = apply_with_tag(vault)
    p = vault / "Projects/Beta.md"
    p.write_bytes(p.read_bytes() + b"\nA pass added this line.\n")
    git(vault, "commit", "-qam", "nightly pass")
    r = run(vault, "--clean-window", "--manifest", mf)
    assert r.returncode == 1
    assert "not clean" in r.stdout and "Projects/Beta.md" in r.stdout


def test_clean_window_says_not_clean_after_a_pass_writes_a_new_room(vault):
    _, mf = apply_with_tag(vault)
    _w(vault, "Journal/2026-12-07.md", note("daily", "A new day. [[Knowledge/Tool A]]"))
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "nightly pass")
    r = run(vault, "--clean-window", "--manifest", mf)
    assert r.returncode == 1
    assert "Journal/2026-12-07.md" in r.stdout


def test_reverse_undoes_the_whole_apply_after_a_pass(vault, tmp_path):
    pages = tmp_path / "pages"
    _w(pages, "Home.md", note("home", "New home."))
    _w(pages, "_system/Bases/Knowledge.base", 'filters:\n  and:\n    - file.inFolder("Knowledge")\n')
    _, mf = apply_with_tag(vault, "--pages", pages)
    # A simulated pass after the Apply: edits a note C4 rewrote, writes a new Journal note that links
    # moved notes, and logs an entry.
    p = vault / "Projects/Beta.md"
    p.write_bytes(p.read_bytes() + b"\nPass line: [[Knowledge/Pat Doe]].\n")
    _w(vault, "Journal/2026-12-07.md", note("daily", "New day. [[Knowledge/Tool A]] [[Journal/2026-11-01]]"))
    _w(vault, "Journal/2026-12-07 - Session.md", note("dev-log", "A session."))
    lg = vault / "log.md"
    lg.write_bytes(lg.read_bytes() + b"\n## [2026-12-07] nightly | ok\n")
    # The human edits one keyed item after the Apply.
    rd = vault / "Tasks/Human/Real due.md"
    rd.write_bytes(rd.read_bytes() + b"\nCalled them.\n")
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "nightly pass")
    # The wrapper moves Episodes back before anything else.
    (vault / "Episodes").mkdir()
    (vault / "Sources/Episodes/2026-11-01-abcd1234.md").rename(vault / EPISODE)
    (vault / "Sources/Episodes").rmdir()

    r = ok(vault, "--reverse", "--manifest", mf)
    assert "reverse" in r.stdout
    assert git(vault, "log", "-1", "--format=%s").strip() == "Layout migration: reverse"
    assert git(vault, "status", "--porcelain").strip() == ""
    # Moved back.
    for rel in ("Entities/Tool A.md", "People/Pat Doe.md", "Daily/2026-11-01.md", "Logs/inbox/auto-x.md",
                "Knowledge/Sessions/s1.md", "Bases/Daily.base", "Templates/Goal.md", "Home.md", EPISODE):
        assert (vault / rel).is_file(), rel
    assert not (vault / "Journal").exists() and not (vault / "_system").exists()
    assert not (vault / "Sources").exists()
    # Files created after the Apply in a new room went to that room's old folder.
    assert (vault / "Daily/2026-12-07.md").is_file()
    assert (vault / "Dev Logs/2026-12-07 - Session.md").is_file()
    # Inverse link rewrites, including on notes edited since and on new notes.
    beta = _r(vault, "Projects/Beta.md")
    assert "[[Entities/Tool A]]" in beta and "[[Dev Logs/2026-11-01 - Fix]]" in beta
    assert "Pass line: [[People/Pat Doe]]." in beta
    day = _r(vault, "Daily/2026-12-07.md")
    assert "[[Entities/Tool A]]" in day and "[[Daily/2026-11-01]]" in day
    assert "[[Entities/Tool A]]" in _r(vault, "Projects/Alpha.md")
    # Pages restored from pre-e124 (Home, the bases, index.md), created pages removed, a root file the
    # layout does not name untouched.
    assert _r(vault, "Home.md") == OLD_FILES["Home.md"]
    assert _r(vault, "index.md") == OLD_FILES["index.md"]
    assert _r(vault, "Bases/Daily.base") == OLD_FILES["Bases/Daily.base"]
    assert not (vault / "Bases/Knowledge.base").exists()
    assert _r(vault, ".feed-optin") == OLD_FILES[".feed-optin"]
    # log.md restored, plus what was written after the Apply.
    lg = _r(vault, "log.md")
    assert lg.startswith(OLD_FILES["log.md"])
    assert "## [2026-12-07] nightly | ok" in lg
    assert "layout migration to the five rooms" not in lg
    # Episodes: untracked and ignored, both lines kept.
    assert not any("Episodes/" in p for p in tracked(vault))
    git(vault, "check-ignore", "-q", "Episodes/x.md")
    git(vault, "check-ignore", "-q", "Sources/Episodes/x.md")
    assert "Episodes" not in git(vault, "add", "-A", "--dry-run")
    # Items and ideas untouched since the Apply are back as they were; one edited since keeps its key.
    assert _r(vault, "Tasks/Human/Steam page.md") == OLD_FILES["Tasks/Human/Steam page.md"]
    assert _r(vault, "Ideas/Idea One.md") == OLD_FILES["Ideas/Idea One.md"]
    rd = _r(vault, "Tasks/Human/Real due.md")
    assert "Called them." in rd and "\nkey: " in rd
    # Keep files the Apply deleted are back.
    for old in ("Entities/.gitkeep", "Daily/.gitkeep", "Logs/inbox/.gitkeep", "Bases/.gitkeep"):
        assert old in tracked(vault), old


def test_reverse_right_after_the_apply_restores_the_tree_but_the_ignore_line(vault):
    _, mf = apply_with_tag(vault)
    (vault / "Episodes").mkdir()
    (vault / "Sources/Episodes/2026-11-01-abcd1234.md").rename(vault / EPISODE)
    (vault / "Sources/Episodes").rmdir()
    ok(vault, "--reverse", "--manifest", mf)
    assert git(vault, "diff", "--name-only", "pre-e124", "HEAD").split() == [".gitignore"]
    diff = git(vault, "diff", "-U0", "pre-e124", "HEAD", "--", ".gitignore").splitlines()
    added = [ln[1:] for ln in diff if ln.startswith("+") and not ln.startswith("+++")]
    removed = [ln for ln in diff if ln.startswith("-") and not ln.startswith("---")]
    assert added == ["/Sources/Episodes/"] and removed == []
    assert git(vault, "status", "--porcelain", "--untracked-files=all").strip() == ""


def test_reverse_refuses_without_an_applied_manifest(vault):
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    r = run(vault, "--reverse", "--manifest", mf)
    assert r.returncode != 0


def test_reverse_says_what_it_restores_and_keeps_later_edits_it_can_invert(vault):
    _, mf = apply_with_tag(vault)
    # After the Apply the human edits _CLAUDE.md, which C4 only touched for links.
    cl = vault / "_CLAUDE.md"
    cl.write_bytes(cl.read_bytes() + b"\nA rule added after the Apply.\n")
    git(vault, "commit", "-qam", "edit rules")
    _episodes_back(vault)
    r = ok(vault, "--reverse", "--manifest", mf)
    claude = _r(vault, "_CLAUDE.md")
    assert "A rule added after the Apply." in claude
    assert "[[Knowledge/Sessions/s1]]" in claude  # its link inverted, not restored from the tag
    assert "restored from pre-e124: index.md" in r.stdout
    assert "_CLAUDE.md" not in r.stdout


def test_reverse_warns_when_it_restores_a_page_edited_since(vault, tmp_path):
    pages = tmp_path / "pages"
    _w(pages, "_CLAUDE.md", "# Rules\n\nNew rules.\n")
    _, mf = apply_with_tag(vault, "--pages", pages)
    cl = vault / "_CLAUDE.md"
    cl.write_bytes(cl.read_bytes() + b"\nEdited after the Apply.\n")
    git(vault, "commit", "-qam", "edit rules")
    edited_at = git(vault, "rev-parse", "HEAD").strip()
    _episodes_back(vault)
    r = ok(vault, "--reverse", "--manifest", mf)
    assert _r(vault, "_CLAUDE.md") == OLD_FILES["_CLAUDE.md"]
    line = [ln for ln in r.stdout.splitlines() if "_CLAUDE.md" in ln]
    assert line and "edits since the Apply are in" in line[0] and edited_at[:12] in line[0]


# ---- collisions and pages ----------------------------------------

def test_a_target_that_would_move_again_is_a_collision(vault):
    _w(vault, "Entities/Sessions/x.md", note("entity", "Nested."))
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "nested")
    head = git(vault, "rev-parse", "HEAD")
    m = dry(vault)
    assert any("Entities/Sessions/x.md" in c and "moves again" in c for c in m["collisions"])
    r = run(vault, "--apply", "--manifest", manifest_path(vault))
    assert r.returncode == 2 and "collision" in r.stderr
    assert git(vault, "rev-parse", "HEAD") == head and (vault / "Entities/Tool A.md").is_file()


def test_a_new_room_that_exists_in_another_case_is_a_collision(vault):
    _w(vault, "journal/old.md", note("note", "A lower-case journal folder."))
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "case")
    m = dry(vault)
    assert any("journal" in c and "case" in c for c in m["collisions"])


def test_an_obsidian_page_that_exists_is_recorded_as_replaced(vault, tmp_path):
    _w(vault, ".obsidian/app.json", '{"old": true}')
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "obsidian")
    pages = tmp_path / "pages"
    _w(pages, ".obsidian/app.json", '{"new": true}')
    m = dry(vault, "--pages", pages)
    assert {p["path"]: p["existed"] for p in m["pages"]} == {".obsidian/app.json": True}


def test_a_page_over_an_untracked_file_is_refused(vault, tmp_path):
    gi = vault / ".gitignore"
    gi.write_bytes(gi.read_bytes() + b".obsidian/workspace.json\n")
    git(vault, "commit", "-qam", "ignore workspace")
    _w(vault, ".obsidian/workspace.json", '{"mine": true}')
    pages = tmp_path / "pages"
    _w(pages, ".obsidian/workspace.json", '{"theirs": true}')
    m = dry(vault, "--pages", pages)
    assert any(".obsidian/workspace.json" in c and "not tracked" in c for c in m["collisions"])
    r = run(vault, "--apply", "--manifest", manifest_path(vault), "--pages", pages)
    assert r.returncode == 2
    assert _r(vault, ".obsidian/workspace.json") == '{"mine": true}'


# ---- a stopped Apply -------------------------------------------------------------

STOP_POINTS = ["c2", "move:1", "move:20", "c3", "edit:1", "edit:5", "verify", "c4", "manifest"]


def marker(vault: Path) -> Path:
    return vault / ".git" / "meridian-e124-apply.json"


def run_env(vault: Path, env_extra: dict, *args) -> subprocess.CompletedProcess:
    import os
    env = dict(os.environ, **env_extra)
    return subprocess.run([sys.executable, str(SCRIPT), "--path", str(vault), "--today", TODAY,
                           *map(str, args)], capture_output=True, text=True, encoding="utf-8", env=env)


def _episodes_back(vault: Path) -> None:
    (vault / "Episodes").mkdir()
    (vault / "Sources/Episodes/2026-11-01-abcd1234.md").rename(vault / EPISODE)
    (vault / "Sources/Episodes").rmdir()


def assert_at_start(vault: Path, head: str) -> None:
    """The vault is exactly as it was before the Apply: HEAD, a clean tree, every file's bytes."""
    assert git(vault, "rev-parse", "HEAD") == head
    assert git(vault, "status", "--porcelain", "--untracked-files=all").strip() == ""
    for rel, text in OLD_FILES.items():
        assert _r(vault, rel) == text, rel
    assert _r(vault, EPISODE) == "verbatim words\n"
    assert set(walk_all(vault)) == set(OLD_FILES) | {EPISODE}
    assert not marker(vault).exists()


@pytest.mark.parametrize("point", STOP_POINTS)
def test_a_failure_mid_apply_rolls_back_to_the_start(vault, point):
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    r = run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": f"{point}:raise"}, "--apply", "--manifest", mf)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "rolled back" in r.stderr
    assert_at_start(vault, head)
    assert "applied" not in json.loads(mf.read_text(encoding="utf-8"))
    # A fresh dry run and Apply then finish normally.
    m = apply(vault)
    assert m["applied"]["commits"]["c4"]


@pytest.mark.parametrize("point", STOP_POINTS)
def test_a_kill_mid_apply_is_detected_then_rolled_back(vault, point):
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    r = run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": f"{point}:exit"}, "--apply", "--manifest", mf)
    assert r.returncode == 9, r.stdout + r.stderr
    assert marker(vault).exists()
    # Nothing but --recover runs on a half-done vault.
    for args in (["--manifest", vault.parent / "m2.json"], ["--apply", "--manifest", mf],
                 ["--clean-window", "--manifest", mf], ["--reverse", "--manifest", mf]):
        rr = run(vault, *args)
        assert rr.returncode == 2 and "--recover" in rr.stderr, args
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert "rolled back" in rr.stdout
    assert_at_start(vault, head)
    assert "applied" not in json.loads(mf.read_text(encoding="utf-8"))
    rr = run(vault, "--recover")
    assert rr.returncode == 0 and "no interrupted Apply" in rr.stdout
    m = apply(vault)
    assert m["applied"]["commits"]["c4"]


def test_recover_removes_the_stale_index_lock_a_kill_leaves(vault):
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "move:5:exit"}, "--apply", "--manifest", mf)
    (vault / ".git" / "index.lock").write_bytes(b"")
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert not (vault / ".git" / "index.lock").exists()
    assert_at_start(vault, head)


def test_recover_removes_the_temp_file_a_kill_leaves_mid_write(vault):
    # note_file.store_note writes .<name>.<random>.tmp beside the note, then renames it: a hard kill
    # between the two leaves the temp file (the real-snapshot taskkill repro found one).
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "edit:5:exit"}, "--apply", "--manifest", mf)
    _w(vault, "Tasks/Human/.Steam page.md.k3j9x2.tmp", "half written")
    _w(vault, "Journal/.2026-11-01.md.a1b2c3.tmp", "half written")
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert_at_start(vault, head)


PASS_NOTE = "Journal/2026-12-07.md"


def _pass_commit(vault: Path) -> str:
    """A pass after a kill: run-agent's Save-VaultCommit (add -A, then commit) knows no marker."""
    _w(vault, PASS_NOTE, "---\ntype: daily\n---\n\nA pass wrote this after the kill.\n")
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "nightly pass")
    return git(vault, "rev-parse", "HEAD").strip()


@pytest.mark.parametrize("point", ["move:5", "edit:5", "c4", "manifest"])
def test_recover_refuses_to_reset_over_a_pass_commit_made_after_the_kill(vault, point):
    # The reset to the base must never drop a commit the Apply did not make.
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": f"{point}:exit"}, "--apply", "--manifest", mf)
    pass_c = _pass_commit(vault)
    rr = run(vault, "--recover")
    assert rr.returncode == 2, rr.stdout + rr.stderr
    assert "nightly pass" in rr.stderr and pass_c[:12] in rr.stderr
    assert "--keep-later" in rr.stderr
    # Nothing touched: HEAD, the pass's note, the marker.
    assert git(vault, "rev-parse", "HEAD").strip() == pass_c
    assert (vault / PASS_NOTE).is_file()
    assert marker(vault).exists()
    assert not git(vault, "for-each-ref", "refs/meridian/")
    # Asked to keep it: the commit stays reachable from a named ref, then the rollback runs.
    rr = run(vault, "--recover", "--keep-later")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    refs = [r for r in git(vault, "for-each-ref", "--format=%(refname) %(objectname)",
                           "refs/meridian/").splitlines() if "-wt-" not in r]
    assert len(refs) == 1 and refs[0].split()[1] == pass_c
    assert refs[0].split()[0] in rr.stdout
    kept = subprocess.run(["git", "-C", str(vault), "cat-file", "-e", f"{refs[0].split()[0]}:{PASS_NOTE}"])
    assert kept.returncode == 0
    assert_at_start(vault, head)


def test_recover_knows_the_commit_subjects_of_an_older_migrator(vault):
    # An Apply stopped by the migrator before its subjects were renamed: its commits still read as its own.
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "move:1:exit"}, "--apply", "--manifest", mf)
    assert git(vault, "log", "-1", "--format=%s").strip() == "Layout migration: ignore Sources/Episodes"
    git(vault, "commit", "-q", "--amend", "--only", "-m", "E124: ignore Sources/Episodes")
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert_at_start(vault, head)


def test_recover_refuses_when_head_left_the_applys_base(vault):
    # Someone reset or checked out another commit after the kill: nothing on HEAD is the Apply's.
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "c3:exit"}, "--apply", "--manifest", mf)
    base = json.loads(marker(vault).read_text(encoding="utf-8"))["base"]
    git(vault, "checkout", "-q", "--orphan", "side")
    git(vault, "rm", "-rq", "--cached", ".")
    _w(vault, "side.md", "x\n")
    git(vault, "add", "side.md")
    git(vault, "commit", "-q", "-m", "side work")
    side = git(vault, "rev-parse", "HEAD")
    rr = run(vault, "--recover")
    assert rr.returncode == 2, rr.stdout + rr.stderr
    assert "not on top of" in rr.stderr and base[:12] in rr.stderr
    assert git(vault, "rev-parse", "HEAD") == side and marker(vault).exists()


def test_keep_later_is_only_for_recover(vault):
    r = run(vault, "--keep-later")
    assert r.returncode == 2 and "--keep-later" in r.stderr


def test_recover_refuses_while_the_apply_that_wrote_the_marker_runs(vault):
    import os
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "move:5:exit"}, "--apply", "--manifest", mf)
    import migrate_layout as ml
    data = json.loads(marker(vault).read_text(encoding="utf-8"))
    data["pid"] = os.getpid()  # this test process: alive, and started when the marker says
    data["pid_start"] = ml._proc_start(os.getpid())
    marker(vault).write_text(json.dumps(data), encoding="utf-8")
    rr = run(vault, "--recover")
    assert rr.returncode == 2 and "still running" in rr.stderr
    assert marker(vault).exists()


def test_a_reused_pid_does_not_read_as_the_apply_still_running(vault):
    # The pid is alive, but it is another process (another start time).
    import os
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "move:5:exit"}, "--apply", "--manifest", mf)
    data = json.loads(marker(vault).read_text(encoding="utf-8"))
    data["pid"], data["pid_start"] = os.getpid(), 12345
    marker(vault).write_text(json.dumps(data), encoding="utf-8")
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert_at_start(vault, head)


def test_a_live_pid_with_no_start_time_says_it_may_not_be_the_migrator(vault):
    import os
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "move:5:exit"}, "--apply", "--manifest", mf)
    data = json.loads(marker(vault).read_text(encoding="utf-8"))
    data["pid"] = os.getpid()
    data.pop("pid_start", None)  # a marker from before the start time was recorded
    marker(vault).write_text(json.dumps(data), encoding="utf-8")
    rr = run(vault, "--recover")
    assert rr.returncode == 2 and "still running" in rr.stderr
    assert "if it is not the migrator" in rr.stderr
    assert marker(vault).exists()


# ---- work done after a kill survives the recovery -----------------------

def _kill_at(vault: Path, point: str) -> dict:
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    r = run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": f"{point}:exit"}, "--apply", "--manifest", mf)
    assert r.returncode == 9, r.stdout + r.stderr
    return json.loads(marker(vault).read_text(encoding="utf-8"))


def _now_at(vault: Path, mk: dict, old_rel: str) -> str:
    """Where a pre-Apply file sits right now: at its move target once it has moved."""
    to = next((m["to"] for m in mk["moves"] if m["from"] == old_rel), None)
    return to if to and (vault / to).is_file() else old_rel


def _wt_ref(vault: Path, out: str) -> str:
    refs = [r for r in git(vault, "for-each-ref", "--format=%(refname)", "refs/meridian/").split()
            if "-wt-" in r]
    assert len(refs) == 1, refs
    assert refs[0] in out
    return refs[0]


def _blob(vault: Path, spec: str) -> str | None:
    r = subprocess.run(["git", "-C", str(vault), "cat-file", "blob", spec], capture_output=True)
    return r.stdout.decode("utf-8") if r.returncode == 0 else None


def _untouched(mk: dict) -> str:
    """A tracked note the Apply neither moves nor writes."""
    busy = {m["from"] for m in mk["moves"]} | {m["to"] for m in mk["moves"]} | set(mk["written"])
    free = sorted(r for r in OLD_FILES if r.endswith(".md") and r not in busy)
    assert free
    return free[0]


@pytest.mark.parametrize("point", ["c3", "edit:5", "verify", "c4"])
def test_recover_keeps_a_tracked_note_edited_after_the_kill(vault, point):
    # An Obsidian edit after the kill: saved under the work-tree ref, then put back after the reset.
    head = git(vault, "rev-parse", "HEAD")
    mk = _kill_at(vault, point)
    free = _untouched(mk)
    _w(vault, free, OLD_FILES[free] + "Edited in Obsidian after the kill.\n")
    # And a note the Apply moves and rewrites: its date line, far from the link lines.
    old = "Projects/Alpha.md"
    now = _now_at(vault, mk, old)
    text = _r(vault, now)
    assert "date: 2026-11-01" in text
    _w(vault, now, text.replace("date: 2026-11-01", "date: 2026-11-09", 1))
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    ref = _wt_ref(vault, rr.stdout)
    assert "Edited in Obsidian after the kill." in _blob(vault, f"{ref}:{free}")
    assert "date: 2026-11-09" in _blob(vault, f"{ref}:{now}")
    assert git(vault, "rev-parse", "HEAD") == head
    assert not marker(vault).exists()
    # Both edits are back on the pre-Apply files, uncommitted; nothing else changed.
    assert _r(vault, free) == OLD_FILES[free] + "Edited in Obsidian after the kill.\n"
    assert _r(vault, old) == OLD_FILES[old].replace("date: 2026-11-01", "date: 2026-11-09", 1)
    st = sorted(git(vault, "status", "--porcelain", "--untracked-files=all").splitlines())
    assert st == sorted([f" M {old}", f" M {free}"]), st
    assert "re-applied 2" in rr.stdout
    for rel, t in OLD_FILES.items():
        if rel not in (free, old):
            assert _r(vault, rel) == t, rel


@pytest.mark.parametrize("point", ["c3", "edit:5", "verify"])
def test_recover_keeps_a_capture_append_after_the_kill(vault, point):
    # Capture appends to an inbox file a pass committed earlier: a tracked file, moved (and maybe
    # rewritten) by the stopped Apply.
    head = git(vault, "rev-parse", "HEAD")
    mk = _kill_at(vault, point)
    old = "Logs/inbox/auto-x.md"
    now = _now_at(vault, mk, old)
    line = "- [[Projects/Alpha]]: appended after the kill.\n"
    _w(vault, now, _r(vault, now) + line)
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    ref = _wt_ref(vault, rr.stdout)
    assert _blob(vault, f"{ref}:{now}").endswith(line)
    assert git(vault, "rev-parse", "HEAD") == head
    assert _r(vault, old) == OLD_FILES[old] + line
    assert git(vault, "status", "--porcelain", "--untracked-files=all").splitlines() == [f" M {old}"]
    assert not marker(vault).exists()


def test_recover_reports_an_edit_it_cannot_put_back_and_keeps_it_in_the_ref(vault):
    # The edit changes a line the Apply rewrote: no clean merge. The pre-Apply file comes back, and
    # the edit is named and kept in the work-tree ref.
    head = git(vault, "rev-parse", "HEAD")
    mk = _kill_at(vault, "verify")
    old = "Projects/Alpha.md"
    now = _now_at(vault, mk, old)
    text = _r(vault, now)
    line = next(ln for ln in text.splitlines() if ln.startswith("Uses [["))
    assert line not in OLD_FILES[old]  # the Apply rewrote it
    _w(vault, now, text.replace(line, "Uses a different tool now, by hand."))
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    ref = _wt_ref(vault, rr.stdout)
    assert "not re-applied" in rr.stdout and now in rr.stdout
    assert "by hand" in _blob(vault, f"{ref}:{now}")
    assert git(vault, "rev-parse", "HEAD") == head
    assert _r(vault, old) == OLD_FILES[old]
    assert git(vault, "status", "--porcelain", "--untracked-files=all").strip() == ""
    assert not marker(vault).exists()


def test_recover_keeps_an_untracked_inbox_file_appended_after_c4_edited_it(vault):
    # An untracked capture file that C4 edits gets its old bytes from the marker; an append made
    # after the kill goes back on top of them.
    late = "---\ntype: inbox\n---\n\n- [[Entities/Tool A]]: late.\n"
    _w(vault, "Logs/inbox/auto-late.md", late)
    mk = _kill_at(vault, "verify")
    now = _now_at(vault, mk, "Logs/inbox/auto-late.md")
    assert _r(vault, now) != late  # C4 rewrote its link
    _w(vault, now, _r(vault, now) + "- appended after the kill.\n")
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert _r(vault, "Logs/inbox/auto-late.md") == late + "- appended after the kill.\n"


def test_planned_writes_match_what_the_apply_writes(vault):
    # --recover tells the Apply's own changes by the planned blobs in the marker: at the verify point
    # every write is done, and each path holds the last text planned for it, byte for byte.
    mk = _kill_at(vault, "verify")
    assert set(mk["planned"]) >= {".gitignore", "index.md", "log.md"}
    for rel, ids in mk["planned"].items():
        assert _blob(vault, ids[-1]) == _r(vault, rel), rel
    assert run(vault, "--recover").returncode == 5


DAILY = "Daily/2026-11-01.md"


def _move_point(vault: Path, rel: str) -> str:
    """The move:N stop right after rel moves: plain moves count first, then git moves and deletes."""
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    moves = json.loads(mf.read_text(encoding="utf-8"))["moves"]
    order = [m for m in moves if m["kind"] == "plain"] + [m for m in moves if m["kind"] != "plain"]
    return f"move:{1 + next(i for i, m in enumerate(order) if m['from'] == rel)}"


@pytest.mark.parametrize("point", ["c3", "edit:5", "move"])
def test_a_file_created_again_at_a_moved_away_path_is_new_not_an_edit(vault, point):
    # Obsidian re-creates today's Daily note at the old path after the Apply
    # moved it away. The original comes back there, byte for byte; the new file goes beside it.
    head = git(vault, "rev-parse", "HEAD")
    if point == "move":
        point = _move_point(vault, DAILY)
    mk = _kill_at(vault, point)
    to = next(m["to"] for m in mk["moves"] if m["from"] == DAILY)
    assert (vault / to).is_file() and not (vault / DAILY).exists()
    fresh = "---\ntype: daily\n---\n\nA new note Obsidian made after the kill.\n"
    _w(vault, DAILY, fresh)
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert _r(vault, DAILY) == OLD_FILES[DAILY]
    beside = [x for x in walk_all(vault) if x.startswith("Daily/2026-11-01 (recovered ") and x.endswith(".md")]
    assert len(beside) == 1, walk_all(vault)
    assert _r(vault, beside[0]) == fresh
    assert beside[0] in rr.stdout
    ref = _wt_ref(vault, rr.stdout)
    assert _blob(vault, f"{ref}:{DAILY}") == fresh
    assert _blob(vault, f"{ref}:{to}") is not None
    assert git(vault, "rev-parse", "HEAD") == head
    assert not marker(vault).exists()
    assert git(vault, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")[:-1] == [f"?? {beside[0]}"]
    for rel, t in OLD_FILES.items():
        assert _r(vault, rel) == t, rel


def test_an_unrelated_untracked_note_does_not_fail_the_recovery(vault):
    # A new note the Apply has nothing to do with stays, and is named.
    head = git(vault, "rev-parse", "HEAD")
    mk = _kill_at(vault, "c3")
    folder = _untouched(mk).rpartition("/")[0]
    _w(vault, f"{folder}/A new note.md", "Written after the kill.\n")
    rr = run(vault, "--recover")
    assert rr.returncode == 5, rr.stdout + rr.stderr
    assert "not the Apply's" in rr.stdout and f"{folder}/A new note.md" in rr.stdout
    assert _r(vault, f"{folder}/A new note.md") == "Written after the kill.\n"
    assert git(vault, "rev-parse", "HEAD") == head
    assert not marker(vault).exists()


def test_an_untracked_inbox_file_edited_by_c4_comes_back_byte_identical(vault):
    _w(vault, "Logs/inbox/auto-late.md", "---\ntype: inbox\n---\n\n- [[Entities/Tool A]]: late.\n")
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    run_env(vault, {"MERIDIAN_MIGRATE_TEST_STOP": "verify:exit"}, "--apply", "--manifest", mf)
    assert run(vault, "--recover").returncode == 5
    assert _r(vault, "Logs/inbox/auto-late.md") == "---\ntype: inbox\n---\n\n- [[Entities/Tool A]]: late.\n"
    assert git(vault, "rev-parse", "HEAD") == head
    assert git(vault, "status", "--porcelain").strip() == "?? Logs/inbox/auto-late.md"


def test_more_broken_links_after_the_moves_roll_back(vault, monkeypatch, capsys):
    import migrate_layout as ml
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    counts = iter([1, 4])
    monkeypatch.setattr(ml, "count_broken_links", lambda v, exclude=(): next(counts))
    code = ml.main(["--path", str(vault), "--today", TODAY, "--apply", "--manifest", str(mf)])
    assert code == 1
    assert "broken links" in capsys.readouterr().err
    assert_at_start(vault, head)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows share modes")
def test_a_file_held_open_is_refused_before_anything_moves(vault):
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    with (vault / "Entities/Tool A.md").open("rb"):
        r = ok(vault, "--manifest", mf)
        assert "held open by another program: 1" in r.stdout
        r = run(vault, "--apply", "--manifest", mf)
        assert r.returncode == 2 and "held open" in r.stderr
    assert_at_start(vault, head)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows share modes")
@pytest.mark.parametrize("held", ["Bases/Projects.base", "Entities/Tool A.md", "Templates/Project.md"])
def test_a_file_held_open_mid_apply_rolls_back(vault, held):
    head = git(vault, "rev-parse", "HEAD")
    mf = manifest_path(vault)
    ok(vault, "--manifest", mf)
    with (vault / held).open("rb"):
        r = run(vault, "--apply", "--manifest", mf, "--skip-open-check")
        assert r.returncode == 1, r.stdout + r.stderr
        assert "rolled back" in r.stderr
    assert_at_start(vault, head)


# ---- nits ---------------------------------------------------------------------------------------

def test_the_migrator_source_is_ascii():
    assert SCRIPT.read_bytes().isascii()


def test_piped_output_is_utf8_whatever_the_console(vault):
    import os
    _w(vault, "Logs/inbox/auto-\u6771 \u2013 x.md", "---\ntype: inbox\n---\n\n- a name outside cp1252\n")
    git(vault, "add", "-A")
    git(vault, "commit", "-q", "-m", "unicode")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    r = subprocess.run([sys.executable, str(SCRIPT), "--path", str(vault), "--today", TODAY,
                        "--manifest", str(manifest_path(vault))], capture_output=True, env=env)
    assert r.returncode == 0, r.stderr
    assert "auto-\u6771 \u2013 x.md".encode() in r.stdout  # inbox moves are listed by name
