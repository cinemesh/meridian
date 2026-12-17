"""Paths are vault-relative, and writes stay out of protected places.

Every refusal is {"error": ...} and leaves the disk as it was.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from _vault import link_dir, note


def _files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


BAD_WRITES = ["../x.md", "C:/x.md", "c:\\x.md", "/x.md", ".git/x", ".git/x.md", "Sources/Library/a.md",
              "sources/library/a.md", "raw/a.md", ".claude-runs/a.md", "Knowledge/../../x.md",
              ".obsidian/x.md", "Sources/Episodes/x.md", "Knowledge/notes.txt",
              # Windows-reserved characters: ':' names a stream, the rest are not file names
              "Knowledge/x.md:ads.md", "Know:ledge/x.md", "Knowledge/a<b.md", "Knowledge/a>b.md",
              'Knowledge/a"b.md', "Knowledge/a|b.md", "Knowledge/a?b.md", "Knowledge/a*b.md"]


@pytest.mark.parametrize("rel", BAD_WRITES)
def test_save_to_a_bad_path_is_refused_and_writes_nothing(engine, tmp_path, rel):
    vo, v = engine
    before = _files(tmp_path)
    out = vo.save_note("Title", "body", path=rel)
    assert set(out) == {"error"}, out
    assert _files(tmp_path) == before


@pytest.mark.parametrize("rel", ["../x.md", "C:/x.md", ".git/x.md", "Sources/Library/a.md"])
def test_every_edit_refuses_a_bad_path(engine, rel):
    vo, v = engine
    note(v, "Knowledge/ok.md", "fine")
    assert "error" in vo.update_note(rel, append="x")
    assert "error" in vo.replace_text(rel, "a", "b")
    assert "error" in vo.move_note(rel, "Knowledge/moved.md")
    assert "error" in vo.move_note("Knowledge/ok.md", rel)
    assert (v / "Knowledge/ok.md").exists()


def test_existing_library_note_is_not_edited(engine):
    vo, v = engine
    p = note(v, "Sources/Library/d/s/source.md", "verbatim source text")
    before = p.read_bytes()
    assert "error" in vo.update_note("Sources/Library/d/s/source.md", append="note")
    assert "error" in vo.replace_text("Sources/Library/d/s/source.md", "verbatim", "edited")
    assert p.read_bytes() == before


def test_reads_refuse_paths_outside_the_vault(engine, tmp_path):
    vo, v = engine
    (tmp_path / "secret.md").write_text("secret", encoding="utf-8")
    assert "error" in vo.read_note("../secret.md")
    assert "error" in vo.read_note(str(tmp_path / "secret.md"))
    assert "error" in vo.validate_note("../secret.md")


def test_a_link_out_of_the_vault_is_refused(engine, tmp_path):
    vo, v = engine
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.md").write_text("outside", encoding="utf-8")
    link_dir(v / "link", outside)
    assert "error" in vo.read_note("link/x.md")
    assert "error" in vo.save_note("T", "b", path="link/new.md")
    assert not (outside / "new.md").exists()


def test_errors_are_returned_not_raised_when_no_vault(monkeypatch):
    import vault_ops

    monkeypatch.delenv("MERIDIAN_MEM_VAULT_PATH", raising=False)
    for call in (lambda: vault_ops.save_note("t", "b"), lambda: vault_ops.capture_idea("x"),
                 lambda: vault_ops.update_note("a.md", append="x"), lambda: vault_ops.read_note("a.md"),
                 lambda: vault_ops.replace_text("a.md", "a", "b"), lambda: vault_ops.move_note("a.md", "b.md"),
                 lambda: vault_ops.validate_note("a.md"), lambda: vault_ops.backlinks("a"),
                 vault_ops.vault_health):
        assert set(call()) == {"error"}


def test_a_write_through_a_link_into_the_library_is_refused(engine):
    vo, v = engine
    library = v / "Sources" / "Library"
    library.mkdir(parents=True)
    link_dir(v / "Knowledge" / "lib", library)
    out = vo.save_note("T", "b", path="Knowledge/lib/new.md")
    assert set(out) == {"error"}, out
    assert list(library.iterdir()) == []


@pytest.mark.parametrize("rel", ["", "  "])
def test_an_empty_path_means_the_inbox(engine, rel):
    """MCP clients send "" for an omitted optional string."""
    vo, v = engine
    out = vo.save_note("Kestrel", "body", path=rel)
    assert out["saved"].startswith("Sources/inbox/"), out
    assert (v / out["saved"]).is_file()


def test_a_junction_out_of_the_vault_does_not_vouch_for_a_link(engine, tmp_path):
    """validate looks for linked files inside the vault only."""
    vo, v = engine
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "secret-name.pdf").write_bytes(b"%PDF-1.4")
    link_dir(v / "Knowledge" / "ext", outside, "junction")
    note(v, "Knowledge/A.md", "see [[secret-name.pdf]]")
    assert vo.validate_note("Knowledge/A.md")["issues"] == ["unresolved link [[secret-name.pdf]]"]


@pytest.mark.skipif(os.name != "nt", reason="the extended path form is Windows only")
def test_an_extended_form_from_resolve_still_counts_as_inside(engine, monkeypatch):
    """Windows' resolve can return \\\\?\\C:\\... while another writer creates a folder on the way."""
    vo, v = engine
    plain = Path.resolve

    def extended(self, strict=False):
        real = plain(self, strict)
        return Path("\\\\?\\" + str(real)) if real.name == "x.md" else real

    monkeypatch.setattr(Path, "resolve", extended)
    assert vo._real_rel(v, v / "Knowledge" / "x.md") == "Knowledge/x.md"
    out = vo.save_note("X", "body", path="Knowledge/x.md")
    assert out.get("saved") == "Knowledge/x.md", out
