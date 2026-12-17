"""brain_ls, brain_tree and brain_overview walk the folder tree without writing, skip what
search skips, and show Sources/Episodes as a count only."""

from __future__ import annotations

import importlib
import json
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


def _page(vault: Path, rel: str, front: str = "type: concept", body: str = "text") -> None:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{front}\n---\n\n{body}\n", encoding="utf-8")


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    root.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(root))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    _page(root, "Knowledge/Zebra note.md", 'type: concept\nsummary: "Stripes and grazing"')
    _page(root, "Knowledge/apple.md", "type: concept")
    _page(root, "Knowledge/Color/Color.md", 'type: folder\nabstract: "Hues and pigments"',
          "## For future agent\n\nOrientation.\n\n## Map\n\n- [[Knowledge/Color/Ochre|Ochre]] earth tone\n\n## Later\n\nx")
    _page(root, "Knowledge/Color/Ochre.md")
    _page(root, "Knowledge/Birds/Wren.md")
    (root / "Knowledge" / "Empty").mkdir()
    for skipped in (".obsidian", "_trash", "node_modules", ".claude-runs", "Templates"):
        _page(root, f"Knowledge/{skipped}/hidden.md")
    _page(root, "Sources/Episodes/2026-12-01-aaaa1111.md", "type: episode", "word for word")
    _page(root, "Sources/Episodes/2026-12-02-bbbb2222.md", "type: episode", "word for word")
    _page(root, "Sources/inbox/drop.md")
    return root


def _json(raw: str) -> dict:
    out = json.loads(raw)
    assert "error" not in out, out
    return out


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.stat().st_mtime_ns for p in root.rglob("*")}


def test_ls_lists_folders_first_then_notes_with_summaries(monkeypatch, vault):
    srv = _load(monkeypatch)
    out = _json(srv.brain_ls("Knowledge"))
    entries = out["entries"]
    assert [(e["kind"], e["name"]) for e in entries] == [
        ("folder", "Birds"), ("folder", "Color"), ("folder", "Empty"), ("note", "apple"), ("note", "Zebra note")]
    by = {e["name"]: e for e in entries}
    assert by["Color"]["summary"] == "Hues and pigments" and by["Color"]["notes"] == 2
    assert by["Birds"]["summary"] == "" and by["Birds"]["notes"] == 1 and by["Empty"]["notes"] == 0
    assert by["Zebra note"]["summary"] == "Stripes and grazing" and by["apple"]["summary"] == ""
    assert by["Zebra note"]["path"] == "Knowledge/Zebra note.md" and by["Color"]["path"] == "Knowledge/Color"
    assert out["truncated"] is False


def test_ls_skips_what_search_skips(monkeypatch, vault):
    srv = _load(monkeypatch)
    names = [e["name"] for e in _json(srv.brain_ls("Knowledge"))["entries"]]
    for skipped in (".obsidian", "_trash", "node_modules", ".claude-runs", "Templates"):
        assert skipped not in names
    assert "error" in json.loads(srv.brain_ls("Knowledge/.obsidian"))


def test_ls_cuts_at_the_limit(monkeypatch, vault):
    srv = _load(monkeypatch)
    out = _json(srv.brain_ls("Knowledge", limit=2))
    assert [e["name"] for e in out["entries"]] == ["Birds", "Color"] and out["truncated"] is True


def test_ls_root_shows_episodes_as_a_folder_with_a_count(monkeypatch, vault):
    srv = _load(monkeypatch)
    sources = {e["name"]: e for e in _json(srv.brain_ls("Sources"))["entries"]}
    assert sources["Episodes"]["notes"] == 2


def test_ls_inside_episodes_gives_a_count_and_no_names(monkeypatch, vault):
    srv = _load(monkeypatch)
    for path in ("Sources/Episodes", "sources/episodes/"):
        raw = srv.brain_ls(path)
        out = _json(raw)
        assert out["count"] == 2 and out["entries"] == []
        assert "aaaa1111" not in raw and "bbbb2222" not in raw


def test_tree_and_overview_never_name_an_episode(monkeypatch, vault):
    srv = _load(monkeypatch)
    for raw in (srv.brain_tree(), srv.brain_tree("Sources"), srv.brain_overview("Sources/Episodes")):
        assert "aaaa1111" not in raw and "bbbb2222" not in raw, raw


def test_tree_clamps_depth_to_three(monkeypatch, vault):
    _page(vault, "Knowledge/A/B/C/D/deep.md")
    srv = _load(monkeypatch)
    out = _json(srv.brain_tree(depth=9))
    assert out["depth"] == 3
    assert max(n["depth"] for n in out["nodes"]) == 3
    assert not any(n["path"].startswith("Knowledge/A/B/C/") for n in out["nodes"])


def test_tree_stops_at_the_limit(monkeypatch, tmp_path):
    root = tmp_path / "flat"
    root.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(root))
    for n in range(4):
        for m in range(4):
            _page(root, f"F{n}/note {m}.md")
    srv = _load(monkeypatch)
    every = _json(srv.brain_tree())
    assert len(every["nodes"]) == 20 and every["truncated"] is False
    out = _json(srv.brain_tree(limit=5))
    assert len(out["nodes"]) == 5 and out["truncated"] is True
    assert [n["kind"] for n in out["nodes"][:4]] == ["folder"] * 4  # breadth first


def test_overview_reads_the_folder_note(monkeypatch, vault):
    srv = _load(monkeypatch)
    out = _json(srv.brain_overview("Knowledge/Color"))
    assert out["folder_note"] == "Knowledge/Color/Color.md"
    assert out["abstract"] == "Hues and pigments"
    assert "Ochre" in out["map"] and "Later" not in out["map"] and "Orientation" not in out["map"]


def test_overview_without_a_folder_note_generates_the_map(monkeypatch, vault):
    srv = _load(monkeypatch)
    out = _json(srv.brain_overview("Knowledge"))
    assert out["folder_note"] is None and out["abstract"] == ""
    names = [e["name"] for e in _json(srv.brain_ls("Knowledge"))["entries"]]
    lines = [ln for ln in out["map"].splitlines() if ln.strip()]
    assert len(lines) == len(names)
    assert all(name in line for name, line in zip(names, lines))
    assert "Hues and pigments" in out["map"]


def test_listing_calls_write_nothing(monkeypatch, vault):
    srv = _load(monkeypatch)
    before = _snapshot(vault)
    for raw in (srv.brain_ls(), srv.brain_ls("Knowledge"), srv.brain_tree(),
                srv.brain_overview("Knowledge/Color"), srv.brain_overview("Knowledge")):
        assert "error" not in json.loads(raw)
    assert _snapshot(vault) == before


@pytest.mark.parametrize("bad", ["..", "Knowledge/../..", "C:/", "/", "a\x00b", "Knowledge/Nope", "Knowledge/apple.md"])
def test_bad_listing_paths_are_errors(monkeypatch, vault, bad):
    srv = _load(monkeypatch)
    for raw in (srv.brain_ls(bad), srv.brain_tree(bad), srv.brain_overview(bad)):
        assert "error" in json.loads(raw), (bad, raw)


# ---- edges ------------------------------------------------------------------------------

def test_overview_inside_episodes_reads_no_folder_note(monkeypatch, vault):
    # Capture writes Episodes flat, but a folder note placed inside one must not be read out either.
    _page(vault, "Sources/Episodes/2026/2026.md", 'type: folder\nabstract: "Secret abstract"',
          "## Map\n\n- secret map line")
    _page(vault, "Sources/Episodes/Episodes.md", 'type: folder\nabstract: "Secret root abstract"', "## Map\n\n- x")
    srv = _load(monkeypatch)
    for path in ("Sources/Episodes", "Sources/Episodes/2026"):
        raw = srv.brain_overview(path)
        out = _json(raw)
        assert out["episodes"] is True and isinstance(out["count"], int)
        assert out["folder_note"] is None and out["abstract"] == "" and out["map"] == ""
        assert "Secret" not in raw and "secret" not in raw and "2026.md" not in raw, raw
    raw = srv.brain_ls("Sources")
    episodes = {e["name"]: e for e in _json(raw)["entries"]}["Episodes"]
    assert episodes["summary"] == "" and "Secret" not in raw


def test_a_stray_episode_copy_is_not_listed(monkeypatch, vault):
    # Search leaves out a note whose own frontmatter says type: episode wherever it sits; so do listings.
    _page(vault, "Knowledge/stray-episode-copy.md", "type: episode", "word for word")
    _page(vault, "Knowledge/Birds/Stray Too.md", "type: Episode", "word for word")
    srv = _load(monkeypatch)
    raws = [srv.brain_ls("Knowledge"), srv.brain_ls("Knowledge/Birds"), srv.brain_tree(),
            srv.brain_overview("Knowledge"), srv.brain_overview("Knowledge/Birds")]
    for raw in raws:
        assert "stray-episode-copy" not in raw and "Stray Too" not in raw, raw
    root = {e["name"]: e for e in _json(srv.brain_ls())["entries"]}
    assert root["Knowledge"]["notes"] == 5
    assert {e["name"]: e for e in _json(srv.brain_ls("Knowledge"))["entries"]}["Birds"]["notes"] == 1
    assert _json(srv.brain_ls("Sources/Episodes"))["count"] == 2  # Episodes themselves are still counted


def test_listings_never_follow_a_folder_link(monkeypatch, vault, tmp_path):
    from _vault import link_dir

    outside = tmp_path / "outside"
    _page(outside, "far-secret.md", "type: concept", "far away")
    _page(outside, "Deeper/far-deeper.md", "type: concept", "farther")
    link_dir(vault / "Knowledge" / "Birds" / "Out", outside)
    link_dir(vault / "Knowledge" / "Birds" / "Eps", vault / "Sources" / "Episodes")
    srv = _load(monkeypatch)
    raws = [srv.brain_ls("Knowledge/Birds"), srv.brain_ls("Knowledge"), srv.brain_ls(),
            srv.brain_tree(), srv.brain_tree("Knowledge"), srv.brain_tree("Knowledge/Birds"),
            srv.brain_overview("Knowledge/Birds"), srv.brain_overview("Knowledge")]
    for raw in raws:
        assert "error" not in json.loads(raw), raw
        for name in ("far-secret", "far-deeper", "Deeper", "aaaa1111", "bbbb2222", "Birds/Out", "Birds/Eps"):
            assert name not in raw, (name, raw)
    birds = _json(srv.brain_ls("Knowledge/Birds"))
    assert [e["name"] for e in birds["entries"]] == ["Wren"]
    assert {e["name"]: e for e in _json(srv.brain_ls("Knowledge"))["entries"]}["Birds"]["notes"] == 1
