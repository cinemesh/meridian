"""The scan reads at most SEARCH_MAX_FILES notes, newest first, and says so."""

from __future__ import annotations

import os
import time


def _many(v, count):
    folder = v / "Knowledge" / "bulk"
    folder.mkdir(parents=True)
    now = time.time()
    for i in range(count):
        p = folder / f"n{i:05d}.md"
        p.write_bytes(b"---\ntype: concept\n---\n\nwombat\n")
        os.utime(p, (now - 100_000 + i, now - 100_000 + i))  # n00000 is the oldest
    return folder


def test_ten_thousand_and_one_files_leave_the_oldest_out(engine):
    vo, v = engine
    assert vo.SEARCH_MAX_FILES == 10_000
    _many(v, 10_001)
    stats = {}
    hits = vo.search("wombat", limit=20, stats=stats)
    assert stats["N"] == 10_000
    assert "Knowledge/bulk/n00000.md" not in stats["matched"]
    assert "Knowledge/bulk/n00001.md" in stats["matched"]
    assert "10000 newest of 10001" in hits[0]["warning"]
    assert stats["warning"] == hits[0]["warning"]


def test_cap_is_a_setting_and_no_warning_under_it(engine, monkeypatch):
    vo, v = engine
    _many(v, 5)
    hits = vo.search("wombat", limit=20)
    assert len(hits) == 5 and not any("warning" in h for h in hits)
    monkeypatch.setenv("MERIDIAN_MEM_SEARCH_MAX_FILES", "3")
    stats = {}
    hits = vo.search("wombat", limit=20, stats=stats)
    assert len(hits) == 3 and stats["N"] == 3
    assert sorted(stats["matched"]) == [f"Knowledge/bulk/n0000{i}.md" for i in (2, 3, 4)]
