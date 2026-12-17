"""An edit or a move never loses a change someone else made meanwhile."""

from __future__ import annotations

from datetime import date

from _vault import note


def _edit_after_first_read(vo, monkeypatch, path, extra):
    """Make the engine's first read of `path` be followed at once by another writer's edit."""
    real = vo._read_bytes
    state = {"done": False}

    def read(p):
        data = real(p)
        if not state["done"] and str(p) == str(path):
            state["done"] = True
            path.write_bytes(path.read_bytes() + extra)
        return data

    monkeypatch.setattr(vo, "_read_bytes", read)


def test_update_after_another_process_changed_the_note_is_refused(engine, monkeypatch):
    vo, v = engine
    p = note(v, "Knowledge/A.md", "first")
    _edit_after_first_read(vo, monkeypatch, p, b"their edit\n")
    out = vo.update_note("Knowledge/A.md", append="mine")
    assert "error" in out and "changed" in out["error"]
    text = p.read_text(encoding="utf-8")
    assert text.endswith("first\ntheir edit\n") and "mine" not in text


def test_replace_after_another_process_changed_the_note_is_refused(engine, monkeypatch):
    vo, v = engine
    p = note(v, "Knowledge/A.md", "alpha beta")
    _edit_after_first_read(vo, monkeypatch, p, b"their edit\n")
    assert "error" in vo.replace_text("Knowledge/A.md", "alpha", "gamma")
    assert p.read_text(encoding="utf-8").endswith("alpha beta\ntheir edit\n")


def test_move_onto_an_existing_file_is_refused(engine):
    vo, v = engine
    src = note(v, "Sources/inbox/a.md", "source")
    dst = note(v, "Knowledge/a.md", "already here")
    before = (src.read_bytes(), dst.read_bytes())
    out = vo.move_note("Sources/inbox/a.md", "Knowledge/a.md")
    assert "error" in out
    assert (src.read_bytes(), dst.read_bytes()) == before


def test_source_edited_mid_move_keeps_the_edit_in_the_source(engine, monkeypatch):
    vo, v = engine
    src = note(v, "Sources/inbox/a.md", "source")
    _edit_after_first_read(vo, monkeypatch, src, b"late edit\n")
    out = vo.move_note("Sources/inbox/a.md", "Knowledge/New/a.md")
    assert "error" in out and "changed" in out["error"]
    assert src.read_text(encoding="utf-8").endswith("source\nlate edit\n")
    assert not (v / "Knowledge" / "New").exists(), "the move removes the folder it created"
    assert [p.name for p in src.parent.iterdir()] == ["a.md"]


def test_destination_appearing_mid_move_is_kept(engine, monkeypatch):
    vo, v = engine
    src = note(v, "Sources/inbox/a.md", "source")
    dst = v / "Knowledge" / "a.md"
    real = vo._read_bytes

    def read(p):
        data = real(p)
        if str(p) == str(src) and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text("theirs", encoding="utf-8")
        return data

    monkeypatch.setattr(vo, "_read_bytes", read)
    assert "error" in vo.move_note("Sources/inbox/a.md", "Knowledge/a.md")
    assert dst.read_text(encoding="utf-8") == "theirs"
    assert src.read_text(encoding="utf-8").endswith("source\n")


def test_a_clean_move(engine):
    vo, v = engine
    src = note(v, "Sources/inbox/a.md", "source")
    data = src.read_bytes()
    out = vo.move_note("Sources/inbox/a.md", "Knowledge/Deep/a.md")
    assert out["moved"] == "Knowledge/Deep/a.md" and out["from"] == "Sources/inbox/a.md"
    assert not src.exists() and (v / "Knowledge/Deep/a.md").read_bytes() == data
    assert [p.name for p in src.parent.iterdir()] == []


def test_same_day_title_clash_is_refused(engine):
    vo, v = engine
    first = vo.save_note("Harbour permit", "one")
    assert first["saved"] == f"Sources/inbox/{date.today().isoformat()} - Harbour permit.md"
    second = vo.save_note("Harbour permit", "two")
    assert "error" in second
    assert (v / first["saved"]).read_text(encoding="utf-8").rstrip().endswith("one")


def test_save_never_overwrites_a_given_path(engine):
    vo, v = engine
    p = note(v, "Knowledge/A.md", "mine")
    before = p.read_bytes()
    assert "error" in vo.save_note("A", "new", path="Knowledge/A.md")
    assert p.read_bytes() == before


def test_captures_with_the_same_words_both_land(engine):
    vo, v = engine
    a = vo.capture_idea("try the blue die on the crimp tool")
    b = vo.capture_idea("try the blue die on the crimp tool")
    assert a["saved"] != b["saved"]
    assert "type: idea" in (v / b["saved"]).read_text(encoding="utf-8")
