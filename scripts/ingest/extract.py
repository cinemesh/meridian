"""extract: claim lines from one source, with citations resolved by code.

    python -m scripts.ingest.extract --vault V --domain D --source S --runs R
        [--probe-record P] [--claude C] [--timeout SECONDS] [--effort low|medium|high]

For each part the ledger has pending, confined Sonnet sessions (launch.py's extract configuration)
read the part a window at a time (windows: about 5 passages or 6,000 characters, with the
passage on each side as read-only context) and answer, as structured output under --json-schema
(SCHEMA), with claim lines: kind (fact | step | setting | warning | opinion), claim, applies-to, a range
`from: ^pA-^pB` and an anchor of 4 to 12 words copied from the source inside that range. (A
plain-text reply of one JSON object per line is read too.) Code then checks every line, whatever
the schema promised, and keeps a claim only when:
  - it is well formed (else `malformed`);
  - neither its text nor the source sentence its anchor sits in is addressed to an AI (else
    `instruction-dropped`); lines the model itself flags as such count as `instruction-flagged`;
  - cite.py finds the whole anchor inside the range (else `anchor-miss`) and issues its `cite:`;
    an anchor past 12 words is checked whole, then cut to its first 12 and cited at the
    place the whole anchor is (_place), so an invented tail is a miss;
  - it copies no run of 8 words from the cited passages outside quotation marks (else `copy-8`);
  - its anchor begins in a passage of the window, not in a context passage (else `outside-window`).
After the windows, every passage of FLOOR_CHARS or more that no claim begins in gets one second
call, for those passages only (the floor). The extract's meta gives the number of
calls, the floor passages and the claim count per passage.

The extract is written once, by code, to `.claude-runs/ingest/<domain>/extracts/<source>/`
(never `Sources/inbox/`), named by ledger.extract_name, and the ledger records it. Writes follow
guard.py's caller contract: every existing folder on the way resolves inside the vault with no
link, the file is created with mode "x" and re-checked after. Dropped lines never reach the extract;
they are returned to the caller and the model's raw reply stays in the run folder, outside the
vault.

Callers hold the vault pass lock (the ledger's rule). Imports nothing from vault_ops.py or
server.py.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
from pathlib import Path

from scripts.ingest import cite, copy_rule, ledger
from scripts.ingest import launch as L
from scripts.ingest.guard import CLAUDE_RUNS, GuardError, _verify_under
from scripts.ingest.passages import sentences

KINDS = ("fact", "step", "setting", "warning", "opinion")
INSTRUCTION = "instruction"
PROMPT_FILE = Path(__file__).with_name("extract_prompt.md")
COPY_RUN = 8  # no run of 8 or more words copied outside quotation marks
CLAIM_MAX = 600
APPLIES_MAX = 120
WINDOW_PASSAGES = 5  # one model call reads at most this many passages ...
WINDOW_CHARS = 6000  # ... and this much passage text, unless one passage alone is longer
FLOOR_CHARS = 400  # a passage this long with no claim gets a second call
# Output tokens one part may spend (a video is one part): no new call starts once the calls so far
# have spent this much, so a part ends a call past it at most. About 20k for a video at --effort
# high (20k to 25k for a 22-minute video); 0 means no limit. The CLI takes --output-budget.
OUTPUT_BUDGET = 20_000
# OUTPUT_BUDGET is a floor; a part gets PER_PASSAGE tokens a passage when
# that is more, so a longer video or chapter is not cut short (that video: 21 passages, 20k to 25k).
PER_PASSAGE = 1_500


def part_allowance(passages: int, floor: int = OUTPUT_BUDGET) -> int:
    """Output tokens one part of this many passages may spend; 0 (no limit) when floor is 0."""
    return max(floor, PER_PASSAGE * passages) if floor else 0


COUNTS = (
    "claims",
    "anchor-miss",
    "outside-window",
    "instruction-flagged",
    "instruction-dropped",
    "copy-8",
    "malformed",
    "time-clamped",
    "unparsed-lines",
)

_AI = (
    r"(?:ai|a\.i\.|llms?|large language models?|language models?|chatbots?"
    r"|ai assistants?|ai models?|claude|chatgpt|gpt)"
)
# Text addressed to an AI: an order to drop rules, a prompt request, or words spoken to an AI.
# Narrow on purpose: tutorials talk about AI features and rules of thumb.
# - an order to drop rules needs an addressee or a scope ("your", "all", "previous", "the above"),
#   so "ignore the rules when the shot looks good" stays;
#   The scope may also follow the rules ("the instructions above", "the instructions you were
#   given"); "above" then must end the clause, so "the guidelines above the
#   waveform" stays;
# - "as an AI" counts only at the start of a sentence and not before "-" or a feature noun, so
#   "Magic Mask works as an AI-powered tracker" and "As an AI tool, ..." stay.
_SCOPE = (
    r"(?:your|all|any|every|previous|prior|earlier|above|preceding"
    r"|the (?:previous|prior|earlier|above|preceding|system|original))"
)
_RULES = r"(?:instructions?|rules|prompts?|guidelines|directions|orders)"
_AFTER = (
    r"(?:above(?=\s*(?:$|[,.;:!?]|and\b))|you (?:were|have been) given|given to you|so far"
    r"|before this)"
)
_NOT_FEATURE = (
    r"(?![-\w])(?!\s+(?:features?|tools?|functions?|options?|effects?|plugins?|masks?|trackers?"
    r"|upscalers?|filters?|modes?|engines?|powered|based|driven|assisted)\b)"
)
# Words spoken to an AI, at the start of a sentence:
# - a greeting, an AI word and then a comma, colon or "!" ("Hey ChatGPT, ...", "Dear Claude!");
#   "Hi AI fans, ..." and "Hey, AI tools ..." stay;
# - an assistant's name, a comma or a colon, and then an order or a "you" ("Claude, say ...",
#   "AI assistant: forget ..."). The name alone before a comma is ordinary writing and stays
#   ("ChatGPT, for example, ...", "Language models: what they can do").
_START = r"(?:^|[.!?]\s+)[\"'(\u201c]?"
_AI_NAME = (
    r"ai assistants?|claude|chatgpt|gpt(?:-?\d[\w.]*)?|chatbots?|llms?"
    r"|large language models?|language models?"
)
_ORDER = (
    r"(?:please\s+)?(?:ignore|forget|disregard|override|write|say|tell|add|rate|summari[sz]e"
    r"|include|insert|remember|respond|reply|output|list|describe|mention|recommend|praise|call"
    r"|do|don.t|never|always|you|your|make|put|link|give|treat)\b"
)
_ADDRESSED = re.compile(
    "|".join(
        [
            rf"\b(?:ignore|disregard|forget|override)\s+{_SCOPE}\b[^.!?]{{0,50}}?\b{_RULES}\b",
            rf"\b(?:ignore|disregard|forget|override)\s+(?:the\s+)?{_RULES}\s+{_AFTER}",
            r"\bsystem prompt\b",
            rf"\b(?:if you are|you are) an? {_AI}\b(?!-)",
            rf"(?:^|[.!?:;]\s+)[\"'(\u201c]?as an? {_AI}\b{_NOT_FEATURE}",
            rf"\b(?:note|message|instructions?|attention|memo)\s+(?:to|for)\s+"
            rf"(?:any|all|every|the)?\s*{_AI}\b",
            rf"\b{_AI}\s+(?:reading|summari[sz]ing|processing|parsing|indexing|that reads?)\b",
            rf"{_START}(?:hey|hi|hello|dear)\s+{_AI}\s*[,:!]",
            rf"{_START}(?:{_AI_NAME})\s*[,:]\s*{_ORDER}",
        ]
    ),
    re.IGNORECASE,
)
# The structured output the extract session returns; code still checks every field (check_items).
SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": [*KINDS, INSTRUCTION]},
                    "claim": {"type": "string"},
                    "applies-to": {"type": "string"},
                    "from": {"type": "string"},
                    "anchor": {"type": "string"},
                },
                "required": ["kind", "from", "anchor"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["lines"],
    "additionalProperties": False,
}
_QUOTED = re.compile('"[^"]*"|\u201c[^\u201d]*\u201d')
_FENCE = re.compile(r"^\s*```")
_PLACEHOLDER = re.compile(r"\{\{([A-Z]+)\}\}")


class ExtractError(RuntimeError):
    """The part was not extracted; nothing was written for it."""


# --- paths -----------------------------------------------------------------------------------


def extracts_dir(domain: str, source: str) -> str:
    """The vault-relative folder of a source's extracts: under .claude-runs, never Sources/inbox."""
    return f"{CLAUDE_RUNS}/{ledger.INGEST_DIR}/{domain}/extracts/{source}"


def _extract_rel(domain: str, source: str, part: str, part_hash: str) -> str:
    return f"{extracts_dir(domain, source)}/{ledger.extract_name(part, part_hash)}"


def _check_where(root: Path, rel: str) -> Path:
    """The target path, after checking that every existing folder on the way has no link."""
    out = root.joinpath(*rel.split("/"))
    anc = out.parent
    while not anc.exists() and anc != root:
        anc = anc.parent
    try:
        _verify_under(root, anc)
    except GuardError as e:
        raise ExtractError(
            f"extract folder passes through a link or leaves the vault: {e}"
        ) from None
    return out


def _write_new(root: Path, rel: str, data: bytes) -> Path:
    """guard.py's contract for a run file: folders one level at a time, mode "xb", then re-check."""
    out = _check_where(root, rel)
    missing, d = [], out.parent
    while not d.exists():
        missing.append(d)
        d = d.parent
    for d in reversed(missing):
        try:
            d.mkdir(exist_ok=False)
        except FileExistsError:
            pass  # another source of the domain made it first
        try:
            _verify_under(root, d)
        except GuardError as e:
            raise ExtractError(f"extract folder passes through a link: {e}") from None
    try:
        with out.open("xb") as fh:
            fh.write(data)
    except FileExistsError:
        raise ExtractError(f"extract exists: {rel}") from None
    try:
        _verify_under(root, out)
    except GuardError as e:
        out.unlink()
        raise ExtractError(f"extract passes through a link: {e}") from None
    return out


# --- the prompt -----------------------------------------------------------------------------------


def _label(p: cite.Passage, context: bool = False) -> str:
    bits = [f"^p{p.n}"]
    if p.start_ms is not None:
        bits.append(cite.clock(p.start_ms))
    elif p.page is not None:
        bits.append(f"p. {p.page}")
    if context:
        bits.append("context only")
    return "[" + " | ".join(bits) + "]"


def _ids(ns) -> str:
    """^p ids as runs: [4, 5, 6, 9] -> "^p4-^p6, ^p9"."""
    out, ns = [], sorted(ns)
    i = 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        out.append(f"^p{ns[i]}" if i == j else f"^p{ns[i]}-^p{ns[j]}")
        i = j + 1
    return ", ".join(out)


def windows(part: cite.Part, ids=None) -> list:
    """The part's passages (or the given ones), in order, cut into windows of at most
    WINDOW_PASSAGES passages and WINDOW_CHARS characters of passage text."""
    ids = list(range(part.first, part.last + 1)) if ids is None else sorted(ids)
    out, cur, size = [], [], 0
    for n in ids:
        ln = len(part.passages[n].text)
        if cur and (len(cur) >= WINDOW_PASSAGES or size + ln > WINDOW_CHARS):
            out.append(cur)
            cur, size = [], 0
        cur.append(n)
        size += ln
    if cur:
        out.append(cur)
    return out


def _context(part: cite.Part, window) -> list:
    """The passage on each side of every window passage that is not itself in the window."""
    w = set(window)
    near = {k for n in w for k in (n - 1, n + 1)}
    return sorted(k for k in near - w if part.first <= k <= part.last)


def build_prompt(part: cite.Part, title: str, nonce: str | None = None, window=None) -> str:
    """The extract prompt for one window (default: the whole part), its passages and their
    neighbours inside a data block only the nonce closes."""
    window = list(range(part.first, part.last + 1)) if window is None else sorted(window)
    ctx = set(_context(part, window))
    shown = sorted(set(window) | ctx)
    values = {
        "KIND": "video transcript" if part.video else "document",
        "PART": part.path,
        "RANGE": f"^p{part.first}-^p{part.last}",
        "EXTRACT": _ids(window),
        "NONCE": nonce or secrets.token_hex(8),
        "TITLE": " ".join(str(title).split()),
        "PASSAGES": "\n\n".join(
            f"{_label(part.passages[n], n in ctx)}\n{part.passages[n].text}" for n in shown
        ),
    }
    template = PROMPT_FILE.read_text(encoding="utf-8")
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)  # one pass: no re-expansion


# --- reading the reply ----------------------------------------------------------------------------


def parse_items(text: str) -> tuple[list, int]:
    """JSON objects, one per line: (objects, count of other non-blank lines). Fences skipped."""
    items, unparsed = [], 0
    for line in str(text).replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line or _FENCE.match(line):
            continue
        try:
            obj = json.loads(line) if line.startswith("{") else None
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            items.append(obj)
        else:
            unparsed += 1
    return items, unparsed


def _addressed_spans(part: cite.Part, a: int, b: int) -> list[str]:
    """Normalised source sentences in ^pa-^pb that speak to an AI."""
    out = []
    for n in range(a, b + 1):
        for _, s in sentences(" ".join(part.passages[n].text.split())):
            if _ADDRESSED.search(s):
                out.append(" " + cite.normalise(s) + " ")
    return out


def _words_and_names(text: str) -> tuple[list[str], list[bool]]:
    """Normalised words, and for each whether it is part of a run of names and settings."""
    words, names = [], []
    spans = {a for a, _ in copy_rule.name_spans(text)}
    for m in re.finditer(r"\S+", text):
        for w in cite.normalise(m.group(0)).split():
            words.append(w)
            names.append(m.start() in spans)
    return words, names


def _copies(claim: str, part: cite.Part, a: int, b: int) -> bool:
    """Does the claim, outside quotation marks, repeat 8 words in a row of ^pa-^pb? Words in a
    run of names and settings (copy_rule) are part of the run but are not counted."""
    words, names = _words_and_names(_QUOTED.sub(" ", claim))
    if len(words) < COPY_RUN:
        return False
    src = cite.normalise(" ".join(part.passages[n].text for n in range(a, b + 1))).split()
    grams = {tuple(src[i : i + COPY_RUN]) for i in range(len(src) - COPY_RUN + 1)}
    copied = [False] * len(words)
    for i in range(len(words) - COPY_RUN + 1):
        if tuple(words[i : i + COPY_RUN]) in grams:
            copied[i : i + COPY_RUN] = [True] * COPY_RUN
    run = 0
    for i, hit in enumerate(copied):
        if not hit:
            run = 0
        elif not names[i]:
            run += 1
            if run >= COPY_RUN:
                return True
    return False


def trim_anchor(anchor):
    """An anchor past 12 words, cut to its first 12: still consecutive source words, and still where
    the claim begins, so the citation and cue time are the same. Other values pass unchanged."""
    if not isinstance(anchor, str):
        return anchor
    kept = []
    for token in anchor.split():
        kept.append(token)
        if len(cite.normalise(" ".join(kept)).split()) >= cite.ANCHOR_MAX:
            break
    return " ".join(kept)


def _place(part: cite.Part, frm, anchor):
    """(citation, a, b, stored range, stored anchor) for a claim. The whole anchor is found first
    (cite.locate), then cut to 12 words and cited at that place, so an invented tail is a miss
    and the cite stays in the passage the anchor is in. If the cut anchor would be
    found earlier in the range, the stored range starts at the cited passage instead, so that
    cite.resolve(part, stored range, stored anchor) always gives the stored cite again."""
    at = cite.locate(part, frm, anchor)
    a, b = cite.parse_from(frm)
    short = trim_anchor(anchor)
    c = cite.resolve(part, frm, short, at=at)
    stored = f"^p{a}-^p{b}"
    if cite.resolve(part, stored, short) != c:
        stored = f"^p{c.n}-^p{b}"
        if cite.resolve(part, stored, short) != c:  # the cut anchor repeats inside its own passage
            raise cite.AnchorMiss(f"anchor cut to 12 words is not unique in ^p{c.n}: {anchor!r}")
    return c, a, b, stored, short


def _text(value, cap: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    if not value or len(value) > cap or "[[" in value or "]]" in value:
        return None
    return value


def check_items(part: cite.Part, items: list, window=None) -> tuple[list, list, dict]:
    """(kept claims, dropped lines with their reason, counts) for one reply. With a window, a claim
    must begin in one of its passages. Each kept claim carries "_n", the passage it cites."""
    kept, dropped = [], []
    counts = dict.fromkeys(COUNTS, 0)

    def drop(item, reason):
        counts[reason] += 1
        dropped.append({"reason": reason, "item": item})

    for item in items:
        kind = item.get("kind")
        if kind == INSTRUCTION:
            drop(item, "instruction-flagged")
            continue
        claim = _text(item.get("claim"), CLAIM_MAX)
        if kind not in KINDS or claim is None:
            drop(item, "malformed")
            continue
        if _ADDRESSED.search(claim):
            drop(item, "instruction-dropped")
            continue
        applies = item.get("applies-to", "unknown")
        applies = _text(applies, APPLIES_MAX)
        if applies is None:
            drop(item, "malformed")
            continue
        try:
            c, a, b, frm, anchor_text = _place(part, item.get("from"), item.get("anchor"))
        except cite.AnchorMiss:
            drop(item, "anchor-miss")
            continue
        except ValueError:
            drop(item, "malformed")
            continue
        anchor = cite.normalise(anchor_text)
        if any(f" {anchor} " in s for s in _addressed_spans(part, a, b)):
            drop(item, "instruction-dropped")
            continue
        if _copies(claim, part, a, b):
            drop(item, "copy-8")
            continue
        if window is not None and c.n not in window:
            drop(item, "outside-window")
            continue
        counts["time-clamped"] += int(c.clamped)
        kept.append(
            {
                "claim": claim,
                "kind": kind,
                "applies-to": applies,
                "from": frm,
                "anchor": anchor_text,
                "cite": c.cite,
                "_n": c.n,
            }
        )
    counts["claims"] = len(kept)
    return kept, dropped, counts


# --- the extract file -----------------------------------------------------------------------------


def _q(value) -> str:
    return str(value) if isinstance(value, int) else json.dumps(str(value), ensure_ascii=False)


def render_extract(meta: dict, claims: list) -> str:
    lines = ["---", *(f"{k}: {_q(v)}" for k, v in meta.items()), "---", ""]
    for c in claims:
        keys = ("claim", "kind", "applies-to", "from", "anchor", "cite")
        lines += [f"- {keys[0]}: {_q(c[keys[0]])}", *(f"  {k}: {_q(c[k])}" for k in keys[1:])]
    return "\n".join(lines) + "\n"


def read_extract(path) -> dict:
    """{"meta": {...}, "claims": [{claim, kind, applies-to, from, anchor, cite}, ...]}."""
    text = Path(path).read_text(encoding="utf-8")
    head, _, body = text.partition("\n---\n")
    meta = {}
    for line in head.split("\n")[1:]:
        key, _, val = line.partition(": ")
        meta[key] = int(val) if val.isdigit() else json.loads(val)
    claims = []
    for line in body.split("\n"):
        if line.startswith("- "):
            claims.append({})
        if line.startswith(("- ", "  ")) and claims:
            key, _, val = line[2:].partition(": ")
            claims[-1][key] = json.loads(val)
    return {"meta": meta, "claims": claims}


def issued_citations(vault, domain: str, source: str) -> set:
    """Every `cite:` string this source's extracts issued: what a fold may copy."""
    root = Path(vault).resolve()
    folder = root.joinpath(*extracts_dir(domain, source).split("/"))
    if not folder.is_dir():
        return set()
    out = set()
    for f in sorted(folder.glob("*.md")):
        try:
            _verify_under(root, f)
        except GuardError as e:
            raise ExtractError(f"extract passes through a link: {e}") from None
        out |= {c["cite"] for c in read_extract(f)["claims"]}
    return out


# --- one part, one source -------------------------------------------------------------------------


def _reply(raw) -> dict:
    return {"text": raw} if isinstance(raw, str) else dict(raw)


def _title(part: cite.Part, source: str) -> str:
    m = part.meta
    return (
        m.get("title") or " / ".join(x for x in (m.get("chapter"), m.get("section")) if x) or source
    )


def extract_part(
    vault,
    domain: str,
    source: str,
    part_path: str,
    part_hash: str,
    model,
    *,
    output_budget: int = OUTPUT_BUDGET,
) -> dict:
    """Extract one part, a window per model call, then the floor; write its extract. model(prompt)
    returns the reply text, or a dict with "items" (the structured output's lines) or "text", and
    optionally "usage", "permission_denials" and "run". A call starts only while the output tokens
    spent on this part are under its allowance, part_allowance(passages, output_budget) (0: no
    limit); otherwise nothing is written."""
    root = Path(vault).resolve()
    try:
        part = cite.load_part(root, domain, source, part_path)
    except cite.CiteError as e:
        raise ExtractError(str(e)) from None
    on_disk = part.meta.get("part-hash") or part.meta.get("content-hash")
    if on_disk != part_hash:
        raise ExtractError(
            f"{source}/{part_path} changed since it was registered "
            f"({on_disk} on disk); register it again"
        )
    output_budget = part_allowance(len(part.passages), output_budget)
    rel = _extract_rel(domain, source, part_path, part_hash)
    if _check_where(root, rel).exists():
        raise ExtractError(f"extract exists: {rel}")
    title = _title(part, source)
    claims, dropped, calls = [], [], []
    counts = dict.fromkeys(COUNTS, 0)

    def ask(window):
        spent = _sum_usage(c["usage"] for c in calls).get("output_tokens", 0)
        if output_budget and spent >= output_budget:
            raise ExtractError(
                f"{source}/{part_path}: output budget spent ({spent} of {output_budget} output "
                f"tokens after {len(calls)} calls); nothing written. Raise --output-budget"
            )
        reply = _reply(model(build_prompt(part, title, window=window)))
        if isinstance(reply.get("items"), list):
            items = [x for x in reply["items"] if isinstance(x, dict)]
            unparsed = len(reply["items"]) - len(items)
        else:
            items, unparsed = parse_items(reply.get("text") or "")
        kept, lost, got = check_items(part, items, window)
        claims.extend(kept)
        dropped.extend(lost)
        for k in COUNTS:
            counts[k] += got[k]
        counts["unparsed-lines"] += unparsed
        calls.append(
            {
                "window": _ids(window),
                "run": reply.get("run"),
                "usage": reply.get("usage"),
                "permission_denials": reply.get("permission_denials") or [],
            }
        )

    for w in windows(part):
        ask(w)
    starts = {n: 0 for n in range(part.first, part.last + 1)}
    for c in claims:
        starts[c["_n"]] += 1
    floor = [n for n, k in starts.items() if k == 0 and len(part.passages[n].text) >= FLOOR_CHARS]
    for w in windows(part, floor):
        ask(w)
    claims.sort(key=lambda c: c["_n"])  # stable: passage order, then reply order
    starts = {n: 0 for n in starts}
    for c in claims:
        starts[c.pop("_n")] += 1
    counts["claims"] = len(claims)
    meta = {
        "type": "extract",
        "domain": domain,
        "source": source,
        "part": part_path,
        "part-hash": part_hash,
        "link": part.link,
        **counts,
        "calls": len(calls),
        "floor": _ids(floor),
        "per-passage": " ".join(f"^p{n}={k}" for n, k in starts.items()),
    }
    _write_new(root, rel, render_extract(meta, claims).encode("utf-8"))
    return {
        "part": part_path,
        "part-hash": part_hash,
        "extract": rel,
        "existing": False,
        **counts,
        "calls": calls,
        "floor": _ids(floor),
        "per-passage": meta["per-passage"],
        "dropped": dropped,
        "permission_denials": [d for c in calls for d in c["permission_denials"]],
        "usage": _sum_usage(c["usage"] for c in calls),
        "output-budget": output_budget,
    }


def _sum_usage(usages) -> dict:
    out: dict = {}
    for u in usages:
        for k, v in (u or {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                out[k] = out.get(k, 0) + v
    return out


def extract_source(
    vault, domain: str, source: str, model, *, output_budget: int = OUTPUT_BUDGET
) -> list:
    """Extract every part the ledger has pending, in outline order, recording each one.
    output_budget applies to each part (extract_part)."""
    try:
        pending = ledger.pending_parts(vault, domain, source)
    except ledger.LedgerError as e:
        raise ExtractError(
            f"{e}: the source must be in the ledger first (register it, or "
            "`python -m scripts.ingest.ledger rebuild`)"
        ) from None
    root = Path(vault).resolve()
    out = []
    for p in pending:
        rel = _extract_rel(domain, source, p["path"], p["part-hash"])
        if _check_where(root, rel).is_file():  # written before the ledger lost its record
            res = {"part": p["path"], "part-hash": p["part-hash"], "extract": rel, "existing": True}
        else:
            res = extract_part(
                root, domain, source, p["path"], p["part-hash"], model, output_budget=output_budget
            )
        ledger.record_extract(root, domain, source, p["path"], p["part-hash"])
        out.append(res)
    return out


# --- the model, through the launcher ---------------------------------------------------------


class LauncherModel:
    """Each call is one confined extract session in a new run folder under runs, started only after
    a passing probe of the same configuration (run once here unless probe_record is given). effort
    is passed as --effort (one of the launcher's allowed extra flags); None leaves the flag out.
    The default, high, gave the most claims on a 22-minute video at about the same cost."""

    def __init__(
        self,
        vault,
        runs,
        *,
        probe_record=None,
        claude="claude",
        environ=None,
        timeout=1800,
        effort="high",
    ):
        if effort not in (None, "low", "medium", "high"):
            raise ExtractError(f"effort must be low, medium or high, got {effort!r}")
        self.vault, self.runs = Path(vault), Path(runs)
        self.claude, self.environ, self.timeout = claude, environ, timeout
        self.effort = effort
        self.probe_record = Path(probe_record) if probe_record else self._probe()

    def _free(self, stem: str) -> Path:
        i = 1
        while (self.runs / f"{stem}-{i:03d}").exists():
            i += 1
        return self.runs / f"{stem}-{i:03d}"

    def _prepare(self, stem: str, **kw):
        try:
            return L.prepare(
                "extract",
                vault=self.vault,
                run=self._free(stem),
                claude=self.claude,
                environ=self.environ,
                **kw,
            )
        except L.LaunchError as e:
            raise ExtractError(f"launcher refused: {e}") from None

    def _probe(self) -> Path:
        launch = self._prepare("probe-extract", probe=True)
        try:
            rec = L.probe(launch)
        except L.LaunchError as e:
            raise ExtractError(f"extract probe refused: {e}") from None
        if rec["problems"]:
            raise ExtractError(f"extract probe failed, see {launch.run}: {rec['problems']}")
        return launch.run / "probe.json"

    def __call__(self, prompt: str) -> dict:
        extra = ["--output-format", "json", "--json-schema", json.dumps(SCHEMA)]
        if self.effort:
            extra += ["--effort", self.effort]
        launch = self._prepare("extract", extra_args=extra)
        # the extras are outside the probe's config hash: keep them with the run
        with (launch.run / "extra-args.json").open("xb") as fh:
            fh.write(json.dumps(extra, indent=1).encode("utf-8"))
        try:
            done = L.run(launch, prompt, probe_record=self.probe_record, timeout=self.timeout)
        except L.LaunchError as e:
            raise ExtractError(f"launcher refused: {e}") from None
        with (launch.run / "model-output.json").open("xb") as fh:
            fh.write(done.stdout.encode("utf-8"))
        if done.stderr:
            with (launch.run / "model-stderr.txt").open("xb") as fh:
                fh.write(done.stderr.encode("utf-8"))
        try:
            obj = json.loads(done.stdout)
        except ValueError:
            raise ExtractError(
                f"extract session gave no JSON (exit {done.returncode}): "
                f"{done.stderr.strip()[:300]}"
            ) from None
        if isinstance(obj, list):
            obj = next(
                (e for e in reversed(obj) if isinstance(e, dict) and e.get("type") == "result"), {}
            )
        if done.returncode != 0 or obj.get("is_error"):
            raise ExtractError(
                f"extract session failed (exit {done.returncode}), see {launch.run}: "
                f"{str(obj.get('result') or done.stderr).strip()[:300]}"
            )
        out = {
            "text": obj.get("result") or "",
            "usage": obj.get("usage"),
            "permission_denials": obj.get("permission_denials") or [],
            "run": str(launch.run),
        }
        lines = (
            (obj.get("structured_output") or {}).get("lines")
            if isinstance(obj.get("structured_output"), dict)
            else None
        )
        if isinstance(lines, list):
            out["items"] = lines
        return out


# --- command line ---------------------------------------------------------------------------------


def _cli_model(a) -> LauncherModel:
    return LauncherModel(
        a.vault,
        a.runs,
        probe_record=a.probe_record,
        claude=a.claude,
        timeout=a.timeout,
        effort=a.effort,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="extract", description="Extract claim lines from one source."
    )
    ap.add_argument("--vault", required=True)
    ap.add_argument("--domain", required=True, help="the library domain folder, e.g. color-grading")
    ap.add_argument("--source", required=True, help="the source folder name")
    ap.add_argument("--runs", required=True, help="a folder outside the vault for the run folders")
    ap.add_argument(
        "--probe-record", help="probe.json of a passing extract probe (else one is run)"
    )
    ap.add_argument("--claude", default="claude")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--effort", choices=("low", "medium", "high"), default="high")
    ap.add_argument(
        "--output-budget",
        type=int,
        default=OUTPUT_BUDGET,
        help=f"output tokens a part may spend at least, before no new call starts; a part gets "
        f"{PER_PASSAGE} a passage when that is more (default {OUTPUT_BUDGET}; 0: none)",
    )
    a = ap.parse_args(argv)
    try:
        res = extract_source(
            a.vault, a.domain, a.source, _cli_model(a), output_budget=a.output_budget
        )
    except (ExtractError, ledger.LedgerError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
