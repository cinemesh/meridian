"""The vault engine: find notes for a query, and read or edit notes without losing a byte.

Everything that reaches the vault goes through here: the MCP server's tools, the recall hook, the
local index, meridian_index.py (which borrows the ranking helpers below) and scripts/vault_search.py.

Search
  With the local index switched on (MERIDIAN_MEM_INDEX=1) a query is handed to meridian_index.search with
  the same arguments. Otherwise the vault is scanned: newest files first, at most SEARCH_MAX_FILES of
  them, Episodes never. Each note gets one score and is placed by it: BM25F over its matched terms, a
  title hit as five in the text; times what kind of note it is, raw material (old raw/, Sources/Library/,
  log.md) x0.2, a person or entity x1.25, any other x1 (a journal page has a setting of its own); times
  how things stand with it, x0.5 when it has ended or another note took its place, and its age, which
  counts little unless the query asks for the state now. One task note may keep a place in the first
  two; other task notes go after everything else unless the query is about tasks. Ranking is lexical only: no vector model, nothing fetched
  over the network. docs/how-recall-works.md says why each weight is what it is, and
  tests/test_rank_parity.py holds the answers on three invented vaults to recorded ones.

Notes
  Paths are always vault-relative. Absolute paths, `..`, and paths that lead out of the vault through
  a link are refused, and so is any write into a machine-owned folder, raw material or Episodes.
  Every file a write creates, changes or removes, log.md included, is first put to the ingest guard
  (scripts/ingest/guard.py, actor mcp); when the guard cannot be imported, every write is refused.
  A write lands whole or not at all (temp file, then rename), keeps the file's mode, and touches no
  byte the caller did not ask to change. An edit refuses when the note changed after it was read.
  Every write and edit returns a dict; a refusal is {"error": ...}, never an exception.
  After a write, one line goes to log.md and an optional command runs (bookkeeping).
"""

from __future__ import annotations

import functools
import itertools
import json
import math
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import unicodedata
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Collection, Dict, Iterator, List, Optional, Tuple

_HERE = Path(__file__).resolve().parent
_PLUGIN_ROOT = _HERE.parent.parent
_SCRIPTS = _PLUGIN_ROOT / "scripts"
if _SCRIPTS.is_dir() and str(_SCRIPTS) not in sys.path:
    sys.path.append(str(_SCRIPTS))  # appended: this folder's own vault_layout copy is found first

import meridian_env  # noqa: E402
import unspaced_text  # noqa: E402
import vault_layout  # noqa: E402
import vault_scan  # noqa: E402

# ---- settings ------------------------------------------------------------------------------------

_VAULT_ENV = "MERIDIAN_MEM_VAULT_PATH"


def _setting(name: str, default: str = "") -> str:
    return meridian_env.env_value(name, default)


def _setting_on(name: str, default: bool) -> bool:
    raw = _setting(name).lower()
    if not raw:
        return default
    return raw not in ("0", "false", "no", "off")


def _setting_float(name: str, default: float) -> float:
    try:
        return float(_setting(name) or default)
    except ValueError:
        return default


def _setting_int(name: str, default: int) -> int:
    try:
        return int(float(_setting(name) or default))
    except ValueError:
        return default


# Scoring switches, read once at import (tests set the attribute instead).
_SEARCH_IDF = _setting_on("MERIDIAN_MEM_SEARCH_IDF", True)
_SEARCH_WHOLE_WORD = _setting_on("MERIDIAN_MEM_SEARCH_WHOLEWORD", True)
_SEARCH_LENGTHNORM = _setting_on("MERIDIAN_MEM_SEARCH_LENGTHNORM", True)
_SEARCH_TASKS_LAST = _setting_on("MERIDIAN_MEM_SEARCH_TASKS_LAST", True)
# What a kind of note weighs; docs/how-recall-works.md gives the reason for each default.
# The index stores the weight these give a note, and rebuilds itself when one differs (meridian_index._weights_key).
_SEARCH_LOG_WEIGHT = _setting_float("MERIDIAN_MEM_SEARCH_LOG_WEIGHT", 1.0)
_SEARCH_ENTITY_BOOST = _setting_float("MERIDIAN_MEM_SEARCH_ENTITY_BOOST", 1.25)
_STATUS_FADE = _setting_float("MERIDIAN_MEM_SEARCH_STATUS_FADE", 0.5)
_SEARCH_DEWEIGHT_FACTOR = _setting_float("MERIDIAN_MEM_SEARCH_DEWEIGHT", 0.2)
# Raw material: found when asked for, never ahead of the notes written from it.
_SEARCH_DEWEIGHT_PREFIXES: Tuple[str, ...] = ("raw/", vault_layout.SOURCES_LIBRARY + "/")
_SEARCH_DEWEIGHT_FILES = frozenset({vault_layout.LOG_FILE})

SEARCH_MAX_FILES = 10_000
SCAN_CACHE_CHARS = 64_000_000
_PRE_PARTITION_KEEP = 20
# Scan scoring is BM25F, with the numbers the index's FTS5 uses: how soon more mentions stop counting, how much
# a note's length counts, and a hit in the title as five in the text. Only the first _SCORED_CHARS are read.
_SATURATION = 1.2
_LENGTH_SHARE = 0.75
_TITLE_FACTOR = 5.0
_SCORED_CHARS = 200_000
_EXCERPT_CHARS = 300  # about three lines: enough to decide whether to open the note
_EXCERPT_LEAD = 80  # an excerpt starts at its line's start when that is at most this far back
_WORD_REACH = 40  # an excerpt gives up at most this much at each end to cut between words
# The weight a note keeps after a year without an edit, by whether the query asks for the state now. Then it
# counts as one whose status says it ended (_STATUS_FADE); otherwise age only settles near ties.
_AFTER_A_YEAR = {False: 0.95, True: 0.5}
_AGE_UNIT_DAYS = 30.0
_SAMPLE = 20

# Episodes are the verbatim session records. Their roots: the layout's, and the old top-level one.
_EPISODE_ROOTS: Tuple[str, ...] = (vault_layout.SOURCES_EPISODES, "Episodes")
# Never written by a tool: raw material and Episodes (machine-owned folders are refused separately).
_WRITE_REFUSED_PREFIXES: Tuple[str, ...] = (
    "raw/", vault_layout.SOURCES_LIBRARY + "/", ".claude-runs/",
    *(root + "/" for root in _EPISODE_ROOTS),
)
_UNLOGGED_FILES = frozenset({vault_layout.LOG_FILE.lower(), "index.md"})

# The statuses that end a note: how tasks end (done, cancelled, migrated), how decisions do (rejected,
# superseded, deprecated), how a tool or an entity does (retired), and the everyday words for the same. A note
# that waits (on hold, paused, parked) is not here: what it says is still so.
_ENDED = frozenset("""
done completed closed cancelled canceled migrated
rejected declined superseded replaced deprecated obsolete
retired inactive archived abandoned
""".split())
# One page per subject, and questions name the subject.
_SUBJECT_TYPES = ("person", "entity")
# Types vaults use for a type of the note-type table: an entity is a tool, a company or a system by that type's own
# definition (references/folder-map.md), and a dev log has more than one spelling.
_SAME_TYPE = {"tool": "entity", "company": "entity", "system": "entity",
              "log": "dev-log", "devlog": "dev-log", "worklog": "dev-log"}
# Questions about how things stand now, not how they came to be.
_NOW_RE = re.compile(
    r"\b(?:now|nowadays|today|current(?:ly)?|latest|newest|recent(?:ly)?|still|any ?more"
    r"|at (?:the moment|present)|these days|this (?:week|month)|as of|up[ -]to[ -]date)\b", re.I)
_TASK_INTENT_RE = re.compile(r"(?<![A-Za-z])(?:backlog|overdue|tasks?|to-?dos?)(?![A-Za-z])", re.I)

# Words that never become search terms, by one rule: a word is here when it belongs to a closed class of English
# grammar (a class no new word joins), or is a courtesy people type to an assistant. Everything else is a term,
# however common: how much a common word counts is what its document frequency is for. Words of one or two
# letters never become terms, so they are not listed.
_GRAMMAR_WORDS = {
    "pronouns": "you your yours yourself yourselves him his himself she her hers herself its itself our ours "
                "ourselves they them their theirs themselves mine myself someone somebody something anyone "
                "anybody anything everyone everybody everything nobody nothing",
    "determiners": "the this that these those some any each every either neither both all such another other "
                   "others many much more most few fewer less least several enough own same",
    "question words": "who whom whose whoever what whatever which whichever when whenever where wherever why how "
                      "however",
    "auxiliary verbs": "are was were been being has have had having does did doing can could may might must shall "
                       "should will would ought",
    "prepositions": "about above across after against along among around before behind below beneath beside "
                    "besides between beyond despite down during except for from inside into near off onto out "
                    "outside over per since than through throughout toward towards under until unto upon via "
                    "with within without",
    "conjunctions": "and but nor yet because although though unless whereas whether while",
    "adverbs that only point or stress": "here there then thus hence not just also too very quite rather even only",
    "courtesies": "please pls thanks thank okay yes yeah hey hello sorry",
}
_NOT_TERMS = frozenset(w for words in _GRAMMAR_WORDS.values() for w in words.split())

# ---- text helpers --------------------------------------------------------------------------------

# Frontmatter: a block fenced by `---` lines at the very top. group(1) is its text (possibly empty).
_FM_BLOCK_RE = re.compile(r"\A\ufeff?---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
# The frontmatter as ranking reads it: the text between a `---` first line and the next line that is
# `---` (trailing blanks allowed), the newline before that fence not included. An empty block is not one.
_RANK_FRONT_RE = re.compile(r"\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_EDGE_ITEM_RE = re.compile(r"\s*-\s*(.*)$")
_TYPE_RE = re.compile(r"(?mi)^type[ \t]*:[ \t]*\[?[ \t]*[\"']?([\w-]+)")
_DAY_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_WORD_RE = re.compile(r"\w+?(?=n['\u2019]t\b|\b)")  # "doesn't" gives its verb, "does", and no "doesn"
_FENCE_RE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)")
# An inline code span: a run of backticks to the next run of the same length; it may wrap a line
# but not cross a blank one.
_INLINE_CODE_RE = re.compile(r"(`+)(?:(?!\n[ \t]*\n).)+?\1", re.S)
_LINK_RE = re.compile(r"!?\[\[([^\[\]\n]+?)\]\]")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
# Not allowed in a Windows (or Obsidian) file name; ':' would also name an NTFS stream.
_RESERVED_CHARS = frozenset(':<>"|?*')
_FUTURE_AGENT_RE = re.compile(r"(?i)\A\s*(?:#{1,6}[ \t]+for future agent\b|>[ \t]*\[![^\]]*\][-+]?[ \t]*for future agent\b)")


def _split_frontmatter(text: str) -> Tuple[str, str, bool]:
    """(frontmatter text, body, whether there is a block), for editing: an empty block counts as one."""
    block = _FM_BLOCK_RE.match(text)
    return (block[1], text[block.end():], True) if block else ("", text, False)


def _fm_scalar(fm: str, key: str) -> str:
    """A top-level frontmatter value as plain text, quotes removed; "" when absent."""
    m = re.search(rf"(?mi)^{re.escape(key)}[ \t]*:[ \t]*(.*?)[ \t]*$", fm)
    if not m:
        return ""
    value = m.group(1)
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        value = value[1:-1]
    return value


def _fm_items(fm: str, key: str) -> List[str]:
    """The values of a frontmatter key: a scalar, an inline [a, b] list or a block `- a` list."""
    lines = fm.splitlines()
    for i, line in enumerate(lines):
        m = re.match(rf"(?i){re.escape(key)}[ \t]*:[ \t]*(.*?)[ \t]*$", line)
        if not m:
            continue
        rest = m.group(1)
        if rest.startswith("[") and not rest.startswith("[["):
            inner = rest[1:-1] if rest.endswith("]") else rest[1:]
            raw = re.findall(r"\[\[[^\]]*\]\]|\"[^\"]*\"|'[^']*'|[^,]+", inner)
        elif rest:
            raw = [rest]
        else:
            raw = []
            for nxt in lines[i + 1:]:
                item = re.match(r"[ \t]*-[ \t]+(.*?)[ \t]*$", nxt)
                if not item:
                    break
                raw.append(item.group(1))
        out = []
        for v in raw:
            v = v.strip()
            if len(v) > 1 and v[0] in "\"'" and v[-1] == v[0]:
                v = v[1:-1].strip()
            if v:
                out.append(v)
        return out
    return []


def _fm_edges(fm: str, key: str) -> List[str]:
    """Targets a frontmatter key such as `supersedes:` names, wherever the key sits (indented under
    `relations:` too): its inline value, or else the `- item` lines right below it. A value holding
    wikilinks gives their targets; any other value is split at commas, with brackets and quotes
    trimmed and `null` and `~` skipped."""
    key_line = re.compile(r"\s*" + re.escape(key) + r":\s*(.*?)\s*$")
    lines = fm.splitlines()
    out: List[str] = []
    for at, line in enumerate(lines):
        m = key_line.match(line)
        if m is None:
            continue
        values = [m.group(1)] if m.group(1) else _items_below(lines[at + 1:])
        for value in values:
            links = [re.split(r"[|#]", inner)[0].strip() for inner in _LINK_RE.findall(value)]
            if links:
                out.extend(link for link in links if link)
                continue
            for part in value.strip().strip("[]").strip().split(","):
                part = part.strip().strip("'\"").strip()
                if part and part not in ("null", "~"):
                    out.append(part)
    return out


def _items_below(lines: List[str]) -> List[str]:
    """The values of the `- item` lines a list starts with."""
    items = []
    for line in lines:
        m = _EDGE_ITEM_RE.match(line)
        if m is None:
            break
        items.append(m.group(1))
    return items


def _strip_code(text: str) -> str:
    return _INLINE_CODE_RE.sub(" ", _FENCE_RE.sub(" ", text))


def _wikilinks(text: str) -> List[str]:
    """Targets of the [[links]] in `text`, outside code, in order. Alias, heading and block parts are
    dropped; a table-escaped `\\|` counts as the alias bar."""
    out = []
    for m in _LINK_RE.finditer(_strip_code(text)):
        inner = m.group(1).replace("\\|", "|")
        target = inner.split("|", 1)[0].split("#", 1)[0].split("^", 1)[0].strip()
        if target:
            out.append(target)
    return out


def _link_key(name: str) -> str:
    """How a link target or a note path is compared: NFC, case-folded, forward slashes, no .md."""
    k = unicodedata.normalize("NFC", name).replace("\\", "/").strip().casefold()
    while k.startswith(("./", "/")):
        k = k[1:] if k.startswith("/") else k[2:]
    if k.endswith(".md"):
        k = k[:-3]
    return k


def _spoken(text: str) -> Iterator[Tuple[str, bool]]:
    """(word, whether it says what the text is about) for lower-cased text, left to right. A word has three letters
    or more and loses its "n't"; a run of a script without spaces gives its pieces (scripts/unspaced_text.py)."""
    at = 0
    for run in itertools.chain(unspaced_text.RUN_RE.finditer(text), (None,)):
        for word in _WORD_RE.findall(text[at:run.start()] if run else text[at:]):
            if len(word) > 2:
                yield word, word not in _NOT_TERMS
        if run:
            yield from ((piece, True) for piece in unspaced_text.pieces(run[0]))
            at = run.end()


def search_terms(query: str) -> List[str]:
    """What a query is searched by, each once, in its own order: the words that say what it is about, or all its
    words when none does ("who are you")."""
    words = dict(_spoken((query or "").lower()))
    return [word for word, telling in words.items() if telling] or list(words)


@functools.lru_cache(maxsize=4096)
def _bounded(term: str) -> "re.Pattern[str]":
    # Letters, digits and the underscore all continue a word: `po` is not in `po_number`.
    return re.compile(r"(?<![0-9_a-z])" + re.escape(term) + r"(?![0-9_a-z])")


def _count(low: str, term: str) -> int:
    """Occurrences of `term` in already lower-cased text. With _SEARCH_WHOLE_WORD on, an ASCII term
    counts only where it stands as a whole word; other terms (unspaced text, accented) count as substrings.
    The plain count goes first: the pattern runs only on text that holds the term at all."""
    found = low.count(term) if term else 0
    if found and _SEARCH_WHOLE_WORD and term.isascii():
        return len(_bounded(term).findall(low))
    return found


def _term_count(text: str, term: str) -> int:
    return _count(text.lower(), term.lower())


def _places(low: str, term: str) -> Iterator[int]:
    """Where `term` occurs in lower-cased text, by the rule _count counts with; the first 50."""
    if term not in low:
        return iter(())
    whole = _SEARCH_WHOLE_WORD and term.isascii()
    pattern = _bounded(term) if whole else re.compile(re.escape(term))
    return (m.start() for m in itertools.islice(pattern.finditer(low), 50))


def _lower(text: str) -> str:
    """Lower case with every character in its place; a few (the Turkish dotted capital I) grow in str.lower."""
    low = text.lower()
    return low if len(low) == len(text) else "".join(c.lower()[0] for c in text)


def _parts_words(text: str, at: int) -> bool:
    """True when a cut at `at` splits no word: a space on either side, or a character of a script without spaces,
    though never between a letter and the accent, vowel sign or tone mark written on it."""
    if text[at - 1].isspace() or text[at].isspace():
        return True
    if unicodedata.category(text[at]).startswith("M"):
        return False
    return bool(unspaced_text.CHAR_RE.match(text[at - 1]) or unspaced_text.CHAR_RE.match(text[at]))


def _excerpt(text: str, terms: List[str]) -> str:
    """One line of at most _EXCERPT_CHARS from the place where the most different terms stand together (the
    first such place), so a reader sees what the hit is about and not just its first common word. It starts
    at that line's start when near, and cuts a word only when it is longer than _WORD_REACH (a long link). With no
    term in the text: the start of the body."""
    low = _lower(text)
    spots = sorted((at, t) for t in terms for at in _places(low, t))
    if not spots:
        text = _rank_front(text)[1].lstrip()
        start = 0
    else:
        reach = _EXCERPT_CHARS - _EXCERPT_LEAD - _WORD_REACH  # so every term counted is in what is shown
        inside: Dict[str, int] = {}
        best, first, last = 0, spots[0][0], 0
        for at, term in spots:  # [last] is the oldest spot the window still reaches back to
            inside[term] = inside.get(term, 0) + 1
            while spots[last][0] < min(at, at + len(term) - reach):
                gone = spots[last][1]
                inside[gone] -= 1
                if not inside[gone]:
                    del inside[gone]
                last += 1
            if len(inside) > best:
                best, first = len(inside), spots[last][0]
        near = max(0, min(first - _EXCERPT_LEAD, len(text) - _EXCERPT_CHARS))
        start = text.rfind("\n", near, first) + 1
        if near and not start:
            start = next((at for at in range(near, min(first, near + _WORD_REACH) + 1) if _parts_words(text, at)), near)
    end = start + _EXCERPT_CHARS
    if end < len(text):
        end = next((at for at in range(end, end - _WORD_REACH, -1) if _parts_words(text, at)), end)
    return " ".join(text[start:end].split())


def _task_intent(query: str) -> bool:
    """True when the query is about tasks, to-dos, the backlog or what is overdue."""
    return bool(_TASK_INTENT_RE.search(query or ""))


def _is_task_path(rel: str) -> bool:
    return rel.replace("\\", "/").split("/", 1)[0].lower() == vault_layout.TASKS.lower()


def _tasks_last(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The Tasks cap. The first task note keeps its place when that place is the first or
    the second; every other task note moves behind all the hits that are not task notes. Both groups
    keep their order, and the list passed in is left as it was. Applying it twice changes nothing."""
    tasky = [_is_task_path(str(r.get("path", ""))) for r in results]
    first = tasky.index(True) if True in tasky else None
    kept = first if first is not None and first < 2 else None
    ahead = [r for k, r in enumerate(results) if k == kept or not tasky[k]]
    behind = [r for k, r in enumerate(results) if k != kept and tasky[k]]
    return ahead + behind


def _note_kind(fm: str) -> str:
    """The note's `type:` in lower case, in the note-type table's own word for it; "" without one."""
    kinds = _fm_items(fm, "type")
    kind = kinds[0].lower() if kinds else ""
    return _SAME_TYPE.get(kind, kind)


def _in_journal(rel: str, kind: str) -> bool:
    """A page that tells what happened then: its type belongs to the journal room or, when the note-type table
    does not know the type, the note sits in that room."""
    room = vault_scan.TYPE_ROOMS.get(kind)
    if room is not None:
        return room == "journal"
    folder, _, name = rel.partition("/")
    return bool(name) and folder.casefold() == vault_layout.JOURNAL.casefold()


def _looks_like_journal(rel: str, kind: str) -> bool:
    """_in_journal, or a note of no known type whose file is named by a day: that is a journal page as a rule, but
    only a guess, so it sets the weight and does not keep the note from ending."""
    return _in_journal(rel, kind) or (kind not in vault_scan.TYPE_ROOMS and bool(_DAY_RE.match(PurePosixPath(rel).name)))


def _is_deweighted(rel: str) -> bool:
    return rel in _SEARCH_DEWEIGHT_FILES or rel.startswith(_SEARCH_DEWEIGHT_PREFIXES)


def _rank_front(text: str) -> Tuple[str, str]:
    """(frontmatter, body) as ranking and the index read them (_RANK_FRONT_RE); ("", text) when none."""
    m = _RANK_FRONT_RE.match(text)
    return (m.group(1), text[m.end():]) if m else ("", text)


def _has_ended(rel: str, fm: str) -> bool:
    """The note's own frontmatter says it no longer holds: it names the note that took its place in
    `superseded_by:`, or its `status:` is one that ends a note. A status never ends a journal page: what happened
    stays so when the work is done."""
    if _fm_edges(fm, "superseded_by"):
        return True
    status = _fm_scalar(fm, "status").lower().split()
    return bool(status and status[0] in _ENDED) and not _in_journal(rel, _note_kind(fm))


def _static_weight(rel: str, text: str) -> float:
    """What a note weighs before any query; the scan and the index (which stores it per document) use this one
    rule. Raw material: _SEARCH_DEWEIGHT_FACTOR. A person or entity, the page on its subject:
    _SEARCH_ENTITY_BOOST. A journal page: _SEARCH_LOG_WEIGHT. Any other note: 1. Times _STATUS_FADE when the
    note has ended."""
    fm = _rank_front(text)[0]
    kind = _note_kind(fm)
    if _is_deweighted(rel):
        weight = _SEARCH_DEWEIGHT_FACTOR
    elif kind in _SUBJECT_TYPES:
        weight = _SEARCH_ENTITY_BOOST
    else:
        weight = _SEARCH_LOG_WEIGHT if _looks_like_journal(rel, kind) else 1.0
    return weight * _STATUS_FADE if _has_ended(rel, fm) else weight


def _now() -> datetime:
    """The clock the age rules read; tests set it."""
    return datetime.now()


def _note_day(fm: str, mtime: float) -> date:
    """The day a note last held: its `updated:`, else its `date:`, else the day its file was modified."""
    day = _parse_day(_fm_scalar(fm, "updated")) or _parse_day(_fm_scalar(fm, "date"))
    try:
        return day or datetime.fromtimestamp(mtime).date()
    except (OSError, OverflowError, ValueError):  # Windows knows no time before 1970
        return date(1970, 1, 1)


def _age_weight(day: date, wants_now: bool) -> float:
    """1 for a note of today, _AFTER_A_YEAR for one a year old, and between and beyond them by the ratio of
    ages, not their difference: a week against two months says a lot, five years against six almost nothing."""
    days = max(0, (_now().date() - day).days)
    years = math.log1p(days / _AGE_UNIT_DAYS) / math.log1p(365 / _AGE_UNIT_DAYS)
    return _AFTER_A_YEAR[bool(wants_now)] ** years


def _replaces(text: str) -> List[str]:
    """The notes this one says it took the place of, in `supersedes:`, as _link_key compares them."""
    return [key for key in map(_link_key, _fm_edges(_rank_front(text)[0], "supersedes")) if key]


def _standing(rel: str, ended: bool, replaced: Collection[str], day: Optional[date], wants_now: bool) -> float:
    """What a note's score is multiplied by for how things stand: _STATUS_FADE when a note in the vault names it
    in `supersedes:` and it does not say itself that it has ended (_static_weight counts that), times its age."""
    weight = 1.0
    if replaced and not ended:
        steps = _link_key(rel).split("/")  # a link names a note by its path or by any tail of it
        if any("/".join(steps[k:]) in replaced for k in range(len(steps))):
            weight = _STATUS_FADE
    return weight * (_age_weight(day, wants_now) if day else 1.0)


def _parse_day(value: str) -> Optional[date]:
    m = _DAY_RE.search(value or "")
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


# ---- the vault and paths -------------------------------------------------------------------------

class _Refused(Exception):
    """A request the engine will not carry out; reported as {"error": message}."""


def resolve_vault() -> Path:
    """The vault folder the settings name; RuntimeError says what is missing."""
    named = meridian_env.vault_path()
    vault = Path(named).expanduser()
    if named and vault.is_dir():
        return vault
    raise RuntimeError(f"vault folder not found: {vault}" if named else f"no vault configured: set {_VAULT_ENV}")


def _refusals(fn):
    """Turn a refusal, a missing vault or a file-system error into {"error": ...}."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (_Refused, RuntimeError) as exc:
            return {"error": str(exc)}
        except OSError as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}
    return wrapper


def _clean_rel(rel: Any) -> str:
    if not isinstance(rel, str) or not rel.strip():
        raise _Refused("a vault-relative path is required")
    s = rel.strip().replace("\\", "/")
    if "\x00" in s:
        raise _Refused("path contains a NUL character")
    if s.startswith("/") or _DRIVE_RE.match(s):
        raise _Refused(f"{rel}: absolute paths are refused; give a vault-relative path")
    bad = sorted(set(s) & _RESERVED_CHARS)
    if bad:
        raise _Refused(f"{rel}: {' '.join(bad)} cannot be part of a note path")
    parts = [p for p in s.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise _Refused(f"{rel}: '..' is refused; the path must stay inside the vault")
    if not parts:
        raise _Refused("a vault-relative path is required")
    return "/".join(parts)


def _resolved(path: Path) -> Path:
    """`path.resolve()` in its plain form. On Windows, resolve can hand back the extended form
    (\\\\?\\C:\\...) when a folder on the way is being created at that moment by another writer; two
    forms of one place would not compare equal."""
    return _plain(Path(path).resolve())


def _plain(real: Path) -> Path:
    text = str(real)
    if text.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + text[8:])
    if text.startswith("\\\\?\\"):
        return Path(text[4:])
    return real


def _fd_path(fd: int) -> Optional[Path]:
    """Where an open file really is, asked of its handle rather than its name, so a folder swapped
    for a link before or after the open cannot change the answer. None when the system cannot say."""
    try:
        if os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                                      wintypes.DWORD, wintypes.DWORD]
            k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
            handle = msvcrt.get_osfhandle(fd)
            size = 1024
            for _ in range(3):
                buf = ctypes.create_unicode_buffer(size)
                n = k32.GetFinalPathNameByHandleW(handle, buf, size, 0)
                if n == 0:
                    return None
                if n < size:
                    return _plain(Path(buf.value))
                size = n + 1
            return None
        proc = Path(f"/proc/self/fd/{fd}")
        if proc.exists():
            return proc.readlink()
        import fcntl

        if hasattr(fcntl, "F_GETPATH"):
            raw = fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024)
            return Path(os.fsdecode(raw.split(b"\0", 1)[0]))
    except (OSError, ValueError, ImportError, AttributeError):
        return None
    return None


def _real_rel(vault: Path, path: Path) -> str:
    """The path's place inside the vault after every link is followed; refuses one outside it."""
    real_vault = _resolved(vault)
    real = _resolved(path)
    if real != real_vault and real_vault not in real.parents:
        raise _Refused(f"{path.name}: the path leads outside the vault")
    return real.relative_to(real_vault).as_posix()


def _write_refusal(rel: str) -> Optional[str]:
    parts = rel.split("/")
    for part in parts:
        if vault_scan.skips_folder(part):
            return f"{rel}: writes inside {part}/ are refused"
    low = rel.lower() + ("/" if not rel.lower().endswith(".md") else "")
    for prefix in _WRITE_REFUSED_PREFIXES:
        if low.startswith(prefix.lower()):
            return f"{rel}: {prefix.rstrip('/')}/ is read-only for tools"
    return None


_GUARD_MODULE = "scripts.ingest.guard"


def _load_guard():
    """The ingest guard module. The plugin root (two folders up) goes on sys.path so `scripts` is
    found as a package; the guard is never copied here. Raises ImportError when it is missing."""
    import importlib

    root = str(_PLUGIN_ROOT)
    if root not in sys.path:
        sys.path.append(root)
    return importlib.import_module(_GUARD_MODULE)


def _guard_check(vault: Path, rel: str) -> None:
    """Put one vault-relative write to the guard as actor mcp; fail closed."""
    try:
        guard = _load_guard()
    except Exception as exc:  # noqa: BLE001 - any failure to load the guard means no writes
        raise _Refused(f"refused: the write guard ({_GUARD_MODULE}) could not be loaded: {exc}") from None
    try:
        guard.check_write(vault, rel, "mcp")
    except guard.GuardError as exc:
        raise _Refused(f"refused: {rel}: {exc}") from None


def _target(rel: Any, *, write: bool, note: bool = True) -> Tuple[Path, str, Path]:
    """(vault, clean rel, path) for a request, or _Refused."""
    vault = resolve_vault()
    clean = _clean_rel(rel)
    if write:
        _guard_check(vault, clean)
        if _setting_on("MERIDIAN_MEM_BOOKKEEPING", True) and clean.lower() not in _UNLOGGED_FILES:
            _guard_check(vault, vault_layout.LOG_FILE)
    if note and not clean.lower().endswith(".md"):
        raise _Refused(f"{clean}: only markdown notes (.md) are handled")
    path = vault / clean
    real = _real_rel(vault, path)
    if write:
        for candidate in (clean, real):
            why = _write_refusal(candidate)
            if why:
                raise _Refused(why)
    return vault, clean, path


# ---- byte-exact file io (the note_file rules, kept here because this server ships alone) -----------

def _read_bytes(path: Path) -> Optional[bytes]:
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


# The guard's caller contract (scripts/ingest/guard.py): it judges a path at one moment, and a folder
# can be swapped for a link after that. So each temp file is checked once it exists, by asking its
# open handle where it really is, and removed and refused unless that is the folder the guard passed.
# Its rename then names that checked folder's real path on both sides: a later swap can only make the
# rename fail, never carry the bytes elsewhere, so nothing is checked or removed by name after it. A
# file the engine removes (a moved note's source, a cancelled move's copy) goes only through a handle
# checked the same way and found to hold the bytes expected.

def _same_name(a: str, b: str) -> bool:
    """One name as the file system has it and as it was written. Only ASCII letters may differ in
    case: casefold also joins names NTFS keeps apart (a long s and s, the Kelvin sign and k)."""
    return a == b or (a.isascii() and b.isascii() and a.lower() == b.lower())


def _same_place(a: Path, b: Path) -> bool:
    return len(a.parts) == len(b.parts) and all(_same_name(x, y) for x, y in zip(a.parts, b.parts))


def _meant_folder(vault: Path, target: Path) -> Path:
    """The real folder `target` is meant to land in: the vault's real path plus the written parts."""
    return _resolved(vault).joinpath(*target.relative_to(vault).parent.parts)


def _drop(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _temp_beside(vault: Path, target: Path) -> Tuple[int, Path, Path]:
    """(open fd, real temp path, real target path) for a temp file made beside `target`. Refused, with
    the temp file removed wherever it landed, unless it sits in the folder the guard passed."""
    fd, temp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    where = _fd_path(fd) or _resolved(Path(temp_name))
    if not _same_place(where.parent, _meant_folder(vault, target)):
        os.close(fd)
        _drop(where)
        raise _Refused(f"refused: {target.relative_to(vault).as_posix()}: a folder on the way became "
                       "a link during the write; nothing was written")
    return fd, where, where.parent / target.name


def _fill(fd: int, data: bytes) -> None:
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _swap_in(vault: Path, target: Path, data: bytes, expected: Optional[bytes], check: bool) -> None:
    """Write `data` to a temp file beside `target` and rename it over `target`; with `check`, only
    while `target` still holds `expected` (None: while it is absent). The old file stays whole on
    failure, its mode carries over, and the temp file never outlives the call.

    The check is best effort, not a lock: it re-reads the note just before the rename, so a write
    another process lands between that re-read and the rename is still replaced (the window is a
    few file-system calls wide). Tools refuse when they see a change; they cannot see that one."""
    mode = None
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        pass
    fd, temp, dest = _temp_beside(vault, target)
    try:
        _fill(fd, data)
        if mode is not None:
            temp.chmod(mode)
        if check and _read_bytes(dest) != expected:
            raise _Refused(f"{target.name} changed since it was read; read it again and retry")
        temp.replace(dest)
    except BaseException:
        _drop(temp)
        raise


def _write_if_unchanged(vault: Path, target: Path, data: bytes, expected: Optional[bytes]) -> None:
    """Replace `target` only while it holds `expected`; best effort, see `_swap_in`."""
    if _read_bytes(target) != expected:
        raise _Refused(f"{target.name} changed since it was read; read it again and retry")
    _swap_in(vault, target, data, expected, check=True)


def _create_new(vault: Path, target: Path, data: bytes, mode: Optional[int] = None) -> bool:
    """Create `target` holding `data` (with `mode`, when given), all at once; False (and nothing
    written) when it exists."""
    fd, temp, dest = _temp_beside(vault, target)
    try:
        _fill(fd, data)
        if mode is not None:
            temp.chmod(mode)
        try:
            if os.name == "nt":
                temp.rename(dest)  # refuses an existing target on Windows
            else:
                dest.hardlink_to(temp)  # refuses an existing target on POSIX
        except FileExistsError:
            return False
        return True
    finally:
        _drop(temp)


def _open_to_remove(path: Path) -> Tuple[int, Callable[[], None]]:
    """(read fd, remove) for an existing file. On Windows the handle has delete access and lets no
    one else write while it is open, and `remove` marks that very file for deletion when the fd
    closes; elsewhere `remove` unlinks the name only while it still names the file the fd holds."""
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))

        def unlink() -> None:
            held, now = os.fstat(fd), path.stat(follow_symlinks=False)
            if (held.st_dev, held.st_ino) != (now.st_dev, now.st_ino):
                raise OSError(f"{path.name} was replaced meanwhile")
            path.unlink()

        return fd, unlink
    import ctypes
    import msvcrt
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                               wintypes.DWORD]
    k32.SetFileInformationByHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read, delete_access = 0x80000000, 0x00010000
    share_read, share_delete = 0x1, 0x4
    open_existing, open_reparse_point = 3, 0x00200000
    handle = k32.CreateFileW(str(path), generic_read | delete_access, share_read | share_delete, None,
                             open_existing, open_reparse_point, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        k32.CloseHandle(handle)
        raise

    def mark() -> None:
        file_disposition_info = 4
        flag = wintypes.BOOLEAN(True)
        if not k32.SetFileInformationByHandle(handle, file_disposition_info, ctypes.byref(flag),
                                              ctypes.sizeof(flag)):
            raise ctypes.WinError(ctypes.get_last_error())

    return fd, mark


def _read_fd(fd: int) -> bytes:
    chunks = []
    while True:
        chunk = os.read(fd, 1 << 20)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _remove_checked(vault: Path, path: Path, expected: bytes) -> Optional[str]:
    """Remove `path` only through a handle found to be in the folder the guard passed and to hold
    `expected`. None once removed; otherwise why not ("changed" when the bytes differ), and the file
    stays where it is."""
    try:
        fd, remove = _open_to_remove(path)
    except OSError as exc:
        return f"could not be taken ({type(exc).__name__}: {exc})"
    try:
        where = _fd_path(fd) or (None if os.name == "nt" else _resolved(path))
        if (where is None or not _same_place(where.parent, _meant_folder(vault, path))
                or not _same_name(where.name, path.name)):
            return "is no longer in the folder the guard passed"
        if _read_fd(fd) != expected:
            return "changed"
        remove()
        return None
    except OSError as exc:
        return f"could not be removed ({type(exc).__name__}: {exc})"
    finally:
        os.close(fd)


def _decode(data: bytes, rel: str) -> Tuple[str, str, str]:
    """(byte order mark, text, newline style) of a note's bytes."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _Refused(f"{rel}: not UTF-8 text; left alone") from None
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    text = text[len(bom):]
    nl = "\r\n" if "\r\n" in text else "\n"
    return bom, text, nl


def _make_dirs(folder: Path, vault: Path) -> List[Path]:
    """Create `folder` and missing parents inside the vault; the real paths of the ones made, deepest
    last."""
    made: List[Path] = []
    for parent in reversed([folder, *folder.parents]):
        if parent == vault or vault not in parent.parents:
            continue
        if not parent.exists():
            try:
                parent.mkdir()
            except FileExistsError:  # another writer made it meanwhile: theirs, not ours to remove
                continue
            made.append(_resolved(parent))
    return made


def _remove_dirs(made: List[Path]) -> None:
    """Remove the (empty) folders a refused write made, each only while its real path still leads to
    itself: a folder on the way swapped for a link since is left alone."""
    for folder in reversed(made):
        try:
            if _resolved(folder) == folder:
                folder.rmdir()
        except OSError:
            pass


# ---- scanning ------------------------------------------------------------------------------------

class _Doc:
    """A note as the scan sees it, cached by size and mtime. `low` is the scored text: the first
    _SCORED_CHARS characters, lower-cased."""

    __slots__ = ("size", "mtime_ns", "text", "low", "body", "title", "title_low", "has_fm", "fm",
                 "type", "weight", "ended", "replaces", "day", "chars")

    def __init__(self, rel: str, size: int, mtime_ns: int, text: str):
        self.size = size
        self.mtime_ns = mtime_ns
        self.text = text
        scored = text[:_SCORED_CHARS]
        self.low = scored.lower()
        fm, body, has_fm = _split_frontmatter(text)
        self.fm = fm
        self.body = body
        self.has_fm = has_fm
        self.title = unicodedata.normalize("NFC", Path(rel).stem)
        self.title_low = Path(rel).stem.lower()
        m = _TYPE_RE.search(fm)
        self.type = m.group(1).lower() if m else ""
        self.weight = _static_weight(rel, scored)
        self.ended = _has_ended(rel, _rank_front(scored)[0])
        self.replaces = _replaces(scored)
        self.day = _note_day(fm, mtime_ns / 1e9)
        self.chars = 2 * len(text) + len(self.low)


_CACHE: "OrderedDict[Tuple[str, str], _Doc]" = OrderedDict()
_CACHE_CHARS = [0]


def _cache_limit() -> int:
    return max(0, _setting_int("MERIDIAN_MEM_SCAN_CACHE_CHARS", SCAN_CACHE_CHARS))


def _load(vault_key: str, rel: str, path: Path, size: int, mtime_ns: int) -> Optional[_Doc]:
    key = (vault_key, rel)
    doc = _CACHE.get(key)
    if doc is not None and doc.size == size and doc.mtime_ns == mtime_ns:
        _CACHE.move_to_end(key)
        return doc
    if doc is not None:
        _CACHE_CHARS[0] -= doc.chars
        del _CACHE[key]
    data = _read_bytes(path)
    if data is None:
        return None
    text = data.decode("utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    # Line endings as universal-newline reading gives them (the index reads that way): a CRLF or CR note
    # scores, dates and shows as its LF twin.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    doc = _Doc(rel, size, mtime_ns, text)
    limit = _cache_limit()
    if doc.chars <= limit:
        _CACHE[key] = doc
        _CACHE_CHARS[0] += doc.chars
        while _CACHE_CHARS[0] > limit and _CACHE:
            _, old = _CACHE.popitem(last=False)
            _CACHE_CHARS[0] -= old.chars
    return doc


def _forget_missing(vault_key: str, seen: set) -> None:
    for key in [k for k in _CACHE if k[0] == vault_key and k[1] not in seen]:
        _CACHE_CHARS[0] -= _CACHE.pop(key).chars


_REPARSE_LINK_TAGS = (0xA0000003, 0xA000000C)  # junction (mount point), symbolic link


def _is_dir_link(entry: os.DirEntry) -> bool:
    """A directory reached through a symlink or a junction: never followed by the scan."""
    try:
        if entry.is_symlink():
            return True
        is_junction = getattr(entry, "is_junction", None)
        if is_junction is not None and is_junction():
            return True
        tag = getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0)
        return tag in _REPARSE_LINK_TAGS
    except OSError:
        return True


def _episode_rel(rel: str) -> bool:
    low = rel.lower()
    return any(low == r.lower() or low.startswith(r.lower() + "/") for r in _EPISODE_ROOTS)


def _real_episode_roots(vault: Path) -> List[Path]:
    roots = []
    for root in _EPISODE_ROOTS:
        try:
            roots.append(_resolved(vault / root))
        except OSError:
            continue
    return roots


def _walk(vault: Path, episodes: bool) -> Iterator[Tuple[str, Path, int, int]]:
    """(rel, path, size, mtime_ns) of each markdown file the tools may read.

    Skips machine-owned and dot folders, templates and drawings, and never follows a directory
    link. Without `episodes`, an Episode root is left out by its name (any case) and by its real
    path, and a file link that resolves into one, or out of the vault, is left out too."""
    real_vault = _resolved(vault)
    ep_roots = [] if episodes else _real_episode_roots(vault)

    def in_episode_root(real: Path) -> bool:
        return any(real == r or r in real.parents for r in ep_roots)

    stack = [(vault, "")]
    while stack:
        folder, prefix = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in sorted(entries, key=lambda e: e.name):
            name = entry.name
            rel = f"{prefix}{name}"
            try:
                linked = _is_dir_link(entry)
                if entry.is_dir(follow_symlinks=False) or (linked and entry.is_dir()):
                    if linked or vault_scan.skips_folder(name) or name.lower().endswith("templates"):
                        continue
                    if not episodes and (_episode_rel(rel) or in_episode_root(_resolved(Path(entry.path)))):
                        continue
                    stack.append((Path(entry.path), rel + "/"))
                    continue
                if not name.lower().endswith(".md") or name.lower().endswith(".excalidraw.md"):
                    continue
                if name.startswith("."):
                    continue
                if entry.is_symlink():
                    real = _resolved(Path(entry.path))
                    if real_vault not in real.parents or in_episode_root(real):
                        continue
                st = entry.stat()
            except OSError:
                continue
            yield rel, Path(entry.path), st.st_size, st.st_mtime_ns


def _vault_key(vault: Path) -> str:
    return str(_resolved(vault)).casefold()


def _iter_notes(vault: Path, episodes: bool = False) -> Iterator[Path]:
    """Every note the tools read. Without `episodes`, Episodes are left out: by their root folder
    (any case, links resolved) and by their own `type: episode`."""
    vault = Path(vault)
    key = _vault_key(vault)
    for rel, path, size, mtime_ns in _walk(vault, episodes):
        if not episodes:
            doc = _load(key, rel, path, size, mtime_ns)
            if doc is None or doc.type == "episode":
                continue
        yield path


def _scan(vault: Path) -> Tuple[List[Tuple[str, _Doc]], bool, int]:
    """([(rel, doc)], capped, files found): the newest SEARCH_MAX_FILES notes, newest first (equal
    times by path), Episodes never."""
    key = _vault_key(vault)
    found = sorted(_walk(vault, episodes=False), key=lambda f: (-f[3], f[0]))
    total = len(found)
    cap = max(1, _setting_int("MERIDIAN_MEM_SEARCH_MAX_FILES", SEARCH_MAX_FILES))
    capped = total > cap
    if capped:
        found = found[:cap]
    _forget_missing(key, {f[0] for f in found})
    docs = []
    for rel, path, size, mtime_ns in found:
        doc = _load(key, rel, path, size, mtime_ns)
        if doc is not None and doc.type != "episode":
            docs.append((rel, doc))
    return docs, capped, total


# ---- ranking -------------------------------------------------------------------------------------

def _head(vault: Path, rel: str) -> Optional[_Doc]:
    path = Path(vault) / rel
    try:
        st = path.stat()
    except OSError:
        return None
    return _load(_vault_key(Path(vault)), rel, path, st.st_size, st.st_mtime_ns)


def _note_rel(path: str) -> str:
    """The file a hit stands for: an index folder record (`<note>#folder`) is its folder note."""
    return path[: -len("#folder")] if path.endswith("#folder") else path


def _wants_now(query: str) -> bool:
    """True when the query asks how things stand now."""
    return bool(_NOW_RE.search(query or ""))


def _clamp_limit(limit: Any) -> int:
    try:
        n = int(limit)
    except (TypeError, ValueError):
        n = 6
    return max(1, min(n, 20))


def _index_on() -> bool:
    return _setting("MERIDIAN_MEM_INDEX").lower() in ("1", "true", "yes", "on")


# ---- narrowing a search, and folder notes --------------------------------------------------------

_FILTER_KEY_RE = re.compile(r"[A-Za-z0-9_][\w-]*")


def _scope_folders(scope: Any) -> List[str]:
    """The scope's folders, slash-joined and case-folded. ValueError for an entry that is empty,
    absolute or climbs out with `..`."""
    if scope is None:
        return []
    items = [scope] if isinstance(scope, str) else list(scope)
    out = []
    for item in items:
        text = item.strip().replace("\\", "/") if isinstance(item, str) else ""
        if not text or "\x00" in text:
            raise ValueError(f"scope entry {item!r}: give a vault-relative folder")
        if text.startswith("/") or _DRIVE_RE.match(text):
            raise ValueError(f"scope entry {item!r}: absolute paths are refused")
        parts = [p for p in text.split("/") if p not in ("", ".")]
        if not parts or ".." in parts:
            raise ValueError(f"scope entry {item!r}: the folder must be inside the vault, without '..'")
        out.append("/".join(parts).casefold())
    return out


def _frontmatter_tests(tags: Any) -> List[Tuple[str, Optional[str]]]:
    """(key, folded value or None for "key is present") per `k=v` or bare `k` entry."""
    if tags is None:
        return []
    items = [tags] if isinstance(tags, str) else list(tags)
    out = []
    for item in items:
        key, eq, value = (item if isinstance(item, str) else "").partition("=")
        key, value = key.strip(), value.strip()
        if not _FILTER_KEY_RE.fullmatch(key) or (eq and not value):
            raise ValueError(f"tag filter {item!r}: write key=value, or a bare key")
        out.append((key, value.casefold() if eq else None))
    return out


def _fm_holds(fm: str, key: str, value: Optional[str]) -> bool:
    if value is None:
        return re.search(rf"(?mi)^{re.escape(key)}[ \t]*:", fm) is not None
    return value in {v.casefold() for v in _fm_items(fm, key)}


def _hit_filter(vault: Path, scope: Any = None, tags: Any = None) -> Optional[Callable[[str], bool]]:
    """None when neither filter is given; else a test on a hit's vault-relative path: under one of
    the scope folders (case and slashes ignored), and every frontmatter test holding (a scalar equal,
    a list holding the value, a bare key present). ValueError for a bad entry."""
    folders = _scope_folders(scope)
    tests = _frontmatter_tests(tags)
    if not folders and not tests:
        return None

    def keep(rel: str) -> bool:
        low = rel.replace("\\", "/").casefold()
        if folders and not any(low == f or low.startswith(f + "/") for f in folders):
            return False
        if tests:
            doc = _head(vault, rel)
            if doc is None or not all(_fm_holds(doc.fm, k, v) for k, v in tests):
                return False
        return True
    return keep


def _is_folder_note(rel: str) -> bool:
    """`<F>/<F>.md`: the note that describes its own folder."""
    parts = rel.replace("\\", "/").split("/")
    if len(parts) < 2 or not parts[-1].lower().endswith(".md"):
        return False
    return parts[-1][:-3].casefold() == parts[-2].casefold()


def _fm_text(fm: str, key: str) -> str:
    """A frontmatter value as one line of text; a `|` or `>` block is joined."""
    fm = fm.replace("\r\n", "\n")
    value = _fm_scalar(fm, key)
    if value[:1] not in ("|", ">") or value.strip("|>+-0123456789 "):
        return value
    lines = fm.splitlines()
    for i, line in enumerate(lines):
        if re.match(rf"(?i){re.escape(key)}[ \t]*:", line):
            block = []
            for nxt in lines[i + 1:]:
                if nxt.strip() and not nxt[:1].isspace():
                    break
                block.append(nxt.strip())
            return " ".join(b for b in block if b)
    return ""


def _folder_note_parts(text: str) -> Tuple[str, str]:
    """(abstract, map) of a folder note: its `abstract:` field, and the text under its Map heading up
    to the next heading of that level or above (no Map heading: the whole body)."""
    fm, body, _ = _split_frontmatter(text.lstrip("\ufeff"))
    abstract = _fm_text(fm, "abstract")
    lines = body.splitlines()
    start: Optional[int] = None
    level = 0
    fence = False
    for i, line in enumerate(lines):
        if re.match(r"[ \t]*(```|~~~)", line):
            fence = not fence
            continue
        m = None if fence else _HEADING_RE.match(line)
        if m is None:
            continue
        if start is None:
            if m.group(2).strip().lower() == "map":
                start, level = i + 1, len(m.group(1))
        elif len(m.group(1)) <= level:
            return abstract, "\n".join(lines[start:i]).strip()
    if start is not None:
        return abstract, "\n".join(lines[start:]).strip()
    return abstract, body.strip()


# ---- search --------------------------------------------------------------------------------------

def search(query: str, *, limit: int = 6, semantic: Optional[bool] = None,
           stats: Optional[Dict[str, Any]] = None, episodes: bool = True,
           scope: Optional[List[str]] = None, tags: Optional[List[str]] = None,
           notes_below: int = 0) -> List[Dict[str, Any]]:
    """Ranked notes for `query`: dicts with path, title, snippet, score, updated and kind (a folder
    note's hit has kind "folder").

    With the index on, meridian_index answers (and adds its own keys). `semantic` and `episodes` are
    the index's; the scan never reads Episodes. `stats`, when given, receives what the recall gate
    reads: N, idf, matched, pre_partition_ranking and pre_partition_top. `scope` (folders) and `tags`
    (`k=v` or `k`) narrow the hits before `limit` applies; a bad entry raises ValueError. `notes_below`
    is the index's (the notes episodes ranked out of the top, for recall); the scan has no episodes and
    ignores it."""
    vault = resolve_vault()
    if _index_on():
        import meridian_index
        narrow = {k: v for k, v in (("scope", scope), ("tags", tags)) if v is not None}
        return meridian_index.search(vault, query, limit=limit, semantic=semantic, stats=stats,
                                    episodes=episodes, notes_below=notes_below, **narrow)
    keep = _hit_filter(vault, scope, tags)
    return _scan_search(vault, query, _clamp_limit(limit), stats, keep)


def _scan_search(vault: Path, query: str, limit: int, stats: Optional[Dict[str, Any]],
                 keep: Optional[Callable[[str], bool]] = None) -> List[Dict[str, Any]]:
    if stats is not None:
        stats.update(N=0, idf={}, matched={}, pre_partition_ranking=[], pre_partition_top=None)
    terms = search_terms(query)
    if not terms:
        return []
    docs, capped, total = _scan(vault)
    docs = [(rel, doc) for rel, doc in docs if doc.text]  # an empty file is not a note
    n_docs = len(docs)
    warning = ""
    if capped:
        warning = (f"searched the {n_docs} newest of {total} notes; raise MERIDIAN_MEM_SEARCH_MAX_FILES "
                   "to search them all")
    if stats is not None:
        stats["N"] = n_docs
        if warning:
            stats["warning"] = warning

    # One pass counts every term in every note; document frequency comes from the same counts.
    found: List[Tuple[str, _Doc, Dict[str, Tuple[int, int]]]] = []
    df = dict.fromkeys(terms, 0)
    for rel, doc in docs:
        counts = {}
        for t in terms:
            pair = (_count(doc.low, t), _count(doc.title_low, t))
            if pair != (0, 0):
                counts[t] = pair
                df[t] += 1
        if counts:
            found.append((rel, doc, counts))
    idf = {t: (math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5)) if _SEARCH_IDF else 1.0) for t in terms}
    if stats is not None:
        stats["idf"] = idf
        stats["matched"] = {rel: list(counts) for rel, _, counts in found}

    wants_now = _wants_now(query)
    replaced = {name for _, doc in docs for name in doc.replaces}
    usual = sum(len(doc.low) for _, doc in docs) / max(1, n_docs)
    scored = []
    for rel, doc, counts in found:
        if keep is not None and not keep(rel):
            continue
        s = _match_score(len(doc.low) / usual, counts, idf) * doc.weight
        s *= _standing(rel, doc.ended, replaced, doc.day, wants_now)
        scored.append({"path": rel, "title": doc.title, "snippet": "", "score": round(s, 4), "updated": doc.day.isoformat(),
                       "kind": "folder" if _is_folder_note(rel) else "note", "_s": s})
    scored.sort(key=lambda r: r["_s"], reverse=True)  # equal scores stay newest first
    for r in scored:
        del r["_s"]

    if stats is not None:  # what recall gates on: the order before the Tasks cap moves anything
        stats["pre_partition_ranking"] = [r["path"] for r in scored[:min(limit, _PRE_PARTITION_KEEP)]]
        stats["pre_partition_top"] = scored[0]["path"] if scored else None
    out = (_tasks_last(scored) if _SEARCH_TASKS_LAST and not _task_intent(query) else scored)[:limit]
    texts = {rel: doc.text for rel, doc, _ in found}
    for r in out:
        r["snippet"] = _excerpt(texts[r["path"]][:_SCORED_CHARS], terms)
    if warning and out:
        out[0]["warning"] = warning
    return out


def _match_score(length: float, counts: Dict[str, Tuple[int, int]], idf: Dict[str, float]) -> float:
    """BM25F over a note's (text, title) count per matched term. `length` is the note's, as a share of the usual
    note's: with the length norm on, a note twice as long needs about twice the mentions."""
    room = _SATURATION * (1.0 - _LENGTH_SHARE + _LENGTH_SHARE * length if _SEARCH_LENGTHNORM else 1.0)
    total = 0.0
    for term, (text, title) in counts.items():
        said = text + _TITLE_FACTOR * title
        total += idf[term] * said * (_SATURATION + 1.0) / (said + room)
    return total


# ---- bookkeeping ---------------------------------------------------------------------------------

def _bookkeep(vault: Path, rel: str, kind: str) -> Dict[str, Any]:
    """After a write: one `## [day] kind | rel` line in log.md, then the post-write command."""
    if not _setting_on("MERIDIAN_MEM_BOOKKEEPING", True):
        return {"bookkeeping": "off"}
    out: Dict[str, Any] = {"log": _log_line(vault, rel, kind)}
    command = _setting("MERIDIAN_MEM_POST_WRITE_CMD")
    if command:
        out["post_write"] = _post_write(command, vault, rel, kind)
    return out


def _log_line(vault: Path, rel: str, kind: str) -> Dict[str, Any]:
    """Append the R15 line to log.md in one write at the end of the file as it is then, so a line
    another writer adds meanwhile is never lost. The file's byte order mark and newline style stay;
    it is read only to choose the line's leading newline."""
    if rel.lower() in _UNLOGGED_FILES:
        return {"skipped": f"{rel} is bookkeeping itself"}
    line = f"## [{date.today().isoformat()}] {kind} | {rel}"
    log = vault / vault_layout.LOG_FILE
    try:
        _guard_check(vault, vault_layout.LOG_FILE)
        why = _write_refusal(_real_rel(vault, log))
        if why:
            raise _Refused(why)
        before = _read_bytes(log)
        nl, lead = "\n", ""
        if before:
            _bom, text, nl = _decode(before, vault_layout.LOG_FILE)
            if text and not text.endswith(("\n", "\r")):
                lead = nl
            if text.strip():
                lead += nl
        _append_bytes(log, (lead + line + nl).encode("utf-8"))
        return {"file": vault_layout.LOG_FILE, "line": line}
    except (_Refused, OSError) as exc:
        return {"error": str(exc)}


def _append_bytes(path: Path, data: bytes) -> None:
    """Add `data` at the end of `path`, creating it when missing, in one write the system places at
    the end of the file as it is at that moment: O_APPEND on POSIX; on Windows a handle opened for
    append access only, which NTFS treats the same way (the C runtime's O_APPEND seeks, then
    writes, and two processes can land on the same offset).

    A file with a second name (a hard link, which no path check can see) gets nothing: the bytes
    would land in whatever file that other name is, perhaps outside the vault."""
    linked = _Refused(f"{path.name} has more than one name (a hard link); nothing was added to it")
    if os.name != "nt":
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            if os.fstat(fd).st_nlink > 1:
                raise linked
            if os.write(fd, data) != len(data):
                raise OSError(f"{path.name}: short write")
        finally:
            os.close(fd)
        return
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD,
                              ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.WriteFile.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    class _FileInfo(ctypes.Structure):  # BY_HANDLE_FILE_INFORMATION
        _fields_ = [("attributes", wintypes.DWORD), ("times", wintypes.DWORD * 6),
                    ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD),
                    ("size_low", wintypes.DWORD), ("links", wintypes.DWORD),
                    ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]

    k32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(_FileInfo)]
    k32.GetFileInformationByHandle.restype = wintypes.BOOL
    file_append_data, read_attributes = 0x0004, 0x0080
    share_all, open_always, normal = 0x0007, 4, 0x80
    handle = k32.CreateFileW(str(path), file_append_data | read_attributes, share_all, None, open_always,
                             normal, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = _FileInfo()
        if not k32.GetFileInformationByHandle(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.links > 1:
            raise linked
        done = wintypes.DWORD(0)
        if not k32.WriteFile(handle, data, len(data), ctypes.byref(done), None):
            raise ctypes.WinError(ctypes.get_last_error())
        if done.value != len(data):
            raise OSError(f"{path.name}: short write")
    finally:
        k32.CloseHandle(handle)


def _post_write(command: str, vault: Path, rel: str, kind: str) -> Dict[str, Any]:
    try:
        argv = shlex.split(command, posix=os.name != "nt")
        argv = [a[1:-1] if len(a) > 1 and a[0] == a[-1] and a[0] in "\"'" else a for a in argv]
        timeout = _setting_float("MERIDIAN_MEM_POST_WRITE_TIMEOUT", 30.0)
        done = subprocess.run([*argv, str(vault), rel, kind], capture_output=True, text=True,
                              timeout=timeout, encoding="utf-8", errors="replace")
        return {"ok": done.returncode == 0, "returncode": done.returncode,
                "stderr": (done.stderr or "")[-500:]}
    except Exception as exc:  # noqa: BLE001 - a hook's failure is reported, never raised
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# ---- writing notes -------------------------------------------------------------------------------

def _safe_title(title: Any) -> str:
    if not isinstance(title, str):
        raise _Refused("a title is required")
    t = re.sub(r"[\x00-\x1f<>:\"/\\|?*\[\]#^]", " ", unicodedata.normalize("NFC", title))
    t = " ".join(t.split()).strip(" .")
    if not t:
        raise _Refused("the title has no characters a file name can hold")
    return t[:120].rstrip(" .")


def _yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    s = str(value)
    if "\n" in s or "\r" in s:
        raise _Refused("frontmatter values must be one line")
    if (re.fullmatch(r"[A-Za-z0-9][\w ./@+-]*", s) and not s.endswith(" ")
            and s.lower() not in ("yes", "no", "true", "false", "null", "on", "off", "y", "n")):
        return s
    return json.dumps(s, ensure_ascii=False)


def _tag_list(tags: Any, default: List[str]) -> List[str]:
    if tags is None:
        return list(default)
    if isinstance(tags, str):
        tags = [tags]
    out = []
    for t in tags:
        t = str(t).strip().lstrip("#").strip().lower().replace(" ", "-")
        if t and t not in out:
            out.append(t)
    return out


def _one_line(text: str, cap: int = 300) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= cap else flat[:cap - 3].rstrip() + "..."


def _create_with_dirs(vault: Path, path: Path, data: bytes,
                      mode: Optional[int] = None) -> Tuple[bool, List[Path]]:
    """(created, folders made) for `_create_new`; the folders it made go again unless it created."""
    made = _make_dirs(path.parent, vault)
    try:
        created = _create_new(vault, path, data, mode)
    except BaseException:
        _remove_dirs(made)
        raise
    if not created:
        _remove_dirs(made)
    return created, made


def _new_note(vault: Path, rel: str, path: Path, data: bytes) -> None:
    if not _create_with_dirs(vault, path, data)[0]:
        raise _Refused(f"{rel} already exists; nothing was overwritten")


def _result(vault: Path, rel: str, kind: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"saved": rel} if kind in ("save", "capture") else {kind: rel}
    if extra:
        out.update(extra)
    out["validation"] = validate_note(rel)
    out.update(_bookkeep(vault, rel, kind))
    return out


@_refusals
def save_note(title: str, content: str, *, note_type: str = "note", tags: Optional[List[str]] = None,
              path: Optional[str] = None, summary: Optional[str] = None) -> Dict[str, Any]:
    """Create a new note: frontmatter type, date, tags, ai-first (and summary), then the body.

    No `path`: a dated note in the capture inbox. A note that exists already is never overwritten.
    `summary` opens the body as the orientation paragraph under `## For future agent` and is kept,
    on one line, as the `summary:` key."""
    vault = resolve_vault()
    clean = _safe_title(title)
    today = date.today().isoformat()
    if path is None or not str(path).strip():
        path = f"{vault_layout.SOURCES_INBOX}/{today} - {clean}.md"
    vault, rel, target = _target(path, write=True)
    body = str(content or "").replace("\r\n", "\n").strip("\n")
    lines = ["---", f"type: {_yaml_scalar(note_type or 'note')}", f"date: {today}",
             "tags: [" + ", ".join(_yaml_scalar(t) for t in _tag_list(tags, [])) + "]", "ai-first: true"]
    if summary and str(summary).strip():
        lines.append(f"summary: {_yaml_scalar(_one_line(summary))}")
        if not _FUTURE_AGENT_RE.match(body):
            body = f"## For future agent\n\n{str(summary).strip()}\n\n{body}".rstrip("\n")
    text = "\n".join(lines) + "\n---\n\n" + body + "\n"
    _new_note(vault, rel, target, text.encode("utf-8"))
    return _result(vault, rel, "save")


@_refusals
def capture_idea(text: str, *, tags: Optional[List[str]] = None) -> Dict[str, Any]:
    """A quick idea as its own small note (type: idea) in the capture inbox."""
    if not isinstance(text, str) or not text.strip():
        raise _Refused("nothing to capture")
    vault = resolve_vault()
    first = text.strip().splitlines()[0]
    title = _safe_title(" ".join(first.split()[:8]) or "idea")[:60].rstrip(" .") or "idea"
    today = date.today().isoformat()
    head = ("---\ntype: idea\n" f"date: {today}\n"
            "tags: [" + ", ".join(_yaml_scalar(t) for t in _tag_list(tags, ["idea"])) + "]\n"
            "ai-first: true\n---\n\n")
    data = (head + text.replace("\r\n", "\n").strip("\n") + "\n").encode("utf-8")
    for n in range(1, 100):
        name = f"{today} - {title}" + (f" {n}" if n > 1 else "")
        vault, rel, target = _target(f"{vault_layout.SOURCES_INBOX}/{name}.md", write=True)
        if _create_with_dirs(vault, target, data)[0]:
            return _result(vault, rel, "capture")
    raise _Refused("too many captures with this title today")


def _fm_block_span(lines: List[str]) -> Optional[Tuple[int, int]]:
    """(first line, closing line) indexes of the frontmatter fences, or None."""
    if not lines or lines[0].rstrip("\r\n").rstrip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r\n").rstrip() == "---":
            return 0, i
    return None


def _set_fields(text: str, nl: str, fields: Dict[str, str]) -> str:
    lines = text.splitlines(keepends=True)
    span = _fm_block_span(lines)
    if span is None:
        if text.startswith("---"):
            raise _Refused("the frontmatter is not closed; fix it before setting fields")
        lines = ["---" + nl, "---" + nl, *([nl] if text.strip() else []), *lines]
        span = (0, 1)
    start, end = span
    for key, value in fields.items():
        found = None
        for i in range(start + 1, end):
            if re.match(rf"{re.escape(key)}[ \t]*:", lines[i]):
                found = i
                break
        new_line = f"{key}: {value}"
        if found is None:
            lines.insert(end, new_line + nl)
            end += 1
            continue
        rest = lines[found].split(":", 1)[1].strip()
        follows_list = found + 1 < end and re.match(r"[ \t]+-[ \t]|-[ \t]", lines[found + 1])
        if rest.startswith("[") and not rest.startswith("[[") or (not rest and follows_list):
            raise _Refused(f"{key} is a list field; it is left as it is")
        ending = lines[found][len(lines[found].rstrip("\r\n")):] or nl
        lines[found] = new_line + ending
    return "".join(lines)


_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")


def _append(text: str, nl: str, block: str, heading: Optional[str]) -> str:
    block = block.replace("\r\n", "\n").strip("\n").replace("\n", nl)
    if not text.endswith(("\n", "\r")) and text:
        text += nl
    if not heading:
        return text + (nl if text.strip() else "") + block + nl
    name = heading.strip().lstrip("#").strip()
    lines = text.splitlines(keepends=True)
    level = 0
    at = None
    fence = False
    for i, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if re.match(r"[ \t]*(```|~~~)", bare):
            fence = not fence
            continue
        m = None if fence else _HEADING_RE.match(bare)
        if m is None:
            continue
        if at is None and m.group(2).strip().lower() == name.lower():
            at, level = i, len(m.group(1))
        elif at is not None and len(m.group(1)) <= level:
            before = "".join(lines[:i]).rstrip("\r\n") + nl + nl
            return before + block + nl + nl + "".join(lines[i:])
    if at is not None:
        return text.rstrip("\r\n") + nl + nl + block + nl
    return text + (nl if text.strip() else "") + f"## {name}" + nl + nl + block + nl


@_refusals
def update_note(rel: str, *, append: Optional[str] = None, heading: Optional[str] = None,
                set_fields: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Edit an existing note: set scalar frontmatter fields and/or append text (under `heading`).

    `updated` is stamped with today's date. List fields such as tags are never touched. Every byte
    outside the edit stays as it was, and the edit is refused when the note changed after it was read."""
    vault, rel, path = _target(rel, write=True)
    if not path.is_file():
        raise _Refused(f"{rel} does not exist; update_note never creates a note")
    if not append and not set_fields:
        raise _Refused("nothing to do: give append and/or set_fields")
    fields: Dict[str, str] = {}
    for key, value in (set_fields or {}).items():
        key = str(key).strip()
        if not re.fullmatch(r"[A-Za-z0-9_][\w-]*", key):
            raise _Refused(f"{key!r} is not a frontmatter key this tool sets")
        if key.lower() in ("tags", "aliases"):
            raise _Refused(f"{key} is a list field; it is left as it is")
        if isinstance(value, (list, dict)):
            raise _Refused(f"{key}: only single values are set")
        fields[key] = _yaml_scalar(value)
    fields.setdefault("updated", date.today().isoformat())
    before = _read_bytes(path)
    if before is None:
        raise _Refused(f"{rel} could not be read")
    bom, text, nl = _decode(before, rel)
    new = _set_fields(text, nl, fields)
    if append:
        new = _append(new, nl, str(append), heading)
    _write_if_unchanged(vault, path, (bom + new).encode("utf-8"), before)
    extra: Dict[str, Any] = {"fields": sorted(fields), "appended": bool(append)}
    status = str((set_fields or {}).get("status", "")).strip().strip("\"'").lower()
    if status in _ENDED:
        extra["faded"] = f"status {status} fades this note in every search"
    return _result(vault, rel, "updated", extra)


@_refusals
def replace_text(rel: str, old_text: str, new_text: str) -> Dict[str, Any]:
    """Replace one exact block of a note; refused unless `old_text` occurs exactly once."""
    vault, rel, path = _target(rel, write=True)
    if not isinstance(old_text, str) or not old_text:
        raise _Refused("old_text is required")
    if not isinstance(new_text, str):
        raise _Refused("new_text must be text")
    before = _read_bytes(path)
    if before is None:
        raise _Refused(f"{rel} does not exist")
    bom, text, nl = _decode(before, rel)
    old, new = old_text, new_text
    if text.count(old) == 0 and nl == "\r\n" and "\n" in old:
        old = old.replace("\r\n", "\n").replace("\n", "\r\n")
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
    hits = text.count(old)
    if hits != 1:
        raise _Refused(f"old_text occurs {hits} times in {rel}; it must occur exactly once")
    _write_if_unchanged(vault, path, (bom + text.replace(old, new, 1)).encode("utf-8"), before)
    return _result(vault, rel, "replaced")


@_refusals
def move_note(source: str, destination: str) -> Dict[str, Any]:
    """Move a note inside the vault. Never overwrites; a change to the source during the move, or a
    destination that appears meanwhile, cancels it, and only what the move created is removed.

    The copy is made as any new note is. The source, and on a cancel the copy, are removed only
    through a handle found to be in the folder the guard passed and to hold the note's bytes, so a
    folder swapped for a link meanwhile never makes the move remove a file elsewhere."""
    vault, src_rel, src = _target(source, write=True)
    _, dst_rel, dst = _target(destination, write=True)
    if not src.is_file():
        raise _Refused(f"{src_rel} does not exist")
    original = _read_bytes(src)
    if original is None:
        raise _Refused(f"{src_rel} could not be read")
    try:
        mode: Optional[int] = stat.S_IMODE(src.stat().st_mode)
    except OSError:
        mode = None
    created, made = _create_with_dirs(vault, dst, original, mode)
    if not created:
        raise _Refused(f"{dst_rel} already exists; nothing was moved or overwritten")
    why = _remove_checked(vault, src, original)
    if why is not None:
        if _remove_checked(vault, dst, original) is None:
            _remove_dirs(made)
            kept = ""
        else:
            kept = f"; the copy at {dst_rel} could not be removed safely and was left"
        if why == "changed":
            raise _Refused(f"{src_rel} changed during the move; it was left in place with the change{kept}")
        raise _Refused(f"{src_rel} {why}; nothing was moved{kept}")
    return _result(vault, dst_rel, "moved", {"from": src_rel, "note": "links that name the old path "
                                             "need updating"})


# ---- reading -------------------------------------------------------------------------------------

@_refusals
def read_note(rel: str, *, offset: int = 0, limit: int = 20000) -> Dict[str, Any]:
    """A slice of a note's text; `next_offset` is where the next call starts, None at the end."""
    vault, rel, path = _target(rel, write=False)
    data = _read_bytes(path)
    if data is None:
        raise _Refused(f"{rel} does not exist")
    text = data.decode("utf-8", errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        start = max(0, int(offset))
        size = max(1, min(int(limit), 200_000))
    except (TypeError, ValueError):
        raise _Refused("offset and limit must be whole numbers") from None
    piece = text[start:start + size]
    end = start + len(piece)
    more = end < len(text)
    return {"path": rel, "content": piece, "offset": start, "total_chars": len(text),
            "truncated": more, "next_offset": end if more else None}


def _resolver(vault: Path):
    """A function telling whether a link target names a note, an alias or a file in the vault."""
    keys: set = set()
    for path in _iter_notes(vault, episodes=True):
        rel = path.relative_to(vault).as_posix()
        k = _link_key(rel)
        parts = k.split("/")
        keys.update("/".join(parts[i:]) for i in range(len(parts)))
        doc = _head(vault, rel)
        if doc is not None:
            keys.update(_link_key(a) for a in _fm_items(doc.fm, "aliases"))
    files: set = set()
    stack = [(vault, "")]
    while stack:  # like _walk: skip folders are pruned and a directory link is never followed
        folder, prefix = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            try:
                if _is_dir_link(entry) and entry.is_dir():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if not vault_scan.skips_folder(name):
                        stack.append((Path(entry.path), f"{prefix}{name}/"))
                    continue
            except OSError:
                continue
            if not name.lower().endswith(".md"):
                k = unicodedata.normalize("NFC", prefix + name).casefold()
                parts = k.split("/")
                files.update("/".join(parts[i:]) for i in range(len(parts)))

    def resolves(target: str) -> bool:
        k = _link_key(target)
        return k in keys or unicodedata.normalize("NFC", target.strip()).casefold() in files
    return resolves


@_refusals
def validate_note(rel: str) -> Dict[str, Any]:
    """{path, ok, issues}: frontmatter present and closed, a `type`, and every wikilink outside code
    resolving to a note (by name, path or alias, Unicode-normalised) or a file."""
    vault, rel, path = _target(rel, write=False)
    data = _read_bytes(path)
    if data is None:
        raise _Refused(f"{rel} does not exist")
    text = data.decode("utf-8", errors="replace").lstrip("\ufeff")
    issues = []
    fm, body, has_fm = _split_frontmatter(text)
    if not has_fm:
        issues.append("frontmatter is not closed" if text.startswith("---") else "no frontmatter")
    elif not _TYPE_RE.search(fm):
        issues.append("frontmatter has no type")
    resolves = _resolver(vault)
    seen = set()
    for target in _wikilinks(body):
        k = _link_key(target)
        if k not in seen and not resolves(target):
            issues.append(f"unresolved link [[{target}]]")
        seen.add(k)
    return {"path": rel, "ok": not issues, "issues": issues}


@_refusals
def backlinks(target: str) -> Dict[str, Any]:
    """The notes that link to `target` (a note name or a vault-relative path)."""
    vault = resolve_vault()
    if not isinstance(target, str) or not target.strip():
        raise _Refused("a target is required")
    full = _link_key(target)

    def names_target(k: str) -> bool:
        if "/" in full:  # a path: the link may give it whole or any tail of it
            return k == full or full.endswith("/" + k)
        return k == full or k.endswith("/" + full)  # a name: the link may add folders

    found = []
    for rel, doc in _scan(vault)[0]:
        own = _link_key(rel)
        if own == full or own.endswith("/" + full) and "/" in full:
            continue
        for link in _wikilinks(doc.body):
            if names_target(_link_key(link)):
                found.append({"path": rel, "title": doc.title})
                break
    return {"target": target, "count": len(found), "backlinks": found[:100]}


_HEALTH_QUIET_PREFIXES = ("sources/", "episodes/", "_system/")
_HEALTH_QUIET_FILES = frozenset({vault_layout.LOG_FILE.lower(), "index.md"})


@_refusals
def vault_health() -> Dict[str, Any]:
    """Counts and samples: orphans (no links in or out; the raw layer and bookkeeping files are not
    counted), wanted notes (links to notes that do not exist), notes with no frontmatter."""
    vault = resolve_vault()
    docs, capped, _ = _scan(vault)
    resolves = _resolver(vault)
    names: Dict[str, str] = {}
    for rel, doc in docs:
        parts = _link_key(rel).split("/")
        for i in range(len(parts)):
            names.setdefault("/".join(parts[i:]), rel)
    linked_in: set = set()
    linked_out: set = set()
    wanted: Dict[str, Dict[str, str]] = {}
    missing_fm = []
    for rel, doc in docs:
        if not doc.has_fm:
            missing_fm.append(rel)
        for link in _wikilinks(doc.body):
            linked_out.add(rel)
            k = _link_key(link)
            if k in names:
                if names[k] != rel:
                    linked_in.add(names[k])
            elif not resolves(link):
                wanted.setdefault(k, {"link": link, "from": rel})
    orphans = [rel for rel, _ in docs
               if rel not in linked_in and rel not in linked_out
               and not rel.lower().startswith(_HEALTH_QUIET_PREFIXES)
               and rel.lower() not in _HEALTH_QUIET_FILES]

    def part(items: list) -> Dict[str, Any]:
        return {"count": len(items), "sample": items[:_SAMPLE]}

    return {"notes_scanned": len(docs), "capped": capped, "orphans": part(sorted(orphans)),
            "wanted_notes": part(list(wanted.values())), "missing_frontmatter": part(sorted(missing_fm))}


# ---- skills --------------------------------------------------------------------------------------

def _commands_dir() -> Path:
    chosen = _setting("MERIDIAN_MEM_COMMANDS_DIR")
    return Path(chosen).expanduser() if chosen else _PLUGIN_ROOT / "commands"


def _skills() -> Dict[str, Dict[str, str]]:
    """The commands folder by command name. A file that cannot be read is left out."""
    found = {}
    for path in sorted(_commands_dir().glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        fm, body, _ = _split_frontmatter(text)
        found[path.stem] = {"name": path.stem, "description": _fm_scalar(fm, "description"), "instructions": body.strip()}
    return found


def list_skills() -> List[Dict[str, str]]:
    """The plugin's commands: name and description of each."""
    return [{"name": name, "description": skill["description"]} for name, skill in _skills().items()]


def get_skill(name: str) -> Dict[str, str]:
    """One command's instructions by name, or {"error": ...}. Only a name list_skills gives is one, so none is a path."""
    skills = _skills()
    wanted = name.strip() if isinstance(name, str) else ""
    return skills.get(wanted) or {"error": f"no skill named {wanted!r}; there are: {', '.join(skills)}"}
