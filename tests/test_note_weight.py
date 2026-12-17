"""What a note weighs in search before any query is read: its kind, whether its status says it has ended, and its age.

The kinds come from the note-type table (scripts/vault_scan.py, TYPE_ROOMS), the shapes of the numbers from
docs/how-recall-works.md, "How a note is weighted".
"""

from __future__ import annotations

import math
import os
from datetime import date, datetime, timedelta

import pytest
from _vault import note

TODAY = date(2026, 6, 15)


@pytest.fixture()
def vo(engine, monkeypatch):
    monkeypatch.setattr(engine[0], "_now", lambda: datetime(2026, 6, 15, 12, 0))
    # By default a journal page weighs as any other note; a weight of its own here shows which notes count as one.
    monkeypatch.setattr(engine[0], "_SEARCH_LOG_WEIGHT", 0.9)
    return engine[0]


def _front(**keys) -> str:
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in keys.items()) + "---\n\nBody text.\n"


# ---- kind ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["person", "entity", "Person", '"entity"', "[person]"])
def test_the_one_page_about_a_subject_weighs_more(vo, kind):
    assert vo._static_weight("Knowledge/Dana Reyes.md", _front(type=kind)) == vo._SEARCH_ENTITY_BOOST > 1


@pytest.mark.parametrize("kind", ["company", "tool", "system", "Company"])
def test_a_word_for_a_sort_of_entity_weighs_as_an_entity(vo, kind):
    # An entity note is about a tool, a company or a system (references/folder-map.md); vaults name those directly.
    assert vo._static_weight("Knowledge/Harrowgate Supply.md", _front(type=kind)) == vo._SEARCH_ENTITY_BOOST


@pytest.mark.parametrize("kind", ["log", "devlog", "worklog"])
def test_another_spelling_of_dev_log_is_a_journal_page_wherever_it_lies(vo, kind):
    assert vo._static_weight("Logs/Harbour.md", _front(type=kind)) == vo._SEARCH_LOG_WEIGHT
    assert vo._static_weight("Logs/Harbour.md", _front(type=kind, status="done")) == vo._SEARCH_LOG_WEIGHT


def test_every_journal_type_weighs_as_a_log(vo):
    import vault_scan

    journal = [t for t, room in vault_scan.TYPE_ROOMS.items() if room == "journal"]
    assert {"daily", "dev-log", "meeting", "review", "health"} <= set(journal)
    for kind in journal:
        assert vo._static_weight("Knowledge/Somewhere.md", _front(type=kind)) == vo._SEARCH_LOG_WEIGHT < 1, kind


@pytest.mark.parametrize("rel", ["Journal/Harbour week.md", "journal/2026/Harbour week.md", "Knowledge/2026-06-01.md",
                                 "Old logs/2026-06-01 - harbour.md"])
@pytest.mark.parametrize("front", ["", _front(date="2026-06-01"), _front(type="worklog")])
def test_without_a_known_type_the_room_or_a_dated_name_says_journal(vo, rel, front):
    assert vo._static_weight(rel, front or "No frontmatter here.\n") == vo._SEARCH_LOG_WEIGHT


def test_a_known_type_beats_the_folder_and_the_name(vo):
    assert vo._static_weight("Journal/2026-06-01.md", _front(type="knowledge")) == 1.0
    assert vo._static_weight("Journal/Journal.md", _front(type="folder")) == 1.0  # a folder note maps its room


@pytest.mark.parametrize("rel", ["Knowledge/Logs/Harbour.md", "Projects/Harbour 2026-06-01.md", "Harbour.md"])
def test_any_other_note_weighs_one(vo, rel):
    assert vo._static_weight(rel, _front(type="concept")) == 1.0


def test_only_the_frontmatter_names_the_kind(vo):
    body = "---\ntitle: Template\n---\n\ntype: person\nstatus: archived\n"
    assert vo._static_weight("Knowledge/How to write a person note.md", body) == 1.0
    far = "---\n" + "".join(f"alias-{k}: a long value to fill the block\n" for k in range(40)) + "type: person\n---\n"
    assert vo._static_weight("Knowledge/Dana Reyes.md", far) == vo._SEARCH_ENTITY_BOOST


# ---- status ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["done", "cancelled", "canceled", "migrated", "archived", "retired", "superseded",
                                    "rejected", "declined", "deprecated", "closed", "inactive", "Archived", '"done"'])
def test_a_note_whose_status_says_it_ended_fades(vo, status):
    assert vo._static_weight("Projects/Pier.md", _front(type="project", status=status)) == pytest.approx(vo._STATUS_FADE)


@pytest.mark.parametrize("status", ["active", "open", "planned", "accepted", "on-hold", "paused", "parked", "idea"])
def test_a_note_that_waits_or_runs_still_holds(vo, status):
    assert vo._static_weight("Projects/Pier.md", _front(type="project", status=status)) == 1.0


def test_a_superseded_by_link_fades_too(vo):
    text = _front(type="adr", status="accepted", superseded_by='"[[Pier plan 2]]"')
    assert vo._static_weight("Knowledge/Pier plan 1.md", text) == pytest.approx(vo._STATUS_FADE)


def test_a_journal_page_cannot_end(engine, vo):
    # It tells what happened that day, and that stays so.
    ended = _front(type="dev-log", status="retired")
    assert vo._static_weight("Journal/2026-05-02 - pier.md", ended) == vo._SEARCH_LOG_WEIGHT
    _, v = engine
    note(v, "Journal/2026-05-02 - pier.md", "pier crane hook", type="dev-log", status="retired")
    note(v, "Journal/2026-05-03 - pier.md", "pier crane hook", type="dev-log")
    ended_page, page = (next(h["score"] for h in vo.search("pier crane hook") if day in h["path"]) for day in ("05-02", "05-03"))
    assert ended_page == pytest.approx(page, rel=0.1)


@pytest.mark.parametrize("front", [{"status": "superseded"}, {"status": "archived"}, {"superseded_by": '"[[Pricing]]"'},
                                   {"status": "superseded", "superseded_by": '"[[Pricing]]"'}])
@pytest.mark.parametrize("kind", ["note", "concept", None])
def test_a_dated_name_outside_the_journal_does_not_keep_a_note_from_ending(vo, front, kind):
    # The day in the name only suggests a journal page; what the note says of itself goes first.
    text = _front(**({"type": kind} if kind else {}), **front)
    assert vo._static_weight("Knowledge/2026-05-01 Pricing.md", text) == pytest.approx(vo._SEARCH_LOG_WEIGHT * vo._STATUS_FADE)
    assert vo._static_weight("Journal/2026-05-01 Pricing.md", _front(type="note", status="done")) == vo._SEARCH_LOG_WEIGHT


@pytest.mark.parametrize("rel,kind", [("Journal/2026-05-01.md", "daily"), ("Journal/2026-05-01 - pier.md", "dev-log"),
                                      ("Journal/2026-05-01.md", "note"), ("Knowledge/Pricing old.md", "knowledge")])
def test_a_note_that_names_its_successor_fades_whatever_it_is(vo, rel, kind):
    with_link, without = _front(type=kind, superseded_by='"[[Pricing]]"'), _front(type=kind)
    assert vo._static_weight(rel, with_link) == pytest.approx(vo._static_weight(rel, without) * vo._STATUS_FADE)


def test_a_replaced_note_with_a_dated_name_goes_behind_the_live_one(engine, monkeypatch, tmp_path):
    vo, v = engine
    body = "Pricing tier for the acme plan is ten dollars."
    note(v, "Knowledge/2026-05-01 Pricing.md", body, type="note", status="superseded", superseded_by='"[[Pricing new]]"',
         date="2026-06-14")
    note(v, "Knowledge/Pricing new.md", body + " It holds for every customer.", type="note", date="2026-06-14")
    for index in ("0", "1"):
        monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
        monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
        hits = vo.search("acme pricing tier", semantic=False)
        assert [h["path"] for h in hits] == ["Knowledge/Pricing new.md", "Knowledge/2026-05-01 Pricing.md"], index


def test_one_mention_in_a_note_beats_any_number_in_raw_text(engine):
    vo, v = engine
    note(v, "Sources/Library/b/s/source.md", "the sextant. " * 2000, type="source")
    note(v, "Knowledge/Navigation.md", "Fixes are taken by sextant. " + "Other ways of finding a position. " * 60)
    hits = vo.search("sextant")
    assert [h["path"] for h in hits] == ["Knowledge/Navigation.md", "Sources/Library/b/s/source.md"]


def test_raw_material_stays_far_back_whatever_it_says(vo):
    for rel in ("raw/Dana.md", "Sources/Library/b/s/source.md", "log.md"):
        assert vo._static_weight(rel, _front(type="person")) == vo._SEARCH_DEWEIGHT_FACTOR


# ---- age -------------------------------------------------------------------------------------------

def _day(days: int) -> date:
    return TODAY - timedelta(days=days)


def test_a_year_costs_what_the_rule_says(vo):
    assert vo._age_weight(_day(365), False) == pytest.approx(0.95)
    # Asked for the state now, a page untouched for a year counts like one whose status says it ended.
    assert vo._age_weight(_day(365), True) == pytest.approx(0.5)


@pytest.mark.parametrize("wants_now", [False, True])
def test_age_weight_starts_at_one_and_only_falls(vo, wants_now):
    weights = [vo._age_weight(_day(d), wants_now) for d in (0, 1, 7, 30, 90, 365, 1500, 9000)]
    assert weights[0] == 1.0 and weights == sorted(weights, reverse=True) and weights[-1] > 0
    assert len(set(weights)) == len(weights)
    assert vo._age_weight(_day(-5), wants_now) == 1.0  # a date in the future is not younger than today


def test_the_same_gap_counts_less_between_old_notes(vo):
    def drop(near, far):
        return vo._age_weight(_day(near), True) - vo._age_weight(_day(far), True)

    assert drop(0, 60) > 3 * drop(1000, 1060)


def test_without_a_question_about_now_age_never_outweighs_the_kind_or_the_end(vo):
    ten_years = vo._age_weight(_day(3650), False)
    assert vo._SEARCH_ENTITY_BOOST * ten_years > 1 and ten_years > vo._STATUS_FADE


def test_a_note_is_as_old_as_its_updated_key_then_its_date_then_its_file(vo, tmp_path):
    stamp = datetime(2026, 3, 1, 12, 0).timestamp()
    assert vo._note_day("date: 2020-01-01\nupdated: 2026-05-30\n", stamp) == date(2026, 5, 30)
    assert vo._note_day("date: 2026-05-02\n", stamp) == date(2026, 5, 2)
    assert vo._note_day("updated: soon\ndate: 2026-02-31\n", stamp) == date(2026, 3, 1)
    assert vo._note_day("", stamp) == date(2026, 3, 1)


def test_a_file_dated_before_1970_is_old_and_not_an_error(engine, monkeypatch, tmp_path):
    vo, v = engine
    note(v, "Knowledge/Old crane.md", "harbour crane plan")
    old = v / "Knowledge/Old crane.md"
    try:
        os.utime(old, (-86400 * 400, -86400 * 400))
    except OSError:
        pytest.skip("this file system keeps no time before 1970")
    assert vo._note_day("", -86400 * 400) <= date(1970, 1, 1)
    for index in ("0", "1"):
        monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
        monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
        assert vo.search("latest harbour crane plan", semantic=False)[0]["path"] == "Knowledge/Old crane.md"


def test_a_date_line_in_the_body_is_not_the_notes_age(engine, monkeypatch):
    vo, v = engine
    old = note(v, "Knowledge/Plan.md", "date: 2026-06-14\nharbour crane plan", date="2021-06-15")
    new = note(v, "Knowledge/Plan again.md", "harbour crane plan, shorter", date="2026-06-01")
    for path in (old, new):
        os.utime(path, (1_600_000_000, 1_600_000_000))
    monkeypatch.setattr(vo, "_now", lambda: datetime(2026, 6, 15, 12, 0))
    assert vo.search("current harbour crane plan")[0]["path"] == "Knowledge/Plan again.md"


# ---- the question ----------------------------------------------------------------------------------

@pytest.mark.parametrize("query", [
    "what is the current gateway port", "which port do we use now", "latest pricing", "newest crane plan",
    "what are we on at the moment", "does the old script still run", "pricing as of june", "most recent backup",
    "is the pricing page up to date", "what is Dana working on these days", "CURRENTLY open berths"])
def test_a_question_about_now_is_noticed(vo, query):
    assert vo._wants_now(query)


@pytest.mark.parametrize("query", [
    "why did we choose postgres", "actual budget for the pier", "knowledge base layout", "distillery contract",
    "how does the crane work", "history of the pier project", "concurrently running jobs", ""])
def test_other_questions_are_not(vo, query):
    assert not vo._wants_now(query)


def test_the_year_numbers_follow_one_curve(vo):
    # weight(age) = year ** (log(1 + age / 30) / log(1 + 365 / 30)): one number per kind of question sets it.
    for wants_now, year in ((False, 0.95), (True, 0.5)):
        for days in (10, 45, 800):
            expected = year ** (math.log1p(days / 30) / math.log1p(365 / 30))
            assert vo._age_weight(_day(days), wants_now) == pytest.approx(expected)
