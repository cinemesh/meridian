"""A new vault is born in the one shipped layout, and the four everyday commands say so.

The number in a test's name groups the tests of one part. The vaults are built here in tmp_path;
nothing is read from a real vault.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "bootstrap_vault.py"
sys.path.insert(0, str(REPO / "scripts"))

import bootstrap_vault  # noqa: E402
import vault_layout  # noqa: E402

ROOMS = {"Projects", "Knowledge", "Journal", "Tasks", "Sources", "Archive", "_system"}
SUBFOLDERS = ["Tasks/Human", "Tasks/Archive", "Sources/inbox", "Sources/Sessions", "_system/Bases",
              "_system/Templates"]
METRICS_KEYS = ["inbox-processed", "planned-day", "closed-day", "meetings", "meeting-hours",
                "emails-awaiting-reply", "teams-mentions", "follow-ups-open"]
COMMANDS = ["vault-init", "save", "daily", "log"]
OLD_NAMES = ["Logs/", "Daily/", "Dev Logs", "wiki/", "migrate_log", "First-Brain"]


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8")


def _boot(target, *extra, name="Test Owner"):
    r = _run("--path", target, "--name", name, *extra)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    v = tmp_path_factory.mktemp("fresh") / "Vault"
    _boot(v)
    return v


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ---- 1: the rooms --------------------------------------------------------------------------------

def test_1_empty_dir_gets_the_seven_rooms_and_their_subfolders(fresh):
    top = {p.name for p in fresh.iterdir() if p.is_dir()}
    assert top == ROOMS | {".claude"}
    missing = [s for s in SUBFOLDERS if not (fresh / s).is_dir()]
    assert not missing, missing


def test_1_capture_and_fetch_folders_are_left_to_their_owners(fresh):
    assert not (fresh / "Sources" / "Episodes").exists()
    assert not (fresh / "Sources" / "Library").exists()


def test_1_root_files(fresh):
    for rel in ("Home.md", "_CLAUDE.md", "index.md", "log.md", ".claude/CLAUDE.md", "Sources/inbox/README.md",
                "Tasks/Agent to-dos.md"):
        assert (fresh / rel).is_file(), rel
    assert (fresh / ".claude" / "CLAUDE.md").read_text(encoding="utf-8").strip() == "@../_CLAUDE.md"
    log = (fresh / "log.md").read_text(encoding="utf-8").splitlines()
    entries = [ln for ln in log if ln.startswith("## [")]
    assert len(entries) == 1
    assert re.fullmatch(r"## \[\d{4}-\d\d-\d\d\] bootstrap \| .+", entries[0])
    index = (fresh / "index.md").read_text(encoding="utf-8")
    for room in ("Projects", "Knowledge", "Journal", "Sources"):
        assert f"## {room}" in index
    readme = (fresh / "Sources" / "inbox" / "README.md").read_text(encoding="utf-8")
    assert "deposit" in readme.lower() and "Sources/Sessions/" in readme
    # A folder guide, not a typed note: the folder map has no row for it.
    assert readme.startswith("---\n") and not re.search(r"^type:", readme, re.M)


def test_1_agent_page_comes_from_agent_next(fresh):
    page = (fresh / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert "type: generated" in page and "## Waiting on you" in page


def test_1_no_agent_next_base_anywhere(fresh):
    assert not list(fresh.rglob("Agent next.base"))


# ---- 2: Home has no dead link --------------------------------------------------------------------

def _resolves(vault: Path, target: str) -> bool:
    target = target.split("#", 1)[0].split("|", 1)[0].strip()
    for cand in (vault / target, vault / f"{target}.md"):
        if cand.is_file():
            return True
    return False


def test_2_every_home_link_and_embed_resolves(fresh):
    home = (fresh / "Home.md").read_text(encoding="utf-8")
    links = re.findall(r"!?\[\[([^\]]+)\]\]", home)
    embeds = re.findall(r"!\[\[([^\]]+)\]\]", home)
    assert len(embeds) == 3
    assert any(e.endswith("Projects.base#Active") for e in embeds)
    assert any(e.endswith("Journal.base#Recent") for e in embeds)
    assert any("Agent to-dos" in e for e in embeds)
    dead = [x for x in links if not _resolves(fresh, x)]
    assert not dead, dead


# ---- 3: the day page has no trackers ---------------------------------------------------------------

def test_3_daily_template_has_no_tracking_keys(fresh):
    text = (fresh / "_system" / "Templates" / "Daily Note.md").read_text(encoding="utf-8")
    for key in METRICS_KEYS:
        assert key not in text, key
    for word in ("Top 3", "Habits", "focus", "energy", "win"):
        assert not re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE), word
    for key in ("type:", "date:", "tags:", "ai-first:"):
        assert key in text
    assert "## Nightly" in text


def test_3_other_templates(fresh):
    t = fresh / "_system" / "Templates"
    assert sorted(p.name for p in t.iterdir()) == ["Daily Note.md", "Dev Log.md", "Person.md", "Project.md"]
    project = (t / "Project.md").read_text(encoding="utf-8")
    assert "status:" in project and "repo:" in project
    assert "## Key Decisions" in project and "## Recent Activity" in project
    assert "type: dev-log" in (t / "Dev Log.md").read_text(encoding="utf-8")


# ---- 4: the Bases ----------------------------------------------------------------------------------

def test_4_exactly_four_bases_filled_with_active_and_recent_views(fresh):
    bases = fresh / "_system" / "Bases"
    assert sorted(p.name for p in bases.iterdir()) == ["Journal.base", "Knowledge.base", "Projects.base",
                                                       "Tasks.base"]
    for p in bases.iterdir():
        assert "{{" not in p.read_text(encoding="utf-8"), p.name
    assert "name: Active" in (bases / "Projects.base").read_text(encoding="utf-8")
    journal = (bases / "Journal.base").read_text(encoding="utf-8")
    assert "name: Recent" in journal and "14" in journal and "type ==" not in journal
    knowledge = (bases / "Knowledge.base").read_text(encoding="utf-8")
    for view in ("All", "People", "Tools and systems", "Lessons and references"):
        assert f"name: {view}" in knowledge, view
    tasks = (bases / "Tasks.base").read_text(encoding="utf-8")
    for view in ("Human", "Archive", "All"):
        assert f"name: {view}" in tasks, view


def _view(base_text: str, name: str) -> str:
    """The block of one view in a .base file, from its name line to the next view."""
    block = base_text.split(f"name: {name}\n", 1)[1]
    return block.split("\n  - type:", 1)[0]


def test_4_journal_recent_keys_on_the_note_date_not_mtime(fresh):
    journal = (fresh / "_system" / "Bases" / "Journal.base").read_text(encoding="utf-8")
    recent = _view(journal, "Recent")
    assert "file.mtime" not in recent, "Recent must filter and sort on the note's date"
    assert 'formula.day > now() - "14 days"' in recent
    assert "property: formula.day" in recent
    formula = re.search(r"^  day: '(.*)'$", journal, re.M)
    assert formula, "no day formula"
    expr = formula.group(1)
    assert expr.index("note.date") < expr.index("file.name") < expr.index("file.mtime"), expr


def test_4_projects_base_keeps_a_stale_days_formula(fresh):
    text = (fresh / "_system" / "Bases" / "Projects.base").read_text(encoding="utf-8")
    assert "formulas:" in text and "stale_days" in text


def test_4_templates_use_only_the_four_placeholders():
    found = set()
    for p in (REPO / "references" / "bases").glob("*.base.template"):
        found |= set(re.findall(r"\{\{[^}]*\}\}", p.read_text(encoding="utf-8")))
    assert found <= {"{{PROJECTS}}", "{{KNOWLEDGE}}", "{{JOURNAL}}", "{{TASKS}}"}
    names = sorted(p.name for p in (REPO / "references" / "bases").iterdir())
    assert names == [f"{n}.base.template" for n in ("journal", "knowledge", "projects", "tasks")]


def test_4_every_formula_and_time_filter_is_on_the_obsidian_checklist():
    checklist = (REPO / "tests" / "manual" / "bases-check.md").read_text(encoding="utf-8")
    assert checklist.isascii()
    wanted = []
    for p in (REPO / "references" / "bases").glob("*.base.template"):
        text = p.read_text(encoding="utf-8")
        wanted += re.findall(r"^  \w+: '(.*)'$", text, re.M)
        wanted += [e for e in re.findall(r"^ +- '(.*)'$", text, re.M) if "now()" in e]
    assert wanted
    missing = [e for e in wanted if e not in checklist]
    assert not missing, missing


# ---- 5: kept, then replaced with --force ---------------------------------------------------------

def test_5_rerun_keeps_an_edited_file_and_force_replaces_it(tmp_path):
    v = tmp_path / "Vault"
    _boot(v)
    rules = v / "_CLAUDE.md"
    rules.write_text("mine\n", encoding="utf-8")
    r = _boot(v)
    assert rules.read_text(encoding="utf-8") == "mine\n"
    assert r.stdout.lower().count("not empty") == 1
    _boot(v, "--force")
    assert rules.read_text(encoding="utf-8") != "mine\n"


def test_5_force_never_replaces_the_log_the_index_or_home(tmp_path):
    v = tmp_path / "Vault"
    _boot(v)
    owned = {
        "log.md": "## [2026-11-01] bootstrap | built\n## [2026-11-02] save | 3 notes\n",
        "index.md": "# my catalog\n- [[Alpha]] - a project\n",
        "Home.md": "# my own home\n",
    }
    for rel, text in owned.items():
        (v / rel).write_bytes(text.encode("utf-8"))
    r = _boot(v, "--force")
    for rel, text in owned.items():
        assert (v / rel).read_bytes() == text.encode("utf-8"), rel
        assert f"replaced: {rel}" not in r.stdout, rel


def test_5_force_still_adds_a_missing_log_index_and_home(tmp_path):
    v = tmp_path / "Vault"
    v.mkdir()
    (v / "note.md").write_bytes(b"x\n")
    _boot(v, "--force")
    for rel in ("log.md", "index.md", "Home.md"):
        assert (v / rel).is_file(), rel


# ---- 6: one preset, its alias, and the flags that are gone --------------------------------------

def test_6_default_preset_is_the_work_tree(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    _boot(a, "--preset", "work")
    _boot(b, "--preset", "default")
    assert _tree(a) == _tree(b)


@pytest.mark.parametrize("extra", [["--preset", "executive"], ["--style", "wiki"], ["--mode", "assistant"],
                                   ["--jobs"], ["--no-sidebiz"]])
def test_6_removed_presets_and_flags_exit_2_and_make_nothing(tmp_path, extra):
    v = tmp_path / "v"
    r = _run("--path", v, "--name", "X", *extra)
    assert r.returncode == 2, r.stdout + r.stderr
    assert not v.exists()


def test_6_module_interface():
    assert set(bootstrap_vault.PRESETS) == {"work"}
    assert isinstance(bootstrap_vault.PRESETS["work"]["folders"], list)
    assert isinstance(bootstrap_vault.WORK_RULES, str) and bootstrap_vault.WORK_RULES.strip()
    assert callable(bootstrap_vault.bootstrap) and callable(bootstrap_vault.main)


# ---- 7: names come only from vault_layout --------------------------------------------------------

def test_7_a_changed_layout_value_changes_the_vault(tmp_path, monkeypatch):
    monkeypatch.setitem(vault_layout.LAYOUT, "journal", "Diary")
    v = tmp_path / "Vault"
    bootstrap_vault.bootstrap(v, "Test Owner")
    assert (v / "Diary").is_dir()
    assert not (v / "Journal").exists()
    assert "Diary" in (v / "_system" / "Bases" / "Journal.base").read_text(encoding="utf-8")


def test_7_no_room_name_is_written_in_the_code():
    code = SCRIPT.read_text(encoding="utf-8")
    hits = re.findall(r"\b(?:Projects|Knowledge|Journal|Tasks|Sources|Archive)\b|_system", code)
    assert not hits, hits


# ---- 8: a fresh vault reads clean ----------------------------------------------------------------

def test_8_vault_health_has_no_finding_above_info(fresh):
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "vault_health.py"), "--path", str(fresh), "--json"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    report = json.loads(r.stdout)
    above = [i for i in report["issues"] if i["severity"] != "info"]
    assert not above, above


# ---- 9: the four command files ---------------------------------------------------------------------

def _front(text: str) -> str:
    assert text.startswith("---\n"), "no frontmatter"
    return text.split("\n---\n", 1)[0]


@pytest.mark.parametrize("name", COMMANDS)
def test_9_command_files(name):
    text = (REPO / "commands" / f"{name}.md").read_text(encoding="utf-8")
    front = _front(text)
    assert re.search(r"^description: \S", front, re.M)
    assert ("disable-model-invocation: true" in front) == (name == "vault-init")
    for old in OLD_NAMES:
        assert old not in text, old
    bad = [(n, ln) for n, ln in enumerate(text.splitlines(), 1) if not ln.isascii()]
    assert not bad, bad
    for call in re.findall(r"uv run [^\n`]*", text):
        assert call.startswith('uv run --directory "SKILL_ROOT" '), call


def test_9_init_replaces_an_existing_claude_md_only_with_force():
    text = (REPO / "commands" / "vault-init.md").read_text(encoding="utf-8")
    assert 'argument-hint: "[vault path] [--force]"' in _front(text)
    step = text.split("3. **`_CLAUDE.md`.**", 1)[1].split("\n4. ", 1)[0]
    flat = " ".join(step.split())
    no, yes = "differs, without `--force`", "differs, with `--force`"
    assert no in flat and yes in flat
    without = flat.split(no, 1)[1].split(yes, 1)[0]
    assert "diff" in without and "keep it unchanged" in without and "re-run" in without
    assert not re.search(r"\bask", without, re.I), without
    with_force = flat.split(yes, 1)[1]
    assert "diff" in with_force and "replace" in with_force
    for call in re.findall(r"python scripts/bootstrap_vault\.py[^\n`]*", text):
        assert "--force" not in call, call
    assert "never passed on to the bootstrap script" in " ".join(text.split())


def test_9_commands_name_no_tracker_board_or_metrics():
    for name in COMMANDS:
        text = (REPO / "commands" / f"{name}.md").read_text(encoding="utf-8").lower()
        for word in ("kanban", "metrics", "habits", "calendar"):
            assert word not in text, (name, word)


# ---- setup.ps1 runs bootstrap with no project packages ------------------------------------------

def test_bootstrap_runs_without_pyyaml(tmp_path):
    v = tmp_path / "v"
    code = ("import runpy, sys; sys.modules['yaml'] = None; "
            f"sys.argv = ['bootstrap_vault.py', '--path', {str(v)!r}, '--name', 'X', '--preset', 'work']; "
            f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "## Waiting on you" in (v / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")


# ---- 10 (code half): init's fill-in step on an already migrated vault --------------------------
# This pins the part of /meridian-memory:vault-init that init hands to bootstrap: nothing existing changes, nothing lands at the old root names.

def test_10_fill_in_on_a_migrated_vault_moves_nothing_and_keeps_the_log(tmp_path):
    v = tmp_path / "Migrated"
    seeded = {
        "Home.md": "# my own home\n",
        "log.md": "## [2026-11-01] nightly | absorbed 2\n## [2026-11-02] save | 1 note\n",
        "Projects/Alpha.md": "---\ntype: project\nstatus: active\n---\n\nBody.\n",
        "Journal/2026-11-02.md": "---\ntype: daily\n---\n\nDay.\n",
        "Archive/Logs/2026-11-01.md": "old per-day log\n",
    }
    for rel, text in seeded.items():
        (v / rel).parent.mkdir(parents=True, exist_ok=True)
        (v / rel).write_bytes(text.encode("utf-8"))
    r = _boot(v)
    assert r.stdout.lower().count("not empty") == 1
    for rel, text in seeded.items():
        assert (v / rel).read_bytes() == text.encode("utf-8"), rel
    for old in ("Logs", "Bases", "Templates"):
        assert not (v / old).exists(), old
    assert (v / "_system" / "Bases" / "Projects.base").is_file()
    assert (v / ".claude" / "CLAUDE.md").is_file()
