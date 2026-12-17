"""With the index off, search is lexical and local; with it on, the index answers.

There is no embedding arm: no model, no HTTP call, no semantic index file. `semantic` is passed to
the index unchanged.
"""

from __future__ import annotations

import socket

import pytest
from _vault import ENGINE_DIR, note, paths


@pytest.fixture()
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("search tried to open a network connection")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.mark.parametrize("semantic", [None, True, False])
def test_one_word_query_is_lexical_with_no_network(engine, no_network, semantic):
    vo, v = engine
    note(v, "Knowledge/Garage.md", "The car needs new tyres.")
    hits = vo.search("tyres", semantic=semantic)
    assert paths(hits) == ["Knowledge/Garage.md"]
    assert set(hits[0]) >= {"path", "title", "snippet", "score", "updated"}


def test_no_embedding_code_is_left_in_the_engine():
    text = (ENGINE_DIR / "vault_ops.py").read_text(encoding="utf-8").lower()
    for word in ("ollama", "embed", "urllib", "http", "semantic-index", "index_coverage"):
        assert word not in text, word


def test_index_on_hands_the_same_arguments_to_the_index(engine, monkeypatch):
    vo, _ = engine
    import meridian_index

    seen = {}

    def fake(vault, query, **kwargs):
        seen.update(vault=vault, query=query, **kwargs)
        return [{"path": "x.md", "kind": "note"}]

    monkeypatch.setattr(meridian_index, "search", fake)
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    stats = {}
    assert vo.search("q", limit=3, semantic=True, stats=stats, episodes=False,
                     notes_below=4) == [{"path": "x.md", "kind": "note"}]
    assert seen == {"vault": vo.resolve_vault(), "query": "q", "limit": 3, "semantic": True,
                    "stats": stats, "episodes": False, "notes_below": 4}


def test_missing_vault_raises(monkeypatch, tmp_path):
    import vault_ops

    monkeypatch.delenv("MERIDIAN_MEM_VAULT_PATH", raising=False)
    with pytest.raises(RuntimeError):
        vault_ops.search("x")
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError):
        vault_ops.resolve_vault()


def test_stats_hold_what_the_recall_gate_reads(engine):
    vo, v = engine
    note(v, "Knowledge/A.md", "lynx and heron")
    note(v, "Knowledge/B.md", "heron only")
    stats = {}
    vo.search("lynx heron", stats=stats)
    assert stats["N"] == 2
    assert set(stats["idf"]) == {"lynx", "heron"}
    assert sorted(stats["matched"]["Knowledge/A.md"]) == ["heron", "lynx"]
    assert stats["matched"]["Knowledge/B.md"] == ["heron"]
    assert stats["pre_partition_ranking"][0] == stats["pre_partition_top"] == "Knowledge/A.md"
