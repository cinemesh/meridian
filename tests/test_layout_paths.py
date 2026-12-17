"""Recall, the MCP engine, the index and health read the new layout.

Rules under test:
- an Episode is found by its path prefix, so one under `Sources/Episodes/` is kind `episode`, capped like any
  other Episode and absent from a notes-only scan;
- until the vault moves, the old root `Episodes/` is still an Episode root: its Episodes keep their kind
  and an excluded project's Episodes there stay out of recall;
- recall never injects the capture inbox `Sources/inbox/`;
- recall's subject notes come from `Knowledge/` and `Projects/`, only for `type:` person, entity or project;
- health does not report the raw layer `Sources/Sessions/`, `Sources/inbox/` and `Sources/Episodes/` as orphans.
"""
import importlib.util
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))
sys.path.insert(0, str(REPO / "scripts"))

import vault_layout  # noqa: E402

ROOTS = [vault_layout.SOURCES_EPISODES, "Episodes"]


def _write(v, rel, body, type_="concept", day="2026-11-20"):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\ndate: {day}\n---\n\n{body}\n", encoding="utf-8")
    return p


def _episode(v, root, days_ago, sid, body):
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    p = v / root / f"{day}-{sid}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: {day}\nsession: "{sid}aaaa"\n---\n\n## Session {day}\n\n{body}\n',
                 encoding="utf-8")
    return p


@pytest.fixture()
def ci(tmp_path, monkeypatch):
    import meridian_index as m
    import vault_ops as vo
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vo._VAULT_ENV, str(v))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    for k in ("MERIDIAN_MEM_EPISODE_MAX_MB", "MERIDIAN_MEM_EPISODE_MAX_DAYS"):
        monkeypatch.delenv(k, raising=False)
    return m, vo, v


# ---- episodes are found by path prefix, under both roots ---------------------------------------------------------

@pytest.mark.parametrize("root", ROOTS)
def test_an_episode_under_either_root_is_kind_episode(ci, root):
    m, _, v = ci
    p = _episode(v, root, 2, "aaaaaaaa", "USER: the quillotron deploy runs at noon")
    _write(v, "Knowledge/Quillotron.md", "quillotron is the deploy tool")
    hits = {h["path"]: h["kind"] for h in m.search(v, "quillotron deploy", limit=10, semantic=False)}
    assert hits[p.relative_to(v).as_posix()] == "episode", hits
    assert hits["Knowledge/Quillotron.md"] == "note", hits
    assert m.doc_count(v, "episode") == 1


@pytest.mark.parametrize("root", ROOTS)
def test_an_episode_under_either_root_is_capped(ci, monkeypatch, root):
    m, _, v = ci
    old = _episode(v, root, 400, "aaaaaaaa", "USER: the quillotron migration ran on a friday")
    _episode(v, root, 10, "bbbbbbbb", "USER: quillotron again, the rollback this time")
    assert old.relative_to(v).as_posix() in {h["path"] for h in m.search(v, "quillotron", limit=10, semantic=False)}
    assert m.doc_count(v, "episode") == 2
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_MAX_DAYS", "365")
    got = {h["path"] for h in m.search(v, "quillotron", limit=10, semantic=False)}
    assert old.relative_to(v).as_posix() not in got
    assert m.doc_count(v, "episode") == 1
    assert old.exists()


@pytest.mark.parametrize("root", ROOTS)
def test_an_episode_under_either_root_is_left_out_of_a_notes_only_scan(ci, root):
    _, vo, v = ci
    ep = _episode(v, root, 2, "aaaaaaaa", "USER: the quillotron deploy runs at noon")
    _write(v, "Knowledge/Quillotron.md", "quillotron is the deploy tool")
    _write(v, f"{vault_layout.SOURCES_SESSIONS}/2026-11-20 - digest.md", "quillotron digest", type_="session")
    notes = {p.relative_to(v).as_posix() for p in vo._iter_notes(v)}
    assert ep.relative_to(v).as_posix() not in notes
    assert {"Knowledge/Quillotron.md", f"{vault_layout.SOURCES_SESSIONS}/2026-11-20 - digest.md"} <= notes
    assert ep.relative_to(v).as_posix() in {p.relative_to(v).as_posix() for p in vo._iter_notes(v, True)}


def test_a_folder_merely_named_episodes_elsewhere_is_not_an_episode_root(ci):
    m, vo, v = ci
    p = _write(v, "Projects/Episodes/plan.md", "quillotron plan for the podcast episodes")
    hits = {h["path"]: h["kind"] for h in m.search(v, "quillotron plan", limit=10, semantic=False)}
    assert hits["Projects/Episodes/plan.md"] == "note", hits
    assert p in list(vo._iter_notes(v))


# ---- recall: never-inject paths -------------------------------------------------------------------------------

def _hook():
    spec = importlib.util.spec_from_file_location("recall_hook_paths", REPO / "hooks" / "obsidian-recall.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def test_the_capture_inbox_is_never_injected(tmp_path):
    hook = _hook()
    assert hook._never_inject(tmp_path, f"{vault_layout.SOURCES_INBOX}/2026-11-20 - extract.md")
    assert hook._never_inject(tmp_path, "Logs/inbox/2026-11-20 - extract.md")  # the old inbox
    assert not hook._never_inject(tmp_path, f"{vault_layout.SOURCES_SESSIONS}/2026-11-20 - digest.md")
    assert not hook._never_inject(tmp_path, "Knowledge/Fact.md")


@pytest.mark.parametrize("root", ROOTS)
def test_an_excluded_episode_under_either_root_is_never_injected(tmp_path, monkeypatch, root):
    hook = _hook()
    monkeypatch.setattr(hook, "_capture_excluded", lambda cwd: cwd.endswith("privproj"))
    for name, cwd in (("a.md", "C:/work/privproj"), ("b.md", "C:/work/openproj")):
        p = tmp_path / root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f'---\ntype: episode\ncwd: "{cwd}"\n---\n\nbody\n', encoding="utf-8")
    assert hook._never_inject(tmp_path, f"{root}/a.md")
    assert not hook._never_inject(tmp_path, f"{root}/b.md")


def _run(vault, prompt, tmp_path, **extra):
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1",
           "MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_EMBED": "0",
           "PYTHONIOENCODING": "utf-8", "MERIDIAN_MEM_RECALL_CARD": "0", "MERIDIAN_MEM_RECALL_DEADLINE_S": "30", **extra}
    env.pop("MERIDIAN_MEM_RECALL_EPISODE_FILTER", None)
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt, "transcript_path": "", "cwd": str(tmp_path)}), env=env,
                       cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    for i in range(36):  # above MIN_NOTES_FOR_IDF_GATE, so the IDF gate is active
        _write(v, f"Notes/Note {i}.md", f"weekly work item {i}: meetings, reviews and planning")
    return v


@pytest.mark.parametrize("root", ROOTS)
def test_the_episode_line_filter_runs_under_either_root(vault, tmp_path, root):
    _episode(vault, root, 60, "e1e1e1e1", "User: the gravelfin importer always retries three times with a backoff "
             "of 40 seconds. Just confirm in one line. Don't create any files.")
    out = _run(vault, "Configure the gravelfin importer retry settings.", tmp_path)
    assert "40 seconds" in out, out
    assert "create any files" not in out, out


# ---- recall: subject notes come from Knowledge/ and Projects/, by type ---------------------------------------------

def test_a_person_in_knowledge_is_a_subject(vault, tmp_path):
    _write(vault, f"{vault_layout.KNOWLEDGE}/Halvard Quist.md", "# Halvard Quist\n\n## Facts\n"
           "- Write to him in the shared channel #zebrafin-fisk, not email.\n"
           "- Open with \"Hei Halvard,\".\n", type_="person")
    ctx = _run(vault, "Draft the message telling Halvard the export fix is live.", tmp_path)
    assert "#zebrafin-fisk" in ctx and "Hei Halvard" in ctx, ctx


def test_an_entity_in_knowledge_is_a_subject(vault, tmp_path):
    _write(vault, f"{vault_layout.KNOWLEDGE}/Brannock Freight.md", "# Brannock Freight\n\n"
           "- Invoices go to the ap-desk mailbox, net 45.\n", type_="entity")
    ctx = _run(vault, "Ask Brannock about the late pallet.", tmp_path)
    assert "net 45" in ctx, ctx


def test_a_knowledge_note_of_another_type_is_not_a_subject(vault, tmp_path):
    _write(vault, f"{vault_layout.KNOWLEDGE}/Brannock Freight.md", "# Brannock Freight\n\n"
           "- Invoices go to the ap-desk mailbox, net 45.\n", type_="knowledge")
    ctx = _run(vault, "Ask Brannock about the late pallet.", tmp_path)
    assert "net 45" not in ctx, ctx


def test_an_old_people_folder_is_not_a_subject_folder(vault, tmp_path):
    _write(vault, "People/Halvard Quist.md", "# Halvard Quist\n\n## Facts\n"
           "- Write to him in the shared channel #zebrafin-fisk, not email.\n"
           "- Open with \"Hei Halvard,\".\n", type_="person")
    ctx = _run(vault, "Draft the message telling Halvard the export fix is live.", tmp_path)
    assert "#zebrafin-fisk" not in ctx, ctx  # a search hit brings its matching lines; a subject, all its facts


# ---- health: the raw layer is not reported as orphans ----------------------------------------------------------

def _orphans(vault):
    import vault_health
    notes = vault_health.load_vault(vault)
    return sorted(f for i in vault_health.check_orphans(notes) for f in i["files"])


def test_the_raw_layer_is_not_orphaned(tmp_path):
    for folder in (vault_layout.SOURCES_SESSIONS, vault_layout.SOURCES_INBOX, vault_layout.SOURCES_EPISODES):
        _write(tmp_path, f"{folder}/2026-11-20 - x.md", "body", type_="session")
    _write(tmp_path, "Knowledge/Sessions/2026-11-20 - old.md", "body", type_="session")
    _write(tmp_path, "Knowledge/Lonely Fact.md", "body")
    _write(tmp_path, "Projects/Sessions/stray.md", "body")
    assert _orphans(tmp_path) == ["Knowledge/Lonely Fact.md", "Projects/Sessions/stray.md"]
