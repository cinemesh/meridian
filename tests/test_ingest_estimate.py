"""The cost estimate an ingest prints before any model call.

estimate.py's arithmetic on made-up pieces, the window and floor counts on a fixture text, the block's
labels, and a prediction check: the real orchestrator, run with recording fake models, makes exactly
the extract calls the estimate counted, with prompts whose characters / 4 sum to its Sonnet figure.
Nothing here calls a network or a model.
"""

from __future__ import annotations

import json
import math

import pytest
from _ingest_run_fakes import (
    DOMAIN,
    KNOW,
    TEXT_SLUG,
    TODAY,
    VIDEO_SLUG,
    VIDEO_URL,
    CitingExtract,
    PageFold,
    git_vault,
    text_file,
    transcript_api,
    yt_run,
)
from _ingest_sources import long_source, tree_source

from scripts.ingest import cite, estimate
from scripts.ingest import extract as X
from scripts.ingest import fold as FD
from scripts.ingest import ingest as IG
from scripts.ingest import launch as L

PROBE = math.ceil(len(L.PROBE_PROMPT) / 4)
CALL = estimate.CALL_OVERHEAD
FOLD_TURNS = estimate.FOLD_TURN_ALLOWANCE


# --- (a) arithmetic ------------------------------------------------------------------------------


def test_tokens_are_characters_over_four_rounded_up_per_piece():
    assert [estimate.tokens("x" * n) for n in (10, 11, 4000)] == [3, 3, 1000]
    assert estimate.total_tokens(["x" * 10, "x" * 11, "x" * 4000]) == 1006
    assert estimate.total_tokens([]) == 0


def test_fold_sessions_follow_the_split_size():
    assert estimate.fold_sessions(0) == 1
    assert estimate.fold_sessions(FD.SPLIT_TOKENS) == 1
    assert estimate.fold_sessions(FD.SPLIT_TOKENS + 1) == 2


# --- (b) windows and the floor on a fixture text -------------------------------------------------


def test_seven_passages_of_1000_characters_give_two_calls_and_up_to_two_more(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    slug, res = long_source(root, [1000] * 7, register=False)
    part = cite.load_part(root, DOMAIN, slug, "source.md")
    assert len(part.passages) == 7
    pieces = estimate.extract_pieces(part, X._title(part, slug))
    assert len(pieces) == 2
    assert estimate.floor_calls(part) == 2
    # the pieces are the prompts extract would send, with a nonce of the same length
    assert pieces[0] == X.build_prompt(part, X._title(part, slug), nonce="0" * 16,
                                       window=X.windows(part)[0])


# --- (e2) the per-call overhead ------------------------------------------------------------------


def test_the_overhead_constants_are_the_measured_ones():
    # smoke run on Claude Code 2.1.345: actual - characters/4 estimate, per call (see estimate.py)
    assert estimate.CALL_OVERHEAD == 1_100
    assert estimate.FOLD_TURN_ALLOWANCE == 3_800


def test_the_overhead_is_added_per_extract_call_and_per_fold_session(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    slug, res = long_source(root, [1000] * 7, register=False)
    path = res["parts"][0]["path"]
    part = cite.load_part(root, DOMAIN, slug, path)
    pieces = estimate.extract_pieces(part, X._title(part, slug))
    est = estimate.source_estimate(root, DOMAIN, slug, [path], all_parts=[path], fold=True)
    assert est["extract"] == len(pieces) == 2
    assert est["sonnet_in"] == estimate.total_tokens(pieces) + (2 + est["floor"]) * CALL
    assert est["fold"] == 1
    info = FD._source_info(root, DOMAIN, slug)
    text = "\n\n".join(part.passages[n].text for n in sorted(part.passages))
    bare = estimate.tokens(estimate.fold_piece(info, text, []))
    assert est["opus_in"] == bare + CALL + FOLD_TURNS


def test_a_multi_session_fold_carries_the_overhead_once_per_session(tmp_path, monkeypatch):
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 10_000)  # the 20,000 allowance now splits in two
    root = tmp_path / "scratch"
    root.mkdir()
    slug, res = long_source(root, [1000] * 7, register=False)
    path = res["parts"][0]["path"]
    part = cite.load_part(root, DOMAIN, slug, path)
    est = estimate.source_estimate(root, DOMAIN, slug, [path], all_parts=[path], fold=True)
    sessions = estimate.fold_sessions(X.part_allowance(len(part.passages)))
    assert sessions == est["fold"] == 2
    info = FD._source_info(root, DOMAIN, slug)
    text = "\n\n".join(part.passages[n].text for n in sorted(part.passages))
    bare = estimate.tokens(estimate.fold_piece(info, text, []))
    assert est["opus_in"] == bare + sessions * (CALL + FOLD_TURNS)
    assert est["opus_out"] == sessions * FD.OUTPUT_BUDGET


def test_floor_calls_carry_the_overhead_too(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    slug, res = long_source(root, [1000] * 7, register=False)
    path = res["parts"][0]["path"]
    part = cite.load_part(root, DOMAIN, slug, path)
    pieces = estimate.extract_pieces(part, X._title(part, slug))
    est = estimate.source_estimate(root, DOMAIN, slug, [path], all_parts=[path], fold=True)
    assert est["floor"] == estimate.floor_calls(part) == 2
    assert est["sonnet_in"] == estimate.total_tokens(pieces) + (len(pieces) + est["floor"]) * CALL
    short = estimate.source_estimate(root, DOMAIN, slug, [], all_parts=[path], fold=False)
    assert short["floor"] == 0 and short["sonnet_in"] == 0


def test_a_source_with_nothing_to_extract_or_fold_has_no_overhead(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    slug, res = tree_source(root, register=False)
    paths = [p["path"] for p in res["parts"]]
    est = estimate.source_estimate(root, DOMAIN, slug, [], all_parts=paths, fold=False)
    assert (est["sonnet_in"], est["opus_in"]) == (0, 0)


def test_a_probe_adds_the_overhead_for_its_model_and_only_a_model_that_runs():
    one = {"extract": 1, "fold": 0, "sonnet_in": 100, "opus_in": 0}
    only_sonnet = estimate.combine([one], [], {"sonnet": 10**9, "opus": 10**9})
    assert (only_sonnet["probe"], only_sonnet["sonnet_in"], only_sonnet["opus_in"]) == (
        1, 100 + PROBE + CALL, 0)
    both = estimate.combine([{**one, "fold": 1, "opus_in": 50}], [], {"sonnet": 10**9,
                                                                       "opus": 10**9})
    assert both["probe"] == 2
    assert both["sonnet_in"] == 100 + PROBE + CALL
    assert both["opus_in"] == 50 + PROBE + CALL


def test_the_caps_check_uses_the_estimate_with_its_overhead():
    base = {"extract": 1, "fold": 0, "sonnet_in": 0, "opus_in": 0, "sonnet_out": 1000}
    total_in = PROBE + CALL
    exact = estimate.combine([base], [], {"sonnet": total_in + 1000, "opus": 10**9})
    assert exact["over"] == []
    short = estimate.combine([base], [], {"sonnet": total_in + 999, "opus": 10**9})
    assert short["over"] == ["sonnet"]


# --- (f) a resumed source counts only its pending parts ------------------------------------------


def test_a_resumed_source_counts_only_its_pending_parts(tmp_path):
    root = tmp_path / "scratch"
    root.mkdir()
    slug, res = tree_source(root, register=False)
    paths = [p["path"] for p in res["parts"]]
    assert len(paths) >= 2
    whole = estimate.source_estimate(root, DOMAIN, slug, paths, all_parts=paths, fold=True)
    rest = estimate.source_estimate(root, DOMAIN, slug, paths[1:], all_parts=paths, fold=True)
    one = estimate.source_estimate(root, DOMAIN, slug, paths[:1], all_parts=paths, fold=True)
    assert rest["extract"] + one["extract"] == whole["extract"]
    assert rest["sonnet_in"] + one["sonnet_in"] == whole["sonnet_in"]
    assert rest["fold"] == whole["fold"] == 1
    assert rest["opus_in"] == whole["opus_in"]


# --- (g) the block --------------------------------------------------------------------------------


def _est(**kw):
    base = {"sources": 3, "new": 1, "resume": 1, "done": 1, "extract": 1200, "floor": 30,
            "fold": 2, "probe": 2, "sonnet_in": 1_234_567, "opus_in": 45_000,
            "sonnet_out": 40_000, "opus_out": 40_000}
    base.update(kw)
    return estimate.combine_totals(base, caps={"sonnet": 2_000_000, "opus": 2_000_000})


def test_the_block_has_its_four_labelled_lines():
    lines = estimate.block(_est())
    assert lines == [
        "ingest plan: 3 sources (1 new, 1 to resume, 1 already folded)",
        "claude -p calls: 1,200 extract (+ up to 30 floor), 2 fold, 2 probe = 1,204 (up to 1,234)",
        "tokens (characters / 4, plus 1,100 per call and 3,800 per fold for its tool turns): "
        "sonnet in ~1,234,567, opus in ~45,000; output caps: "
        "sonnet 40,000, opus 40,000",
        "caps per batch: sonnet 2,000,000, opus 2,000,000: within",
    ]


def test_the_block_says_the_tokens_include_the_overhead():
    line = estimate.block(_est())[2]
    assert line.startswith(
        "tokens (characters / 4, plus 1,100 per call and 3,800 per fold for its tool turns): ")


def test_over_compares_input_plus_output_cap_per_model():
    # sonnet: 1,960,001 + 40,000 = 2,000,001 is over 2M; exactly 2M is within
    assert _est(sonnet_in=1_960_001)["over"] == ["sonnet"]
    assert _est(sonnet_in=1_960_000)["over"] == []
    assert _est(opus_in=1_960_001)["over"] == ["opus"]
    assert estimate.block(_est(opus_in=1_960_001))[-1].endswith(": OVER")


# --- (c), (d), (e): the estimate predicts the orchestrator's calls -------------------------------


def _hooks(vault, ex, fold):
    return IG.Hooks(run=yt_run(), transcript_api=transcript_api(),
                    extract_model=lambda v, r: ex, fold_model=lambda v, r, k: fold)


def _args(vault, runs, inputs, *more):
    return ["--vault", str(vault), "--domain", DOMAIN, "--knowledge", KNOW, "--runs", str(runs),
            *inputs, "--today", TODAY, "--json", *more]


def _plan(capsys, vault, runs, inputs, hooks, *more):
    code = IG.main(_args(vault, runs, inputs, "--dry-run", *more), hooks=hooks)
    out = json.loads(capsys.readouterr().out)
    return code, out


@pytest.fixture
def setup(tmp_path):
    vault = git_vault(tmp_path)
    runs = tmp_path / "runs"
    inputs = ["--url", VIDEO_URL, "--file", str(text_file(tmp_path)), "--private-ok"]
    return vault, runs, inputs


def _tokens(prompts):
    return sum(math.ceil(len(p) / 4) for p in prompts)


def test_the_estimate_predicts_the_extract_calls_and_their_size(setup, capsys):
    vault, runs, inputs = setup
    ex = CitingExtract()
    fold = PageFold(vault)
    code, plan = _plan(capsys, vault, runs, inputs, _hooks(vault, ex, fold))
    assert code == 0, plan
    est = plan["estimate"]
    assert (est["sources"], est["new"]) == (2, 2)
    assert ex.prompts == [] and fold.prompts == []
    code = IG.main(_args(vault, runs, inputs), hooks=_hooks(vault, ex, fold))
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    assert [s["status"] for s in result["sources"]] == ["ok", "ok"]
    assert len(ex.prompts) == est["extract"]
    assert _tokens(ex.prompts) == est["sonnet_in"] - PROBE - CALL * (
        est["extract"] + est["floor"] + 1)
    assert len(fold.prompts) == est["fold"] == 2
    assert est["probe"] == 2


def test_unclaimed_passages_land_between_the_estimate_and_its_up_to(tmp_path, capsys):
    from _ingest_sources import long_paragraph

    vault = git_vault(tmp_path)
    runs = tmp_path / "runs"
    text = "# Long guide\n\n" + "\n\n".join(long_paragraph(n, 1000) for n in range(1, 8)) + "\n"
    inputs = ["--file", str(text_file(tmp_path, "long-guide.md", text)), "--private-ok"]
    ex = CitingExtract(skip=lambda n, seen: n % 2 == 0 and seen == 0)
    hooks = _hooks(vault, ex, PageFold(vault))
    code, plan = _plan(capsys, vault, runs, inputs, hooks)
    est = plan["estimate"]
    assert (est["extract"], est["floor"]) == (2, 2)
    assert IG.main(_args(vault, runs, inputs), hooks=hooks) == 0
    capsys.readouterr()
    assert est["extract"] < len(ex.prompts) <= est["extract"] + est["floor"]


def test_an_already_folded_source_counts_no_calls(setup, capsys):
    vault, runs, inputs = setup
    hooks = _hooks(vault, CitingExtract(), PageFold(vault))
    assert IG.main(_args(vault, runs, inputs), hooks=hooks) == 0
    capsys.readouterr()
    code, plan = _plan(capsys, vault, runs, inputs, hooks)
    est = plan["estimate"]
    assert code == 0
    assert (est["done"], est["extract"], est["floor"], est["fold"], est["probe"]) == (2, 0, 0, 0, 0)
    assert [s["status"] for s in plan["sources"]] == ["done", "done"]
    assert {s["slug"] for s in plan["sources"]} == {VIDEO_SLUG, TEXT_SLUG}
