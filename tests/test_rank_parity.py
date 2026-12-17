"""Search and recall answer as recorded: any change to ranking shows here as a list of changed answers.

The answers on three invented vaults are frozen in tests/fixtures/rank_parity/frozen.json, recorded from
this engine by record.py there; the file's `reference` says which state of it. This test runs the same
measuring child (tests/_rank_parity.py) on the checkout and wants the same answers, in five runs: the main
and the small vault, each with the local index on (as the recall hook runs) and off (the scan), and the
crowded vault, the main one after a backfill of 40 sessions, with the index on.

A change meant to alter ranking records a new file, and its commit says what moved and why. A new recording
agrees with the code by construction, so it proves nothing about quality; two checks here do not depend on
it: the answer ranks in RECORDED_RANKS, which the code of 0.1.1 gave on these same vaults, and the count of
silence prompts that inject.

Each run compares, for every query of the set and every silence prompt:
- the hits, in order, at limit 6 (the recall call) and 10 (the personal eval's CLI call);
- every field of a hit both engines return (title, kind, date, session, cites, snippet, passage);
- what the recall gate reads from `stats`: N, idf, matched, pre_partition_ranking, pre_partition_top;
- what the recall hook does with the prompt: the context it injects and its log row.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import _rank_parity as rp
import pytest

REPO = Path(__file__).resolve().parents[1]
FROZEN = json.loads((REPO / "tests" / "fixtures" / "rank_parity" / "frozen.json").read_text(encoding="utf-8"))
RUNS = sorted(FROZEN["runs"])
SHOW = 8  # differences listed in a failure message

# The note that answers each query (main vault), for the CLI's rank-1 and MRR check.
GOLD = {
    "what port does the staging gateway listen on": ["Projects/Staging gateway.md"],
    "latest decision on the billing retry policy": ["Projects/Billing retry policy.md"],
    "who owns the kestrel valve maintenance": ["Knowledge/Kestrel valve.md"],
    "how do we rotate the api keys for the payments vendor": ["Logs/2026-05-20.md"],
    "logging setup for the ingest worker": ["Projects/Ingest worker.md"],
    "parse_date helper behaviour": ["Knowledge/Identifiers.md"],
    "po number on the supplier report": ["Knowledge/Harrowgate Supply.md"],
    "read-write lock in the cache layer": ["Knowledge/Cache layer.md"],
    "what did we decide with Ana Lopes": ["Knowledge/Ana Lopes.md"],
    "Harrowgate Supply contract renewal": ["Knowledge/Harrowgate Supply.md"],
    "gateway rollout plan blue green": ["Knowledge/Gateway plan v2.md"],
    "widget pricing table": ["Knowledge/Pricing 2026.md"],
    "onboarding checklist laptop badge": ["Knowledge/Onboarding guide.md"],
    "do we still use the old deploy script": ["Knowledge/Deploy pipeline.md"],
    "actual budget for the solar install": ["Projects/Solar install.md"],
    "quay office keys": ["Knowledge/Quay office.md"],
    "CI pipeline failing on the db migration": ["Projects/Release train.md"],
    "what changed in week 23": ["Journal/Week 23.md"],
}

# (questions answered at rank 1, mean reciprocal rank) over GOLD: what 0.1.1 gave on these vaults, and what
# this engine must give at least.
RECORDED_RANKS = {"main/index": ((14, 0.8565), (17, 0.9722)), "main/scan": ((14, 0.8611), (16, 0.9444))}
# Silence prompts that inject, of 31, at most. 0.1.1 gave the same numbers but for main/index, 14: the question about
# a mutex and a read-write lock now finds the one note on them.
SILENCE_INJECTED = {"main/index": 15, "main/scan": 14, "small/index": 6, "small/scan": 6, "crowded/index": 15}


@pytest.fixture(scope="module")
def measured(tmp_path_factory):
    work = tmp_path_factory.mktemp("rank-parity")
    out = {}
    for run in RUNS:
        vault_name, tag = run.split("/")
        place = work / run.replace("/", "-")
        vault = rp.build(place, vault_name)
        out[run] = rp.measure(REPO, vault, tag == "index", place / "work")
    return out


def _differences(run, measured, pick):
    """[(prompt, reference, ours)] where pick(entry) differs, over the run's searches or hook prompts."""
    ref, got = FROZEN["runs"][run], measured[run]
    return [(q, pick(ref, q), pick(got, q)) for q in sorted(ref["search"]) if pick(ref, q) != pick(got, q)]


def _report(what, diffs, total):
    lines = [f"{what}: {len(diffs)} of {total} prompts differ from the reference"]
    for q, ref, got in diffs[:SHOW]:
        lines.append(f"- {q!r}\n    reference: {ref}\n    meridian:  {got}")
    return "\n".join(lines)


def test_the_frozen_file_covers_the_query_set():
    assert FROZEN["reference"]
    assert FROZEN["frozen_now"] == rp.FROZEN_NOW.isoformat()
    assert RUNS == ["crowded/index", "main/index", "main/scan", "small/index", "small/scan"]
    for run in RUNS:
        assert sorted(FROZEN["runs"][run]["search"]) == sorted(set(rp.QUERIES + rp.SILENCE))
        assert sorted(FROZEN["runs"][run]["hook"]) == sorted(set(rp.QUERIES + rp.SILENCE))


@pytest.mark.parametrize("run", RUNS)
def test_hits_come_in_the_reference_order(run, measured):
    def order(side, q):
        e = side["search"][q]
        return [h["path"] for h in e["6"]["hits"]], e["10"]["hits"]

    diffs = _differences(run, measured, order)
    assert not diffs, _report(f"{run}: top 6 and top 10", diffs, len(FROZEN["runs"][run]["search"]))


@pytest.mark.parametrize("run", RUNS)
def test_hit_fields_match_the_reference(run, measured):
    # The fields the reference returned; a field only this engine adds (the scan's `kind`) is not compared.
    keys = {k for e in FROZEN["runs"][run]["search"].values() for h in e["6"]["hits"] for k in h}

    def fields(side, q):
        return [{k: v for k, v in h.items() if k in keys} for h in side["search"][q]["6"]["hits"]]

    diffs = _differences(run, measured, fields)
    assert not diffs, _report(f"{run}: hit fields", diffs, len(FROZEN["runs"][run]["search"]))


@pytest.mark.parametrize("run", RUNS)
def test_the_stats_recall_gates_on_match_the_reference(run, measured):
    def stats(side, q):
        return side["search"][q]["6"]["stats"]

    diffs = _differences(run, measured, stats)
    assert not diffs, _report(f"{run}: N, idf, matched, pre_partition", diffs, len(FROZEN["runs"][run]["search"]))


@pytest.mark.parametrize("run", RUNS)
def test_the_recall_hook_injects_what_the_reference_injected(run, measured):
    def hook(side, q):
        return side["hook"][q]

    diffs = _differences(run, measured, hook)
    assert not diffs, _report(f"{run}: hook context and log", diffs, len(FROZEN["runs"][run]["hook"]))


@pytest.mark.parametrize("run", RUNS)
def test_silence_prompts_get_the_same_gate_decision(run, measured):
    # The 31 generic coding prompts inject (or abstain) as recorded, on the same gate evidence.
    def decision(side, q):
        h = side["hook"][q]
        return bool(h["context"]), h["log"].get("reason"), h["log"].get("gate_idf"), h["log"].get("notes")

    ref, got = FROZEN["runs"][run], measured[run]
    diffs = [(q, decision(ref, q), decision(got, q)) for q in rp.SILENCE if decision(ref, q) != decision(got, q)]
    assert not diffs, _report(f"{run}: silence gate", diffs, len(rp.SILENCE))
    assert any(decision(ref, q)[0] for q in rp.SILENCE) or run.startswith("small")  # the gate is tested both ways
    assert sum(decision(got, q)[0] for q in rp.SILENCE) <= SILENCE_INJECTED[run]


def _rank_one_and_mrr(lists):
    ranks = [next((k for k, p in enumerate(lists[q], 1) if p in gold), 0) for q, gold in GOLD.items()]
    return sum(r == 1 for r in ranks), sum(1 / r for r in ranks if r) / len(ranks)


@pytest.mark.parametrize("run", sorted(RECORDED_RANKS))
def test_the_note_that_answers_keeps_its_rank(run, measured):
    # The CLI's --lexical call: limit 10, no vectors.
    before, floor = RECORDED_RANKS[run]
    got = _rank_one_and_mrr({q: measured[run]["search"][q]["10"]["hits"] for q in GOLD})
    assert got[0] >= floor[0] and got[1] >= floor[1], f"rank 1, MRR: {got}; must be {floor}, 0.1.1 gave {before}"


def test_the_lexical_cli_is_the_measured_call(tmp_path, measured):
    # The CLI's --lexical asks the engine exactly what the child measured: with the index on, its top 10 is
    # the index run's. It runs at the child's moment: age counts a little in every search.
    vault = rp.build(tmp_path, "main")
    env = rp.child_env(__import__("os").environ, {
        "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_INDEX": "1",
        "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_SEARCH_WHOLEWORD": "1",
        "MERIDIAN_MEM_ENV_FILE": str(tmp_path / "none" / ".env")})
    at_that_moment = ("import sys; sys.path.insert(0, sys.argv.pop(1)); import vault_search;"
                      " sys.path.insert(0, str(vault_search.ENGINE_HOME)); import vault_ops; from datetime import datetime;"
                      " now = datetime.fromisoformat(sys.argv.pop(1)); vault_ops._now = lambda: now;"
                      " sys.exit(vault_search.main(sys.argv[1:]))")
    for q in ["who owns the kestrel valve maintenance", "widget pricing table", "renew the harbour permit"]:
        done = subprocess.run([sys.executable, "-c", at_that_moment, str(REPO / "scripts"), rp.FROZEN_NOW.isoformat(),
                               q, "--lexical", "--limit", "10"], env=env, capture_output=True, timeout=120)
        assert done.returncode == 0, done.stderr
        assert [h["path"] for h in json.loads(done.stdout)] == measured["main/index"]["search"][q]["10"]["hits"]


def test_the_scan_reads_a_note_the_same_whatever_its_line_endings(engine, monkeypatch):
    # The reference read notes with universal newlines: a CRLF or CR note scored and showed as its LF twin.
    vo, v = engine
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    text = "---\ntype: concept\ndate: 2026-04-01\n---\n\nTide table for the outer harbour.\nCheck the tide table.\n"
    for name, ending in [("LF", "\n"), ("CRLF", "\r\n"), ("CR", "\r")]:
        (v / f"Tide {name}.md").write_bytes(text.replace("\n", ending).encode("utf-8"))
    hits = {h["path"]: h for h in vo.search("tide table", limit=3, semantic=False)}
    assert sorted(hits) == ["Tide CR.md", "Tide CRLF.md", "Tide LF.md"]
    assert len({h["score"] for h in hits.values()}) == 1, {p: h["score"] for p, h in hits.items()}
    assert all("\r" not in h["snippet"] for h in hits.values())
