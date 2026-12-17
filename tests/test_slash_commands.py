"""The slash commands: frontmatter, banned words, script calls and what their command lines do.

What needs a model is checked by hand, on a test vault under git: tests/manual/commands-check.md.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
COMMANDS = ROOT / "commands"
NAMES = ["decide", "find", "health", "project", "reindex", "task", "world"]
FILES = [COMMANDS / f"{n}.md" for n in NAMES]
ALLOWED_KEYS = {"description", "argument-hint", "disable-model-invocation"}

DESCRIPTIONS = {
    "decide": "Record the decisions this conversation reached, as a dated line in the project note or, with --formal, an ADR note; today's Journal page links them.",
    "find": "Look up the vault notes that answer a question and list them by room, each with its type and a short excerpt. Changes nothing.",
    "health": "Check the vault's structure (dead links, orphans, bad frontmatter or tags, notes in the wrong room), explain what it found, and fix only what the owner approves.",
    "project": "Create or update the single note for a project from this conversation: status, repo, next step, decisions. An existing match is confirmed before it is touched.",
    "reindex": "Bring the local full-text index in line with the vault and say how many notes and Episodes it added, changed or removed.",
    "task": "Put work where it belongs: an agent's next step in the note's next: field, or an owner item in Waiting on you when the owner asked or is the blocker.",
    "world": "A short read-only status of the vault: what waits on the owner, the agents' next steps, active projects, recent log lines and the last three days.",
}

BANNED = [
    "Logs/", "Daily/", "Dev Logs", "Entities/", "People/", "wiki/", "raw/", "kanban", "board",
    "telegram", "catchup", "semantic_search", "ollama", "SOUL.md", "PINNED.md",
    "mine_commit_decisions", "triage_links", "link_graph", "freshness_lint",
]


def _split(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path.name}: no frontmatter"
    head, _, body = text[4:].partition("\n---\n")
    fm: dict[str, str] = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        assert sep, f"{path.name}: frontmatter line without a colon: {line!r}"
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        fm[key.strip()] = value
    return fm, body


def _run_lines(body: str) -> list[str]:
    """Every line of a fenced block that starts a `uv run` call."""
    return [_strip_env(ln.strip()) for ln in body.splitlines() if _strip_env(ln.strip()).startswith("uv run")]


def _strip_env(line: str) -> str:
    """Drop a leading VAR="value" prefix; the env is set by the caller."""
    return re.sub(r'^[A-Z_]+="[^"]*"\s+', "", line)


def _bind(line: str, skill_root: Path, vault: Path) -> list[str]:
    """Split a command line and put real paths where SKILL_ROOT and VAULT stand as whole arguments."""
    out = []
    for tok in shlex.split(line):
        out.append({"SKILL_ROOT": str(skill_root), "VAULT": str(vault)}.get(tok, tok))
    return out


def _note(path: Path, kind: str, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\ntype: {kind}\ndate: 2026-12-01\ntags: [fixture]\nai-first: true\n---\n\n"
        f"## For future agent\n\n{text}\n",
        encoding="utf-8",
    )


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for var in ("MERIDIAN_MEM_INDEX", "MERIDIAN_MEM_REFRESH_BUDGET_S", "MERIDIAN_MEM_VAULT_PATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    return dict(os.environ)


# 1 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
def test_frontmatter_keys_and_description(name):
    fm, _ = _split(COMMANDS / f"{name}.md")
    assert set(fm) <= ALLOWED_KEYS
    assert fm["description"] == DESCRIPTIONS[name]
    assert len(fm["description"]) <= 200


def test_argument_hints():
    hints = {n: _split(COMMANDS / f"{n}.md")[0].get("argument-hint") for n in NAMES}
    assert hints["decide"] == "[topic] [--formal]"
    assert hints["find"] == "<query>"
    assert hints["project"] == "<name>"
    assert hints["task"] == "[text] [--agent-todos]"


# 1b --------------------------------------------------------------------------------------------

def test_catchup_is_gone():
    assert not (COMMANDS / "catchup.md").exists()


# 2 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", FILES, ids=NAMES)
def test_no_banned_text(path):
    text = path.read_text(encoding="utf-8").lower()
    hits = [b for b in BANNED if b.lower() in text]
    assert not hits, hits


@pytest.mark.parametrize("path", FILES, ids=NAMES)
def test_ascii_only(path):
    assert path.read_text(encoding="utf-8").isascii()


# 3 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", FILES, ids=NAMES)
def test_script_calls_are_anchored_and_exist(path):
    body = path.read_text(encoding="utf-8")
    for line in body.splitlines():
        bare = _strip_env(line.strip())
        if "scripts/" in bare and ".py" in bare and bare.startswith(("uv", "python")):
            assert bare.startswith('uv run --directory "SKILL_ROOT" python '), line
    for line in _run_lines(body):
        assert line.startswith('uv run --directory "SKILL_ROOT" python '), line
    for script in re.findall(r"scripts/([\w/]+\.py)", body):
        assert (ROOT / "scripts" / script).is_file(), script
    server = (ROOT / "integrations" / "obsidian-mcp-server" / "server.py").read_text(encoding="utf-8")
    for tool in set(re.findall(r"\bobsidian_[a-z_]+\b", body)):
        assert tool in server, tool


# 4 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "needle",
    ["agent_next.py set", "waiting add", "--requested", "--reason blocked", "worktree", "task: agent", "inbox"],
)
def test_task_holds_the_model(needle):
    assert needle in (COMMANDS / "task.md").read_text(encoding="utf-8")


def test_task_script_calls_use_flags_the_script_has():
    body = (COMMANDS / "task.md").read_text(encoding="utf-8")
    for sub, flags in (("set", "--date"), ("set", "--force"), ("set", "--clear")):
        assert flags in body, (sub, flags)
    helper = subprocess.run(
        ["uv", "run", "--directory", str(ROOT), "python", "scripts/agent_next.py", "waiting", "add", "--help"],
        capture_output=True, text=True, timeout=120,
    )
    assert helper.returncode == 0
    for flag in ("--vault", "--project", "--text", "--source", "--requested", "--reason"):
        assert flag in helper.stdout, flag
        assert flag in body, flag


# 5 ---------------------------------------------------------------------------------------------

def test_reindex_block_adds_then_adds_nothing(tmp_path, clean_env):
    vault = tmp_path / "vault"
    _note(vault / "Knowledge" / "Alpha.md", "knowledge", "Alpha note about harbour tides.")
    _note(vault / "Knowledge" / "Beta.md", "knowledge", "Beta note about kiln temperatures.")
    _note(vault / "Projects" / "Gamma.md", "project", "Gamma project about a bicycle trip.")
    (vault / "Sources" / "Episodes").mkdir(parents=True)
    (vault / "Sources" / "Episodes" / "2026-12-01-abcd1234.md").write_text(
        "A session recorded word for word.\n", encoding="utf-8"
    )
    block = [ln for ln in _run_lines((COMMANDS / "reindex.md").read_text(encoding="utf-8")) if " -c " in ln]
    assert len(block) == 1
    argv = _bind(block[0], ROOT, vault)

    first = subprocess.run(argv, capture_output=True, text=True, env=clean_env, timeout=300)
    assert first.returncode == 0, first.stderr
    one = json.loads(first.stdout.strip().splitlines()[-1])
    assert one["refresh"]["added"] == 4
    assert (one["notes"], one["episodes"]) == (3, 1)

    second = subprocess.run(argv, capture_output=True, text=True, env=clean_env, timeout=300)
    assert second.returncode == 0, second.stderr
    two = json.loads(second.stdout.strip().splitlines()[-1])
    assert two["refresh"]["added"] == 0
    assert two["refresh"]["changed"] == 0
    assert two["refresh"]["removed"] == 0


# 6 ---------------------------------------------------------------------------------------------

def test_health_line_on_a_bootstrapped_vault(tmp_path, clean_env):
    vault = tmp_path / "vault"
    boot = subprocess.run(
        ["uv", "run", "--directory", str(ROOT), "python", "scripts/bootstrap_vault.py",
         "--path", str(vault), "--name", "Fixture Owner"],
        capture_output=True, text=True, env=clean_env, timeout=300,
    )
    assert boot.returncode == 0, boot.stderr
    line = [ln for ln in _run_lines((COMMANDS / "health.md").read_text(encoding="utf-8"))
            if "vault_health.py" in ln]
    assert len(line) == 1
    done = subprocess.run(_bind(line[0], ROOT, vault), capture_output=True, text=True, env=clean_env, timeout=300)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout[done.stdout.index("{"):])
    assert "issues" in report
    for finding in report["issues"]:
        assert finding.get("severity") in {"error", "warning", "info"}, finding
        assert finding.get("type"), finding


def test_health_body_orders_severities_and_has_no_numbered_steps():
    body = _split(COMMANDS / "health.md")[1]
    at = [body.index(f"`{word}`") for word in ("error", "warning", "info")]
    assert at == sorted(at)
    assert not re.search(r"(?m)^\s*\d+[.)]\s", body)


@pytest.mark.parametrize("path", FILES, ids=NAMES)
def test_no_numbered_step_lists(path):
    assert not re.search(r"(?m)^\s*\d+[.)]\s", _split(path)[1])


def test_health_never_touches_the_protected_rooms():
    body = _split(COMMANDS / "health.md")[1]
    for protected in ("Sources", "_system", "Tasks/Human", "Agent to-dos"):
        assert protected in body
    assert "exclude-dirs" in body and "exclude-paths" in body


# 7 ---------------------------------------------------------------------------------------------

def test_find_line_returns_the_planted_note_first(tmp_path, clean_env):
    vault = tmp_path / "vault"
    _note(vault / "Knowledge" / "Planted.md", "knowledge", "Zyglorbex calibration for the quantum widget.")
    _note(vault / "Knowledge" / "Other.md", "knowledge", "Tomatoes like sun; a garden widget helps with water.")
    _note(vault / "Projects" / "Boats.md", "project", "A project about restoring a small boat.")
    line = [ln for ln in _run_lines((COMMANDS / "find.md").read_text(encoding="utf-8"))
            if "vault_search.py" in ln]
    assert len(line) == 1
    argv = [a.replace("<query>", "Zyglorbex widget") for a in _bind(line[0], ROOT, vault)]
    env = dict(clean_env, MERIDIAN_MEM_VAULT_PATH=str(vault))
    done = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=300)
    assert done.returncode == 0, done.stderr
    hits = json.loads(done.stdout[done.stdout.index("["):])
    assert hits and hits[0]["path"] == "Knowledge/Planted.md"


# Owner items are code-only, a no-shell route, day pages ---------------

def _body(name: str) -> str:
    return _split(COMMANDS / f"{name}.md")[1]


def test_task_does_not_license_hand_edits_of_owner_items():
    body = _body("task")
    assert not re.search(r"(?i)never creates, edits or ticks", body)
    assert not re.search(r"(?i)agents? (create|edit|tick)", body)
    assert re.search(r"(?i)never (edit|tick|move)[^.]*Tasks/Human", body)
    assert "agent_next.py waiting" in body


def test_task_closes_an_item_through_a_done_line():
    body = _body("task")
    assert 'done: "' in body
    assert "waiting apply" in body or "the nightly pass" in body.lower()


def test_task_and_project_have_a_route_without_a_shell():
    for name in ("task", "project"):
        body = _body(name)
        assert "no shell" in body.lower(), name
        assert "obsidian_save_note" in body, name
        assert "Sources/inbox" in body, name


def test_task_deposit_spells_out_its_lines():
    body = _body("task")
    for needle in ("type: deposit", "task: agent", "waiting:", "requested:", "reason: blocked", "[[", "HHMM"):
        assert needle in body, needle


def test_task_says_which_runs_log():
    body = _body("task")
    assert re.search(r"(?i)(--agent-todos|dry run|deposit)[^.]*(no|not|never|none)[^.]*log", body) or (
        re.search(r"(?i)no log line", body)
    )


def test_day_pages_by_name_and_type():
    assert "type: daily" in _body("world")
    assert "STALE" in _body("world")
    assert "oldest-looking" not in _body("world")
    project = _body("project")
    assert "## Sessions" in project
    assert "daily command" in project


def test_project_repo_is_the_main_checkout():
    body = _body("project")
    assert "git-common-dir" in body
    assert "{{date:YYYY-MM-DD}}" in body


def test_find_sets_the_vault_variable_for_the_cli():
    assert 'MERIDIAN_MEM_VAULT_PATH="VAULT"' in _body("find")


def test_health_names_the_no_shell_fallback_and_the_progress_header():
    body = _body("health")
    assert "obsidian_vault_health" in body
    assert "progress" in body.lower()


def test_decide_formal_names_the_adr_keys():
    body = _body("decide")
    assert "decision:" in body and "related-projects:" in body
    assert "any date" in body


def test_reindex_says_it_needs_a_shell():
    assert "needs a shell" in _body("reindex")


# The bodies' examples -------------------------------------------------------------------------------

def _deposit_example() -> str:
    blocks = re.findall(r"```text\n(.*?)```", _body("task"), re.S)
    found = [b for b in blocks if "waiting:" in b and "requested:" in b]
    assert found, "task has no deposit example block"
    return found[0]


def test_task_deposit_example_is_accepted_by_the_parser(tmp_path, clean_env):
    vault = tmp_path / "vault"
    _note(vault / "Projects" / "Harbour.md", "project", "Harbour project.")
    inbox = vault / "Sources" / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "2026-12-06-0900 - harbour.md").write_text(
        "---\ntype: deposit\ndate: 2026-12-06\ntags: [deposit]\nai-first: true\n---\n\n"
        "## For future agent\n\nA deposit.\n\n" + _deposit_example(),
        encoding="utf-8",
    )
    done = subprocess.run(
        ["uv", "run", "--directory", str(ROOT), "python", "scripts/agent_next.py", "waiting", "apply",
         "--vault", str(vault), "--inbox", "Sources/inbox", "--dry-run", "--today", "2026-12-06"],
        capture_output=True, text=True, env=clean_env, timeout=300,
    )
    assert done.returncode == 0, done.stderr
    assert "CREATE" in done.stdout, done.stdout + done.stderr


def test_task_deposit_example_warns_about_the_layout_the_parser_ignores():
    body = _body("task")
    assert re.search(r"(?i)marker[^.]*(start|begin)", body)
    assert re.search(r"(?i)silently|ignored|nothing", body)


def test_project_worktree_session_puts_everything_in_the_deposit():
    body = _body("project")
    assert "worktree session" in body
    assert re.search(r"(?i)everything[^.]*deposit", body)
    sentence = [x for x in re.split(r"(?<=\.)\s+", body) if "other fields" in x]
    assert sentence and "no shell" in sentence[0].lower() and "outside a worktree" in sentence[0]
