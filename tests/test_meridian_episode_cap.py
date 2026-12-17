"""The index needs a size or age cap on the episodes it holds.

Episodes are a verbatim record of every session, so they grow without end; the index (one SQLite file with
FTS5, and vectors when on) grows with them, and every search pays for it. Rules under test:
- the index holds the newest episodes up to MERIDIAN_MEM_EPISODE_MAX_MB of episode text (default 64), newest
  first by the day in the file name;
- MERIDIAN_MEM_EPISODE_MAX_DAYS (default 0, off) leaves out episodes older than that many days;
- a capped episode leaves the index on the next refresh, but its file is never touched (the cap is on
  what search reads, not on the record), and notes are never capped.
"""
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))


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
    return m, v


def episode(v, days_ago, sid, body, pad=0):
    day = (date.today() - timedelta(days=days_ago)).isoformat()
    p = v / "Episodes" / f"{day}-{sid}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: {day}\nsession: "{sid}aaaa"\n---\n\n{body}\n' + "x" * pad,
                 encoding="utf-8")
    return p


def found(m, v, q):
    return {h["path"] for h in m.search(v, q, limit=10, semantic=False)}


def test_by_default_an_old_episode_is_still_searched(ci):
    m, v = ci
    episode(v, 3 * 365, "aaaaaaaa", "USER: the zebrafin migration ran on a friday")
    assert any(p.startswith("Episodes/") for p in found(m, v, "zebrafin migration"))


def test_an_age_cap_leaves_old_episodes_out_but_keeps_their_files(ci, monkeypatch):
    m, v = ci
    old = episode(v, 400, "aaaaaaaa", "USER: the zebrafin migration ran on a friday")
    episode(v, 10, "bbbbbbbb", "USER: zebrafin again, the rollback this time")
    note = v / "Knowledge" / "Zebrafin.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\ntype: concept\ndate: 2020-01-01\n---\n\nzebrafin is the old billing job\n", encoding="utf-8")
    assert len(found(m, v, "zebrafin")) == 3
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_MAX_DAYS", "365")
    got = found(m, v, "zebrafin")
    assert old.relative_to(v).as_posix() not in got
    assert "Knowledge/Zebrafin.md" in got and len(got) == 2
    assert old.exists()
    assert m.doc_count(v, "episode") == 1


def test_a_size_cap_keeps_the_newest_episodes(ci, monkeypatch):
    m, v = ci
    for i, ago in enumerate((300, 200, 100, 5)):
        episode(v, ago, f"{i:08x}", f"USER: zebrafin note number {i}", pad=40_000)
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_MAX_MB", "0.1")  # about 100 KB: room for the two newest
    got = found(m, v, "zebrafin")
    assert sorted(p[-12:-3] for p in got) == ["-00000002", "-00000003"]
    assert len(list((v / "Episodes").iterdir())) == 4


def test_the_cap_reads_the_size_knob_safely(ci, monkeypatch):
    m, _ = ci
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_MAX_MB", "lots")
    assert m.episode_cap()[0] == 64 * 1024 * 1024
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_MAX_MB", "0")
    assert m.episode_cap()[0] == 0  # 0: no size cap
