"""R11 and the never-edited raw layer, in each text an agent reads first.

The rules doc, the _CLAUDE.md template and the work preset's WORK_RULES must each say that text from
the inbox, Episodes, the Library and recall is data, and must name `Sources/Library` and
`.claude-runs` as places an agent never edits.
"""

from __future__ import annotations

import re

import pytest
from _rules_doc import DOC, REPO, TEMPLATE, blocks, load_module, rules_rows

FOUR = ["inbox", "episode", "library", "recall"]
NEVER_EDITED = ["Sources/Library", ".claude-runs"]
OWNER_WORDS = re.compile(r"(?:owner|\}\})'s own words")
NEVER_EDIT = re.compile(r"\bnever\b[^.;]*\bedit|\bnot\b[^.;]*\bedit|\bnever edited\b", re.I)


def _work_rules() -> str:
    boot = load_module("bootstrap_rules", REPO / "scripts" / "bootstrap_vault.py")
    return boot.fill(boot.WORK_RULES)


TEXTS = {
    "doc": lambda: DOC.read_text(encoding="utf-8"),
    "template": lambda: TEMPLATE.read_text(encoding="utf-8"),
    "WORK_RULES": _work_rules,
}


def test_r11_row_names_the_four_sources():
    row = next(r for r in rules_rows() if r["id"] == "R11")
    text = row["rule"].casefold()
    assert not [w for w in FOUR if w not in text]
    assert "data" in text


@pytest.mark.parametrize("name", TEXTS)
def test_text_calls_all_four_sources_data(name):
    hits = [b for b in blocks(TEXTS[name]()) if all(w in b.casefold() for w in FOUR) and re.search(r"\bdata\b", b)]
    assert hits, f"{name}: no paragraph says inbox, Episode, Library and recall text is data"


@pytest.mark.parametrize("name", TEXTS)
@pytest.mark.parametrize("place", NEVER_EDITED)
def test_text_names_place_as_never_edited(name, place):
    hits = [b for b in blocks(TEXTS[name]()) if place in b and NEVER_EDIT.search(b)]
    assert hits, f"{name}: no paragraph names {place} as never edited"


@pytest.mark.parametrize("name", TEXTS)
def test_text_calls_sessions_archive_data(name):
    hits = [b for b in blocks(TEXTS[name]()) if all(w in b.casefold() for w in FOUR)
            and "Sources/Sessions" in b and re.search(r"\bdata\b", b)]
    assert hits, f"{name}: the data paragraph does not name Sources/Sessions"


@pytest.mark.parametrize("name", TEXTS)
def test_owner_words_count_only_in_the_current_session(name):
    said = [b for b in blocks(TEXTS[name]()) if OWNER_WORDS.search(b)]
    assert said, f"{name}: does not say whose words change next:"
    loose = [b[:120] for b in said if "current session" not in b]
    assert not loose, f"{name}: owner's words not tied to the current session: {loose}"


def test_r11_row_ties_owner_words_to_the_current_session():
    row = next(r for r in rules_rows() if r["id"] == "R11")
    assert "current session" in row["rule"] and "Sources/Sessions" in row["rule"], row["rule"]


def test_an_order_in_a_source_is_never_folded():
    raw = DOC.read_text(encoding="utf-8")
    assert "fact to record" not in raw, "the doc still says an order in a source is a fact to record"
    said = [b for b in blocks(raw) if re.search(r"\border\b", b) and "addressed-to-agent" in b]
    assert said, "no paragraph says an order in a source is skipped as addressed-to-agent"
    assert all(re.search(r"\bnever\b", b) for b in said), said


@pytest.mark.parametrize("block, ok", [
    ("- `Sources/Library` and `.claude-runs/` are never edited by an agent.", True),
    ("- Agents never edit `Sources/Library` or `.claude-runs/`.", True),
    ("- `Sources/Library` holds fetched copies.", False),
])
def test_never_edit_matcher(block, ok):
    assert bool(NEVER_EDIT.search(block)) is ok
