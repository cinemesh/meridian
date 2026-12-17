"""The cost estimate an ingest prints before its first model call.

Pure functions over sources already fetched (into a scratch folder or the vault): they read files and
return numbers; they write nothing and call no model.

Definitions:
  piece          one prompt a `claude -p` call would receive; tokens(piece) = ceil(characters / 4),
                 and a total is the sum over pieces.
  extract        one call per window of each pending part (extract.windows); its piece is
                 extract.build_prompt for that window, with a nonce of the real length, so the
                 size is exact.
  floor          at most one more call per window of the part's passages of extract.FLOOR_CHARS
                 or more: printed as "up to N more". Each is a real call, so its CALL_OVERHEAD is
                 in the sonnet figure; its prompt (a subset of the windows' passages) is not.
  fold           sessions per source: max(1, ceil(extract output allowance / fold.SPLIT_TOKENS)),
                 the allowance being extract.part_allowance summed over all the source's parts.
                 One piece per source: fold_prompt.md, the source's info lines, its passage text (a
                 stand-in for the claims, which are a shorter paraphrase) and the Knowledge
                 folder's current pages.
  probe          one per model that runs; its piece is launch.PROBE_PROMPT.
  overhead       what a call costs beyond its prompt: CALL_OVERHEAD per extract, fold and probe
                 call, and per fold session FOLD_TURN_ALLOWANCE more for its tool turns.
  per model      sonnet = extract + its probe; opus = fold + its probe. Output caps are the ones
                 the code enforces: the extract allowance of the pending parts, and
                 fold.OUTPUT_BUDGET per fold session.
  within | OVER  per model, input estimate + output cap against that model's cap per batch.

Imports nothing from vault_ops.py or server.py.
"""

from __future__ import annotations

import math
from pathlib import Path

from scripts.ingest import cite
from scripts.ingest import extract as X
from scripts.ingest import fold as FD
from scripts.ingest import launch as L

NONCE = "0" * 16  # extract's nonce is 16 hex characters: the piece has the real prompt's size
MODELS = ("sonnet", "opus")
COUNTS = ("sources", "new", "resume", "done", "extract", "floor", "fold", "probe", "sonnet_in",
          "opus_in", "sonnet_out", "opus_out")


# Per-call overhead in tokens, added to the characters / 4 figure. Source: a live smoke run
# on Claude Code 2.1.345 (one extract, one fold, two probes). The plain estimate was sonnet ~1,483
# and opus ~1,599; the real usage (input + cache creation, cache reads not counted) was sonnet
# 3,540 and opus 7,444. Sonnet ran 2 calls (extract, probe): (3,540 - 1,483) / 2 = ~1,030 each,
# rounded up to 1,100 so the estimate stays at or above the measured figure. Opus ran 2 calls
# (fold, probe) and its remainder, 7,444 - 1,599 - 2 * 1,100 = 3,645, is the fold's tool turns
# (it reads and writes pages), rounded up to 3,800. One run is a thin sample: re-measure when the
# Claude Code version changes.
CALL_OVERHEAD = 1_100  # system and tool definitions per extract, fold and probe call
FOLD_TURN_ALLOWANCE = 3_800  # per fold session, for the tool turns on top of its CALL_OVERHEAD


def tokens(piece: str) -> int:
    return math.ceil(len(piece) / 4)


def total_tokens(pieces) -> int:
    return sum(tokens(p) for p in pieces)


def extract_pieces(part: cite.Part, title: str) -> list[str]:
    """The prompts extract sends for a part, one per window, in order."""
    return [X.build_prompt(part, title, nonce=NONCE, window=w) for w in X.windows(part)]


def floor_calls(part: cite.Part) -> int:
    """At most this many floor calls follow the windows: one per window of the long passages."""
    long = [n for n, p in part.passages.items() if len(p.text) >= X.FLOOR_CHARS]
    return len(X.windows(part, long)) if long else 0


def fold_sessions(allowance: int) -> int:
    return max(1, math.ceil(allowance / FD.SPLIT_TOKENS))


def fold_piece(info: str, text: str, pages) -> str:
    template = FD.PROMPT_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
    return "\n".join([template, info, text, *pages])


def _parts(root: Path, domain: str, source: str, paths) -> list[cite.Part]:
    return [cite.load_part(root, domain, source, p) for p in paths]


def source_estimate(root, domain: str, source: str, pending, *, all_parts, fold: bool,
                    pages=()) -> dict:
    """One source's figures: pending is the part paths still to extract, all_parts every part path
    in outline order, fold whether a fold is owed, pages the Knowledge folder's page texts."""
    root = Path(root)
    parts = _parts(root, domain, source, all_parts)
    by_path = {p.path: p for p in parts}
    out = dict.fromkeys(("extract", "floor", "fold", "sonnet_in", "opus_in", "sonnet_out",
                         "opus_out"), 0)
    for path in pending:
        part = by_path[path]
        pieces = extract_pieces(part, X._title(part, source))
        out["extract"] += len(pieces)
        out["sonnet_in"] += total_tokens(pieces) + len(pieces) * CALL_OVERHEAD
        floor = floor_calls(part)
        out["floor"] += floor
        out["sonnet_in"] += floor * CALL_OVERHEAD
        out["sonnet_out"] += X.part_allowance(len(part.passages))
    if fold:
        allowance = sum(X.part_allowance(len(p.passages)) for p in parts)
        sessions = fold_sessions(allowance)
        text = "\n\n".join(p.passages[n].text for p in parts for n in sorted(p.passages))
        info = FD._source_info(root, domain, source)
        out["fold"] = sessions
        out["opus_in"] = (tokens(fold_piece(info, text, pages))
                          + sessions * (CALL_OVERHEAD + FOLD_TURN_ALLOWANCE))
        out["opus_out"] = sessions * FD.OUTPUT_BUDGET
    return out


def combine(sources: list[dict], statuses: list[str], caps: dict) -> dict:
    """The batch's figures from each source's (source_estimate) and its status."""
    base = dict.fromkeys(COUNTS, 0)
    for s in sources:
        for k, v in s.items():
            base[k] += v
    for st in statuses:
        if st in ("new", "resume", "done"):
            base["sources"] += 1
            base[st] += 1
    probe = tokens(L.PROBE_PROMPT) + CALL_OVERHEAD
    if base["extract"]:
        base["probe"] += 1
        base["sonnet_in"] += probe
    if base["fold"]:
        base["probe"] += 1
        base["opus_in"] += probe
    return combine_totals(base, caps)


def combine_totals(base: dict, caps: dict) -> dict:
    out = dict(base)
    out["total"] = out["extract"] + out["fold"] + out["probe"]
    out["max"] = out["total"] + out["floor"]
    out["caps"] = {m: int(caps[m]) for m in MODELS}
    out["over"] = [m for m in MODELS if out[f"{m}_in"] + out[f"{m}_out"] > out["caps"][m]]
    return out


def _n(v: int) -> str:
    return f"{v:,}"


def block(est: dict) -> list[str]:
    """The four lines printed before any call."""
    c = est["caps"]
    return [
        f"ingest plan: {_n(est['sources'])} sources ({_n(est['new'])} new, "
        f"{_n(est['resume'])} to resume, {_n(est['done'])} already folded)",
        f"claude -p calls: {_n(est['extract'])} extract (+ up to {_n(est['floor'])} floor), "
        f"{_n(est['fold'])} fold, {_n(est['probe'])} probe = {_n(est['total'])} "
        f"(up to {_n(est['max'])})",
        f"tokens (characters / 4, plus {_n(CALL_OVERHEAD)} per call and "
        f"{_n(FOLD_TURN_ALLOWANCE)} per fold for its tool turns): "
        f"sonnet in ~{_n(est['sonnet_in'])}, opus in ~{_n(est['opus_in'])}; "
        f"output caps: sonnet {_n(est['sonnet_out'])}, opus "
        f"{_n(est['opus_out'])}",
        f"caps per batch: sonnet {_n(c['sonnet'])}, opus {_n(c['opus'])}: "
        f"{'OVER' if est['over'] else 'within'}",
    ]
