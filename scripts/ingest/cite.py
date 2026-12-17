"""Code-resolved citations.

The extract model gives each claim a passage range (`from: ^pA-^pB`) and an anchor: 4 to 12
consecutive words copied from the source inside that range. This module, not the model, turns the
pair into the `cite:` string pages carry:

    ([[Sources/Library/<d>/<s>/source#^pN]] at mm:ss)        video (h:mm:ss from an hour)
    ([[Sources/Library/<d>/<s>/<NN-ch>/<NN-sec>#^pN]] p. 12)  document with pages
    ([[Sources/Library/<d>/<s>/source#^pN]])                  document without pages

- Anchor and passage text are normalised alike: `&#94;` (fetch's inert caret) read as `^`, NFC,
  casefold, punctuation removed, whitespace collapsed. The anchor must occur, on word boundaries,
  inside the cited passages; otherwise AnchorMiss, and extract drops the claim as `anchor-miss`.
- `^pN` is the passage the anchor begins in.
- Video: the time is the start of the cue where the anchor begins, found through the joined cue
  text of cues.tsv (each passage is located in it). If that cue starts at or after the next
  passage's start (a cue shared by two passages), the time falls back to the passage's start, so
  the time always lies in the passage's range (template section 4); the citation is flagged.

Reads only; never writes. Names are checked and every path must resolve inside the vault with no
link (guard.py's check).
"""

from __future__ import annotations

import argparse
import bisect
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from scripts.ingest.guard import _DOMAIN_RE, GuardError, _verify_under
from scripts.vault_layout import SOURCES_LIBRARY

ANCHOR_MIN, ANCHOR_MAX = 4, 12

_SOURCE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?$")
_PART_RE = re.compile(r"^(?:source|\d{2}-[A-Za-z0-9_-]+(?:/\d{2}-[A-Za-z0-9_-]+)?)\.md$")
_FROM_RE = re.compile(r"^\s*\^p(\d+)\s*(?:-\s*\^p(\d+)\s*)?$")
_ID_RE = re.compile(r"^(.*?)\s*\^p(\d+)\s*$")  # the ledger's id pattern: ^pN at a line's end
_VIDEO_LINK_RE = re.compile(r"^\[[0-9:]+\]\([^)]*\)\s*")
_PAGE_RE = re.compile(r"^\(p\. (\d+)\)\s*")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


class CiteError(ValueError):
    """The source cannot be read for citing (bad name, link, missing or inconsistent files)."""


class AnchorMiss(LookupError):
    """The anchor does not occur inside the cited passages."""


@dataclass(frozen=True)
class Passage:
    n: int
    text: str
    start_ms: int | None = None
    page: int | None = None


@dataclass(frozen=True)
class Citation:
    n: int
    cite: str
    time_ms: int | None = None
    page: int | None = None
    clamped: bool = False


@dataclass
class Part:
    domain: str
    source: str
    path: str
    link: str
    video: bool
    passages: dict
    first: int
    last: int
    meta: dict = field(default_factory=dict)
    norm: str = ""
    spans: dict = field(default_factory=dict)
    nmap: list = field(default_factory=list)
    cue_offsets: list = field(default_factory=list)
    cue_starts: list = field(default_factory=list)


# --- normalising --------------------------------------------------------------------


def _norm_map(text: str) -> tuple[str, list[int]]:
    """Normalised text and, per character of it, its offset in text (text is already NFC)."""
    out: list[str] = []
    idx: list[int] = []
    space = True
    for i, ch in enumerate(text):
        if ch.isspace():
            if not space:
                out.append(" ")
                idx.append(i)
                space = True
            continue
        if unicodedata.category(ch).startswith("P"):
            continue
        for c in ch.casefold():
            out.append(c)
            idx.append(i)
        space = False
    if out and out[-1] == " ":
        out.pop()
        idx.pop()
    return "".join(out), idx


def normalise(text: str) -> str:
    """`&#94;` as `^`, NFC, casefold, punctuation removed, whitespace collapsed and trimmed."""
    return _norm_map(unicodedata.normalize("NFC", str(text).replace("&#94;", "^")))[0]


def clock(ms: int) -> str:
    minutes, seconds = divmod(ms // 1000, 60)
    hours = f"{minutes // 60}:" if minutes >= 60 else ""
    return f"{hours}{minutes % 60:02d}:{seconds:02d}"


def parse_from(frm) -> tuple[int, int]:
    m = _FROM_RE.match(frm) if isinstance(frm, str) else None
    if not m:
        raise ValueError(f"from must be ^pA-^pB or ^pA, got {frm!r}")
    a = int(m.group(1))
    b = int(m.group(2) or a)
    if a > b:
        raise ValueError(f"from {frm!r}: A must not be after B")
    return a, b


# --- reading a part -------------------------------------------------------------------


def _frontmatter(text: str) -> tuple[dict, str]:
    lines = text.lstrip("\ufeff").split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text
    fm = {}
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return fm, "\n".join(lines[i + 1 :])
        key, sep, val = line.partition(":")
        if sep:
            val = val.strip()
            try:
                fm[key.strip()] = json.loads(val) if val.startswith('"') else val
            except ValueError:
                fm[key.strip()] = val.strip('"')
    return {}, text


def _passages(body: str, video: bool) -> list[Passage]:
    """Each block ending `^pN` (inline, or on a line of its own after the block), in file order."""
    out: list[Passage] = []
    pending: list[str] = []
    fence = False
    for line in body.split("\n"):
        if _FENCE_RE.match(line):
            fence = not fence
        m = None if fence else _ID_RE.match(line)
        if m:
            text = "\n".join([*pending, m.group(1)]).strip()
            pending = []
            start = page = None
            if video:
                text = _VIDEO_LINK_RE.sub("", text, count=1)
            else:
                pm = _PAGE_RE.match(text)
                if pm:
                    page, text = int(pm.group(1)), text[pm.end() :]
            out.append(Passage(int(m.group(2)), text, start, page))
        elif not fence and line.startswith("#"):
            pending = []
        else:
            pending.append(line)
    return out


def _cues(path: Path) -> list[tuple[int, str]]:
    rows = path.read_text(encoding="utf-8").split("\n")
    if not rows or rows[0].strip() != "start_ms\tend_ms\ttext":
        raise CiteError(f"cues.tsv has no header: {path}")
    out = []
    for row in rows[1:]:
        if not row:
            continue
        cols = row.split("\t", 2)
        if len(cols) != 3 or not cols[0].isdigit():
            raise CiteError(f"bad cues.tsv row: {row[:80]!r}")
        out.append((int(cols[0]), unicodedata.normalize("NFC", cols[2])))
    if not out:
        raise CiteError("cues.tsv holds no cues")
    return out


def _check_names(domain, source, part) -> None:
    if not isinstance(domain, str) or not _DOMAIN_RE.match(domain) or domain != domain.strip():
        raise CiteError(f"bad domain {domain!r}")
    if not isinstance(source, str) or not _SOURCE_RE.match(source):
        raise CiteError(f"bad source name {source!r}")
    if not isinstance(part, str) or not _PART_RE.match(part):
        raise CiteError(f"bad part path {part!r}")


def load_part(vault, domain: str, source: str, part: str = "source.md") -> Part:
    """Read one part (a flat source.md, or one chapter-tree part file) for resolving anchors."""
    _check_names(domain, source, part)
    root = Path(vault).resolve()
    folder = root.joinpath(*SOURCES_LIBRARY.split("/"), domain, source)
    path = folder.joinpath(*part.split("/"))
    try:
        _verify_under(root, path)
    except GuardError as e:
        raise CiteError(f"source path passes through a link or leaves the vault: {e}") from None
    if not path.is_file():
        raise CiteError(f"no such source part: {SOURCES_LIBRARY}/{domain}/{source}/{part}")
    fm, body = _frontmatter(path.read_text(encoding="utf-8"))
    if part == "source.md" and "parts" in fm:
        raise CiteError(f"{source} is a chapter tree: its source.md holds no passages; name a part")
    video = fm.get("kind") == "video" or "video-id" in fm
    found = _passages(body, video)
    ids = [p.n for p in found]
    if not ids or ids != list(range(ids[0], ids[0] + len(ids))):
        raise CiteError(f"{source}/{part}: passage ids are missing or not one unbroken run")
    link = f"{SOURCES_LIBRARY}/{domain}/{source}/{part[:-3]}"
    out = Part(domain, source, part, link, video, {p.n: p for p in found}, ids[0], ids[-1], fm)
    if video:
        _index_video(out, root, folder)
    else:
        _index_document(out)
    return out


def _index_document(part: Part) -> None:
    pieces, pos = [], 0
    for n in range(part.first, part.last + 1):
        t = normalise(part.passages[n].text)
        part.spans[n] = (pos, pos + len(t))
        pieces.append(t)
        pos += len(t) + 1
    part.norm = " ".join(pieces)


def _index_video(part: Part, root: Path, folder: Path) -> None:
    """Join the cue texts, locate every passage in them, and give each its cue start time."""
    tsv = folder / "cues.tsv"
    try:
        _verify_under(root, tsv)
    except GuardError as e:
        raise CiteError(f"cues.tsv passes through a link: {e}") from None
    if not tsv.is_file():
        raise CiteError(f"video source without cues.tsv: {part.source}")
    cues = _cues(tsv)
    flat, offsets = "", []
    for _, text in cues:
        if flat:
            flat += " "
        offsets.append(len(flat))
        flat += text
    norm, nmap = _norm_map(flat)
    hay = " " + norm + " "
    cursor = 0
    for n in range(part.first, part.last + 1):
        p = part.passages[n]
        t = normalise(p.text)
        at = hay.find(" " + t + " ", cursor) if t else -1
        if at < 0:
            raise CiteError(f"cues.tsv does not match source.md: ^p{n} is not in the cue text")
        part.spans[n] = (at, at + len(t))
        cursor = at + len(t)
        ci = bisect.bisect_right(offsets, nmap[at]) - 1
        part.passages[n] = Passage(n, p.text, cues[ci][0], p.page)
    part.norm, part.nmap = norm, nmap
    part.cue_offsets, part.cue_starts = offsets, [c[0] for c in cues]


# --- resolving -------------------------------------------------------------------------


def _range(part: Part, frm) -> tuple[int, int]:
    a, b = parse_from(frm)
    if not (part.first <= a and b <= part.last):
        raise ValueError(f"from ^p{a}-^p{b} is outside this part (^p{part.first}-^p{part.last})")
    return a, b


def locate(part: Part, frm, anchor) -> int:
    """Where the whole anchor begins in part.norm: it must occur, on word boundaries, inside the
    range. No upper word limit here (extract checks an over-long anchor in full before cutting
    it). ValueError for a bad range or under 4 words; AnchorMiss when it is not
    there."""
    a, b = _range(part, frm)
    an = normalise(anchor) if isinstance(anchor, str) else ""
    if len(an.split()) < ANCHOR_MIN:
        raise ValueError(f"anchor must be at least {ANCHOR_MIN} words, got {anchor!r}")
    s, e = part.spans[a][0], part.spans[b][1]
    pos = (" " + part.norm[s:e] + " ").find(" " + an + " ")
    if pos < 0:
        raise AnchorMiss(f"anchor not in ^p{a}-^p{b}: {anchor!r}")
    return s + pos


def resolve(part: Part, frm, anchor, *, at: int | None = None) -> Citation:
    """The citation for a claim's range and anchor (4 to 12 words). With `at` (from locate), the
    anchor must stand at that place in the range, and the citation is made there; without it, at
    the anchor's first place in the range. ValueError for a bad range or anchor length,
    AnchorMiss when the anchor is not inside the range (or not at `at`)."""
    a, b = _range(part, frm)
    an = normalise(anchor) if isinstance(anchor, str) else ""
    if not ANCHOR_MIN <= len(an.split()) <= ANCHOR_MAX:
        raise ValueError(f"anchor must be {ANCHOR_MIN} to {ANCHOR_MAX} words, got {anchor!r}")
    s, e = part.spans[a][0], part.spans[b][1]
    if at is None:
        at = locate(part, frm, anchor)
    elif not (
        s <= at
        and at + len(an) <= e
        and part.norm[at : at + len(an)] == an
        and (at == 0 or part.norm[at - 1] == " ")
        and (at + len(an) == len(part.norm) or part.norm[at + len(an)] == " ")
    ):
        raise AnchorMiss(f"anchor not at offset {at} of ^p{a}-^p{b}: {anchor!r}")
    n = next(k for k in range(a, b + 1) if part.spans[k][0] <= at < part.spans[k][1] + 1)
    target = f"[[{part.link}#^p{n}]]"
    if not part.video:
        page = part.passages[n].page
        return Citation(
            n, f"({target} p. {page})" if page is not None else f"({target})", page=page
        )
    ci = bisect.bisect_right(part.cue_offsets, part.nmap[at]) - 1
    t = part.cue_starts[ci]
    start = part.passages[n].start_ms
    nxt = part.passages[n + 1].start_ms if n + 1 in part.passages else None
    clamped = not (start // 1000 <= t // 1000 and (nxt is None or t // 1000 < nxt // 1000))
    if clamped:
        t = start
    return Citation(n, f"({target} at {clock(t)})", time_ms=t, clamped=clamped)


# --- command line -------------------------------------------------------------------------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cite", description="Resolve one anchor to a citation.")
    ap.add_argument("--vault", required=True)
    ap.add_argument("--domain", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--part", default="source.md")
    ap.add_argument("--from", dest="frm", required=True)
    ap.add_argument("--anchor", required=True)
    a = ap.parse_args(argv)
    try:
        c = resolve(load_part(a.vault, a.domain, a.source, a.part), a.frm, a.anchor)
    except (CiteError, ValueError, AnchorMiss) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(c.cite)
    return 0


if __name__ == "__main__":
    sys.exit(main())
