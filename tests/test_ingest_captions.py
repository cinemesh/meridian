"""scripts/ingest/captions.py and the cue side of passages.py.

Tracks, the cue table and the content hash.
"""

import hashlib
import json
import os
from pathlib import Path

import pytest

from scripts.ingest.captions import Cue, choose_track, cue_text, cues_tsv, dedupe, parse_vtt
from scripts.ingest.passages import content_hash, cue_passages

FIX = Path(__file__).parent / "fixtures" / "ingest"

# The synthetic VTT's canonical text, written out by hand: tags and entities gone, the two-line cue
# on one line with its double space collapsed, the rolling duplicate dropped, "cafe" + U+0301
# composed (NFC).
SYNTH_TEXT = (
    "So, the first node is a colour space transform.\n"
    "Lift comes before gamma & gain.\n"
    "The café look is an opinion.\n"
    "Save the tree.\n"
)
SYNTH_HASH = "sha256:33c56b5b5ebda66036601c53d836d1f463cb8c7d622c20285b08f10769a1d07e"


def _synth() -> str:
    # LF first: a core.autocrlf=true checkout writes the fixture with CRLF
    return (FIX / "human-en-gb.vtt").read_bytes().decode("utf-8").replace("\r\n", "\n")


# ---- caption track ---------------------------------------------------------------------------


def test_human_en_gb_beats_auto_en():
    info = json.loads((FIX / "ytdlp-info-en-gb.json").read_text(encoding="utf-8"))
    assert choose_track(info) == ("human", "en-GB")


@pytest.mark.parametrize(
    "subs,auto,want",
    [
        ({"en": [{}], "en-GB": [{}]}, {"en": [{}]}, ("human", "en")),
        ({"en-US": [{}], "en-GB": [{}]}, {"en": [{}]}, ("human", "en-GB")),
        ({"fr": [{}], "live_chat": [{}]}, {"en": [{}], "en-orig": [{}]}, ("auto", "en")),
        ({"fr": [{}]}, {"en-orig": [{}], "de": [{}]}, None),
        ({}, {}, None),
        (None, None, None),
    ],
)
def test_track_preference_order(subs, auto, want):
    assert choose_track({"subtitles": subs, "automatic_captions": auto}) == want


def test_a_track_with_no_formats_is_not_offered():
    assert choose_track({"subtitles": {"en": []}, "automatic_captions": {"en": [{}]}}) == (
        "auto",
        "en",
    )


# ---- VTT parsing and de-duplication --------------------------------------------------------------


def test_vtt_cues_and_times():
    cues = dedupe(parse_vtt(_synth()))
    assert [c.text for c in cues] == SYNTH_TEXT.splitlines()
    assert cues[0] == Cue(500, 2000, "So, the first node is a colour space transform.")
    # the dropped duplicate extends the cue it repeats
    assert (cues[1].start_ms, cues[1].end_ms) == (2000, 4260)
    assert (cues[3].start_ms, cues[3].end_ms) == (3723004, 3725000)


def test_auto_rolling_lines_removed():
    cues = dedupe(parse_vtt((FIX / "auto-en-rolling.vtt").read_text(encoding="utf-8")))
    assert [c.text for c in cues] == [
        "so I get a lot of requests of people",
        "wanting me to show them how to grade",
        "particular camera profiles",
    ]
    assert [c.start_ms for c in cues] == [160, 2120, 3480]


# ---- the cue hash ----------------------------------------------------------------------------


def test_synthetic_vtt_gives_its_hand_computed_hash():
    assert hashlib.sha256(SYNTH_TEXT.encode("utf-8")).hexdigest() == SYNTH_HASH.split(":")[1]
    text = cue_text(dedupe(parse_vtt(_synth())))
    assert text == SYNTH_TEXT
    assert content_hash(text) == SYNTH_HASH


@pytest.mark.parametrize("variant", ["crlf", "bom", "cr", "bom+crlf"])
def test_cue_hash_equal_across_crlf_and_bom(variant):
    raw = _synth()
    if "crlf" in variant:
        raw = raw.replace("\n", "\r\n")
    if variant == "cr":
        raw = raw.replace("\n", "\r")
    if "bom" in variant:
        raw = "﻿" + raw
    assert content_hash(cue_text(dedupe(parse_vtt(raw)))) == SYNTH_HASH


# ---- the cue table ---------------------------------------------------------------------------


def test_cue_table_columns_and_rows():
    tsv = cues_tsv(dedupe(parse_vtt(_synth())))
    lines = tsv.split("\n")
    assert lines[0] == "start_ms\tend_ms\ttext"
    assert lines[1] == "500\t2000\tSo, the first node is a colour space transform."
    assert lines[3] == "4260\t7000\tThe café look is an opinion."
    assert tsv.endswith("\n") and "\r" not in tsv
    assert len(lines) == 1 + 4 + 1  # header, 4 cues, the empty string after the last LF


# ---- passages over cues (the pilot's rule) -------------------------------------------------------


def _cues(spec):
    return [Cue(int(s * 1000), int(s * 1000) + 1000, t) for s, t in spec]


def test_passage_closes_at_first_sentence_end_after_60s():
    cues = _cues([(0, "One."), (30, "Two."), (61, "Three."), (62, "Four.")])
    assert cue_passages(cues) == [(0, "One. Two. Three."), (62000, "Four.")]


def test_passage_hard_limits_90s_and_1500_chars():
    long = "word " * 297 + "end."  # 1,489 characters: with the next sentence it passes 1,500
    assert cue_passages(_cues([(0, long), (5, "Short one here.")])) == [
        (0, long),
        (5000, "Short one here."),
    ]
    assert cue_passages(_cues([(0, "One."), (95, "Two.")])) == [(0, "One."), (95000, "Two.")]


def test_a_sentence_is_never_cut():
    cues = _cues([(0, "Start of a sentence that"), (95, "never ends")])
    assert cue_passages(cues) == [(0, "Start of a sentence that never ends")]


def test_passage_time_is_the_cue_where_the_sentence_starts():
    cues = _cues([(0, "Intro."), (61, "Spans"), (65, "two cues. Then"), (70, "more.")])
    assert cue_passages(cues) == [(0, "Intro. Spans two cues."), (65000, "Then more.")]


# ---- a real transcript (local only: the captions cannot be committed) -------------------------------------

PILOT_HASH = "sha256:e3c2f204c20d2bdf7d04e1ca885ba35bb71c035d4d86a6550892edebda3ba51d"


@pytest.mark.skipif(
    not os.environ.get("MERIDIAN_PILOT_VTT"),
    reason="local only: set MERIDIAN_PILOT_VTT to the caption file (.vtt) whose hash this test pins",
)
def test_pilot_transcript_reproduces_its_hash_and_passages():
    cues = dedupe(parse_vtt(Path(os.environ["MERIDIAN_PILOT_VTT"]).read_text(encoding="utf-8")))
    assert content_hash(cue_text(cues)) == PILOT_HASH
    assert len(cues) == 407
    src = os.environ.get("MERIDIAN_PILOT_SOURCE")
    if src:  # the pilot's raw copy: the same 21 passages, start seconds and text
        body = Path(src).read_text(encoding="utf-8").split("\n---\n", 1)[1]
        want = []
        for block in body.strip().split("\n\n"):
            link, rest = block.split(") ", 1)
            want.append((int(link.rsplit("=", 1)[1]), rest.rsplit(" ^p", 1)[0]))
        got = [(ms // 1000, text) for ms, text in cue_passages(cues)]
        assert got == want
