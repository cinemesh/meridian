"""Which words of a prompt become search terms, and the excerpt a hit shows for them."""

from __future__ import annotations

import pytest
from _vault import note


def test_words_of_a_closed_class_are_dropped_and_the_rest_kept_in_order(engine):
    vo, _ = engine
    assert vo.search_terms("Where should the harbour crane be parked while it is between two jobs?") == [
        "harbour", "crane", "parked", "two", "jobs"]


@pytest.mark.parametrize("words", [
    "she hers themselves", "this those every neither", "who whose whichever", "was been has did would shall",
    "into between without toward", "although unless because", "please thanks okay"])
def test_each_class_is_covered(engine, words):
    assert engine[0].search_terms(f"{words} crane") == ["crane"]


def test_a_query_of_grammar_words_alone_is_searched_by_them(engine):
    assert engine[0].search_terms("who are you") == ["who", "are", "you"]
    assert engine[0].search_terms("is it so?") == [] == engine[0].search_terms("")


@pytest.mark.parametrize("word", ["now", "current", "again", "done", "open", "make", "use", "new", "first", "run"])
def test_a_word_that_carries_content_is_kept_however_common(engine, word):
    assert engine[0].search_terms(f"the {word} thing") == [word, "thing"]


def test_a_negated_verb_leaves_no_stump(engine):
    vo, _ = engine
    assert vo.search_terms("why doesn't the crane stop, and why can\u2019t we, or won't it?") == ["crane", "stop"]
    assert vo.search_terms("don't move the crane") == ["move", "crane"]


def test_the_word_table_holds_only_words_that_could_become_terms(engine):
    vo, _ = engine
    for group, words in vo._GRAMMAR_WORDS.items():
        listed = words.split()
        assert listed and len(listed) == len(set(listed)), group
        assert all(len(w) > 2 and w == w.lower() and w.isalpha() for w in listed), group
    everything = [w for words in vo._GRAMMAR_WORDS.values() for w in words.split()]
    assert vo._NOT_TERMS == frozenset(everything)


def test_iteration_marks_and_rare_ideographs_belong_to_a_run(engine):
    vo, _ = engine
    assert vo.search_terms("\u4eba\u3005\u306e") == ["\u4eba\u3005", "\u3005\u306e"]
    assert vo.search_terms("\U00020bb7\u91ce\u5bb6") == ["\U00020bb7\u91ce", "\u91ce\u5bb6"]


# ---- the excerpt -----------------------------------------------------------------------------------

def test_the_excerpt_is_taken_where_the_most_words_meet(engine):
    vo, _ = engine
    text = "The crane came in May.\n" + "Filler about nothing much.\n" * 40 + "The crane hook limit is nine tonnes.\n"
    got = vo._excerpt(text, ["crane", "hook", "limit"])
    assert got.startswith("The crane hook limit is nine tonnes")


def test_an_excerpt_is_one_line_of_whole_words_within_its_length(engine):
    vo, _ = engine
    text = "alphabet " * 200 + "the crane\nhook\tlimit " + "omega " * 200
    got = vo._excerpt(text, ["crane", "hook"])
    assert "crane hook limit" in got and "\n" not in got and len(got) <= vo._EXCERPT_CHARS
    assert set(got.split()) <= {"alphabet", "the", "crane", "hook", "limit", "omega"}


def test_a_longer_word_around_the_term_is_not_a_place(engine, monkeypatch):
    vo, _ = engine
    monkeypatch.setattr(vo, "_SEARCH_WHOLE_WORD", True)
    text = "Craneflies in the reeds.\n" + "Filler about nothing much.\n" * 40 + "The crane is green.\n"
    assert vo._excerpt(text, ["crane"]).startswith("The crane is green.")


def test_a_hit_on_the_title_alone_shows_the_start_of_the_text(engine):
    vo, v = engine
    note(v, "Knowledge/Quokka.md", "First words of the page.\n\nMore of it.", tags="[a, b]")
    assert vo.search("quokka")[0]["snippet"] == "First words of the page. More of it."
