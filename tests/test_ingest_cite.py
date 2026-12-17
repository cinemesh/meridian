"""scripts/ingest/cite.py: anchors resolved to citations by code.

Each test builds a source through fetch.py in a temp vault (tests/_ingest_sources.py, our own
text). No model, no network.
"""

from __future__ import annotations

import os
import stat
import subprocess

import pytest
from _ingest_sources import (
    DOMAIN,
    REPEAT_LONG,
    paged_source,
    repeat_source,
    text_source,
    tree_source,
    video_source,
)

from scripts.ingest import cite as C
from scripts.ingest import fetch as F
from scripts.ingest import lint as LINT

LIB = f"Sources/Library/{DOMAIN}"


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    return v


@pytest.fixture
def video(vault):
    slug, _ = video_source(vault, register=False)
    return C.load_part(vault, DOMAIN, slug)


def _link(slug, part="source"):
    return f"{LIB}/{slug}/{part}"


# --- normalising ---------------------------------------------------------------


def test_normalise_nfc_casefold_punctuation_whitespace():
    assert C.normalise("  Lift  the\tSHADOWS,\n until... ") == "lift the shadows until"
    assert C.normalise("Cafe\u0301 don't") == C.normalise("CAF\u00c9 dont")


def test_normalise_decodes_the_inert_caret_fetch_writes():
    assert C.normalise("see note &#94;p2") == C.normalise("see note ^p2")


# --- video: the cue where the anchor begins -------------------------------------------


def test_video_anchor_gives_the_start_of_its_cue(video):
    c = C.resolve(video, "^p1-^p1", "a neutral grey card in the first shot")
    assert (c.n, c.time_ms, c.clamped) == (1, 30_000, False)
    assert c.cite == f"([[{_link('yt-test-channel-grading-basics')}#^p1]] at 00:30)"


def test_anchor_spanning_two_cues_takes_the_cue_where_it_begins(video):
    c = C.resolve(video, "^p3-^p3", "the finished project with its media")
    assert c.time_ms == 160_000
    assert c.cite.endswith("#^p3]] at 02:40)")


def test_a_range_cites_the_passage_that_holds_the_anchor(video):
    c = C.resolve(video, "^p1-^p2", "use a separate node for each idea")
    assert (c.n, c.time_ms) == (2, 80_000)
    assert "#^p2]] at 01:20)" in c.cite


def test_anchor_outside_its_range_is_a_miss(video):
    with pytest.raises(C.AnchorMiss):
        C.resolve(video, "^p1-^p1", "grain should be added last so")


def test_case_and_punctuation_do_not_matter(video):
    c = C.resolve(video, "^p1", "WAVEFORM. Lift the shadows -- until")
    assert c.time_ms == 0  # the anchor begins in the first cue, at "waveform"


def test_a_partial_word_is_not_a_match(video):
    with pytest.raises(C.AnchorMiss):
        C.resolve(video, "^p1", "tart every grade by checking")


@pytest.mark.parametrize("anchor", ["three words only", " ".join(["word"] * 13), "", "... !!"])
def test_anchor_must_be_4_to_12_words(video, anchor):
    with pytest.raises(ValueError, match="4 to 12"):
        C.resolve(video, "^p1", anchor)


@pytest.mark.parametrize("frm", ["p1", "^p2-^p1", "^p0", "^p4", "^p1-^p4", "^p1 - ^p2 x", 3])
def test_a_bad_or_out_of_part_range_is_refused(video, frm):
    with pytest.raises(ValueError):
        C.resolve(video, frm, "start every grade by checking")


def test_a_range_written_with_spaces_is_read(video):
    assert C.resolve(video, " ^p1 - ^p2 ", "the second pass is where").n == 2


def test_past_an_hour_the_time_is_h_mm_ss(vault):
    slug, _ = video_source(vault, slug="yt-late", offset_s=3600, register=False)
    c = C.resolve(C.load_part(vault, DOMAIN, slug), "^p1", "a neutral grey card in the")
    assert c.cite.endswith("#^p1]] at 1:00:30)")


def test_clock():
    assert C.clock(0) == "00:00"
    assert C.clock(59_999) == "00:59"
    assert C.clock(3_599_000) == "59:59"
    assert C.clock(3_600_000) == "1:00:00"
    assert C.clock(37_230_000) == "10:20:30"


def test_a_cue_shared_with_the_next_passage_falls_back_to_the_passage_start(vault):
    # The cue at 60 s ends ^p1's last sentence and starts ^p2, so ^p2 starts at 60 s too. An anchor
    # there begins in a cue that starts at ^p2's start, outside ^p1's range: the time falls back to
    # ^p1's start, so lint's range check still holds, and the fallback is flagged.
    cues = [
        (0, "Open the colour page first."),
        (30, "Pick the clip you want to balance."),
        (60, "Save the node structure as a still now. The second pass builds the look."),
        (70, "Then add a node for the look itself."),
    ]
    slug, _ = video_source(vault, cues, slug="yt-shared", register=False)
    part = C.load_part(vault, DOMAIN, slug)
    assert [part.passages[n].start_ms for n in (1, 2)] == [0, 60_000]
    c = C.resolve(part, "^p1", "save the node structure as")
    assert (c.n, c.time_ms, c.clamped) == (1, 0, True)
    assert c.cite.endswith("#^p1]] at 00:00)")


def test_cue_table_out_of_step_with_source_md_is_an_error(vault):
    slug, res = video_source(vault, register=False)
    cues = vault / res["source"] / "cues.tsv"
    cues.chmod(stat.S_IWRITE | stat.S_IREAD)
    cues.write_text("start_ms\tend_ms\ttext\n0\t5000\tSomething else entirely.\n", encoding="utf-8")
    with pytest.raises(C.CiteError, match="cues.tsv"):
        C.load_part(vault, DOMAIN, slug)


# --- locate: the whole anchor, then resolve at its place -------------------


def test_locate_finds_a_long_anchor_where_it_begins(vault):
    slug, _ = repeat_source(vault, register=False)
    part = C.load_part(vault, DOMAIN, slug)
    at = C.locate(part, "^p1-^p2", REPEAT_LONG)
    assert part.spans[2][0] <= at < part.spans[2][1]
    first12 = " ".join(REPEAT_LONG.split()[:12])
    assert C.resolve(part, "^p1-^p2", first12).n == 1  # the prefix alone is found in ^p1 first
    c = C.resolve(part, "^p1-^p2", first12, at=at)
    assert (c.n, c.cite) == (2, f"([[{_link(slug)}#^p2]])")


def test_locate_refuses_an_invented_tail(vault):
    slug, _ = repeat_source(vault, register=False)
    part = C.load_part(vault, DOMAIN, slug)
    with pytest.raises(C.AnchorMiss):
        C.locate(part, "^p1-^p2", REPEAT_LONG.replace("very slowly", "by two stops"))


@pytest.mark.parametrize("anchor", ["three words only", "", "... !!"])
def test_locate_needs_4_words(vault, anchor):
    slug, _ = repeat_source(vault, register=False)
    with pytest.raises(ValueError):
        C.locate(C.load_part(vault, DOMAIN, slug), "^p1-^p2", anchor)


def test_resolve_at_a_place_the_anchor_is_not_is_a_miss(vault):
    slug, _ = repeat_source(vault, register=False)
    part = C.load_part(vault, DOMAIN, slug)
    first12 = " ".join(REPEAT_LONG.split()[:12])
    with pytest.raises(C.AnchorMiss):
        C.resolve(part, "^p1-^p2", first12, at=part.spans[2][0] + 4)  # mid-word
    with pytest.raises(C.AnchorMiss):
        C.resolve(part, "^p2-^p2", first12, at=part.spans[1][0])  # before the range


def test_resolve_at_a_video_place_takes_that_cue(video):
    part = video
    long = "use a separate node for each idea so you can switch it off later"
    at = C.locate(part, "^p1-^p3", long)
    c = C.resolve(part, "^p1-^p3", "use a separate node for each idea so you can switch", at=at)
    assert c.cite.endswith("#^p2]] at 01:20)")


# --- documents: the page is the locator ----------------------------------------------------


def test_document_without_pages_cites_the_block_alone(vault):
    slug, _ = text_source(vault, register=False)
    c = C.resolve(C.load_part(vault, DOMAIN, slug), "^p1-^p3", "covered in a warm place")
    assert (c.n, c.page, c.time_ms) == (2, None, None)
    assert c.cite == f"([[{_link(slug)}#^p2]])"


def test_document_with_pages_cites_the_page(vault):
    slug, _ = paged_source(vault, register=False)
    c = C.resolve(C.load_part(vault, DOMAIN, slug), "^p2", "red, green and blue side by side")
    assert c.cite == f"([[{_link(slug)}#^p2]] p. 13)"


@pytest.mark.parametrize(
    "make,frm,anchor,form",
    [
        (text_source, "^p2", "covered in a warm place", "bare"),
        (paged_source, "^p2", "red, green and blue side by side", "page"),
        (video_source, "^p2", "a separate node for each idea", "time"),
    ],
)
def test_every_cite_form_is_one_lint_accepts(vault, make, frm, anchor, form):
    """Lint takes the same three forms, and the bare one only without pages."""
    slug, _ = make(vault, register=False)
    c = C.resolve(C.load_part(vault, DOMAIN, slug), frm, anchor)
    m = LINT._CITE_RE.fullmatch(c.cite)
    assert m is not None, c.cite
    got = "time" if m.group("t") else "page" if m.group("pg") else "bare"
    assert got == form
    src = LINT._Source(vault / f"{LIB}/{slug}/source.md")
    assert src.has_pages == (form == "page")


def test_the_page_prefix_is_not_part_of_the_anchor_text(vault):
    slug, _ = paged_source(vault, register=False)
    with pytest.raises(C.AnchorMiss):
        C.resolve(C.load_part(vault, DOMAIN, slug), "^p2", "p 13 a parade scope")


def test_tree_part_cites_its_own_file(vault):
    slug, res = tree_source(vault, register=False)
    part = C.load_part(vault, DOMAIN, slug, "01-getting-started/02-saving-work.md")
    assert (part.first, part.last) == (3, 3)
    c = C.resolve(part, "^p3", "save themselves every few minutes")
    assert c.cite == f"([[{_link(slug, '01-getting-started/02-saving-work')}#^p3]] p. 5)"
    with pytest.raises(ValueError):  # ^p1 lives in another part
        C.resolve(part, "^p1", "open the project manager from")


def test_tree_source_md_holds_no_passages(vault):
    slug, _ = tree_source(vault, register=False)
    with pytest.raises(C.CiteError, match="part"):
        C.load_part(vault, DOMAIN, slug)


def test_an_inert_caret_line_still_matches_its_anchor(vault):
    text = (
        "# Notes\n\nThe marker in the old manual was written as ^p2\n\nA second paragraph here.\n"
    )
    res = F.fetch_text(vault, DOMAIN, text, title="Notes", slug="notes", today="2026-12-06")
    assert "&#94;p2" in (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    c = C.resolve(C.load_part(vault, DOMAIN, "notes"), "^p1", "manual was written as ^p2")
    assert c.n == 1


# --- names and paths ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "domain,source,part",
    [
        ("../x", "s", "source.md"),
        (DOMAIN, "..", "source.md"),
        (DOMAIN, "a/b", "source.md"),
        (DOMAIN, "s", "../source.md"),
        (DOMAIN, "s", "notes.txt"),
        (DOMAIN, "s", "C:/x/source.md"),
    ],
)
def test_bad_names_refused(vault, domain, source, part):
    with pytest.raises(C.CiteError):
        C.load_part(vault, domain, source, part)


def test_a_source_reached_through_a_junction_is_refused(vault, tmp_path):
    outside = tmp_path / "outside-vault"
    outside.mkdir()
    slug, _ = video_source(outside, register=False)
    (vault / "Sources" / "Library").mkdir(parents=True)
    link = vault / "Sources" / "Library" / DOMAIN
    target = outside / "Sources" / "Library" / DOMAIN
    if os.name == "nt":
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True
        )
        if made.returncode != 0:
            pytest.skip("cannot create a junction here")
    else:
        link.symlink_to(target, target_is_directory=True)
    with pytest.raises(C.CiteError, match="link"):
        C.load_part(vault, DOMAIN, slug)
