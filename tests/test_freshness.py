"""Recency counts only when the query asks for the current state."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from _vault import note, paths


def _two_dated_notes(v):
    old = (date.today() - timedelta(days=700)).isoformat()
    new = (date.today() - timedelta(days=3)).isoformat()
    # The older note says it more often, so it wins on score alone.
    note(v, "Knowledge/Gateway 2024.md", "staging gateway port 8443. staging gateway port. gateway.",
         date=old)
    note(v, "Knowledge/Gateway 2026.md", "staging gateway port 9443.", date=new)


def test_current_state_query_puts_the_newer_note_first(engine):
    vo, v = engine
    _two_dated_notes(v)
    assert paths(vo.search("what is the current staging gateway port"))[:2] == [
        "Knowledge/Gateway 2026.md", "Knowledge/Gateway 2024.md"]


def test_without_the_word_order_is_by_score(engine):
    vo, v = engine
    _two_dated_notes(v)
    hits = vo.search("staging gateway port")
    assert paths(hits)[:2] == ["Knowledge/Gateway 2024.md", "Knowledge/Gateway 2026.md"]
    assert hits[0]["score"] > hits[1]["score"]


def test_updated_wins_over_date_and_is_reported(engine):
    vo, v = engine
    note(v, "Knowledge/A.md", "zebu fact", date="2020-01-01", updated="2026-11-30")
    assert vo.search("zebu")[0]["updated"] == "2026-11-30"


def test_the_age_band_is_narrow_unless_the_query_asks_for_now(engine):
    vo, _ = engine
    old = date.today() - timedelta(days=700)
    assert vo._age_weight(date.today(), False) == 1.0 == vo._age_weight(date.today(), True)
    assert 0.9 < vo._age_weight(old, False) < 0.95
    assert 0.3 < vo._age_weight(old, True) < 0.5


@pytest.fixture(params=["scan", "index"])
def either(engine, monkeypatch, tmp_path, request):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1" if request.param == "index" else "0")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    return engine


def test_a_note_steps_back_for_the_note_that_replaced_it_even_when_that_one_is_no_hit(either):
    vo, v = either
    note(v, "Knowledge/Crane v1.2.md", "crane hook limit nine tonnes, crane hook")
    note(v, "Knowledge/Crane notes.md", "crane hook limit, among other things on the pier and the weather there")
    assert paths(vo.search("crane hook limit", semantic=False))[0] == "Knowledge/Crane v1.2.md"
    note(v, "Projects/Lifting.md", "All about lifting.", supersedes='"[[Knowledge/Crane v1.2|the old page]]"')
    assert paths(vo.search("crane hook limit", semantic=False))[:2] == ["Knowledge/Crane notes.md", "Knowledge/Crane v1.2.md"]


def test_a_note_that_ended_and_was_replaced_fades_once(engine):
    vo, _ = engine
    today = date.today()
    assert vo._standing("Knowledge/Old.md", False, {"old"}, today, False) == vo._STATUS_FADE
    assert vo._standing("Knowledge/Old.md", True, {"old"}, today, False) == 1.0  # its stored weight holds the fade
    assert vo._standing("Knowledge/Old.md", False, {"elsewhere/old", "older"}, today, False) == 1.0


def test_both_ways_of_search_count_age(either):
    vo, v = either
    note(v, "Knowledge/A gate.md", "harbour gate code", date=(date.today() - timedelta(days=700)).isoformat())
    note(v, "Knowledge/B gate.md", "harbour gate code", date=(date.today() - timedelta(days=3)).isoformat())
    for question in ("harbour gate code", "current harbour gate code"):
        assert paths(vo.search(question, semantic=False)) == ["Knowledge/B gate.md", "Knowledge/A gate.md"]
