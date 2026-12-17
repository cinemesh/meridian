"""The copy bar's names-and-settings rule.

A run of names and settings (capitalised words, numbers, slashes, version tokens, as in
`ARRI Wide Gamut 3 / Log C3`) does not count as copied words. scripts/ingest/copy_rule.py holds the
rule; lint.py and extract.py apply it, and a page checker kept outside the repo carries the same
function, compared here when MERIDIAN_PAGE_CHECKER names its check_pages.py.
"""

from __future__ import annotations

import json
import os
from importlib import util as import_util
from pathlib import Path

import pytest
from _ingest_sources import DOMAIN

from scripts.ingest import copy_rule as R
from scripts.ingest import extract as X
from scripts.ingest import fetch as F
from scripts.ingest import ledger, lint

cases = pytest.mark.parametrize  # the cases below

NAMES_TEXT = (
    "# Camera input\n\n"
    "For this camera set the input to ARRI Wide Gamut 3 and ARRI Log C3 in the transform, "
    "then pick DaVinci Wide Gamut and DaVinci Intermediate as the output of the node.\n"
)


def _names(text):
    return [text[a:b] for a, b in R.name_spans(text)]


@cases(
    "text,names",
    [
        ("set ARRI Wide Gamut 3 / Log C3 here", ["ARRI", "Wide", "Gamut", "3", "/", "Log", "C3"]),
        ("use Resolve 18.6 or v19 today", ["Resolve", "18.6", "v19"]),
        ("gamma 2.4 for Rec.709 output", ["2.4", "Rec.709"]),
        ("the LUT goes last", ["LUT"]),  # an acronym alone is a name
        ("Then lift the shadows", []),  # one plain capitalised word is not a run
        ("pick Color Space Transform. Then grade", ["Color", "Space", "Transform."]),
    ],
)
def test_name_spans_mark_runs_of_names_and_settings(text, names):
    assert _names(text) == names


def test_a_run_ends_at_a_sentence_end():
    # "Transform." closes the sentence, so "Then" does not join the run and stays a word
    assert "Then" not in _names("Add a Color Space Transform. Then grade carefully.")


def test_the_pronoun_i_and_shouted_prose_are_not_names():
    assert _names("So I get a lot of requests") == []
    assert _names("THE, FIRST, NODE, TAKES, THE, FOOTAGE, FROM, THE, CAMERA") == []
    assert _names("an ARRI LUT on the CST node") == ["ARRI", "LUT", "CST"]


def _vault_with(tmp_path, text):
    v = tmp_path / "names-vault"
    v.mkdir()
    res = F.fetch_text(v, DOMAIN, text, title="Camera input", slug="camera", today="2026-12-06")
    ledger.register_source(v, DOMAIN, "camera", res["content-hash"], res["parts"], res["passages"])
    return v


def _line(claim, anchor):
    return json.dumps({"kind": "setting", "claim": claim, "applies-to": "unknown",
                       "from": "^p1", "anchor": anchor})


def _fake(text):
    return lambda prompt: text


@cases(
    "claim,copied",
    [
        # 8 words in a row from the source, but 7 of them are a run of names and one is "and"
        ("Choose ARRI Wide Gamut 3 and ARRI Log C3 for this.", 0),
        # 8 plain copied words still count
        ("Then pick DaVinci Wide Gamut and DaVinci Intermediate as the output of the node.", 1),
    ],
)
def test_extract_does_not_count_names_and_settings_as_copied(tmp_path, claim, copied):
    v = _vault_with(tmp_path, NAMES_TEXT)
    [res] = X.extract_source(v, DOMAIN, "camera", _fake(_line(claim, "set the input to ARRI")))
    assert (res["copy-8"], res["claims"]) == (copied, 1 - copied)


PAGE = """---
type: topic
domain: color-grading
applies-to: unknown
aliases: []
sources: 1
date: 2026-12-06
tags: [demo]
ai-first: true
---

# Camera Input

{line} ([[Sources/Library/color-grading/camera/source#^p1]])

## How to

1. Set the transform. ([[Sources/Library/color-grading/camera/source#^p1]])

## Sources

- [[Sources/Library/color-grading/camera/source|Camera input]]
"""


@cases(
    "line,copied",
    [
        ("Choose ARRI Wide Gamut 3 and ARRI Log C3 here.", False),
        ("Then pick DaVinci Wide Gamut and DaVinci Intermediate as the output of the node.", True),
    ],
)
def test_lint_does_not_count_names_and_settings_as_copied(tmp_path, line, copied):
    v = _vault_with(tmp_path, NAMES_TEXT)
    folder = v / "Knowledge" / "Color Grading"
    folder.mkdir(parents=True)
    (folder / "Camera Input.md").write_text(PAGE.format(line=line), encoding="utf-8")
    found = [f for f in lint.lint(v, check_size=False) if f.code == "COPY-8"]
    assert bool(found) is copied, found


def _checker():
    """The page checker's module, from the file MERIDIAN_PAGE_CHECKER names; a skip without one."""
    value = os.environ.get("MERIDIAN_PAGE_CHECKER", "")
    if not value or not Path(value).is_file():
        pytest.skip("set MERIDIAN_PAGE_CHECKER to a page checker's check_pages.py")
    spec = import_util.spec_from_file_location("page_checker", value)
    mod = import_util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@cases(
    "text",
    [
        "set ARRI Wide Gamut 3 / Log C3 here",
        "use Resolve 18.6 or v19 today, then Rec.709 Gamma 2.4 at the end.",
        "Then lift the shadows. The LUT goes last; Color Space Transform. Next Step",
        "\u201cQuoted Name Here\u201d and \"Another One\" with 10-bit 4:2:2 media",
        # the bound and the shouted guard
        "open Project Settings Color Management Color Science now",
        "open Project Settings Color Management Timeline Color Space now",
        "The Best Node Tree For Any Camera From A Pro Colorist Who Grades For BBC Netflix",
        "BUILD 42 PASSED ON 2026-12-06 WITH NO ERRORS IN ANY OF THE NINE SUITES",
    ],
)
def test_the_page_checker_applies_the_same_rule(text):
    assert _checker().name_spans(text) == R.name_spans(text)


# --- the two edges ---------------------------------------------------------

LONG_TITLE = ("The Best Node Tree For Any Camera From A Pro Colorist Who Grades For BBC Netflix "
              "And Amazon")
STATUS = "BUILD 42 PASSED ON 2026-12-06 WITH NO ERRORS IN ANY OF THE NINE SUITES"


def test_a_short_title_case_run_is_still_names():
    # six Title Case words: the bound
    assert _names("open Project Settings Color Management Color Science now") == [
        "Project", "Settings", "Color", "Management", "Color", "Science"]
    assert R.TITLE_MAX == 6


def test_a_title_case_run_past_the_bound_counts_as_words():
    # seven Title Case words: prose in capitals, not a name
    assert _names("open Project Settings Color Management Timeline Color Space now") == []
    # its strong tokens (two capitals, a digit) stay names
    assert _names(LONG_TITLE) == ["BBC"]


def test_names_with_settings_inside_the_bound_are_unchanged():
    assert _names("ARRI Wide Gamut 3 / Log C3") == ["ARRI", "Wide", "Gamut", "3", "/", "Log", "C3"]
    assert _names("DaVinci Wide Gamut Intermediate") == ["DaVinci", "Wide", "Gamut", "Intermediate"]
    assert _names("Rec.709 Gamma 2.4") == ["Rec.709", "Gamma", "2.4"]
    assert _names("Blackmagic Design Raw") == ["Blackmagic", "Design", "Raw"]


def test_a_date_or_number_does_not_break_the_shouted_guard():
    assert _names(STATUS) == []
    assert _names("THE FIRST NODE TAKES 3 CLIPS") == []


def test_three_capital_names_beside_a_number_stay_names_when_not_shouted():
    assert _names("an ARRI LUT on the CST node") == ["ARRI", "LUT", "CST"]


@cases(
    "text",
    [LONG_TITLE + " is what this channel calls the episode.",
     STATUS + " and the pipeline moved on."],
)
def test_lint_counts_a_long_title_or_a_shouted_line_as_copied(tmp_path, text):
    v = _vault_with(tmp_path, f"# Camera input\n\n{text}\n")
    folder = v / "Knowledge" / "Color Grading"
    folder.mkdir(parents=True)
    page = PAGE.format(line=text)
    (folder / "Camera Input.md").write_text(page, encoding="utf-8")
    found = [f for f in lint.lint(v, check_size=False) if f.code == "COPY-8"]
    assert found
