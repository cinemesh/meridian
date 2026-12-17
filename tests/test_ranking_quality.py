"""How the scan ranks notes of different kinds (index off).

- raw material in Sources/Library/ scores a fifth of the same text in Knowledge/;
- a note whose status is over, or that another note supersedes, goes behind its successor;
- one task note may keep a place in the first two (the cap), the others go last, unless the
  query is about tasks;
- a person or entity note weighs 1.25, a journal page what any other note does, unless its setting says less.
"""

from __future__ import annotations

import pytest
from _vault import note, paths

TEXT = "The kestrel valve torque is forty newton metres, checked every spring."


def test_library_copy_scores_a_fifth_of_the_knowledge_note(engine):
    vo, v = engine
    note(v, "Sources/Library/d/s/source.md", TEXT, type="source")
    note(v, "Knowledge/x.md", TEXT)
    hits = vo.search("kestrel valve torque", limit=5)
    assert paths(hits) == ["Knowledge/x.md", "Sources/Library/d/s/source.md"]
    # The scan scores the frontmatter too, so the two type lines move the length norm a little.
    assert hits[1]["score"] == pytest.approx(0.2 * hits[0]["score"], rel=1e-2)


def test_library_prefix_is_in_the_names_the_index_reads(engine):
    vo, _ = engine
    assert "Sources/Library/" in vo._SEARCH_DEWEIGHT_PREFIXES
    assert "raw/" in vo._SEARCH_DEWEIGHT_PREFIXES
    assert "log.md" in vo._SEARCH_DEWEIGHT_FILES
    assert vo._SEARCH_DEWEIGHT_FACTOR == 0.2


def test_superseded_status_puts_the_successor_first(engine):
    vo, v = engine
    note(v, "Knowledge/Gateway plan v1.md", "gateway rollout plan: blue green, gateway first. " * 3,
         status="superseded")
    note(v, "Knowledge/Gateway plan v2.md", "gateway rollout plan: canary.")
    assert paths(vo.search("gateway rollout plan"))[0] == "Knowledge/Gateway plan v2.md"


def test_a_note_another_note_supersedes_fades(engine):
    vo, v = engine
    note(v, "Knowledge/Pricing 2025.md", "pricing table pricing table pricing for the widget line.")
    note(v, "Knowledge/Pricing 2026.md", "pricing table for the widget line.",
         supersedes='"[[Pricing 2025]]"')
    hits = vo.search("widget pricing table")
    assert paths(hits)[:2] == ["Knowledge/Pricing 2026.md", "Knowledge/Pricing 2025.md"]


def _task_vault(v):
    note(v, "Tasks/Agent/Renew the harbour permit.md", "Renew the harbour permit.", type="task")
    note(v, "Knowledge/Harbour.md", "The harbour permit is renewed each March at the port office.")
    note(v, "Projects/Dock.md", "Dock project; the harbour permit is needed before work starts.",
         type="project")
    return "renew the harbour permit"


def test_one_task_note_keeps_its_top_place_and_a_second_goes_last(engine):
    vo, v = engine
    q = _task_vault(v)
    got = paths(vo.search(q, limit=5))
    assert got == ["Tasks/Agent/Renew the harbour permit.md", "Knowledge/Harbour.md", "Projects/Dock.md"], got
    note(v, "Tasks/Agent/Harbour permit renewal form.md", "Renew the harbour permit: the form.", type="task")
    got = paths(vo.search(q, limit=5))
    assert got[0] == "Tasks/Agent/Renew the harbour permit.md" and got[-1] == "Tasks/Agent/Harbour permit renewal form.md", got
    assert not any(p.startswith("Tasks/") for p in got[1:-1]), got


def test_task_note_comes_first_when_the_query_is_about_tasks(engine):
    vo, v = engine
    q = _task_vault(v)
    assert paths(vo.search(q + " task", limit=5))[0] == "Tasks/Agent/Renew the harbour permit.md"


def test_log_and_entity_weights(engine, monkeypatch):
    vo, v = engine
    body = "The ferrule crimp tool needs the blue die."
    note(v, "Knowledge/Plain.md", body)
    note(v, "Knowledge/Tool.md", body, type="tool")
    note(v, "Logs/2026-11-01.md", body, type="log")

    def scores_now():
        return {h["path"]: h["score"] for h in vo.search("ferrule crimp die", limit=5)}

    scores = scores_now()
    # The scan scores the whole text, frontmatter too, so the type line itself moves the length norm a little.
    assert scores["Knowledge/Tool.md"] == pytest.approx(1.25 * scores["Knowledge/Plain.md"], rel=5e-2)
    assert scores["Logs/2026-11-01.md"] == pytest.approx(scores["Knowledge/Plain.md"], rel=5e-2)
    monkeypatch.setattr(vo, "_SEARCH_LOG_WEIGHT", 0.8)
    vo._forget_missing(vo._vault_key(v), set())  # a parsed note keeps its weight; no setting changes while it runs
    assert scores_now()["Logs/2026-11-01.md"] == pytest.approx(0.8 * scores["Knowledge/Plain.md"], rel=5e-2)


def test_limit_is_clamped_to_one_through_twenty(engine):
    vo, v = engine
    for i in range(25):
        note(v, f"Knowledge/n{i}.md", f"quokka note {i}")
    assert len(vo.search("quokka", limit=0)) == 1
    assert len(vo.search("quokka", limit=500)) == 20


def test_stopwords_only_query_still_searches(engine):
    vo, v = engine
    note(v, "Knowledge/Which.md", "which one is it")
    assert paths(vo.search("which")) == ["Knowledge/Which.md"]


def test_cjk_runs_are_split_into_pairs(engine):
    vo, v = engine
    note(v, "Knowledge/kanri.md", "\u77e5\u8b58\u7ba1\u7406\u30b7\u30b9\u30c6\u30e0\u306e\u8a2d\u8a08")
    assert vo.search_terms("\u77e5\u8b58\u7ba1\u7406") == ["\u77e5\u8b58", "\u8b58\u7ba1", "\u7ba1\u7406"]
    assert paths(vo.search("\u7ba1\u7406\u30b7\u30b9\u30c6\u30e0")) == ["Knowledge/kanri.md"]
