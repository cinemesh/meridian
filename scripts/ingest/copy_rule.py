"""The copy bar's names-and-settings rule.

The copy bar forbids 8 or more words in a row copied from a cited passage. Names and settings are
not prose a page could paraphrase, so a run of them does not count towards the 8: in "set ARRI Wide
Gamut 3 / Log C3", only "set" is a counted word.

A token is a whitespace-separated piece of text. It looks like a name or a setting when, with
quotation marks, brackets and trailing punctuation set aside, it
  - holds a digit (a number, a version token such as v19 or 18.6, a value such as C3 or 4:2:2), or
  - begins with a capital letter (Wide, Gamut, DaVinci), or
  - is made of slashes only (the "/" between two names).
The pronoun "I" (and I'm, I've, I'll, I'd) is not a name. A run is a stretch of such tokens in a
row. A run of two or more tokens is a name run. A single token counts alone only when it holds a
digit or two capital letters (LUT, ARRI, DaVinci): one capitalised word, such as a sentence's
first word, is still a counted word. A run ends after a token that ends a sentence or clause
(. ! ? ; :).

Two guards keep prose in capitals counted:
  - shouted prose: a run whose letters-only tokens number three or more and are all capitals is
    not names, whatever digits, dates or values sit among them ("BUILD 42 PASSED ON 2026-12-06");
  - Title Case: a run holding more than TITLE_MAX tokens that are names only by their first capital
    (one capital, no digit: Wide, Gamut, Practise) is a title or a heading in prose; those tokens
    count as words, and only its strong tokens (a digit, or two capitals: BBC, C3) stay names.
    Real names stay inside the bound: "ARRI Wide Gamut 3 / Log C3" holds 3 such tokens,
    "DaVinci Resolve Color Space Transform" 4, a menu path such as "Project Settings Color
    Management Color Science" 6.

name_spans() gives the character spans of the tokens in name runs. lint.py and extract.py use it;
the page template's own checker (check_pages.py, kept outside this repository) carries the same function.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"\S+")
_OPEN = "\"'([{\u201c\u2018"
_CLOSE = "\"')]}\u201d\u2019,.!?;:"
_ENDS = ".!?;:"


def _core(token: str) -> str:
    return token.lstrip(_OPEN).rstrip(_CLOSE)


_PRONOUN = {"i", "i'm", "i've", "i'll", "i'd"}
# The longest run of Title Case tokens still taken as a name. In the
# text this was tuned on no name run holds more than 3; in the pages made from it and the page
# template, 5; a Resolve menu path reaches 6. A copied title or heading is longer (7 to 17 in the
# probe's titles), so past 6 the run is prose.
TITLE_MAX = 6


def _looks_like_name(token: str) -> bool:
    core = _core(token)
    if not core:
        return bool(token) and set(token) <= set("/")
    if set(core) <= set("/"):
        return True
    if core.replace("\u2019", "'").casefold() in _PRONOUN:
        return False
    return any(ch.isdigit() for ch in core) or core[0].isupper()


def _shouted(run) -> bool:
    """Three or more letters-only tokens, all capitals; digits, dates and values do not count."""
    alpha = [c for c in (_core(m.group(0)) for m in run) if c.isalpha()]
    return len(alpha) >= 3 and all(c.isupper() for c in alpha)


def _strong(token: str) -> bool:
    core = _core(token)
    return any(ch.isdigit() for ch in core) or sum(ch.isupper() for ch in core) >= 2


def _weak(token: str) -> bool:
    """A name only by its first capital (Wide, Gamut), not by a digit or a second capital."""
    core = _core(token)
    return bool(core) and not set(core) <= set("/") and not _strong(token)


def _ends_clause(token: str) -> bool:
    tail = token.rstrip("\"')]}\u201d\u2019")
    return bool(tail) and tail[-1] in _ENDS


def name_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every token that belongs to a run of names and settings, in order."""
    out: list[tuple[int, int]] = []
    run: list[re.Match] = []

    def close():
        if _shouted(run):
            run.clear()
            return
        if sum(_weak(m.group(0)) for m in run) > TITLE_MAX:  # a title in prose
            out.extend((m.start(), m.end()) for m in run if _strong(m.group(0)))
            run.clear()
            return
        if len(run) >= 2 or (len(run) == 1 and _strong(run[0].group(0))):
            out.extend((m.start(), m.end()) for m in run)
        run.clear()

    for m in _TOKEN.finditer(text):
        if _looks_like_name(m.group(0)):
            run.append(m)
            if _ends_clause(m.group(0)):
                close()
        else:
            close()
    close()
    return out


def name_mask(text: str) -> list[bool]:
    """For each character of text: True when it sits in a name-run token."""
    mask = [False] * len(text)
    for a, b in name_spans(text):
        mask[a:b] = [True] * (b - a)
    return mask
