"""The index stores each note's weight, so an index written under an older
meridian_index.SCHEMA, or with other weight settings than the engine has now, is dropped and rebuilt on its
next open."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _vault import REPO, note
from fixtures.old_index import make as old_index

OLD_INDEX = Path(old_index.__file__).with_name("index-0.1.1.sqlite")
OLD_WEIGHTS = {"Logs/2026-06-01.md": 0.75, "Journal/2026-06-02.md": 0.75, "Knowledge/Mara Finch.md": 1.5,
               "Knowledge/Old die.md": 0.6, "Knowledge/Crimping.md": 1.0, "log.md": 0.15}


@pytest.fixture()
def index(engine, monkeypatch, tmp_path):
    vo, vault = engine
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    import meridian_index

    return vo, vault, meridian_index


def _weights(mi, vault):
    con = sqlite3.connect(str(mi.db_path(vault)))
    try:
        return dict(con.execute("SELECT path, weight FROM docs"))
    finally:
        con.close()


def _age_the_index(mi, vault, schema, weight):
    """Make the index look like one an older engine wrote: its schema number, its stored log weight."""
    con = sqlite3.connect(str(mi.db_path(vault)))
    try:
        con.execute("UPDATE meta SET value=? WHERE key='schema'", (str(schema),))
        con.execute("UPDATE docs SET weight=? WHERE path='Logs/2026-06-01.md'", (weight,))
        con.commit()
    finally:
        con.close()


def test_the_stored_weights_follow_the_rule(index):
    vo, vault, mi = index
    note(vault, "Logs/2026-06-01.md", "ferrule crimp die", type="log")
    (vault / "Journal").mkdir()
    (vault / "Journal/2026-06-02.md").write_text("---\ndate: 2026-06-02\n---\n\nferrule crimp die\n", encoding="utf-8")
    note(vault, "Knowledge/Ended.md", "ferrule crimp die", status="archived")
    vo.search("ferrule", semantic=False)
    got = _weights(mi, vault)
    assert got["Logs/2026-06-01.md"] == 1.0 == vo._SEARCH_LOG_WEIGHT
    assert got["Journal/2026-06-02.md"] == 1.0  # an untyped journal page weighs as a log
    assert got["Knowledge/Ended.md"] == pytest.approx(0.5)


def _install_the_old_index(mi, vault):
    old_index.write_notes(vault)
    mi.db_path(vault).parent.mkdir(parents=True)
    shutil.copyfile(OLD_INDEX, mi.db_path(vault))
    assert _weights(mi, vault) == OLD_WEIGHTS


def test_the_index_0_1_1_made_takes_the_new_weights_by_itself(index):
    vo, vault, mi = index
    _install_the_old_index(mi, vault)
    assert len(vo.search("ferrule crimp die", semantic=False)) == len(OLD_WEIGHTS)
    assert _weights(mi, vault) == {
        "Logs/2026-06-01.md": 1.0, "Journal/2026-06-02.md": 1.0, "Knowledge/Mara Finch.md": 1.25,
        "Knowledge/Old die.md": 0.5, "Knowledge/Crimping.md": 1.0, "log.md": 0.2}


def test_the_index_0_1_1_made_is_searched_under_a_budget_too(index, monkeypatch):
    # The recall hook's way: each search does a share of the rebuild, and one that has only begun is kept.
    vo, vault, mi = index
    _install_the_old_index(mi, vault)
    monkeypatch.setenv("MERIDIAN_MEM_REFRESH_BUDGET_S", "0.000001")
    for done in range(1, len(OLD_WEIGHTS) + 1):
        assert vo.search("ferrule crimp die", semantic=False)
        assert len(_weights(mi, vault)) == done


def test_a_prompt_does_not_wait_for_the_rebuild_past_the_recall_deadline(index, tmp_path):
    vo, vault, mi = index
    _install_the_old_index(mi, vault)
    env = dict(os.environ, MERIDIAN_MEM_RECALL_ENABLED="1", MERIDIAN_MEM_RECALL_DEADLINE_S="1",
               MERIDIAN_MEM_ENV_FILE=str(tmp_path / "none" / ".env"))
    rebuilding = sqlite3.connect(str(mi.db_path(vault)), isolation_level=None)
    rebuilding.execute("BEGIN IMMEDIATE")  # another session is in the middle of it, and stays there
    try:
        start = time.monotonic()
        done = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")], env=env, text=True,
                              input=json.dumps({"prompt": "where is the ferrule crimp die"}), capture_output=True)
        waited = time.monotonic() - start
    finally:
        rebuilding.close()
    assert (done.returncode, done.stdout) == (0, ""), done.stderr
    assert 1 <= waited < 8  # the index itself would wait 15 s for the lock; the rest is room for a slow start


@pytest.mark.parametrize("setting, rel", [
    ("_SEARCH_LOG_WEIGHT", "Logs/2026-06-01.md"), ("_SEARCH_ENTITY_BOOST", "Knowledge/Mara Finch.md"),
    ("_STATUS_FADE", "Knowledge/Old die.md"), ("_SEARCH_DEWEIGHT_FACTOR", "log.md")])
def test_another_weight_setting_reaches_the_index(index, monkeypatch, setting, rel):
    vo, vault, mi = index
    old_index.write_notes(vault)
    vo.search("ferrule", semantic=False)
    assert _weights(mi, vault)[rel] == getattr(vo, setting)
    monkeypatch.setattr(vo, setting, 0.35)
    vo.search("ferrule", semantic=False)
    assert _weights(mi, vault)[rel] == 0.35


def test_a_refresh_leaves_an_index_another_session_rebuilt_with_its_own_weights(index, monkeypatch):
    # Two sessions with other settings: this one opened the index, then the other rebuilt it.
    vo, vault, mi = index
    old_index.write_notes(vault)
    con = mi._connect(vault)
    try:
        with monkeypatch.context() as other:
            other.setattr(vo, "_SEARCH_LOG_WEIGHT", 0.35)
            mi.refresh(vault)
            (vault / "Logs/2026-06-01.md").write_text("---\ntype: log\n---\n\nThe ferrule came back.\n", encoding="utf-8")
        assert mi.refresh(vault, con)["left"] == 1
        assert _weights(mi, vault)["Logs/2026-06-01.md"] == 0.35
    finally:
        con.close()


def test_a_rebuild_counts_as_a_change(index, monkeypatch):
    # The vectors cached in a running server are kept by this number: it must not start again at 1.
    vo, vault, mi = index
    old_index.write_notes(vault)
    mi.refresh(vault)
    con = mi._connect(vault)
    before = int(mi.generation(con))
    con.close()
    monkeypatch.setattr(vo, "_SEARCH_LOG_WEIGHT", 0.35)
    con = mi._connect(vault)
    try:
        assert int(mi.generation(con)) > before
    finally:
        con.close()


def test_an_index_with_the_current_schema_and_weights_is_kept(index):
    vo, vault, mi = index
    note(vault, "Logs/2026-06-01.md", "ferrule crimp die", type="log")
    vo.search("ferrule", semantic=False)
    _age_the_index(mi, vault, mi.SCHEMA, 0.5)
    vo.search("ferrule", semantic=False)
    assert _weights(mi, vault)["Logs/2026-06-01.md"] == 0.5  # nothing changed on disk, so nothing is redone
