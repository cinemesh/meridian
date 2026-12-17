"""scripts/ingest/lint.py: page template, cue-in-passage, copy bar, folder check."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ingest import lint as L

REPO = Path(__file__).resolve().parents[1]

DOM = "color-grading"
FOLDER = "Knowledge/Color Grading"
SRC_DIR = f"Sources/Library/{DOM}/yt-demo"
SRC = f"{SRC_DIR}/source"

P1 = ("So I get a lot of requests from people who want to learn how to grade particular camera "
      "profiles and in this episode we start from a clean timeline.")
P2 = ("Now I am not going to use automatic colour management because we want to work colour "
      "managed but do it by hand using colour space transforms for every camera.")
P3 = ("The first node takes the footage from the camera colour space into the DaVinci wide gamut "
      "working space and this node never changes for any clip.")
P4 = ("After that a second node returns the image to Rec 709 for the monitor so the look you "
      "build on top always sits in a stable place.")
PASSAGES = [(0, P1), (66, P2), (132, P3), (196, P4)]
CUE_STARTS_MS = [0, 30000, 66000, 100500, 132000, 160000, 196000, 250000]


def C(n, t, src=SRC):
    return f"([[{src}#^p{n}]] at {t})"


def source_md(passages=PASSAGES, duration="05:00"):
    out = ["---", "type: source", "video-id: demo", f'duration: "{duration}"', "---", ""]
    for i, (sec, text) in enumerate(passages, 1):
        out += [f"[{sec // 60:02d}:{sec % 60:02d}](https://youtu.be/demo?t={sec}) {text} ^p{i}", ""]
    return "\n".join(out)


def cues_tsv(starts=CUE_STARTS_MS):
    rows = "".join(f"{s}\t{s + 1000}\tcue {s}\n" for s in starts)
    return "start_ms\tend_ms\ttext\n" + rows


CLEAN = f"""---
type: topic
domain: {DOM}
applies-to: DaVinci Resolve (version not stated)
aliases: []
sources: 1
date: 2026-12-06
tags: [color-grading, resolve]
ai-first: true
---
# Camera Input Color Space

Colour managed grading starts by naming the camera colour space yourself. {C(2, "01:40")}

## How to

1. Add a first node and set its input to the camera colour space. {C(3, "02:12")}
2. Set that node's output to the working space. {C(3, "02:40")}

## Why

- Doing it by hand lets one tree serve every camera. {C(2, "01:06")}

## Gotchas

- Leave the node alone once it is set. (opinion) {C(4, "03:16")}

## Sources

- [[{SRC_DIR}/source|Demo video]]
"""

HUB = f"""---
type: hub
domain: {DOM}
date: 2026-12-06
tags: [color-grading]
ai-first: true
---
# Color Grading

Notes on grading in DaVinci Resolve.

## Pages

- [[Camera Input Color Space]]: naming the camera colour space by hand

## Sources

| Title | Channel | URL | Published | Applies to | Trust | Passages |
|---|---|---|---|---|---|---|
| [[{SRC_DIR}/source|Demo video]] | Demo | https://youtu.be/demo | 2023-12-02 | DaVinci Resolve | t3 | 4 |
"""


def put(vault, rel, text):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    put(v, f"{SRC}.md", source_md())
    put(v, f"{SRC_DIR}/cues.tsv", cues_tsv())
    put(v, f"{FOLDER}/Color Grading.md", HUB)
    put(v, f"{FOLDER}/Camera Input Color Space.md", CLEAN)
    return v


def plant(vault, old, new, page="Camera Input Color Space"):
    p = vault / FOLDER / f"{page}.md"
    text = p.read_text(encoding="utf-8")
    assert old in text, old
    p.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def codes(vault, **kw):
    kw.setdefault("check_size", False)
    return sorted(f.code for f in L.lint(vault, **kw) if f.severity == "deviation")


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        h.update(str(p.relative_to(root)).encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


# ---- the clean fixture ---------------------------------------------------------------------------


def test_clean_vault_has_no_findings(vault):
    assert L.lint(vault, check_size=False) == []


def test_missing_vault_folder_is_an_error(tmp_path):
    with pytest.raises(L.LintError):
        L.lint(tmp_path / "nope")


# ---- template checks: each planted problem reported once --------------------------------------

PLANTS = [
    ("fm key missing", "aliases: []\n", "", "FM-MISSING"),
    ("fm ai-first", "ai-first: true", "ai-first: false", "FM-VALUE"),
    ("fm date", "date: 2026-12-06", "date: 6 Dec 2026", "FM-VALUE"),
    ("fm type", "type: topic", "type: note", "FM-VALUE"),
    ("fm tags not inline", "tags: [color-grading, resolve]", "tags: color-grading", "FM-VALUE"),
    ("h1 mismatch", "# Camera Input Color Space", "# Something Else", "H1"),
    ("section order", "## Why\n", "## Gotchas\n", "SECTION-DUP"),
    ("section unknown", "## Why\n", "## Background\n", "SECTION-UNKNOWN"),
    ("section empty", "## Why\n", "## Why\n\n## Gotchas (x)\n", "SECTION-UNKNOWN"),
    ("no sources section", "\n## Sources\n\n- [[%s/source|Demo video]]\n" % SRC_DIR, "",
     "SECTION-REQUIRED"),
    ("summary missing",
     f"Colour managed grading starts by naming the camera colour space yourself. "
     f"{C(2, '01:40')}\n", "", "SUMMARY"),
    ("version notes", "## Gotchas\n", "## Version notes\n\n- Applies to 18. %s\n\n## Gotchas\n"
     % C(4, "03:16"), "VERSION-NOTES"),
    ("cite missing", f" {C(2, '01:06')}\n\n## Gotchas", "\n\n## Gotchas", "CITE-MISSING"),
    ("cite multi", f"every camera. {C(2, '01:06')}", f"every camera. {C(2, '01:06')} {C(2, '01:07')}",
     "CITE-MULTI"),
    ("cite position", f"working space. {C(3, '02:40')}", f"working space. {C(3, '02:40')} done",
     "CITE-POS"),
    ("cite format single digit", "at 02:40)", "at 2:40)", "CITE-FORMAT"),
    ("cite source missing", f"[[{SRC}#^p3]] at 02:40", f"[[{SRC_DIR}/gone#^p3]] at 02:40",
     "CITE-SOURCE"),
    ("cite outside library", f"[[{SRC}#^p3]] at 02:40", "[[Knowledge/Color Grading/Color "
     "Grading#^p3]] at 02:40", "CITE-SOURCE"),
    ("cite passage missing", f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p9]] at 02:40", "CITE-PASSAGE"),
    ("opinion position", "(opinion) " + C(4, "03:16"), C(4, "03:16") + " (opinion)",
     "CITE-POS"),
    ("opinion capital", "(opinion) ", "(Opinion) ", "OPINION-POS"),
    ("sources count", "sources: 1", "sources: 2", "SOURCES-COUNT"),
    ("sources not linked", f"- [[{SRC_DIR}/source|Demo video]]", "- nothing", "SOURCES-MISSING"),
    ("link broken", "Gotchas\n\n- Leave", "Gotchas\n\n- See [[Nowhere]]. Leave", "LINK-BROKEN"),
]


@pytest.mark.parametrize("old,new,code", [p[1:] for p in PLANTS], ids=[p[0] for p in PLANTS])
def test_planted_template_problem_reported_once(vault, old, new, code):
    plant(vault, old, new)
    found = codes(vault)
    assert code in found
    assert found.count(code) == 1, found


def test_section_order_reported_once(vault):
    text = (vault / FOLDER / "Camera Input Color Space.md").read_text(encoding="utf-8")
    why = "## Why\n\n- Doing it by hand lets one tree serve every camera. " + C(2, "01:06") + "\n\n"
    text = text.replace(why, "").replace("## Sources", why + "## Sources")
    (vault / FOLDER / "Camera Input Color Space.md").write_text(text, encoding="utf-8")
    assert codes(vault) == ["SECTION-ORDER"]


def test_empty_section_reported_once(vault):
    plant(vault, "## Gotchas\n\n- Leave the node alone once it is set. (opinion) "
          + C(4, "03:16") + "\n", "## History\n")
    assert codes(vault) == ["SECTION-EMPTY"]


def test_h1_must_be_unique(vault):
    plant(vault, "## Why\n", "# Another\n\n## Why\n")
    assert codes(vault) == ["H1"]


def test_summary_longer_than_three_sentences(vault):
    plant(vault, "yourself. ", "yourself. One. Two. Three. ")
    assert codes(vault) == ["SUMMARY"]


def test_size_small_and_large(vault):
    got = [f.code for f in L.lint(vault)]
    assert "SIZE-SMALL" in got
    plant(vault, "## Sources", "## Why\n\n" + ("- Filler line. " + C(2, "01:06") + "\n") * 1)
    put(vault, f"{FOLDER}/Big.md", CLEAN.replace("Camera Input Color Space", "Big")
        + "\n" + "x" * 9000)
    assert any(f.code == "SIZE-LARGE" and f.file.endswith("Big.md") for f in L.lint(vault))


def test_hub_is_exempt_from_size_limits(vault):
    assert not [f for f in L.lint(vault) if f.file.endswith("Color Grading.md")
                and f.code.startswith("SIZE")]


def test_table_needs_source_column_and_one_cite_per_row(vault):
    row = lambda t: f"| Canon | CLog3 | {C(3, t)} |"  # noqa: E731
    table = f"| Camera | Space | Source |\n|---|---|---|\n{row('02:12')}\n{row('02:40')}\n"
    plant(vault, "\n## Gotchas", "\n" + table + "\n## Gotchas")
    assert codes(vault) == []
    plant(vault, "| Camera | Space | Source |", "| Camera | Space | Where |")
    assert codes(vault) == ["TABLE-HEAD"]
    plant(vault, "| Canon | CLog3 | " + C(3, "02:12") + " |", "| Canon | CLog3 | none |")
    assert codes(vault) == ["TABLE-CITE", "TABLE-HEAD"]


def test_hub_lists_every_topic_page_and_every_cited_source(vault):
    put(vault, f"{FOLDER}/Another Topic.md", CLEAN.replace("Camera Input Color Space",
                                                          "Another Topic"))
    found = [(f.code, f.file) for f in L.lint(vault, check_size=False)]
    assert found == [("HUB-PAGES", f"{FOLDER}/Color Grading.md")]
    plant(vault, "| Title | Channel", "| Name | Channel", page="Color Grading")
    assert ("HUB-SOURCES", f"{FOLDER}/Color Grading.md") in [
        (f.code, f.file) for f in L.lint(vault, check_size=False)]


def test_notes_do_not_fail_the_run(vault):
    steps = "".join(f"{i}. Label {i}: value. {C(3, '02:12')}\n" for i in range(1, 5))
    plant(vault, "1. Add a first node", steps + "5. Add a first node")
    notes = [f for f in L.lint(vault, check_size=False)]
    assert [f.code for f in notes] == ["NOTE-TABLE"]
    assert notes[0].severity == "note"
    assert L.main([str(vault), "--no-size"]) == 0


# ---- cue in passage ---------------------------------------------------------------------------


def test_cue_time_outside_its_passage_is_one_finding(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 03:30")  # p4 starts at 03:16
    found = L.lint(vault, check_size=False)
    assert [f.code for f in found] == ["CITE-RANGE"]
    assert "^p3" in found[0].message and "02:12" in found[0].message


def test_cue_time_before_its_passage(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 01:00")
    assert codes(vault) == ["CITE-RANGE"]


def test_cue_time_at_the_next_passage_start_is_outside(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 03:16")
    assert codes(vault) == ["CITE-RANGE"]


def test_last_passage_runs_to_the_duration(vault):
    plant(vault, f"[[{SRC}#^p4]] at 03:16", f"[[{SRC}#^p4]] at 04:10")  # cue 250000 ms
    assert codes(vault) == []
    plant(vault, f"[[{SRC}#^p4]] at 04:10", f"[[{SRC}#^p4]] at 05:30")
    assert codes(vault) == ["CITE-RANGE"]


def test_time_inside_passage_but_no_cue_starts_there(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 02:50")
    found = L.lint(vault, check_size=False)
    assert [f.code for f in found] == ["CITE-CUE"]


def test_cue_table_is_optional(vault):
    (vault / SRC_DIR / "cues.tsv").unlink()
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 02:50")
    assert codes(vault) == []


def test_hour_form_is_used_from_an_hour(vault):
    put(vault, f"{SRC}.md", source_md([(0, P1), (3700, P2)], duration="1:30:00"))
    put(vault, f"{SRC_DIR}/cues.tsv", cues_tsv([0, 3725000]))
    plant(vault, f"[[{SRC}#^p3]] at 02:12", f"[[{SRC}#^p2]] at 1:02:05")
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p2]] at 1:02:05")
    plant(vault, f"[[{SRC}#^p2]] at 01:40", f"[[{SRC}#^p1]] at 00:00")
    plant(vault, f"[[{SRC}#^p2]] at 01:06", f"[[{SRC}#^p1]] at 00:00")
    plant(vault, f"[[{SRC}#^p4]] at 03:16", f"[[{SRC}#^p1]] at 00:00")
    assert codes(vault) == []
    plant(vault, "at 1:02:05)", "at 62:05)")
    assert codes(vault) == ["CITE-FORMAT"]


# ---- documents and chapter trees ------------------------------------------------------------------

DOC_DIR = f"Sources/Library/{DOM}/book"


def doc_page(cite):
    return (CLEAN.replace(f"[[{SRC_DIR}/source|Demo video]]", f"[[{DOC_DIR}/source|Book]]")
            .replace(f"[[{SRC}#^p2]] at 01:40", cite)
            .replace(f"[[{SRC}#^p2]] at 01:06", cite)
            .replace(f"[[{SRC}#^p3]] at 02:12", cite)
            .replace(f"[[{SRC}#^p3]] at 02:40", cite)
            .replace(f"[[{SRC}#^p4]] at 03:16", cite))


def doc_vault(vault, cite):
    put(vault, f"{DOC_DIR}/source.md",
        "---\ntype: source\nkind: pdf\n---\n\n(p. 12) " + P2 + " ^p1\n\n(p. 13) " + P3 + " ^p2\n")
    put(vault, f"{FOLDER}/Camera Input Color Space.md", doc_page(cite))
    h = (vault / FOLDER / "Color Grading.md")
    h.write_text(HUB.replace(f"{SRC_DIR}/source", f"{DOC_DIR}/source"), encoding="utf-8")


def test_document_citation_takes_a_page(vault):
    doc_vault(vault, f"[[{DOC_DIR}/source#^p1]] p. 12")
    assert codes(vault) == []


def test_document_citation_with_a_time_is_a_format_deviation(vault):
    doc_vault(vault, f"[[{DOC_DIR}/source#^p1]] at 01:00")
    assert set(codes(vault)) == {"CITE-FORMAT"}


def test_document_page_must_match_the_passage(vault):
    doc_vault(vault, f"[[{DOC_DIR}/source#^p1]] p. 99")
    assert set(codes(vault)) == {"CITE-PAGE"}


def doc_vault_no_pages(vault, cite):
    doc_vault(vault, cite)
    put(vault, f"{DOC_DIR}/source.md",
        "---\ntype: source\nkind: text\n---\n\n" + P2 + " ^p1\n\n" + P3 + " ^p2\n")


# A third form, the bare link, only for a part with no page numbers.
def test_a_part_without_pages_takes_the_bare_form(vault):
    doc_vault_no_pages(vault, f"[[{DOC_DIR}/source#^p1]]")
    assert codes(vault) == []


def test_a_part_without_pages_refuses_a_page(vault):
    doc_vault_no_pages(vault, f"[[{DOC_DIR}/source#^p1]] p. 12")
    assert set(codes(vault)) == {"CITE-FORMAT"}


def test_a_part_with_pages_refuses_the_bare_form(vault):
    doc_vault(vault, f"[[{DOC_DIR}/source#^p1]]")
    assert set(codes(vault)) == {"CITE-FORMAT"}


def test_a_video_refuses_the_bare_form(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40)", f"[[{SRC}#^p3]])")
    assert codes(vault) == ["CITE-FORMAT"]


def test_video_citation_with_a_page_is_a_format_deviation(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40)", f"[[{SRC}#^p3]] p. 4)")
    assert codes(vault) == ["CITE-FORMAT"]


def test_chapter_tree_citation_names_the_part(vault):
    tree = f"Sources/Library/{DOM}/tree"
    put(vault, f"{tree}/source.md", "---\ntype: source\npassages: 2\n---\n\n# T\n")
    put(vault, f"{tree}/01-a/01-x.md", f"---\ntype: source-part\n---\n\n(p. 2) {P2} ^p1\n")
    put(vault, f"{tree}/02-b/01-y.md", f"---\ntype: source-part\n---\n\n(p. 3) {P3} ^p2\n")
    good = f"([[{tree}/02-b/01-y#^p2]] p. 3)"
    page = CLEAN.replace(f"[[{SRC_DIR}/source|Demo video]]", f"[[{tree}/source|Tree]]")
    page = re.sub(r"\(\[\[[^\]]*#\^p\d\]\] at [0-9:]+\)", good, page)
    put(vault, f"{FOLDER}/Camera Input Color Space.md", page)
    (vault / FOLDER / "Color Grading.md").write_text(
        HUB.replace(f"{SRC_DIR}/source", f"{tree}/source"), encoding="utf-8")
    assert codes(vault) == []
    bad = page.replace(good, f"([[{tree}/01-a/01-x#^p2]] p. 3)", 1)
    put(vault, f"{FOLDER}/Camera Input Color Space.md", bad)
    assert codes(vault) == ["CITE-PASSAGE"]
    put(vault, f"{FOLDER}/Camera Input Color Space.md",
        page.replace(good, f"([[{tree}/source#^p2]] p. 3)", 1))
    assert codes(vault) == ["CITE-PASSAGE"]


# ---- the copy bar -----------------------------------------------------------------------------


def words(text, a, b):
    return " ".join(text.replace(".", "").split()[a:b])


def test_eight_copied_words_are_a_deviation_once(vault):
    run = words(P3, 0, 8)
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f"- Doing it by hand: {run} and more.")
    found = [f for f in L.lint(vault, check_size=False) if f.code == "COPY-8"]
    assert len(found) == 1 and found[0].severity == "deviation"


def test_seven_copied_words_are_fine(vault):
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f"- Doing it by hand: {words(P3, 0, 7)} and more.")
    assert codes(vault) == []


def test_copy_is_compared_after_case_and_punctuation(vault):
    run = words(P3, 0, 9).upper().replace(" ", ", ")
    plant(vault, "- Doing it by hand lets one tree serve every camera.", f"- X: {run}.")
    assert codes(vault) == ["COPY-8"]


def test_citation_text_is_ignored_by_the_copy_check(vault):
    # a source folder named with eight words that also occur in a passage
    long = "so-i-get-a-lot-of-requests-from-people"
    assert L.lint(vault, check_size=False) == []
    put(vault, f"Sources/Library/{DOM}/{long}/source.md", source_md())
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[Sources/Library/{DOM}/{long}/source#^p3]] at 02:40")
    assert "COPY-8" not in codes(vault)


def test_one_quoted_sentence_per_page_is_allowed(vault):
    quote = words(P3, 0, 12)
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f'- He says "{quote}" about it.')
    assert codes(vault) == []


def test_a_second_quoted_sentence_is_a_deviation(vault):
    q1, q2 = words(P3, 0, 12), words(P4, 0, 12)
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f'- He says "{q1}" about it.')
    plant(vault, "- Leave the node alone once it is set.", f'- He also says "{q2}" there.')
    found = [f for f in L.lint(vault, check_size=False) if f.code == "COPY-8"]
    assert len(found) == 1 and "second quoted" in found[0].message


def test_curly_quotes_count_as_quotes(vault):
    quote = words(P3, 0, 12)
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f"- He says \u201c{quote}\u201d about it.")
    assert codes(vault) == []


def test_a_run_that_leaves_the_quotes_is_a_deviation(vault):
    run = words(P3, 0, 14)
    cut = " ".join(run.split()[:6])
    rest = " ".join(run.split()[6:])
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f'- He says "{cut}" {rest} about it.')
    assert codes(vault) == ["COPY-8"]


def test_the_copy_bar_compares_only_cited_sources(vault):
    put(vault, f"Sources/Library/{DOM}/other/source.md", source_md([(0, "Alpha " + P1)]))
    plant(vault, "- Doing it by hand lets one tree serve every camera.",
          f"- Doing it by hand: {words(P1, 0, 9)}.")
    assert codes(vault) == ["COPY-8"]  # P1 is in the cited demo source


# ---- folder check ------------------------------------------------------------------------------


def test_domain_folder_holds_only_top_level_md(vault):
    put(vault, f"{FOLDER}/notes.txt", "x")
    (vault / FOLDER / "sub").mkdir()
    put(vault, f"{FOLDER}/sub/Deep.md", "x")
    found = [(f.code, f.file) for f in L.lint(vault, check_size=False)]
    assert found == [("FOLDER", f"{FOLDER}/notes.txt"), ("FOLDER", f"{FOLDER}/sub")]


def test_knowledge_skills_is_not_a_domain_folder(vault):
    put(vault, "Knowledge/Skills/thing/SKILL.md", "---\nname: x\n---\n")
    put(vault, "Knowledge/Skills/thing/extra.txt", "x")
    assert L.lint(vault, check_size=False) == []


def test_domain_argument_limits_the_run(vault):
    put(vault, "Knowledge/Other/stray.txt", "x")
    assert [f.code for f in L.lint(vault, check_size=False)] == ["FOLDER"]
    assert L.lint(vault, domain="Color Grading", check_size=False) == []
    with pytest.raises(L.LintError):
        L.lint(vault, domain="../x")


# ---- the Map markers are skipped -----------------------------------------------------------------

MAP_BODY = (f"- [[Not A Page]] {words(P3, 0, 12)}\n- [[Elsewhere/Thing]] more text, no citation\n")


def test_map_section_is_skipped(vault):
    plant(vault, "## Sources\n", f"## Map\n\n{MAP_BODY}\n## Sources\n")
    assert L.lint(vault, check_size=False) == []


def test_map_markers_are_skipped(vault):
    plant(vault, "## Sources\n",
          f"<!-- map:start -->\n{MAP_BODY}<!-- map:end -->\n\n## Sources\n")
    assert L.lint(vault, check_size=False) == []


def test_map_skip_does_not_hide_the_rest(vault):
    plant(vault, "## Sources\n", f"## Map\n\n{MAP_BODY}\n## Sources\n")
    plant(vault, "- Doing it by hand lets one tree serve every camera. " + C(2, "01:06"),
          "- Doing it by hand lets one tree serve every camera.")
    assert codes(vault) == ["CITE-MISSING"]


def test_line_numbers_survive_a_skipped_map(vault):
    plant(vault, "## Sources\n", f"## Map\n\n{MAP_BODY}\n## Sources\n")
    plant(vault, f"[[{SRC}#^p4]] at 03:16", f"[[{SRC}#^p4]] at 09:99")
    (finding,) = L.lint(vault, check_size=False)
    lines = (vault / FOLDER / "Camera Input Color Space.md").read_text(encoding="utf-8").split("\n")
    assert "09:99" in lines[finding.line - 1]


# ---- read-only, once, CLI ---------------------------------------------------------------------------


def test_lint_edits_nothing(vault):
    plant(vault, "aliases: []\n", "")
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 03:30")
    put(vault, f"{FOLDER}/notes.txt", "x")
    before = tree_hash(vault)
    L.lint(vault)
    L.main([str(vault)])
    assert tree_hash(vault) == before


def test_findings_are_stable_and_unique(vault):
    plant(vault, "aliases: []\n", "")
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 03:30")
    a, b = L.lint(vault, check_size=False), L.lint(vault, check_size=False)
    assert a == b
    keys = [(f.file, f.line, f.code, f.message) for f in a]
    assert len(keys) == len(set(keys)) == 2


def test_same_problem_on_two_lines_is_two_findings(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[{SRC}#^p3]] at 03:30")
    plant(vault, f"[[{SRC}#^p3]] at 02:12", f"[[{SRC}#^p3]] at 03:31")
    assert codes(vault) == ["CITE-RANGE", "CITE-RANGE"]


def run_cli(vault, *args):
    return subprocess.run([sys.executable, "-m", "scripts.ingest.lint", str(vault), *args],
                          cwd=REPO, capture_output=True, text=True, encoding="utf-8")


def test_cli_exit_codes_and_line_format(vault):
    ok = run_cli(vault, "--no-size")
    assert ok.returncode == 0, ok.stderr
    plant(vault, "aliases: []\n", "")
    bad = run_cli(vault, "--no-size")
    assert bad.returncode == 1
    line = next(ln for ln in bad.stdout.splitlines() if "FM-MISSING" in ln)
    assert line.startswith(f"{FOLDER}/Camera Input Color Space.md:1: deviation FM-MISSING ")


def test_cli_json(vault):
    plant(vault, "aliases: []\n", "")
    out = run_cli(vault, "--no-size", "--json")
    data = json.loads(out.stdout)
    assert data[0]["code"] == "FM-MISSING" and data[0]["severity"] == "deviation"
    assert set(data[0]) == {"file", "line", "severity", "code", "message"}


def test_module_imports_no_engine_or_server_and_writes_nothing():
    src = (REPO / "scripts" / "ingest" / "lint.py").read_text(encoding="utf-8")
    imports = [ln for ln in src.splitlines() if ln.startswith(("import ", "from "))]
    assert not [ln for ln in imports if "vault_ops" in ln or "server" in ln]
    assert "write_text" not in src and ".write(" not in src and '"w"' not in src
    assert src.isascii()


# ---- line numbers, bracket-led passages, '..' in a cited path --------------


def test_summary_line_number_with_a_blank_line_before_the_h1(vault):
    plant(vault, "---\n# Camera", "---\n\n# Camera")
    plant(vault, f"[[{SRC}#^p2]] at 01:40", f"[[{SRC}#^p2]] at 09:50")
    (finding,) = L.lint(vault, check_size=False)
    lines = (vault / FOLDER / "Camera Input Color Space.md").read_text(encoding="utf-8").split("\n")
    assert "09:50" in lines[finding.line - 1]


def test_bracket_led_document_passage_is_recognised(vault):
    doc = f"Sources/Library/{DOM}/web"
    put(vault, f"{doc}/source.md", "---\ntype: source\nkind: html\n---\n\n[1] Smith wrote it. ^p1\n")
    page = re.sub(r"\(\[\[[^\]]*#\^p\d\]\] at [0-9:]+\)", f"([[{doc}/source#^p1]])", CLEAN)
    page = page.replace(f"[[{SRC_DIR}/source|Demo video]]", f"[[{doc}/source|Web]]")
    put(vault, f"{FOLDER}/Camera Input Color Space.md", page)
    put(vault, f"{FOLDER}/Color Grading.md", HUB.replace(f"{SRC_DIR}/source", f"{doc}/source"))
    assert codes(vault) == []


def test_dotdot_in_a_cited_path_is_refused(vault):
    plant(vault, f"[[{SRC}#^p3]] at 02:40", f"[[Sources/Library/../Library/{DOM}/yt-demo/source#^p3]] at 02:40")
    assert "CITE-SOURCE" in codes(vault)


# ---- a unit may end with citations of different sources ----------------------------

SRC2_DIR = f"Sources/Library/{DOM}/yt-other"
SRC2 = f"{SRC2_DIR}/source"
ONE = f"working space. {C(3, '02:40')}"


def _second_source(vault):
    put(vault, f"{SRC2}.md", source_md())
    put(vault, f"{SRC2_DIR}/cues.tsv", cues_tsv())
    plant(vault, "sources: 1", "sources: 2")
    plant(vault, f"- [[{SRC_DIR}/source|Demo video]]",
          f"- [[{SRC_DIR}/source|Demo video]]\n- [[{SRC2}|Other video]]")
    row = f"| [[{SRC2}|Other video]] | Other | https://youtu.be/other | 2024-01-02 | DaVinci Resolve | t3 | 4 |\n"
    p = vault / FOLDER / "Color Grading.md"
    p.write_text(p.read_text(encoding="utf-8") + row, encoding="utf-8", newline="\n")


def test_adjacent_citations_of_different_sources_may_end_a_unit(vault):
    _second_source(vault)
    plant(vault, ONE, f"{ONE} {C(3, '02:40', SRC2)}")
    assert codes(vault) == []


def test_two_citations_of_one_source_beside_another_are_still_multi(vault):
    _second_source(vault)
    plant(vault, ONE, f"{ONE} {C(3, '02:41')} {C(3, '02:40', SRC2)}")
    assert "CITE-MULTI" in codes(vault)


def test_citations_of_different_sources_apart_are_still_multi(vault):
    _second_source(vault)
    plant(vault, ONE, f"working {C(3, '02:40', SRC2)} space. {C(3, '02:40')}")
    assert "CITE-MULTI" in codes(vault)


def test_a_missing_second_source_is_still_flagged(vault):
    _second_source(vault)
    plant(vault, ONE, f"{ONE} {C(3, '02:40', SRC_DIR + '-gone/source')}")
    found = codes(vault)
    assert "CITE-SOURCE" in found and "CITE-MULTI" not in found


def test_the_opinion_mark_goes_before_a_group_of_citations(vault):
    _second_source(vault)
    plant(vault, f"(opinion) {C(4, '03:16')}", f"(opinion) {C(4, '03:16')} {C(4, '03:16', SRC2)}")
    assert codes(vault) == []


@pytest.mark.parametrize("a,b,same", [
    ("Sources/Library/d/doc/01-intro/02-setup", "Sources/Library/d/doc/03-nodes/01-serial", True),
    ("Sources/Library/d/doc/source", "Sources/Library/d/other/source", False),
])
def test_a_source_is_its_folder_not_its_part(a, b, same):
    assert (L.source_key(a) == L.source_key(b)) is same
