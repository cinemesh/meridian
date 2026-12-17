"""Every MCP write passes the ingest guard (actor mcp) before a byte lands.

The server and the engine import scripts.ingest.guard; when it cannot be imported, the five write
tools refuse and the read tools keep working. A plain engine import (how the recall hook and the
search CLI load it) still finds the guard and still writes."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MCP_DIR = ROOT / "integrations" / "obsidian-mcp-server"
_FRESH = ("server", "vault_ops", "vault_nav", "meridian_index", "meridian_embed")


def _load(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.syspath_prepend(str(MCP_DIR))
    for name in _FRESH:
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("server")


def _page(vault: Path, rel: str, text: str) -> Path:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    root.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(root))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    _page(root, "Sources/inbox/a.md", "---\ntype: note\n---\n\nInbox page about kettles.\n")
    _page(root, "Knowledge/Tea.md", "---\ntype: concept\n---\n\nKettles boil water for tea.\n")
    return root


def _refused(raw: str) -> bool:
    out = json.loads(raw)
    return isinstance(out, dict) and str(out.get("error", "")).startswith("refused")


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_save_into_the_library_is_refused_and_writes_nothing(vault, monkeypatch):
    srv = _load(monkeypatch)
    before = _snapshot(vault)
    assert _refused(srv.obsidian_save_note("x", "body", path="Sources/Library/d/s/x.md"))
    assert not (vault / "Sources" / "Library").exists()
    assert _snapshot(vault) == before


@pytest.mark.parametrize("target", [".claude-runs/a.md", ".git/config", ".obsidian/plugins/p/main.js", ".gitignore"])
def test_edits_and_moves_into_machine_and_config_trees_are_refused(vault, monkeypatch, target):
    srv = _load(monkeypatch)
    existing = _page(vault, target, "---\ntype: note\n---\n\nold words here\n")
    before = _snapshot(vault)
    assert _refused(srv.obsidian_update_note(target, append="more"))
    assert _refused(srv.obsidian_replace_text(target, "old words", "new words"))
    assert _refused(srv.obsidian_move_note("Sources/inbox/a.md", target))
    assert _refused(srv.obsidian_move_note(target, "Knowledge/moved.md"))
    assert _snapshot(vault) == before
    assert existing.read_bytes() == before[target]


def test_a_move_into_the_library_leaves_the_source(vault, monkeypatch):
    srv = _load(monkeypatch)
    before = _snapshot(vault)
    assert _refused(srv.obsidian_move_note("Sources/inbox/a.md", "Sources/Library/d/a.md"))
    assert (vault / "Sources" / "inbox" / "a.md").is_file()
    assert _snapshot(vault) == before


def test_writes_into_episodes_stay_refused(vault, monkeypatch):
    srv = _load(monkeypatch)
    out = json.loads(srv.obsidian_save_note("ep", "text", path="Sources/Episodes/e.md"))
    assert "error" in out
    assert not (vault / "Sources" / "Episodes").exists()


def test_capture_lands_in_the_inbox_with_one_log_line(vault, monkeypatch):
    srv = _load(monkeypatch)
    out = json.loads(srv.obsidian_capture("idea", tags=["x"]))
    assert "error" not in out, out
    saved = out["saved"]
    assert saved.startswith("Sources/inbox/")
    assert (vault / saved).is_file()
    assert "x" in (vault / saved).read_text(encoding="utf-8")
    lines = [ln for ln in (vault / "log.md").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert lines == [ln for ln in lines if saved in ln] and len(lines) == 1


def test_a_write_through_a_folder_link_is_refused(vault, monkeypatch, tmp_path):
    from _vault import link_dir

    srv = _load(monkeypatch)
    link_dir(vault / "Knowledge" / "Linked", vault / "Sources" / "inbox")
    out = json.loads(srv.obsidian_save_note("via", "body", path="Knowledge/Linked/via.md"))
    assert str(out.get("error", "")).startswith("refused"), out
    assert not (vault / "Sources" / "inbox" / "via.md").exists()


def test_the_log_line_is_guarded_too(vault, monkeypatch):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    calls = []
    real = vo._guard_check

    def spy(root, rel):
        calls.append(rel)
        return real(root, rel)

    monkeypatch.setattr(vo, "_guard_check", spy)
    out = json.loads(srv.obsidian_save_note("Kettle", "Boils.", path="Knowledge/Kettle.md"))
    assert "error" not in out, out
    assert "Knowledge/Kettle.md" in calls and "log.md" in calls


def test_without_the_guard_every_write_tool_refuses_and_reads_still_work(vault, monkeypatch):
    monkeypatch.setitem(sys.modules, "scripts.ingest.guard", None)  # the import now fails
    srv = _load(monkeypatch)
    assert srv.GUARD_ERROR
    before = _snapshot(vault)
    writes = [
        srv.obsidian_save_note("x", "body", path="Knowledge/x.md"),
        srv.obsidian_capture("an idea"),
        srv.obsidian_update_note("Knowledge/Tea.md", append="more"),
        srv.obsidian_replace_text("Knowledge/Tea.md", "Kettles", "Pots"),
        srv.obsidian_move_note("Knowledge/Tea.md", "Knowledge/Tea2.md"),
    ]
    assert all(_refused(w) for w in writes), writes
    assert all("writes are off" in json.loads(w)["error"] for w in writes), writes  # the server's own refusal
    assert _snapshot(vault) == before
    hits = json.loads(srv.obsidian_search("kettles"))["results"]
    assert "Knowledge/Tea.md" in [h["path"] for h in hits]
    read = json.loads(srv.obsidian_read_note("Knowledge/Tea.md"))
    assert "Kettles boil" in read["content"]


def test_the_server_stays_closed_when_the_guard_turns_up_after_its_start(vault, monkeypatch):
    # The server judged the guard once, at its start. A guard that imports later (the engine would
    # now find it) does not reopen writes: the server's own check refuses before the engine runs.
    monkeypatch.setitem(sys.modules, "scripts.ingest.guard", None)
    srv = _load(monkeypatch)
    monkeypatch.delitem(sys.modules, "scripts.ingest.guard")
    before = _snapshot(vault)
    out = json.loads(srv.obsidian_save_note("late", "body", path="Knowledge/late.md"))
    assert out == {"error": srv.GUARD_ERROR}
    assert _snapshot(vault) == before


def test_the_engine_alone_also_fails_closed(vault, monkeypatch):
    srv = _load(monkeypatch)
    monkeypatch.setitem(sys.modules, "scripts.ingest.guard", None)
    out = srv.vault_ops.save_note("x", "body", path="Knowledge/x.md")
    assert str(out.get("error", "")).startswith("refused")
    assert not (vault / "Knowledge" / "x.md").exists()


def test_a_plain_engine_import_finds_the_guard_and_writes(vault):
    # How the recall hook and scripts/vault_search.py load the engine: only its folder on sys.path.
    code = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); import vault_ops as vo;"
        "print(json.dumps(vo.save_note('Plain', 'From a plain import.', path='Knowledge/Plain.md')))"
    )
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_INDEX": "0", "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, "-c", code, str(MCP_DIR)], capture_output=True, text=True,
                          env=env, cwd=str(vault), timeout=120)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out.get("saved") == "Knowledge/Plain.md", out
    assert (vault / "Knowledge" / "Plain.md").is_file()


# ---- The guard's caller contract under a folder swapped for a link mid-write ----------

def _unlink_dir(link: Path) -> None:
    try:
        link.rmdir()  # a junction, or a folder symlink on Windows
    except OSError:
        link.unlink()  # a folder symlink on POSIX


def _race_at_create(monkeypatch, vo, folder: Path, to: Path, swap_back: bool) -> list:
    """Make `folder` a link to `to` just before the engine creates its temp file, as a process racing
    the write could, and with `swap_back` put the real folder back as soon as the file is made."""
    from _vault import link_dir

    real = vo.tempfile.mkstemp
    away = folder.with_name(folder.name + "-away")
    raced = []

    def racing(*args, **kwargs):
        if raced:
            return real(*args, **kwargs)
        folder.rename(away)
        raced.append(link_dir(folder, to))
        made = real(*args, **kwargs)
        if swap_back:
            _unlink_dir(folder)
            away.rename(folder)
        return made

    monkeypatch.setattr(vo.tempfile, "mkstemp", racing)
    return raced


def _files(root: Path) -> list:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


@pytest.mark.parametrize("swap_back", [False, True])
@pytest.mark.parametrize("where", ["outside", "library"])
def test_a_save_raced_by_a_link_leaves_nothing_where_the_link_led(vault, monkeypatch, tmp_path, where, swap_back):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    _page(vault, "Knowledge/R/kept.md", "---\ntype: note\n---\n\nkept\n")
    if where == "outside":
        led = tmp_path / "outside"
    else:
        led = vault / "Sources" / "Library" / "d" / "s"
    led.mkdir(parents=True)
    raced = _race_at_create(monkeypatch, vo, vault / "Knowledge" / "R", led, swap_back)
    out = json.loads(srv.obsidian_save_note("n9", "secret body", path="Knowledge/R/n9.md"))
    assert raced, "the race never ran"
    assert str(out.get("error", "")).startswith("refused"), out
    assert _files(led) == [], _files(led)
    real_folder = vault / "Knowledge" / ("R" if swap_back else "R-away")
    assert _files(real_folder) == ["kept.md"]


@pytest.mark.parametrize("swap_back", [False, True])
def test_an_edit_raced_by_a_link_changes_nothing_where_the_link_led(vault, monkeypatch, tmp_path, swap_back):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    note = "---\ntype: note\n---\n\nold words\n"
    _page(vault, "Knowledge/R/a.md", note)
    outside = tmp_path / "outside"
    _page(outside, "a.md", note)  # the same bytes, so the engine's "unchanged" check passes
    raced = _race_at_create(monkeypatch, vo, vault / "Knowledge" / "R", outside, swap_back)
    out = json.loads(srv.obsidian_replace_text("Knowledge/R/a.md", "old words", "new words"))
    assert raced, "the race never ran"
    assert str(out.get("error", "")).startswith("refused"), out
    assert _files(outside) == ["a.md"]
    assert (outside / "a.md").read_bytes() == note.encode("utf-8")
