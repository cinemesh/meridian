"""The per-file scan cache never serves a stale view of the vault."""

from __future__ import annotations

from _vault import note, paths


def test_edit_add_and_delete_are_each_seen_by_the_next_search(engine):
    vo, v = engine
    a = note(v, "Knowledge/A.md", "the otter count is low")
    assert paths(vo.search("otter")) == ["Knowledge/A.md"]

    a.write_text("---\ntype: concept\n---\n\nthe badger count is low, longer now\n", encoding="utf-8")
    assert vo.search("otter") == []
    assert paths(vo.search("badger")) == ["Knowledge/A.md"]

    note(v, "Knowledge/B.md", "a second badger note")
    assert sorted(paths(vo.search("badger"))) == ["Knowledge/A.md", "Knowledge/B.md"]

    a.unlink()
    assert paths(vo.search("badger")) == ["Knowledge/B.md"]


def test_same_size_edit_with_a_new_mtime_is_seen(engine):
    vo, v = engine
    a = note(v, "Knowledge/A.md", "alpha", mtime=1_700_000_000)
    assert paths(vo.search("alpha")) == ["Knowledge/A.md"]
    note(v, "Knowledge/A.md", "gamma", mtime=1_700_000_100)  # same length, new mtime
    assert a.stat().st_size == len(a.read_bytes())
    assert vo.search("alpha") == []
    assert paths(vo.search("gamma")) == ["Knowledge/A.md"]


def test_cache_is_bounded_in_characters(engine, monkeypatch):
    vo, v = engine
    monkeypatch.setenv("MERIDIAN_MEM_SCAN_CACHE_CHARS", "2000")
    for i in range(20):
        note(v, f"Knowledge/n{i}.md", f"heron {i} " + "pad " * 50)
    assert len(vo.search("heron", limit=20)) == 20
    assert vo._CACHE_CHARS[0] <= 2000
    assert sum(d.chars for d in vo._CACHE.values()) == vo._CACHE_CHARS[0]


def test_a_note_too_big_for_the_cache_is_still_searched(engine, monkeypatch):
    vo, v = engine
    monkeypatch.setenv("MERIDIAN_MEM_SCAN_CACHE_CHARS", "10")
    note(v, "Knowledge/Big.md", "ibis " * 100)
    assert paths(vo.search("ibis")) == ["Knowledge/Big.md"]
