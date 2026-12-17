"""The server's tool list, its JSON answers, path refusals, scoped and tag-filtered search,
and folder hits with the index on and off."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MCP_DIR = ROOT / "integrations" / "obsidian-mcp-server"
SERVER = MCP_DIR / "server.py"
_FRESH = ("server", "vault_ops", "vault_nav", "meridian_index", "meridian_embed")

KEPT = ["obsidian_search", "obsidian_read_note", "obsidian_save_note", "obsidian_capture",
        "obsidian_update_note", "obsidian_replace_text", "obsidian_move_note", "obsidian_validate_note",
        "obsidian_backlinks", "obsidian_vault_health", "obsidian_list_skills", "obsidian_get_skill"]
NEW = ["brain_ls", "brain_tree", "brain_overview", "ingest_plan", "ingest_apply", "ingest_status"]


def _load(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.syspath_prepend(str(MCP_DIR))
    for name in _FRESH:
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("server")


def _page(vault: Path, rel: str, front: str, body: str) -> None:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{front}\n---\n\n{body}\n", encoding="utf-8")


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    root.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(root))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    _page(root, "Projects/Lantern.md", "type: project\nstatus: active", "Lantern rebuild of the quarry pump.")
    _page(root, "Projects/Quarry old.md", "type: project\nstatus: parked", "The quarry pump plan, parked.")
    _page(root, "Knowledge/Pumps.md", "type: concept\ntags: [a, b]", "How a quarry pump moves water uphill.")
    _page(root, "Knowledge/Valves.md", "type: concept\ntags: [c]", "Check valves on the quarry pump line.")
    return root


def _paths(raw: str) -> list:
    out = json.loads(raw)
    assert "error" not in out, out
    return [h["path"] for h in out["results"]]


def test_the_tool_list_is_the_twelve_and_the_new_ones(monkeypatch, vault):
    srv = _load(monkeypatch)
    tools = asyncio.run(srv.mcp.list_tools())
    assert sorted(t.name for t in tools) == sorted(KEPT + NEW)


def test_kept_tools_keep_their_parameters_and_defaults(monkeypatch, vault):
    import inspect

    srv = _load(monkeypatch)
    sig = {n: inspect.signature(getattr(srv, n)).parameters for n in KEPT + NEW}
    assert sig["obsidian_search"]["limit"].default == 6
    assert sig["obsidian_read_note"]["offset"].default == 0 and sig["obsidian_read_note"]["limit"].default == 20000
    save = sig["obsidian_save_note"]
    assert [save[k].default for k in ("type", "tags", "path", "summary")] == ["note", None, None, None]
    assert list(sig["obsidian_update_note"]) == ["path", "append", "heading", "set_fields"]
    assert list(sig["obsidian_move_note"]) == ["source", "destination"]
    assert sig["brain_ls"]["limit"].default == 200 and sig["brain_ls"]["path"].default == ""
    assert sig["brain_tree"]["depth"].default == 3 and sig["brain_tree"]["limit"].default == 200


def test_every_tool_answers_with_a_json_string(monkeypatch, vault):
    srv = _load(monkeypatch)
    answers = [
        srv.obsidian_search("quarry pump"), srv.obsidian_read_note("Knowledge/Pumps.md"),
        srv.obsidian_validate_note("Knowledge/Pumps.md"), srv.obsidian_backlinks("Pumps"),
        srv.obsidian_vault_health(), srv.obsidian_list_skills(), srv.obsidian_get_skill("no-such-skill"),
        srv.brain_ls(), srv.brain_tree(), srv.brain_overview("Knowledge"),
    ]
    for raw in answers:
        assert isinstance(raw, str)
        json.loads(raw)


def test_a_missing_vault_is_an_error_not_an_exception(monkeypatch, tmp_path):
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(tmp_path / "gone"))
    srv = _load(monkeypatch)
    for raw in (srv.obsidian_search("x"), srv.obsidian_read_note("a.md"), srv.brain_ls(),
                srv.obsidian_save_note("t", "b"), srv.obsidian_vault_health()):
        assert "error" in json.loads(raw)


@pytest.mark.parametrize("bad", ["../outside.md", "Knowledge/../../outside.md", "C:/Windows/win.ini",
                                 "/etc/passwd", "Knowledge/a\x00.md"])
def test_bad_paths_are_errors(monkeypatch, vault, bad):
    srv = _load(monkeypatch)
    for raw in (srv.obsidian_read_note(bad), srv.obsidian_update_note(bad, append="x"),
                srv.obsidian_save_note("t", "b", path=bad), srv.obsidian_move_note("Knowledge/Pumps.md", bad),
                srv.obsidian_validate_note(bad), srv.brain_ls(bad), srv.brain_tree(bad), srv.brain_overview(bad)):
        assert "error" in json.loads(raw), raw
    assert (vault / "Knowledge" / "Pumps.md").is_file()


def test_a_link_out_of_the_vault_is_an_error(monkeypatch, vault, tmp_path):
    from _vault import link_dir

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("---\ntype: note\n---\n\nquarry secret\n", encoding="utf-8")
    link_dir(vault / "Knowledge" / "Out", outside)
    srv = _load(monkeypatch)
    for raw in (srv.obsidian_read_note("Knowledge/Out/secret.md"), srv.brain_ls("Knowledge/Out"),
                srv.brain_overview("Knowledge/Out"), srv.brain_tree("Knowledge/Out"),
                srv.obsidian_save_note("t", "b", path="Knowledge/Out/new.md")):
        assert "error" in json.loads(raw), raw
    assert not (outside / "new.md").exists()
    assert "Knowledge/Out/secret.md" not in _paths(srv.obsidian_search("quarry secret"))


@pytest.mark.parametrize("index", ["0", "1"])
def test_scope_keeps_hits_under_the_named_folders(monkeypatch, vault, index):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
    srv = _load(monkeypatch)
    every = _paths(srv.obsidian_search("quarry pump", limit=10))
    assert any(p.startswith("Knowledge/") for p in every) and any(p.startswith("Projects/") for p in every)
    scoped = _paths(srv.obsidian_search("quarry pump", limit=10, scope=["Projects"]))
    assert scoped and all(p.startswith("Projects/") for p in scoped)
    assert _paths(srv.obsidian_search("quarry pump", limit=10, scope=["projects\\"])) == scoped


@pytest.mark.parametrize("index", ["0", "1"])
def test_filters_apply_before_the_limit(monkeypatch, vault, index):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
    for n in range(8):
        _page(vault, f"Knowledge/Extra {n}.md", "type: concept", "quarry pump quarry pump quarry pump")
    srv = _load(monkeypatch)
    assert _paths(srv.obsidian_search("quarry pump", limit=1, scope=["Projects"]))


@pytest.mark.parametrize("bad", [["../x"], ["C:/x"], ["/x"], ["Projects/../.."]])
def test_scope_outside_the_vault_is_an_error(monkeypatch, vault, bad):
    srv = _load(monkeypatch)
    assert "error" in json.loads(srv.obsidian_search("quarry", scope=bad))


@pytest.mark.parametrize("index", ["0", "1"])
def test_tag_filters_match_scalars_list_members_and_bare_keys(monkeypatch, vault, index):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
    srv = _load(monkeypatch)
    assert _paths(srv.obsidian_search("quarry pump", limit=10, tags=["status=active"])) == ["Projects/Lantern.md"]
    assert _paths(srv.obsidian_search("quarry pump", limit=10, tags=["tags=b"])) == ["Knowledge/Pumps.md"]
    both = _paths(srv.obsidian_search("quarry pump", limit=10, tags=["status"]))
    assert sorted(both) == ["Projects/Lantern.md", "Projects/Quarry old.md"]
    assert _paths(srv.obsidian_search("quarry pump", limit=10, tags=["status=active", "type=concept"])) == []


@pytest.mark.parametrize("index", ["0", "1"])
def test_a_folder_note_abstract_gives_a_folder_hit(monkeypatch, vault, index):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
    _page(vault, "Knowledge/Color/Color.md",
          'type: folder\nabstract: "Hues, palettes and pigment mixing for the studio"',
          "## Map\n\n- [[Knowledge/Color/Ochre|Ochre]]")
    _page(vault, "Knowledge/Color/Ochre.md", "type: concept", "An earth tone.")
    srv = _load(monkeypatch)
    out = json.loads(srv.obsidian_search("pigment palettes", limit=6))
    assert "error" not in out, out
    folders = [h for h in out["results"] if h.get("kind") == "folder"]
    assert folders and folders[0]["path"] == "Knowledge/Color/Color.md"
    assert len(out["results"]) <= 6


def _color_folder(vault: Path) -> None:
    # The abstract and the body both carry the query word, so the note record and the folder record match.
    _page(vault, "Knowledge/Color/Color.md", 'type: folder\nabstract: "Pigment mixing for the studio"',
          "## Map\n\nPigment notes live here: pigment grinding, pigment binders.")


@pytest.mark.parametrize("index", ["0", "1"])
def test_a_folder_note_comes_back_once(monkeypatch, vault, index):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
    _color_folder(vault)
    srv = _load(monkeypatch)
    out = json.loads(srv.obsidian_search("pigment", limit=10))
    assert "error" not in out, out
    paths = [h["path"] for h in out["results"]]
    assert paths.count("Knowledge/Color/Color.md") == 1, out["results"]
    engine = sys.modules["vault_ops"].search("pigment", limit=10)
    assert [h["path"] for h in engine].count("Knowledge/Color/Color.md") == 1


def test_folder_records_count_once_in_the_recall_stats(monkeypatch, vault):
    import math

    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    _color_folder(vault)
    _load(monkeypatch)
    ci = importlib.import_module("meridian_index")
    stats: dict = {}
    ci.search(vault, "pigment", limit=6, semantic=False, stats=stats)
    assert stats["N"] == 5  # five notes; the folder record is not a sixth document
    assert list(stats["matched"]) == ["Knowledge/Color/Color.md"]
    if ci.vo._SEARCH_IDF:
        [(term, idf)] = stats["idf"].items()
        assert idf == pytest.approx(math.log(1.0 + (5 - 1 + 0.5) / (1 + 0.5))), term


def test_the_server_never_defers_its_annotations():
    text = SERVER.read_text(encoding="utf-8")
    assert "from __future__ import annotations" not in text
