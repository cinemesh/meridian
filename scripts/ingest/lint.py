"""Lint the pages the ingest wrote. Read-only: it reports, it never edits.

Checks, each planted problem reported once as `<file>:<line>: <severity> <CODE> <message>`:

  template       frontmatter, H1, summary, section names and order, empty sections, citation
                 format and position, opinion marks, tables, Sources section, links, hub rules,
                 page size.
  cue times      every cited cue time lies inside its passage's time range (from that passage's
                 start up to, not including, the next passage's start; the last passage runs to
                 the video's duration). When the source folder holds cues.tsv, the time must also
                 be the start of a cue.
  copy bar       no run of 8 or more words copied from a cited passage, except one
                 quoted sentence per page. Both sides are compared after NFC, case-folding and
                 punctuation removal; citation text is ignored. Words in a run of names
                 and settings (`ARRI Wide Gamut 3 / Log C3`, copy_rule.py) are not counted.
  folder shape   a domain folder under Knowledge/ holds only top-level .md files (Knowledge/Skills
                 holds hand-written skills and is not a domain folder).

A folder note's `## Map` section, and anything between `<!-- map:start -->` and
`<!-- map:end -->`, is skipped by every page check; both forms are accepted.

`deviation` lines make the exit code 1; `note` lines are advisory. This module only reads: it
opens no file for writing, so it has no path through scripts/ingest/guard.py to take. It imports
nothing from vault_ops.py or the MCP server.

Usage: python -m scripts.ingest.lint <vault> [--domain NAME] [--no-size] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

from scripts.ingest import copy_rule
from scripts.ingest.cite import clock
from scripts.vault_layout import KNOWLEDGE, SOURCES_LIBRARY

SECTIONS = [
    "How to",
    "Why",
    "Gotchas",
    "Gaps and corrections",
    "Version notes",
    "History",
    "Sources",
]
CONTENT_SECTIONS = SECTIONS[:4]
TOPIC_KEYS = ["type", "domain", "applies-to", "aliases", "sources", "date", "tags", "ai-first"]
HUB_KEYS = ["type", "domain", "date", "tags", "ai-first"]
HUB_COLUMNS = ["Title", "Channel", "URL", "Published", "Applies to", "Trust", "Passages"]
MIN_BYTES, MAX_BYTES = 1500, 8192
COPY_N = 8
SKILLS_FOLDER = "Skills"  # hand-written skills live here, not a domain folder

_TIME = r"(?:\d+:\d{2}:\d{2}|\d{2}:\d{2})"
# Three forms: `at mm:ss` (video), `p. N` (a part with page numbers), and the bare link (a part
# without page numbers).
_CITE_RE = re.compile(
    r"\(\[\[(?P<path>[^\]|#]+)#\^p(?P<n>\d+)\]\]"
    r"(?: (?:at (?P<t>" + _TIME + r")|p\. (?P<pg>\d+)))?\)"
)
_CITE_LOOSE_RE = re.compile(r"\[\[[^\]]*#\^p\d+[^\]]*\]\]")
_WIKILINK_RE = re.compile(r"\[\[([^\]|#]*)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_STEP_RE = re.compile(r"^\s*\d+\.\s+")
_BULLET_RE = re.compile(r"^\s*[-*]\s+")
_LOOKUP_STEP_RE = re.compile(r"^\s*\d+\.\s+[A-Z][^:]{1,40}: ")
_ABOUT_SOURCE_RE = re.compile(
    r"\b(?:the )?(?:video|presenter|source|tutorial)\b[^.]*?"
    r"\b(?:does not|doesn't|never|did not|but never|omits|mislabel)",
    re.I,
)
_NO_VERSION_RE = re.compile(r"not stated|unknown|^\s*$", re.I)
_PASSAGE_VIDEO_RE = re.compile(r"^\[[^\]]*\]\([^)]*?[?&]t=(\d+)\)\s*(.*?)\s*\^p(\d+)\s*$")
_PASSAGE_RE = re.compile(r"^(.*?)\s*\^p(\d+)\s*$")
_PAGE_PREFIX_RE = re.compile(r"^\(p\. (\d+)\)\s*")
_MAP_HEADING_RE = re.compile(r"^##\s+Map\s*$", re.I)
_MAP_START_RE = re.compile(r"<!--\s*(?:[\w-]+[:-])?map[:-]start\s*-->", re.I)
_MAP_END_RE = re.compile(r"<!--\s*(?:[\w-]+[:-])?map[:-]end\s*-->", re.I)
_QUOTES = {'"': "toggle", "\u201c": "open", "\u201d": "close"}
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


class LintError(ValueError):
    """The lint could not run (bad vault or domain)."""


class Finding(NamedTuple):
    file: str  # vault-relative, forward slashes
    line: int
    severity: str  # deviation | note
    code: str
    message: str


# ---- small helpers -------------------------------------------------------------------------------


def source_key(path: str) -> str:
    """The source a citation path names: its folder `Sources/Library/<domain>/<source>`, whatever
    part of a chapter tree the rest of the path picks."""
    return "/".join(path.split("/")[:4]).casefold()


def group_problem(text: str, cites) -> str | None:
    """Why these citations of one unit may not stand together, or None. A unit ends with one
    citation, or with several side by side when each names a different source and each backs the
    whole unit (a second source for the same claim)."""
    if len(cites) < 2:
        return None
    if any(text[a.end() : b.start()].strip() for a, b in zip(cites, cites[1:])):
        return "citations apart in one unit; one citation, or several side by side at the end"
    keys = [source_key(m.group("path")) for m in cites]
    if len(set(keys)) < len(keys):
        return "two citations of one source in one unit; split the unit or keep one"
    return None


def only_cites(text: str) -> bool:
    """True when text holds nothing but citations and white space."""
    return not _CITE_RE.sub("", text).strip()


def _parse_time(t: str) -> int:
    parts = [int(x) for x in t.split(":")]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return parts[0] * 60 + parts[1]


def _norm_words(text: str) -> list[str]:
    t = unicodedata.normalize("NFC", text).casefold()
    t = t.replace("\u2019", "'").replace("\u2018", "'")
    return re.sub(r"[^\w\s]", "", t).split()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _frontmatter(lines: list[str]):
    """({key: (value, line number)}, index of the first body line); (None, 0) without a block."""
    if not lines or lines[0].strip() != "---":
        return None, 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            fm = {}
            for j in range(1, i):
                m = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", lines[j])
                if m:
                    fm[m.group(1)] = (_unquote(m.group(2)), j + 1)
            return fm, i + 1
    return None, 0


def _unquote(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return raw


def _fence_mask(lines: list[str]) -> list[bool]:
    """True for each line inside (or opening or closing) a fenced code block."""
    mask, inside = [], False
    for ln in lines:
        if _FENCE_RE.match(ln):
            mask.append(True)
            inside = not inside
        else:
            mask.append(inside)
    return mask


def blank_map(lines: list[str]) -> list[str]:
    """The lines with the Map section and map markers replaced by empty lines (numbers kept)."""
    out = list(lines)
    fenced = _fence_mask(lines)
    i = 0
    while i < len(lines):
        if fenced[i]:
            i += 1
        elif _MAP_HEADING_RE.match(lines[i]):
            j = i + 1
            while j < len(lines) and not (
                not fenced[j] and re.match(r"^#{1,2}\s", lines[j])
            ):
                j += 1
            out[i:j] = [""] * (j - i)
            i = j
        elif _MAP_START_RE.search(lines[i]):
            j = i + 1
            while j < len(lines) and not _MAP_END_RE.search(lines[j]):
                j += 1
            end = j + 1 if j < len(lines) else i + 1  # an unclosed marker hides only itself
            out[i:end] = [""] * (end - i)
            i = end
        else:
            i += 1
    return out


# ---- sources -------------------------------------------------------------------------------------


class _Passage(NamedTuple):
    start: int | None  # seconds, video only
    end: int | None  # seconds; None when open-ended
    text: str
    last: bool
    page: int | None


class _Source:
    """A raw copy under Sources/Library: its passages, its kind and its cue starts."""

    def __init__(self, path: Path):
        lines = _read(path).split("\n")
        fm, start = _frontmatter(lines)
        self.fm = {k: v[0] for k, v in (fm or {}).items()}
        cues = path.parent / "cues.tsv"
        self.video = "video-id" in self.fm or (
            path.name == "source.md" and cues.is_file() and self.fm.get("type") == "source"
        )
        self.cue_secs: set[int] | None = None
        if self.video and cues.is_file():
            self.cue_secs = set()
            for row in _read(cues).split("\n")[1:]:
                head = row.split("\t", 1)[0]
                if head.isdigit():
                    self.cue_secs.add(int(head) // 1000)
        found = []  # (n, start, text)
        body = lines[start:]
        for idx, ln in enumerate(body):
            m = _PASSAGE_VIDEO_RE.match(ln)
            if m:
                found.append((int(m.group(3)), int(m.group(1)), m.group(2)))
                continue
            m = _PASSAGE_RE.match(ln)
            if not m or (self.video and ln.startswith("[")):
                continue
            text = m.group(1)
            if not text:  # the id stands alone under a multi-line block
                k = idx - 1
                while k >= 0 and not body[k].strip():
                    k -= 1
                block = []
                while k >= 0 and body[k].strip():
                    block.insert(0, body[k])
                    k -= 1
                text = " ".join(block)
            found.append((int(m.group(2)), None, text))
        dur = self.fm.get("duration", "")
        total = _parse_time(dur) if re.fullmatch(r"(?:\d+:)?\d{1,2}:\d{2}", dur) else None
        self.passages: dict[int, _Passage] = {}
        for i, (n, st, text) in enumerate(found):
            end = found[i + 1][1] if i + 1 < len(found) else total
            pm = _PAGE_PREFIX_RE.match(text)
            self.passages[n] = _Passage(
                st, end, text[pm.end() :] if pm else text, i + 1 == len(found),
                int(pm.group(1)) if pm else None,
            )
        self.has_pages = any(p.page is not None for p in self.passages.values())
        self._grams: dict[tuple, int] | None = None

    def grams(self) -> dict[tuple, int]:
        if self._grams is None:
            self._grams = {}
            for n, p in self.passages.items():
                w = _norm_words(p.text)
                for i in range(len(w) - COPY_N + 1):
                    self._grams.setdefault(tuple(w[i : i + COPY_N]), n)
        return self._grams


# ---- units and sections --------------------------------------------------------------------------


def _segment(lines: list[str], nos: list[int], fenced: list[bool]):
    """Group lines into units: (kind, line number, text); a table's text is its [(no, row)]."""
    units: list[tuple] = []
    cur = None

    def flush():
        nonlocal cur
        if cur:
            units.append(cur)
            cur = None

    for off, ln in enumerate(lines):
        no = nos[off]
        if fenced[off]:
            flush()
        elif not ln.strip() or _HEADING_RE.match(ln):
            flush()
        elif ln.lstrip().startswith("|"):
            if cur and cur[0] == "table":
                cur[2].append((no, ln))
            else:
                flush()
                cur = ("table", no, [(no, ln)])
        elif _STEP_RE.match(ln):
            flush()
            cur = ("step", no, ln.strip())
        elif _BULLET_RE.match(ln):
            flush()
            cur = ("bullet", no, ln.strip())
        elif cur and cur[0] in ("step", "bullet", "para"):
            cur = (cur[0], cur[1], cur[2] + " " + ln.strip())
        else:
            flush()
            cur = ("para", no, ln.strip())
    flush()
    return units


def _split_sections(lines: list[str], start: int, fenced: list[bool]):
    """(H1s [(no, text)], summary (lines, first no, fenced), sections [dict])."""
    h1s, secs = [], []
    summary: list[int] = []
    cur = None
    for i in range(start, len(lines)):
        m = None if fenced[i] else _HEADING_RE.match(lines[i])
        if m and len(m.group(1)) == 1:
            h1s.append((i + 1, m.group(2)))
        elif m and len(m.group(1)) == 2:
            cur = {"name": m.group(2), "line": i + 1, "idx": []}
            secs.append(cur)
        elif cur is None:
            summary.append(i)
        else:
            cur["idx"].append(i)
    return h1s, summary, secs


# ---- the linter ----------------------------------------------------------------------------------


class _Run:
    def __init__(self, vault: Path, check_size: bool):
        self.vault = vault
        self.check_size = check_size
        self.found: dict[tuple, Finding] = {}
        self._sources: dict[Path, _Source | None] = {}

    def add(self, rel: str, line: int, severity: str, code: str, message: str) -> None:
        f = Finding(rel, line, severity, code, message)
        self.found.setdefault((rel, line, code, message), f)

    def source(self, rel: str) -> _Source | None:
        p = self.vault / (rel + ".md")
        if p not in self._sources:
            self._sources[p] = _Source(p) if p.is_file() else None
        return self._sources[p]

    # -- citations ----------------------------------------------------------------------------

    def unit_citation(self, rel, no, text, strict_out) -> None:
        strict = list(_CITE_RE.finditer(text))
        loose = _CITE_LOOSE_RE.findall(text)
        if len(loose) > len(strict):
            self.add(rel, no, "deviation", "CITE-FORMAT",
                     "citation does not match ([[<path>#^pN]] at mm:ss), (... p. N) or "
                     "([[<path>#^pN]]); "
                     "minutes and seconds take two digits and there is no alias")
            strict_out += strict
            return
        if not strict:
            self.add(rel, no, "deviation", "CITE-MISSING", "no citation")
            return
        why = group_problem(text, strict)
        if why:
            self.add(rel, no, "deviation", "CITE-MULTI", f"{len(strict)} citations: {why}")
        if text[strict[-1].end() :].strip():
            self.add(rel, no, "deviation", "CITE-POS",
                     "the citation must be the last thing in the unit")
        for m in strict:
            self.resolve(rel, no, m)
        strict_out += strict

    def resolve(self, rel, no, m) -> None:
        path, n = m.group("path"), int(m.group("n"))
        if not path.startswith(SOURCES_LIBRARY + "/") or ".." in path.split("/"):
            self.add(rel, no, "deviation", "CITE-SOURCE",
                     f"{path} is not under {SOURCES_LIBRARY} (no '..' segments)")
            return
        src = self.source(path)
        if src is None:
            self.add(rel, no, "deviation", "CITE-SOURCE", f"source not found: {path}.md")
            return
        psg = src.passages.get(n)
        if psg is None:
            self.add(rel, no, "deviation", "CITE-PASSAGE", f"^p{n} is not a passage of {path}")
            return
        t, pg = m.group("t"), m.group("pg")
        if t is None:
            if src.video:
                self.add(rel, no, "deviation", "CITE-FORMAT",
                         "a video source takes the time form: at mm:ss")
            elif pg is None and src.has_pages:
                self.add(rel, no, "deviation", "CITE-FORMAT",
                         f"{path} has page numbers: take the page form, p. N")
            elif pg is not None and not src.has_pages:
                self.add(rel, no, "deviation", "CITE-FORMAT",
                         f"{path} has no page numbers: cite the passage alone, ([[...#^p{n}]])")
            elif pg is not None and psg.page is not None and psg.page != int(pg):
                self.add(rel, no, "deviation", "CITE-PAGE",
                         f"p. {pg} but ^p{n} is on page {psg.page}")
            return
        if not src.video:
            self.add(rel, no, "deviation", "CITE-FORMAT",
                     "a document source takes the page form, p. N, or the bare link without pages")
            return
        secs = _parse_time(t)
        parts = t.split(":")
        hour_form = len(parts) == 3
        if (secs >= 3600) != hour_form or int(parts[-1]) > 59 or int(parts[-2]) > 59:
            self.add(rel, no, "deviation", "CITE-FORMAT",
                     f"time {t}: use mm:ss under an hour and h:mm:ss from an hour")
            return
        st, en = psg.start, psg.end
        if st is not None and (
            secs < st or (en is not None and (secs > en if psg.last else secs >= en))
        ):
            span = f"{clock(st * 1000)} up to {'the end' if en is None else clock(en * 1000)}"
            self.add(rel, no, "deviation", "CITE-RANGE",
                     f"{t} lies outside ^p{n} ({span})")
            return
        if src.cue_secs is not None and secs not in src.cue_secs:
            self.add(rel, no, "deviation", "CITE-CUE",
                     f"no cue in cues.tsv starts at {t} (the time must be a cue start)")

    def opinion(self, rel, no, text) -> None:
        marks = re.findall(r"\(opinion\)", text, re.I)
        if not marks:
            return
        tail = text.rstrip()
        ok = any(  # directly before the citation, or the first of the citations, at the end
            only_cites(tail[m.end() :]) and tail[: m.start()].endswith("(opinion) ")
            for m in _CITE_RE.finditer(tail)
        )
        if len(marks) != 1 or not ok:
            self.add(rel, no, "deviation", "OPINION-POS",
                     "write `(opinion)` in lower case, once, directly before the citation "
                     "at the end of the unit")

    def table(self, rel, rows, strict_out) -> None:
        no0 = rows[0][0]
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for _, r in rows]
        if len(cells) < 2 or not re.fullmatch(r"[\s:|-]+", rows[1][1]):
            self.add(rel, no0, "deviation", "TABLE-HEAD",
                     "a table needs a header row and a separator row")
            return
        if cells[0][-1].lower() != "source":
            self.add(rel, no0, "deviation", "TABLE-HEAD",
                     "the last column of a claim table is headed `Source`")
        for (no, _), row in list(zip(rows, cells))[2:]:
            strict = [len(_CITE_RE.findall(c)) for c in row]
            loose = sum(len(_CITE_LOOSE_RE.findall(c)) for c in row)
            last = list(_CITE_RE.finditer(row[-1]))
            if (loose != sum(strict) or not last or sum(strict) != len(last)
                    or group_problem(row[-1], last)):
                self.add(rel, no, "deviation", "TABLE-CITE",
                         "each data row needs one citation in the last column (or several side "
                         "by side, each of a different source)")
                continue
            for m in last:
                self.resolve(rel, no, m)
                strict_out.append(m)

    # -- the copy bar ----------------------------------------------------------------------

    def copy_bar(self, rel, claim_lines, srcs) -> None:
        grams: dict[tuple, tuple[_Source, int]] = {}
        for s in srcs:
            for g, n in s.grams().items():
                grams.setdefault(g, (s, n))
        if not grams:
            return
        quoted: set[tuple[int, int]] = set()
        for no, raw in claim_lines:
            words, spans, names = _quote_tokens(_claim_text(raw))
            i, n = 0, len(words)
            while i <= n - COPY_N:
                if tuple(words[i : i + COPY_N]) not in grams:
                    i += 1
                    continue
                j = i + COPY_N
                while j < n and tuple(words[j - COPY_N + 1 : j + 1]) in grams:
                    j += 1
                p = grams[tuple(words[i : i + COPY_N])][1]
                # each stretch inside one quotation or outside any, by its counted words (a run of
                # names and settings is part of the copy but not counted; copy_rule)
                segs, k = [], i
                while k < j:
                    e = k
                    while e < j and spans[e] == spans[k]:
                        e += 1
                    segs.append((spans[k], sum(not x for x in names[k:e])))
                    k = e
                if sum(ln for _, ln in segs) < COPY_N:
                    i = j
                    continue
                inside = [(sp, ln) for sp, ln in segs if sp is not None and ln >= COPY_N]
                outside = [ln for sp, ln in segs if sp is None]
                partial = [sp for sp, ln in segs if sp is not None and 0 < ln < COPY_N]
                if inside and max(outside, default=0) < COPY_N and not partial:
                    for sp, _ in inside:
                        quoted.add((no, sp))
                    if len(quoted) > 1:
                        self.add(rel, no, "deviation", "COPY-8",
                                 f"second quoted run of {j - i} words copied from ^p{p}: "
                                 "one quoted sentence per page")
                else:
                    self.add(rel, no, "deviation", "COPY-8",
                             f"{j - i} words copied from ^p{p}: "
                             f"\"{' '.join(words[i:j][:12])}...\"")
                i = j

    # -- one page -------------------------------------------------------------------------------

    def page(self, path: Path, folder_stems: set[str]) -> dict:
        rel = path.relative_to(self.vault).as_posix()
        text = _read(path)
        raw_lines = text.split("\n")
        lines = blank_map(raw_lines)
        fenced = _fence_mask(lines)
        fm, start = _frontmatter(lines)
        add = lambda no, sev, code, msg: self.add(rel, no, sev, code, msg)  # noqa: E731
        if fm is None:
            add(1, "deviation", "FM-MISSING", "no frontmatter block")
            fm = {}
        kind = fm["type"][0] if "type" in fm else None
        for k in HUB_KEYS if kind == "hub" else TOPIC_KEYS:
            if k not in fm:
                add(1, "deviation", "FM-MISSING", f"frontmatter key `{k}` missing")
        if "type" in fm and kind not in ("topic", "hub"):
            add(fm["type"][1], "deviation", "FM-VALUE", "type must be `topic` or `hub`")
        if "ai-first" in fm and fm["ai-first"][0] != "true":
            add(fm["ai-first"][1], "deviation", "FM-VALUE", "ai-first must be true")
        if "date" in fm and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fm["date"][0]):
            add(fm["date"][1], "deviation", "FM-VALUE", "date must be YYYY-MM-DD")
        for k in ("aliases", "tags"):
            if k in fm and not re.fullmatch(r"\[.*\]", fm[k][0]):
                add(fm[k][1], "deviation", "FM-VALUE", f"{k} must be an inline list like [a, b]")
        if kind != "hub":
            if "sources" in fm and not re.fullmatch(r"\d+", fm["sources"][0]):
                add(fm["sources"][1], "deviation", "FM-VALUE", "sources must be an integer")
            if "applies-to" in fm and not fm["applies-to"][0]:
                add(fm["applies-to"][1], "deviation", "FM-VALUE", "applies-to must not be empty")

        h1s, summary_idx, secs = _split_sections(lines, start, fenced)
        if len(h1s) != 1:
            add(h1s[1][0] if len(h1s) > 1 else start + 1, "deviation", "H1",
                "exactly one H1 expected")
        elif h1s[0][1] != path.stem:
            add(h1s[0][0], "deviation", "H1",
                f"H1 `{h1s[0][1]}` must equal the file name `{path.stem}`")

        info = {"kind": kind, "cited": _cited_folders(lines), "secs": secs, "lines": lines,
                "rel": rel, "path": path}
        if kind == "hub":
            return info

        seen, last_idx = set(), -1
        for s in secs:
            name = s["name"]
            body = [lines[i] for i in s["idx"]]
            if name not in SECTIONS:
                add(s["line"], "deviation", "SECTION-UNKNOWN",
                    f"`## {name}` is not a template section")
                continue
            if name in seen:
                add(s["line"], "deviation", "SECTION-DUP", f"`## {name}` appears twice")
            seen.add(name)
            idx = SECTIONS.index(name)
            if idx < last_idx:
                add(s["line"], "deviation", "SECTION-ORDER", f"`## {name}` is out of order")
            last_idx = max(last_idx, idx)
            if not any(x.strip() for x in body):
                add(s["line"], "deviation", "SECTION-EMPTY", f"`## {name}` is empty: drop it")
        names = [s["name"] for s in secs]
        if "Sources" not in names:
            add(len(raw_lines), "deviation", "SECTION-REQUIRED", "`## Sources` is missing")
        elif names[-1] != "Sources":
            add(1, "deviation", "SECTION-ORDER", "`## Sources` must be the last section")
        if not any(n in names for n in CONTENT_SECTIONS):
            add(1, "deviation", "SECTION-REQUIRED",
                "need at least one of How to, Why, Gotchas, Gaps and corrections")
        if "Version notes" in names and "applies-to" in fm and _NO_VERSION_RE.search(
            fm["applies-to"][0]
        ):
            no = next(s["line"] for s in secs if s["name"] == "Version notes")
            add(no, "deviation", "VERSION-NOTES",
                "no version is named in applies-to: drop `## Version notes`")

        strict: list = []
        claim_lines: list[tuple[int, str]] = []

        def units_of(idx: list[int], in_sources: bool):
            if not idx:
                return []
            sub = [lines[i] for i in idx]
            units = _segment(sub, [i + 1 for i in idx], [fenced[i] for i in idx])
            for u in units:
                if u[0] == "table":
                    if not in_sources:
                        self.table(rel, u[2], strict)
                elif not in_sources:
                    self.unit_citation(rel, u[1], u[2], strict)
                    self.opinion(rel, u[1], u[2])
            if not in_sources:
                for i in idx:
                    if lines[i].strip() and not _HEADING_RE.match(lines[i]) and not fenced[i]:
                        claim_lines.append((i + 1, lines[i]))
            return units

        sum_units = _segment([lines[i] for i in summary_idx], [i + 1 for i in summary_idx],
                             [fenced[i] for i in summary_idx])
        if not sum_units:
            add(h1s[0][0] if h1s else 1, "deviation", "SUMMARY",
                "the summary (1 to 3 cited paragraphs) is missing")
        else:
            sentences = sum(
                len(_SENTENCE_SPLIT_RE.split(_CITE_RE.sub("", u[2]).strip()))
                for u in sum_units if u[0] == "para"
            )
            if len(sum_units) > 3 or sentences > 3:
                add(sum_units[0][1], "deviation", "SUMMARY",
                    f"summary is {len(sum_units)} paragraph(s) and {sentences} sentence(s); "
                    "at most 3 of each")
        units_of(summary_idx, False)

        for s in secs:
            if s["name"] not in SECTIONS:
                continue
            units = units_of(s["idx"], s["name"] == "Sources")
            if s["name"] == "How to":
                run = 0
                for u in units:
                    run = run + 1 if u[0] == "step" and _LOOKUP_STEP_RE.match(u[2]) else 0
                    if run == 4:
                        add(u[1], "note", "NOTE-TABLE",
                            "four or more `Label: setting` steps in a row: lookup content "
                            "reads better as a cited table")
            if s["name"] == "Gotchas":
                for u in units:
                    if u[0] != "table" and _ABOUT_SOURCE_RE.search(_CITE_RE.sub("", u[2])):
                        add(u[1], "note", "NOTE-GAPS",
                            "this Gotcha is a claim about the source itself; it belongs "
                            "under `Gaps and corrections`")

        folders = _unique_folders(strict)
        if "sources" in fm and re.fullmatch(r"\d+", fm["sources"][0]) and int(
            fm["sources"][0]
        ) != len(folders):
            add(fm["sources"][1], "deviation", "SOURCES-COUNT",
                f"sources: {fm['sources'][0]} but the page cites {len(folders)}")
        sec = next((s for s in secs if s["name"] == "Sources"), None)
        if sec:
            body = "\n".join(lines[i] for i in sec["idx"])
            linked = [m.group(1).strip() for m in _WIKILINK_RE.finditer(body)]
            for folder in folders:
                if not any(t == folder or t.startswith(folder + "/") for t in linked):
                    add(sec["line"], "deviation", "SOURCES-MISSING",
                        f"cited source `{folder}` is not linked here")

        for no, ln in enumerate(lines, 1):
            if no <= start or fenced[no - 1]:
                continue
            for m in _WIKILINK_RE.finditer(_CITE_LOOSE_RE.sub("", ln)):
                tgt = m.group(1).strip()
                if tgt and not tgt.startswith("Sources/") and tgt.casefold() not in folder_stems:
                    add(no, "deviation", "LINK-BROKEN", f"[[{tgt}]] is not a page in this folder")

        srcs = []
        for folder in folders:
            for m in strict:
                if "/".join(m.group("path").split("/")[:4]) == folder:
                    s = self.source(m.group("path"))
                    if s and s not in srcs:
                        srcs.append(s)
        self.copy_bar(rel, claim_lines, srcs)

        if self.check_size:
            size = len(text.encode("utf-8"))
            if size < MIN_BYTES:
                add(1, "deviation", "SIZE-SMALL",
                    f"{size} bytes: under {MIN_BYTES}, fold into the parent page")
            elif size > MAX_BYTES:
                add(1, "deviation", "SIZE-LARGE", f"{size} bytes: over {MAX_BYTES}, split the page")
        return info

    # -- the hub --------------------------------------------------------------------------------

    def hub(self, info: dict, topics: dict[str, dict]) -> None:
        rel, secs, lines = info["rel"], info["secs"], info["lines"]
        by_name = {s["name"]: s for s in secs}
        pages = by_name.get("Pages")
        if not pages:
            self.add(rel, 1, "deviation", "HUB-PAGES", "`## Pages` is missing")
            listed = set()
        else:
            body = "\n".join(lines[i] for i in pages["idx"])
            listed = {m.group(1).strip().casefold() for m in _WIKILINK_RE.finditer(body)}
        for stem in sorted(topics):
            if stem.casefold() not in listed:
                self.add(rel, pages["line"] if pages else 1, "deviation", "HUB-PAGES",
                         f"topic page `{stem}` is not listed under Pages")
        sec = by_name.get("Sources")
        if not sec:
            self.add(rel, 1, "deviation", "HUB-SOURCES", "`## Sources` is missing")
            return
        table = [lines[i] for i in sec["idx"] if lines[i].lstrip().startswith("|")]
        header = [c.strip() for c in table[0].strip().strip("|").split("|")] if table else []
        if header != HUB_COLUMNS:
            self.add(rel, sec["line"], "deviation", "HUB-SOURCES",
                     f"Sources table columns must be: {', '.join(HUB_COLUMNS)}")
        text = "\n".join(table)
        cited = sorted({f for t in topics.values() for f in t["cited"]})
        for folder in cited:
            if folder + "/" not in text:
                self.add(rel, sec["line"], "deviation", "HUB-SOURCES",
                         f"cited source `{folder}` is not in the Sources table")


def _cited_folders(lines: list[str]) -> set[str]:
    return {"/".join(m.group("path").split("/")[:4]) for ln in lines for m in _CITE_RE.finditer(ln)}


def _unique_folders(strict) -> list[str]:
    out: list[str] = []
    for m in strict:
        f = "/".join(m.group("path").split("/")[:4])
        if f not in out:
            out.append(f)
    return out


def _claim_text(raw: str) -> str:
    t = _CITE_RE.sub(" ", raw)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^\s*(?:\d+\.|[-*])\s+", "", t)
    return t.replace("|", " ")


def _quote_tokens(text: str) -> tuple[list[str], list[int | None], list[bool]]:
    """Normalised words; for each the id of the quotation it sits in (None outside one), and
    whether it belongs to a run of names and settings (copy_rule: not counted as copied)."""
    words: list[str] = []
    spans: list[int | None] = []
    names: list[bool] = []
    mask = copy_rule.name_mask(text)
    state = {"in": False, "span": 0}
    tok: list[str] = []
    start = [0]

    def flush():
        if tok:
            for w in _norm_words("".join(tok)):
                words.append(w)
                spans.append(state["span"] if state["in"] else None)
                names.append(mask[start[0]])
            tok.clear()

    for i, ch in enumerate(text):
        kind = _QUOTES.get(ch)
        if kind:
            flush()
            if kind == "close" or (kind == "toggle" and state["in"]):
                state["in"] = False
            else:
                state["in"] = True
                state["span"] += 1
        elif ch.isspace():
            flush()
        else:
            if not tok:
                start[0] = i
            tok.append(ch)
    flush()
    return words, spans, names


# ---- entry points --------------------------------------------------------------------------------


def _domains(vault: Path, domain: str | None) -> list[Path]:
    know = vault / KNOWLEDGE
    if domain is not None:
        if not domain or any(c in domain for c in "/\\:") or domain in (".", ".."):
            raise LintError(f"bad domain name {domain!r}")
        folder = know / domain
        if not folder.is_dir():
            raise LintError(f"no such domain folder: {KNOWLEDGE}/{domain}")
        return [folder]
    if not know.is_dir():
        return []
    return [
        p for p in sorted(know.iterdir())
        if p.is_dir() and p.name.casefold() != SKILLS_FOLDER.casefold()
    ]


def lint(vault, domain: str | None = None, *, check_size: bool = True) -> list[Finding]:
    """Check every domain folder under Knowledge/ (or just `domain`); return the findings."""
    root = Path(vault)
    if not root.is_dir():
        raise LintError(f"not a folder: {vault}")
    run = _Run(root.resolve(), check_size)
    for folder in _domains(run.vault, domain):
        pages = []
        for entry in sorted(folder.iterdir()):
            rel = entry.relative_to(run.vault).as_posix()
            if entry.is_dir():
                run.add(rel, 1, "deviation", "FOLDER",
                        "a domain folder holds only top-level .md files: this is a folder")
            elif entry.suffix.lower() != ".md":
                run.add(rel, 1, "deviation", "FOLDER",
                        "a domain folder holds only top-level .md files: this is not a .md file")
            else:
                pages.append(entry)
        stems = {p.stem.casefold() for p in pages}
        infos = []
        for p in pages:
            try:
                infos.append(run.page(p, stems))
            except UnicodeDecodeError:
                run.add(p.relative_to(run.vault).as_posix(), 1, "deviation", "READ",
                        "the page is not valid UTF-8")
        topics = {i["path"].stem: i for i in infos if i["kind"] != "hub"}
        for i in infos:
            if i["kind"] == "hub":
                run.hub(i, topics)
    return sorted(run.found.values(), key=lambda f: (f.file, f.line, f.code, f.message))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Lint the ingested pages (read-only).")
    ap.add_argument("vault")
    ap.add_argument("--domain", help="a folder name under Knowledge/; default: all of them")
    ap.add_argument("--no-size", action="store_true", help="skip the fold and split size checks")
    ap.add_argument("--json", action="store_true", help="print the findings as a JSON list")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        found = lint(args.vault, args.domain, check_size=not args.no_size)
    except LintError as e:
        print(f"lint: {e}", file=sys.stderr)
        return 2
    dev = sum(1 for f in found if f.severity == "deviation")
    if args.json:
        print(json.dumps([f._asdict() for f in found], indent=2))
    else:
        for f in found:
            print(f"{f.file}:{f.line}: {f.severity} {f.code} {f.message}")
        print(f"{dev} deviations, {len(found) - dev} notes")
    return 1 if dev else 0


if __name__ == "__main__":
    sys.exit(main())
