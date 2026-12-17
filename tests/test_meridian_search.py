"""Meridian search changes: IDF weighting, optional whole-word matching, the recall gate.

Ported from an earlier private search module's tests (2026-10-23), run against this repo's own code.
"""
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))


@pytest.fixture()
def plugin():
    return REPO


@pytest.fixture()
def vault_ops():
    import vault_ops as vo
    return vo


@pytest.fixture()
def vault(tmp_path, monkeypatch, vault_ops):
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vault_ops._VAULT_ENV, str(v))
    return v


# ---- from test_idf.py -------------------------------------------------

def _write(vault, rel, body, type_="concept"):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\n---\n\n{body}\n", encoding="utf-8")


def _hub_vault(vault):
    # One hub that repeats the common words, one note with the single rare word, eight fillers
    # that make the common words common.
    _write(vault, "Entities/Hub.md", "claude transcripts kept " * 6 + "agents quokka walrus " * 20)
    _write(vault, "Knowledge/Retention.md", "Set cleanupperioddays to keep old sessions. claude")
    for i in range(8):
        _write(vault, f"Notes/Filler {i}.md", f"claude transcripts kept filler {i} " * 2)


Q = "how long are claude transcripts kept cleanupPeriodDays"


def test_rare_term_outranks_hub_with_idf(vault, vault_ops, monkeypatch):
    _hub_vault(vault)
    monkeypatch.setattr(vault_ops, "_SEARCH_IDF", True, raising=False)
    hits = vault_ops.search(Q, limit=3, semantic=False)
    assert hits[0]["path"] == "Knowledge/Retention.md", hits


def test_without_idf_the_rare_word_does_not_win(vault, vault_ops, monkeypatch):
    # Proves the fixture discriminates, so the test above means something.
    _hub_vault(vault)
    monkeypatch.setattr(vault_ops, "_SEARCH_IDF", False, raising=False)
    hits = vault_ops.search(Q, limit=3, semantic=False)
    assert hits[0]["path"] != "Knowledge/Retention.md", hits


def test_stats_out_param_reports_idf(vault, vault_ops, monkeypatch):
    _hub_vault(vault)
    monkeypatch.setattr(vault_ops, "_SEARCH_IDF", True, raising=False)
    stats = {}
    vault_ops.search(Q, limit=3, semantic=False, stats=stats)
    assert stats["N"] == 10
    assert stats["idf"]["cleanupperioddays"] == math.log(1 + (10 - 1 + 0.5) / (1 + 0.5))
    assert stats["idf"]["claude"] < stats["idf"]["cleanupperioddays"]


def test_single_note_vault_still_returns_the_note(vault, vault_ops, monkeypatch):
    # Tiny vaults must not lose results to near-zero IDF.
    _write(vault, "Greenhouse vents.md", "The roof vents open at 26 degrees and close at dusk.", "project")
    monkeypatch.setattr(vault_ops, "_SEARCH_IDF", True, raising=False)
    hits = vault_ops.search("when do the greenhouse vents open", limit=3, semantic=False)
    assert hits and hits[0]["path"] == "Greenhouse vents.md"


def test_stats_reports_matched_terms_per_note(vault, vault_ops, monkeypatch):
    _hub_vault(vault)
    stats = {}
    vault_ops.search(Q, limit=3, semantic=False, stats=stats)
    assert "cleanupperioddays" in stats["matched"]["Knowledge/Retention.md"]
    assert "cleanupperioddays" not in stats["matched"]["Entities/Hub.md"]

# ---- from test_wholeword.py -------------------------------------------

def test_whole_word_ignores_substrings(vault_ops, monkeypatch):
    monkeypatch.setattr(vault_ops, "_SEARCH_WHOLE_WORD", True, raising=False)
    assert vault_ops._term_count("the report lists the po number", "po") == 1
    assert vault_ops._term_count("reports and reporting", "report") == 0


def test_substring_mode_unchanged(vault_ops, monkeypatch):
    monkeypatch.setattr(vault_ops, "_SEARCH_WHOLE_WORD", False, raising=False)
    assert vault_ops._term_count("reports and reporting", "report") == 2


def test_non_ascii_terms_keep_substring_counting(vault_ops, monkeypatch):
    # \b boundaries mis-handle CJK and accents; only ASCII terms go whole-word.
    monkeypatch.setattr(vault_ops, "_SEARCH_WHOLE_WORD", True, raising=False)
    assert vault_ops._term_count("知識管理システム", "管理") == 1
    assert vault_ops._term_count("un café crème", "café") == 1


def test_identifier_shapes_still_match(vault_ops, monkeypatch):
    monkeypatch.setattr(vault_ops, "_SEARCH_WHOLE_WORD", True, raising=False)
    assert vault_ops._term_count("set cleanupperioddays: 365", "cleanupperioddays") == 1
    assert vault_ops._term_count("part rm-tt-48rd-ac-tx-h ships", "48rd") == 1

# ---- from test_gate.py ------------------------------------------------

def _write(vault, rel, body, type_="concept"):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\n---\n\n{body}\n", encoding="utf-8")


def _run(plugin, vault, prompt, **env):
    e = dict(os.environ, MERIDIAN_MEM_VAULT_PATH=str(vault), MERIDIAN_MEM_RECALL_ENABLED="1", **env)
    p = subprocess.run([sys.executable, str(plugin / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt}), env=e,
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
    logs = sorted((vault / ".claude-runs").glob("recall-*.jsonl"))
    last = json.loads(logs[-1].read_text(encoding="utf-8").splitlines()[-1]) if logs else {}
    return ctx, last


def _big_vault(vault):
    # 40 notes: above MIN_NOTES_FOR_IDF_GATE, so the IDF gate is active.
    _write(vault, "index.md", "catalog: claude quokka agents retention sessions transcripts", "index")
    _write(vault, "_CLAUDE.md", "rules: claude quokka agents retention sessions", "reference")
    _write(vault, "Knowledge/Retention.md", "Set cleanupperioddays to 365 to keep old claude sessions.")
    for i in range(37):
        _write(vault, f"Notes/Note {i}.md", f"claude sessions agents work item {i}")


def test_catalog_notes_are_never_injected(plugin, tmp_path):
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    ctx, last = _run(plugin, v, "catalog of claude quokka agents retention transcripts")
    assert "(index.md)" not in ctx and "(_CLAUDE.md)" not in ctx


def test_common_words_only_abstain(plugin, tmp_path):
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    ctx, last = _run(plugin, v, "ok the claude sessions are done now")
    assert ctx == ""
    assert last["abstained"] is True and last["reason"] == "low confidence"
    assert "gate_idf" in last


def test_rare_term_injects(plugin, tmp_path):
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    ctx, last = _run(plugin, v, "what should cleanupPeriodDays be set to")
    assert "(Knowledge/Retention.md)" in ctx
    assert last["abstained"] is False and last["gate_idf"] > 0


def test_tiny_vault_keeps_old_one_term_rule(plugin, tmp_path):
    # A vault under 30 notes has no rarity gate.
    v = tmp_path / "v"; v.mkdir()
    _write(v, "Greenhouse vents.md", "# Greenhouse vents\n\nThe roof vents open at 26 degrees and close at dusk.", "project")
    ctx, _ = _run(plugin, v, "at how many degrees do the roof vents open?")
    assert "[[Greenhouse vents]]" in ctx


def test_threshold_is_env_tunable(plugin, tmp_path):
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    ctx, _ = _run(plugin, v, "what should cleanupPeriodDays be set to", MERIDIAN_MEM_RECALL_MIN_IDF="99")
    assert ctx == ""


def test_malformed_threshold_falls_back_instead_of_crashing(plugin, tmp_path):
    # The threshold is read at import, outside main()'s fail-closed guard.
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    ctx, last = _run(plugin, v, "ok the claude sessions are done now", MERIDIAN_MEM_RECALL_MIN_IDF="abc")
    assert ctx == "" and last["reason"] == "low confidence"


def test_rare_term_deep_in_the_body_counts(plugin, tmp_path):
    # An excerpt shows one place; confidence must come from all the terms the top hit
    # contains, or exact lookups score zero.
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    _write(v, "Knowledge/Deep.md", "background notes on claude sessions. " * 30 + "The flag is zqxsetting.")
    # The words stand far apart in the note; no one excerpt holds both.
    ctx, last = _run(plugin, v, "what does the claude zqxsetting do")
    assert "(Knowledge/Deep.md)" in ctx, last


def test_injects_at_most_two_notes(plugin, tmp_path):
    v = tmp_path / "v"; v.mkdir(); _big_vault(v)
    for i in range(5):
        _write(v, f"Knowledge/Widget {i}.md", f"zqxwidget throughput figures, batch {i}.")
    ctx, _ = _run(plugin, v, "zqxwidget throughput figures")
    assert 1 <= sum(1 for line in ctx.splitlines() if line.startswith("- [[")) <= 2


# ---- A citation may carry a turn anchor (#^tN) -------------------------------------------------

_ANCHORED_CITES = [
    ("single", "[[Sources/Episodes/2026-12-01-abcd1234#^t3]]", ["abcd1234"]),
    ("alias", "[[Sources/Episodes/2026-12-01-abcd1234#^t3|turn 3]]", ["abcd1234"]),
    ("range", "[[Sources/Episodes/2026-12-01-abcd1234#^t3]] to [[Sources/Episodes/2026-12-01-abcd1234#^t5]]",
     ["abcd1234"]),
    ("bare name", "[[2026-12-01-abcd1234#^t12]]", ["abcd1234"]),
    ("no anchor", "[[Sources/Episodes/2026-12-01-abcd1234]]", ["abcd1234"]),
    ("two episodes", "[[Sources/Episodes/2026-12-01-abcd1234#^t1]] and [[Sources/Episodes/2026-12-02-ef567890#^t2]]",
     ["abcd1234", "ef567890"]),
]


@pytest.mark.parametrize("text,expected", [c[1:] for c in _ANCHORED_CITES], ids=[c[0] for c in _ANCHORED_CITES])
def test_cites_reads_an_anchored_episode_link(text, expected):
    import meridian_index as ci
    assert ci._cites(f"The port changed. ({text})", "zzzzzzzz").split() == expected


def test_cites_ignores_an_anchor_that_is_not_an_episode_link():
    import meridian_index as ci
    assert ci._cites("see [[Knowledge/Gateway#^t3]] and [[Sources/Library/Book#^t4]]", "zzzzzzzz") == ""


def test_cites_does_not_cite_its_own_episode():
    import meridian_index as ci
    assert ci._cites("[[Sources/Episodes/2026-12-01-abcd1234#^t3]]", "abcd1234-0000") == ""


def test_a_note_with_an_anchored_citation_is_linked_to_its_episode(tmp_path, monkeypatch, vault_ops):
    import meridian_index as ci
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vault_ops._VAULT_ENV, str(v))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    ep = v / "Sources" / "Episodes" / "2026-12-01-abcd1234.md"
    ep.parent.mkdir(parents=True)
    ep.write_text('---\ntype: episode\ndate: 2026-12-01\nsession: "abcd1234-aaaa-bbbb-cccc-dddddddddddd"\n---\n\n'
                  "## Session 2026-12-01\n\nUSER: the zqxrelay port is 9100\n\n^t1\n", encoding="utf-8")
    note = v / "Knowledge" / "Relay.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\ntype: concept\ndate: 2026-12-02\n---\n\nThe zqxrelay port is 9100 "
                    "([[Sources/Episodes/2026-12-01-abcd1234#^t1]]).\n", encoding="utf-8")
    hits = {h["path"]: h for h in ci.search(v, "zqxrelay port", limit=5)}
    assert hits["Knowledge/Relay.md"]["cites"] == ["abcd1234"]
    assert hits["Sources/Episodes/2026-12-01-abcd1234.md"]["session"].startswith("abcd1234")
