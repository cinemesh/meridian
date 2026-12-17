"""Caption tracks and cues for video sources.

choose_track reads yt-dlp's -J track lists; parse_vtt and dedupe turn a WebVTT file into cues;
cue_text is the canonical text the content hash covers; cues_tsv is the cue table written next to
source.md.
"""

from __future__ import annotations

import html
import re
import unicodedata
from typing import NamedTuple

_TIME = r"(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})"
_CUE_RE = re.compile(rf"^{_TIME}\s+-->\s+{_TIME}")
_TAG_RE = re.compile(r"<[^>]*>")
_WS_RE = re.compile(r"\s+")


class Cue(NamedTuple):
    start_ms: int
    end_ms: int
    text: str


def choose_track(info: dict) -> tuple[str, str] | None:
    """Human en, then human en-* (sorted), then auto en; None when there is none of them."""
    human = {k: v for k, v in (info.get("subtitles") or {}).items() if v}
    auto = {k: v for k, v in (info.get("automatic_captions") or {}).items() if v}
    if "en" in human:
        return ("human", "en")
    regional = sorted(k for k in human if k.startswith("en-"))
    if regional:
        return ("human", regional[0])
    if "en" in auto:
        return ("auto", "en")
    return None


def clean(text: str) -> str:
    """One cue's text: NFC, whitespace (newlines included) collapsed to one space, trimmed."""
    return _WS_RE.sub(" ", unicodedata.normalize("NFC", text)).strip()


def _ms(h, m, s, ms) -> int:
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def parse_vtt(raw: str) -> list[Cue]:
    """Every cue with text, in file order: tags removed, entities decoded, cleaned."""
    text = raw.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    for block in text.split("\n\n"):
        lines = block.strip("\n").split("\n")
        for i, line in enumerate(lines):
            m = _CUE_RE.match(line)
            if m:
                body = clean(html.unescape(_TAG_RE.sub("", " ".join(lines[i + 1 :]))))
                if body:
                    cues.append(Cue(_ms(*m.groups()[:4]), _ms(*m.groups()[4:]), body))
                break
    return cues


def dedupe(cues: list[Cue]) -> list[Cue]:
    """Remove rolling duplicates: a cue equal to the previous one extends it; a cue that starts with
    the previous cue's whole text keeps only the rest (the auto-caption roll-up).
    """
    out: list[Cue] = []
    for c in cues:
        if out and c.text == out[-1].text:
            out[-1] = out[-1]._replace(end_ms=max(out[-1].end_ms, c.end_ms))
            continue
        text = c.text
        if out and text.startswith(out[-1].text + " "):
            text = text[len(out[-1].text) + 1 :]
        out.append(Cue(c.start_ms, c.end_ms, text))
    return out


def cue_text(cues: list[Cue]) -> str:
    """The canonical text of a cue source, one cue per line, LF, with a trailing LF."""
    return "".join(c.text + "\n" for c in cues)


def cues_tsv(cues: list[Cue]) -> str:
    """The cue table: columns start_ms, end_ms, text; LF line ends."""
    return "start_ms\tend_ms\ttext\n" + "".join(
        f"{c.start_ms}\t{c.end_ms}\t{c.text}\n" for c in cues
    )


def from_snippets(snippets) -> list[Cue]:
    """Cues from youtube-transcript-api snippets (text, start, duration in s): the fallback track."""
    out = []
    for s in snippets:
        text, start, dur = (
            (s["text"], s["start"], s["duration"])
            if isinstance(s, dict)
            else (s.text, s.start, s.duration)
        )
        body = clean(html.unescape(_TAG_RE.sub("", str(text))))
        if body:
            begin = round(float(start) * 1000)
            out.append(Cue(begin, begin + round(float(dur) * 1000), body))
    return out
