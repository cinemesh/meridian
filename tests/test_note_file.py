"""Byte-exact reads and atomic writes (scripts/note_file.py and the engine's copy)."""

from __future__ import annotations

import importlib
import stat
from pathlib import Path

import pytest
from _vault import note

note_file = importlib.import_module("note_file")  # scripts/ is on sys.path once _vault is imported


def _temps(folder: Path):
    return [p.name for p in folder.iterdir() if p.name.endswith(".tmp")]


def test_load_note_keeps_bom_and_crlf(tmp_path):
    p = tmp_path / "n.md"
    p.write_bytes(b"\xef\xbb\xbf---\r\ntype: x\r\n---\r\nbody\r\n")
    assert note_file.load_note(p) == "\ufeff---\r\ntype: x\r\n---\r\nbody\r\n"
    note_file.store_note(p, note_file.load_note(p))
    assert p.read_bytes() == b"\xef\xbb\xbf---\r\ntype: x\r\n---\r\nbody\r\n"


def test_load_note_is_none_for_missing_or_not_utf8(tmp_path):
    assert note_file.load_note(tmp_path / "missing.md") is None
    (tmp_path / "latin.md").write_bytes(b"caf\xe9")
    assert note_file.load_note(tmp_path / "latin.md") is None


def test_a_failing_rename_leaves_the_original(tmp_path, monkeypatch):
    p = tmp_path / "n.md"
    p.write_bytes(b"original\r\nbytes\n")
    p.chmod(stat.S_IREAD | stat.S_IWRITE)
    mode = stat.S_IMODE(p.stat().st_mode)

    def boom(self, target):
        raise OSError("rename failed")

    monkeypatch.setattr(Path, "replace", boom)
    with pytest.raises(OSError):
        note_file.store_note(p, "new text")
    monkeypatch.undo()
    assert p.read_bytes() == b"original\r\nbytes\n"
    assert stat.S_IMODE(p.stat().st_mode) == mode
    assert _temps(tmp_path) == []


def test_store_note_keeps_the_mode(tmp_path):
    p = tmp_path / "n.md"
    p.write_text("x", encoding="utf-8")
    p.chmod(stat.S_IREAD | stat.S_IWRITE)
    before = stat.S_IMODE(p.stat().st_mode)
    note_file.store_note(p, "y")
    assert stat.S_IMODE(p.stat().st_mode) == before
    assert p.read_text(encoding="utf-8") == "y"


def test_store_note_refuses_when_the_note_is_not_what_it_was(tmp_path):
    p = tmp_path / "n.md"
    p.write_text("one", encoding="utf-8")
    note_file.store_note(p, "two", "one")
    assert p.read_text(encoding="utf-8") == "two"
    with pytest.raises(note_file.NoteChanged):
        note_file.store_note(p, "three", "one")
    assert p.read_text(encoding="utf-8") == "two"
    with pytest.raises(note_file.NoteChanged):
        note_file.store_note(tmp_path / "new.md", "x", "something")
    note_file.store_note(tmp_path / "new.md", "x", None)
    assert (tmp_path / "new.md").read_text(encoding="utf-8") == "x"
    assert _temps(tmp_path) == []


def test_engine_rename_failure_keeps_the_note_whole(engine, monkeypatch):
    vo, v = engine
    p = note(v, "Knowledge/A.md", "keep me")
    before = p.read_bytes()

    def boom(self, target):
        raise OSError("rename failed")

    monkeypatch.setattr(Path, "replace", boom)
    out = vo.update_note("Knowledge/A.md", append="more")
    monkeypatch.undo()
    assert "error" in out
    assert p.read_bytes() == before
    assert _temps(p.parent) == []


def test_read_note_strips_a_bom_and_pages(engine):
    vo, v = engine
    p = v / "Knowledge" / "A.md"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"\xef\xbb\xbfabcdefghij")
    first = vo.read_note("Knowledge/A.md", limit=4)
    assert first["content"] == "abcd" and first["truncated"] and first["next_offset"] == 4
    rest = vo.read_note("Knowledge/A.md", offset=4)
    assert rest["content"] == "efghij" and rest["next_offset"] is None and not rest["truncated"]


def test_update_keeps_crlf_bom_and_unrelated_bytes(engine):
    vo, v = engine
    p = v / "Knowledge" / "A.md"
    p.parent.mkdir(parents=True)
    original = b"\xef\xbb\xbf---\r\ntype: concept\r\ntags: [a, b]\r\n---\r\n\r\nLine one.  \r\nLine two.\r\n"
    p.write_bytes(original)
    out = vo.update_note("Knowledge/A.md", append="Added.", set_fields={"owner": "alex"})
    assert "error" not in out, out
    data = p.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf---\r\ntype: concept\r\ntags: [a, b]\r\n")
    assert b"owner: alex\r\n" in data and b"updated: " in data
    assert b"\r\nLine one.  \r\nLine two.\r\n\r\nAdded.\r\n" in data
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_update_appends_under_a_heading_and_never_touches_lists(engine):
    vo, v = engine
    p = note(v, "Knowledge/A.md", "## Facts\n\n- one\n\n## Later\n\ntext", tags="[x]")
    assert "error" in vo.update_note("Knowledge/A.md", set_fields={"tags": "y"})
    out = vo.update_note("Knowledge/A.md", append="- two", heading="Facts", set_fields={"status": "done"})
    assert out["faded"]
    text = p.read_text(encoding="utf-8")
    assert "- one\n\n- two\n\n## Later" in text
    assert "tags: [x]" in text and "status: done" in text
    assert "error" in vo.update_note("Knowledge/missing.md", append="x")


def test_replace_text_needs_exactly_one_match(engine):
    vo, v = engine
    p = note(v, "Knowledge/A.md", "red fox, red fox, blue jay")
    before = p.read_bytes()
    assert "error" in vo.replace_text("Knowledge/A.md", "green", "x")
    assert "error" in vo.replace_text("Knowledge/A.md", "red fox", "x")
    assert p.read_bytes() == before
    out = vo.replace_text("Knowledge/A.md", "blue jay", "grey owl")
    assert "error" not in out
    assert p.read_text(encoding="utf-8").endswith("red fox, red fox, grey owl\n")
