"""The local index - one local SQLite file (FTS5) over notes and episodes.

Rules under test: episodes (Episodes/, written by capture) are searchable only through the index
and never cut; notes rank above episodes on an equal match (this replaced the related-note rule with
the evidence tie-break, tests/test_meridian_episode_rank.py); date words ("yesterday", "on 11-18") lift that day; the index lives outside the
vault; recall injects an episode's lines only through the index.
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))


@pytest.fixture()
def vault_ops():
    import vault_ops as vo
    return vo


@pytest.fixture()
def ci():
    import meridian_index as m
    return m


@pytest.fixture()
def vault(tmp_path, monkeypatch, vault_ops):
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vault_ops._VAULT_ENV, str(v))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    return v


def note(vault, rel, body, day="2026-11-20", type_="concept", extra=""):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\ndate: {day}\n{extra}---\n\n{body}\n", encoding="utf-8")
    return p


def episode(vault, day, sid, body):
    p = vault / "Episodes" / f"{day}-{sid[:8]}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f'---\ntype: episode\nsource: brain-capture\ndate: {day}\nsession: "{sid}"\nai-first: true\n---\n\n'
        f"## For future agent\n\nVerbatim record.\n\n## Session {day} 10:00 (transcript bytes 0-10)\n\n{body}\n",
        encoding="utf-8",
    )
    return p


def paths(hits):
    return [h["path"] for h in hits]


# ---- the index itself --------------------------------------------------------------------------

def test_index_finds_words_inside_an_episode(vault, ci):
    note(vault, "Knowledge/Nightly.md", "The nightly pass runs at 03:30.")
    episode(vault, "2026-11-21", "aaaaaaaa-1111", "USER: we picked the zebrafish codename for the release")
    hits = ci.search(vault, "zebrafish codename", limit=5)
    assert paths(hits) == ["Episodes/2026-11-21-aaaaaaaa.md"]
    assert hits[0]["kind"] == "episode" and "zebrafish" in hits[0]["snippet"]


def test_long_episode_is_indexed_whole(vault, ci):
    # 342k characters, the session that lost 221k to the 120k capture cap: the last words are found.
    filler = "\n\n".join(f"USER: filler turn {i} " + "lorem ipsum " * 60 for i in range(470))
    episode(vault, "2026-11-21", "bbbbbbbb-2222", "USER: FIRSTWORD at the start\n\n" + filler + "\n\nUSER: LASTWORD at the end")
    assert (vault / "Episodes" / "2026-11-21-bbbbbbbb.md").stat().st_size > 300_000
    assert paths(ci.search(vault, "firstword", limit=3)) == ["Episodes/2026-11-21-bbbbbbbb.md"]
    assert paths(ci.search(vault, "lastword", limit=3)) == ["Episodes/2026-11-21-bbbbbbbb.md"]


def test_notes_rank_above_episodes_on_an_equal_match(vault, ci):
    text = "The gateway port for the staging cluster is 8443."
    note(vault, "Knowledge/Gateway.md", text, day="2026-11-01")
    episode(vault, "2026-11-25", "cccccccc-3333", "USER: " + text)
    assert paths(ci.search(vault, "gateway port staging cluster", limit=5)) == [
        "Knowledge/Gateway.md", "Episodes/2026-11-25-cccccccc.md"]


def test_a_better_episode_match_can_still_lead(vault, ci):
    # Notes win ties; they do not hide an episode that is the only real match.
    note(vault, "Knowledge/Other.md", "Ports in general.")
    episode(vault, "2026-11-25", "dddddddd-4444", "USER: the gateway port for staging is 8443, gateway port 8443")
    assert paths(ci.search(vault, "gateway port 8443", limit=5))[0] == "Episodes/2026-11-25-dddddddd.md"


def test_index_lives_outside_the_vault(vault, ci, tmp_path):
    note(vault, "Knowledge/A.md", "alpha beta")
    before = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*"))
    ci.search(vault, "alpha", limit=3)
    after = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*"))
    assert before == after
    assert list((tmp_path / "index").glob("*.sqlite"))


def test_default_index_dir_is_local_appdata(monkeypatch, ci, tmp_path):
    monkeypatch.delenv("MERIDIAN_MEM_INDEX_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "lad"))
    p = ci.db_path(tmp_path / "some vault")
    assert p.parent == tmp_path / "lad" / "meridian-memory" / "index" and p.suffix == ".sqlite"


def test_refresh_follows_edits_and_deletes(vault, ci):
    p = note(vault, "Knowledge/Moving.md", "the old word is kumquat")
    assert paths(ci.search(vault, "kumquat", limit=3)) == ["Knowledge/Moving.md"]
    time.sleep(0.02)
    p.write_text("---\ntype: concept\n---\n\nthe new word is persimmon\n", encoding="utf-8")
    os.utime(p, None)
    assert ci.search(vault, "kumquat", limit=3) == []
    assert paths(ci.search(vault, "persimmon", limit=3)) == ["Knowledge/Moving.md"]
    p.unlink()
    assert ci.search(vault, "persimmon", limit=3) == []


def test_skip_dirs_and_templates_are_not_indexed(vault, ci):
    note(vault, ".obsidian/x.md", "secretword")
    note(vault, "Templates/T.md", "secretword")
    note(vault, ".git/y.md", "secretword")
    assert ci.search(vault, "secretword", limit=5) == []


def test_concurrent_refreshes_do_not_corrupt(vault, ci):
    for i in range(40):
        note(vault, f"Notes/N{i}.md", f"shared token number{i}")
    errors = []

    def run():
        try:
            ci.search(vault, "shared token", limit=5)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert ci.doc_count(vault) == 40


# ---- date words ----------------------------------------------------------------------------------

def test_date_words_lift_that_day(vault, ci):
    today = date.today()
    yday = (today - timedelta(days=1)).isoformat()
    older = (today - timedelta(days=9)).isoformat()
    episode(vault, older, "eeeeeeee-5555", "USER: we discussed the deploy plan again, deploy plan deploy plan")
    episode(vault, yday, "ffffffff-6666", "USER: we discussed the deploy plan")
    assert paths(ci.search(vault, "deploy plan", limit=2))[0].endswith("eeeeeeee.md")
    assert paths(ci.search(vault, "what was the deploy plan yesterday", limit=2))[0].endswith("ffffffff.md")
    md = date.fromisoformat(older)
    assert paths(ci.search(vault, f"deploy plan on {md.month:02d}-{md.day:02d}", limit=2))[0].endswith("eeeeeeee.md")
    assert paths(ci.search(vault, f"deploy plan on {older}", limit=2))[0].endswith("eeeeeeee.md")


def test_parse_date_words(ci):
    today = date(2026, 12, 3)
    assert ci.date_words("what did we do yesterday", today) == {"2026-12-02"}
    assert ci.date_words("and today?", today) == {"2026-12-03"}
    assert ci.date_words("on 11-18 we", today) == {"2026-11-18"}
    assert ci.date_words("on 2025-11-18 we", today) == {"2025-11-18"}
    assert ci.date_words("on 12-25 we", today) == {"2025-12-25"}  # a future month-day means last year
    assert ci.date_words("plain question", today) == set()


# ---- vault_ops wiring: search and recall go through the index when it is on --------------------

def test_vault_ops_uses_the_index_when_enabled(vault, vault_ops, monkeypatch):
    note(vault, "Knowledge/Gateway.md", "gateway port is 8443")
    episode(vault, "2026-11-25", "abababab-7777", "USER: the zebrafish codename")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    assert paths(vault_ops.search("zebrafish codename", limit=5)) == ["Episodes/2026-11-25-abababab.md"]


def test_old_scan_never_returns_episodes(vault, vault_ops, monkeypatch):
    episode(vault, "2026-11-25", "abababab-7777", "USER: the zebrafish codename")
    monkeypatch.delenv("MERIDIAN_MEM_INDEX", raising=False)
    assert vault_ops.search("zebrafish codename", limit=5, semantic=False) == []


def test_index_search_fills_the_recall_stats(vault, vault_ops, monkeypatch):
    note(vault, "Knowledge/Gateway.md", "gateway port is 8443 on staging")
    for i in range(12):
        note(vault, f"Notes/F{i}.md", f"staging filler {i}")
    episode(vault, "2026-11-25", "abababab-7777", "USER: gateway gateway gateway port")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    stats = {}
    hits = vault_ops.search("gateway port staging", limit=5, semantic=False, stats=stats, episodes=False)
    assert all(not h["path"].startswith("Episodes/") for h in hits)
    assert stats["N"] == 13
    assert stats["idf"]["gateway"] > stats["idf"]["staging"]
    assert set(stats["matched"]["Knowledge/Gateway.md"]) == {"gateway", "port", "staging"}
    assert stats["pre_partition_top"] == "Knowledge/Gateway.md"


def _recall(vault, prompt, env_extra):
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1", **env_extra}
    r = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt, "transcript_path": ""}),
                       capture_output=True, text=True, env=env, timeout=60)
    return r.stdout


def test_recall_injects_an_episode_only_through_the_index(vault, tmp_path):
    # Recall may inject an episode's matching lines (redacted); the old scan never reads one.
    episode(vault, "2026-11-25", "abababab-7777", "USER: the zebrafish codename quartzlight was chosen")
    for i in range(12):
        note(vault, f"Notes/F{i}.md", f"filler note {i}")
    out = _recall(vault, "which zebrafish codename quartzlight did we choose",
                  {"MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "ri")})
    assert "Episodes/2026-11-25-abababab.md" in out and "codename quartzlight was chosen" in out
    out = _recall(vault, "which zebrafish codename quartzlight did we choose", {"MERIDIAN_MEM_INDEX": "0"})
    assert "Episodes/" not in out


def test_recall_through_the_index_still_injects_a_note(vault, tmp_path):
    note(vault, "Knowledge/Quartzlight.md", "The zebrafish codename quartzlight was chosen for the launch.")
    for i in range(12):
        note(vault, f"Notes/F{i}.md", f"filler note {i}")
    out = _recall(vault, "which zebrafish codename quartzlight did we choose",
                  {"MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "ri2")})
    assert "Knowledge/Quartzlight.md" in out


# ---- The ranked chunk query reads only the text of the rows it keeps ----------------------
# On a vault the size of the home vault plus 600 episodes, the hook took about 0.4-0.55 s; the index refresh walk
# was 13 ms of that. The lexical query sorted up to 1,600 matching chunks with their whole text (about 270 ms in
# a fresh process); ranking rowids first and joining the kept rows to their text gives the same rows.

def test_ranked_chunks_are_the_same_rows_in_the_same_order(vault, ci):
    for i in range(40):
        note(vault, f"Knowledge/N{i}.md", "\n\n".join(
            f"zebra deploy step {j} " + ("zebra " * (i % 4)) + "filler words here " * 30 for j in range(4)))
    for i in range(12):
        episode(vault, f"2026-11-{1 + i:02d}", f"ep{i:06d}-0000", "USER: zebra deploy " + "chatter " * 200)
    con = ci._connect(vault)
    try:
        ci.refresh(vault, con)
        for terms in (["zebra"], ["zebra", "deploy"], ["deploy", "step", "filler"], ["nothing"]):
            q = ci._fts_query(terms)
            for n in (5, 50, 4000):
                want = con.execute(
                    "SELECT rowid, path, ord, bm25(chunks, 0.0, 0.0, 5.0, 1.0) AS s, body FROM chunks"
                    " WHERE chunks MATCH ? ORDER BY s, rowid LIMIT ?", (q, n)).fetchall()
                assert ci._lex_rows(con, q, n) == want, (terms, n)
    finally:
        con.close()


def _map_matches_chunks(con):
    chunks = sorted(con.execute("SELECT rowid, path FROM chunks").fetchall())
    mapped = sorted(con.execute("SELECT chunk, path FROM chunkmap").fetchall())
    return chunks == mapped and len(chunks) > 0


def test_the_chunk_map_follows_edits_and_deletes(vault, ci):
    # A change is dropped by rowid through the map (path is an unindexed FTS column: a delete by path read every
    # chunk), and the recall gate's per-term note counts come from the map.
    p = note(vault, "Knowledge/Moving.md", "\n\n".join("kumquat paragraph " * 80 for _ in range(4)))
    note(vault, "Knowledge/Other.md", "kumquat once")
    con = ci._connect(vault)
    try:
        ci.refresh(vault, con)
        assert _map_matches_chunks(con)
        time.sleep(0.02)
        p.write_text("---\ntype: concept\n---\n\nthe new word is persimmon\n", encoding="utf-8")
        os.utime(p, None)
        ci.refresh(vault, con)
        assert _map_matches_chunks(con)
        stats = {}
        ci.search(vault, "kumquat persimmon", limit=3, stats=stats)
        assert stats["matched"] == {"Knowledge/Other.md": ["kumquat"], "Knowledge/Moving.md": ["persimmon"]}
        p.unlink()
        ci.refresh(vault, con)
        assert _map_matches_chunks(con)
        assert {r[0] for r in con.execute("SELECT path FROM chunkmap")} == {"Knowledge/Other.md"}
    finally:
        con.close()


def test_the_time_box_holds_inside_a_batch(vault, ci, monkeypatch):
    # The budget was checked only after a whole batch of 200 files. A batch of large episodes
    # that took longer than the hook's deadline was killed and rolled back on every call: the build never moved.
    # Now the budget is checked after every file and what is done is committed.
    import time as _time
    for i in range(30):
        episode(vault, f"2026-10-{1 + i % 28:02d}", f"s{i:07d}-0000", "USER: a long episode line " * 50)
    slow_add = ci._add

    def add(*a, **k):
        _time.sleep(0.05)  # one large file
        return slow_add(*a, **k)

    monkeypatch.setattr(ci, "_add", add)
    monkeypatch.setenv("MERIDIAN_MEM_REFRESH_BUDGET_S", "0.2")
    con = ci._connect(vault)
    try:
        t0 = _time.monotonic()
        first = ci.refresh(vault, con)
        took = _time.monotonic() - t0
        assert first.get("left", 0) > 0, first   # it stopped inside the batch of 200
        assert took < 0.2 + 0.5, took            # the budget plus at most one file and the commit
        assert con.execute("SELECT count(*) FROM docs").fetchone()[0] == first["added"] > 0  # progress committed
        calls = 1
        while ci.refresh(vault, con).get("left"):
            calls += 1
            assert calls < 30
        assert con.execute("SELECT count(*) FROM docs").fetchone()[0] == 30
        assert _map_matches_chunks(con)
    finally:
        con.close()


def test_a_time_boxed_refresh_keeps_its_progress_notes_first(vault, ci, monkeypatch):
    # The hook's 3 s deadline used to kill a first build of a home-sized vault with 600 episodes: one transaction,
    # rolled back, so the next prompt started over. A budget makes refresh commit in batches and stop when it is
    # spent; the next call goes on from there.
    for i in range(30):
        note(vault, f"Knowledge/N{i}.md", f"note body {i} " * 50)
    for i in range(30):
        episode(vault, f"2026-10-{1 + i % 28:02d}", f"e{i:07d}-0000", "USER: episode talk " * 400)
    monkeypatch.setattr(ci, "_REFRESH_BATCH", 5)
    monkeypatch.setenv("MERIDIAN_MEM_REFRESH_BUDGET_S", "0.000001")
    con = ci._connect(vault)
    try:
        first = ci.refresh(vault, con)
        assert 0 < first["added"] < 60 and first.get("left", 0) > 0
        kinds = {r[0] for r in con.execute("SELECT kind FROM docs")}
        assert kinds == {"note"}  # notes go first
        total, calls = first["added"], 1
        while True:
            c = ci.refresh(vault, con)
            total += c["added"]
            calls += 1
            if not c.get("left"):
                break
            assert calls < 100
        assert total == 60 and con.execute("SELECT count(*) FROM docs").fetchone()[0] == 60
        monkeypatch.delenv("MERIDIAN_MEM_REFRESH_BUDGET_S")
        assert ci.refresh(vault, con) == {"added": 0, "changed": 0, "removed": 0}
        assert _map_matches_chunks(con)
    finally:
        con.close()
