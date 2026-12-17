"""Canonical text, content hash and passage cutting.

Cue sources: a passage closes at the first sentence end 60 s after it starts, and never passes 90 s
or 1,500 characters. Documents: one passage per paragraph or list item, a long
paragraph split at sentence ends to stay within 1,500 characters.
"""

from __future__ import annotations

import hashlib
import re

from scripts.ingest.captions import Cue

PASSAGE_MAX_CHARS = 1500
CLOSE_AFTER_MS = 60_000
HARD_LIMIT_MS = 90_000

_SENTENCE_RE = re.compile(r".+?(?:[.?!](?=\s|$)|$)")


def content_hash(text: str) -> str:
    """sha256 of the UTF-8 bytes (no BOM) of a canonical text."""
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_markdown(text: str) -> str:
    """The canonical text of other sources: no BOM, LF, no trailing whitespace on a line, one trailing LF."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    return "\n".join(lines).rstrip("\n") + "\n"


def sentences(text: str) -> list[tuple[int, str]]:
    """(offset of the first character, sentence) for each sentence of a one-line text."""
    out = []
    for m in _SENTENCE_RE.finditer(text):
        s = m.group(0)
        if s.strip():
            out.append((m.start() + len(s) - len(s.lstrip()), s.strip()))
    return out


def cue_passages(cues: list[Cue]) -> list[tuple[int, str]]:
    """(start ms, text) per passage; start is the cue where its first sentence begins."""
    flat, starts = "", []
    for c in cues:
        if flat:
            flat += " "
        starts.append((len(flat), c.start_ms))
        flat += c.text

    def time_at(offset: int) -> int:
        t = starts[0][1]
        for o, ms in starts:
            if o > offset:
                break
            t = ms
        return t

    out: list[tuple[int, str]] = []
    cur: list[str] = []
    cur_t = 0
    for off, s in sentences(flat):
        t = time_at(off)
        if cur and (
            len(" ".join(cur)) + 1 + len(s) > PASSAGE_MAX_CHARS or t - cur_t >= HARD_LIMIT_MS
        ):
            out.append((cur_t, " ".join(cur)))
            cur = []
        if not cur:
            cur_t = t
        cur.append(s)
        if t - cur_t >= CLOSE_AFTER_MS:
            out.append((cur_t, " ".join(cur)))
            cur = []
    if cur:
        out.append((cur_t, " ".join(cur)))
    return out


def split_long(text: str, limit: int = PASSAGE_MAX_CHARS) -> list[str]:
    """Split a paragraph at sentence ends into pieces of at most limit characters.

    A sentence longer than limit stays whole.
    """
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return [text]
    out: list[str] = []
    cur = ""
    for _, s in sentences(flat):
        if cur and len(cur) + 1 + len(s) > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur} {s}" if cur else s
    if cur:
        out.append(cur)
    return out
