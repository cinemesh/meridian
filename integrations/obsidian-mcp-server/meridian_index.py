"""Meridian's local search index: one SQLite file with FTS5 over the vault's notes and episodes.

Episodes (Episodes/, the verbatim session records capture writes) are searched only
through this index: the old scan in vault_ops never reads them. Notes and episodes are cut into chunks
of about 1,200 characters, so a 342k-character session is searchable to its last word.

Ranking (search()):
- BM25 per chunk (title x5), a document scores its best chunk plus a little for its next two.
- Notes keep vault_ops's query-independent weight (vault_ops._static_weight: raw material,
  journal, person and entity weights, the fade of a note that has ended), stored per document. The file records the
  settings behind them and is rebuilt when they differ (_weights_key); a change to the rule itself bumps SCHEMA.
- Episodes compete on their own score: no blanket demotion by kind or age. An earlier
  ranking had x0.8 and an age factor on every episode, and 6 of 1,155 hits were episodes. Age now only orders equal scores, newer first. EPISODE_WEIGHT stays as a knob, default 1.0.
- Date words in the query ("today", "yesterday", "on 11-18", "on 2026-11-18") lift documents of that day.
- Optional vectors (meridian_embed): reciprocal-rank fusion of the BM25 ranking and a cosine
  ranking (on cosine x weight**0.25, meridian_embed.VECTOR_WEIGHT_EXPONENT; the full weight breaks ties). Search only; recall passes
  semantic=False and never loads a model.
- The score is then multiplied by how things stand (vault_ops._standing, as on the scan): a note another note
  replaces fades, and age counts, for an Episode only when the query asks for the state now.
- The evidence tie-break (evidence_tiebreak): a consolidated note moves just above an episode only when
  it carries the same evidence (every query term the episode's passage matches is in the note's passage)
  and scores within TIE_BAND of it. It replaces an earlier related-note rule, which moved any newer note citing
  the session above its episode whatever the note said.
- The Tasks cap (vault_ops._tasks_last), as on the scan: one task note may keep a place in the first
  two, the others go after every other hit. `stats` records the order from just before it.
- Episode slots (MERIDIAN_MEM_EPISODE_SLOTS, default EPISODE_SLOTS): with a limit of 3 or more, the last slots
  of the top N go to the best matching episodes the ranking left out, so the top N can always hold the
  verbatim record. Chosen by measurement on a dev conversation outside the benchmark questions.

Folder notes: a folder note `<F>/<F>.md` is stored twice, as a note and as a record of kind
`folder` (key `<path>#folder`) whose text is its `abstract:` plus its map, so a broad query can land
on the folder. A folder hit reports the folder note's own path. `scope` and `tags` narrow the hits
with vault_ops's filter before `limit` applies.

Each hit carries `passage`: its best chunk by BM25, joined (in document order) with its best chunk by
vectors or, failing that, its second BM25 chunk when that scores at least half as well. Two chunks at
most: the matching turns of an episode, not the whole session.

The file lives outside the vault (MERIDIAN_MEM_INDEX_DIR, default %LOCALAPPDATA%\\meridian-memory\\index, or
%LOCALAPPDATA%\\cerebro\\index while only that one exists), one per
vault, named by a hash of the vault's full path. Each search refreshes it first by file size and mtime,
under one SQLite write transaction (BEGIN IMMEDIATE, busy timeout): concurrent searches wait for each
other instead of writing twice. Stdlib only.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import vault_layout
import vault_ops as vo

# The modules of scripts/ come through vault_ops, which puts that folder on the path.
from vault_ops import meridian_env, unspaced_text, vault_scan

INDEX_ENV = "MERIDIAN_MEM_INDEX"
INDEX_DIR_ENV = "MERIDIAN_MEM_INDEX_DIR"
# Episode roots, matched as a path prefix: the layout's Sources/Episodes, and the old root
# Episodes/ until the vault moves.
EPISODE_PREFIXES = (vault_layout.SOURCES_EPISODES + "/", "Episodes/")
FOLDER_SUFFIX = "#folder"  # a folder record's key: the folder note's path plus this
WITHHELD_KIND = "withheld"  # a record search never selects: the folder record of a note typed as an episode
CHUNK_CHARS = int(meridian_env.env_value("MERIDIAN_MEM_CHUNK_CHARS") or "1200")
EPISODE_WEIGHT = float(meridian_env.env_value("MERIDIAN_MEM_EPISODE_WEIGHT") or "1.0")
# A note within this fraction of an episode's score, carrying the same evidence, is put above it.
TIE_BAND = float(meridian_env.env_value("MERIDIAN_MEM_TIE_BAND") or "0.9")
# Slots of the top N reserved for the best matching episodes. Measured on a LoCoMo conversation outside the
# benchmark's questions (conv-49, 156 questions, top 5): all evidence turns reached the top 5
# for 41 with the earlier ranking, 83 with scores only, 109 with 2 slots, 114 with 3, 112 with 4, 111 with 5;
# the gold answer was in it for 117 with 3 and fell to 107 and 86 with 4 and 5 (notes crowded out).
# The setting counts reserved slots only: at 0 none is held back, and an episode that ranks into the top N on
# its own stays. Recall sets no episode cap of its own; notes first takes its episodes from these hits in
# rank order, so it never injects more of them than this ranking put at the top.
EPISODE_SLOTS = 3
# A reserved slot goes only to an episode whose keyword (BM25) score is at least this share
# of the best keyword score in the top N. Without it, on a vault of months of long sessions some episode always
# mentions a query word, and 3 of the top 5 went to passing mentions. Chosen on conv-49, not on the
# benchmark's questions.
SLOT_FLOOR = 0.3
# The index holds the newest episodes up to this many MB of episode text
# (MERIDIAN_MEM_EPISODE_MAX_MB; 0 is no cap) and, when MERIDIAN_MEM_EPISODE_MAX_DAYS is set, none older than that.
# 64 MB: on a scratch vault of 40 KB sessions the index is about 1.6x the episode text (104 MB) and a warm
# keyword search p95 124 ms (no cap, 96 MB of episodes: 150 MB, 158 ms); about 5 months at 10 sessions a day.
# Older episodes stay on disk; only search stops reading them. No age cap by default: an age cap would
# drop a long-past conversation whatever it holds.
EPISODE_MAX_MB = 64
PASSAGE_SEP = "\n[...]\n"
DATE_BOOST = 1.6
SCHEMA = 8  # 3: chunkmap, chunk rowid -> path; 4: episode kind by case-folded root or type;
# 5: the stored note weight follows the scan's rule again (log 0.75, status fade 0.6, journal pages as logs);
# 6: the kind from the note-type table and the frontmatter alone, and the statuses that end a note;
# 7: the column of pieces for text without spaces, other words for a type, and the weight settings in meta;
# 8: what a note's standing is read from (ended, held, replaces)
_BUSY_MS = 15000
_FTS_CANDIDATES = 400
# A refresh commits every this many files. With MERIDIAN_MEM_REFRESH_BUDGET_S set (the recall hook sets
# it), it stops after the file that spends the budget (not after the batch), commits, and the next call
# goes on, notes first, then episodes newest first. Without it a first build is one long job that the hook's
# deadline killed and rolled back.
_REFRESH_BATCH = 200

_FM_DATE_RE = re.compile(r"(?m)^(?:date|updated):\s*['\"]?(\d{4}-\d{2}-\d{2})")
_FM_SESSION_RE = re.compile(r"(?m)^session:\s*['\"]?([A-Za-z0-9][\w-]*)")
# A note cites a session as "session 3f9a1c07", "Session b5e2d4a8", "session: \"...\"" or a link to its
# episode file, with or without a turn anchor (`[[Sources/Episodes/<day>-<id8>#^t3]]`); the id is kept by its
# first 8 characters.
_CITE_RE = re.compile(r"(?i)\bsessions?[\s:\"'(]+([0-9a-z][\w-]{3,})")
_EPISODE_LINK_RE = re.compile(r"\d{4}-\d{2}-\d{2}-([0-9A-Za-z_-]{4,8})")


def enabled() -> bool:
    return meridian_env.env_value(INDEX_ENV) == "1"


def index_dir() -> Path:
    env = meridian_env.env_value(INDEX_DIR_ENV)
    if env:
        return Path(env)
    return meridian_env.data_dir("index")


def db_path(vault: Path) -> Path:
    key = str(Path(vault).resolve()).lower().replace("\\", "/").rstrip("/")
    return index_dir() / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".sqlite")


def _connect(vault: Path) -> sqlite3.Connection:
    # Changing the journal mode does not wait on the busy handler: several first opens at once can get
    # "database is locked" there, so the setup is retried for up to the busy timeout.
    deadline = time.monotonic() + _BUSY_MS / 1000
    while True:
        try:
            return _open(vault)
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) and "busy" not in str(e) or time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def _open(vault: Path) -> sqlite3.Connection:
    p = db_path(vault)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), timeout=_BUSY_MS / 1000, isolation_level=None, check_same_thread=False)
    try:
        con.execute(f"PRAGMA busy_timeout={_BUSY_MS}")
        if con.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        _schema(con)
    except Exception:
        con.close()
        raise
    return con


def _weights_key() -> str:
    """The weight settings the stored weights come from (vault_ops._static_weight)."""
    return " ".join(repr(w) for w in (vo._SEARCH_LOG_WEIGHT, vo._SEARCH_ENTITY_BOOST, vo._STATUS_FADE,
                                      vo._SEARCH_DEWEIGHT_FACTOR))


def _is_current(con: sqlite3.Connection) -> bool:
    """The file was built by this schema and these weight settings."""
    meta = dict(con.execute("SELECT key, value FROM meta WHERE key IN ('schema', 'weights')"))
    return meta == {"schema": str(SCHEMA), "weights": _weights_key()}


def _schema(con: sqlite3.Connection) -> None:
    # Read first: the usual case is a current index, and a write transaction on every open costs time.
    try:
        if _is_current(con):
            return
    except sqlite3.OperationalError:
        pass
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        if not _is_current(con):
            for t in ("docs", "chunks", "vecs", "chunkmap"):
                con.execute(f"DROP TABLE IF EXISTS {t}")
            # The generation goes on: a running server may hold vectors of the dropped index under its number.
            con.execute("DELETE FROM meta WHERE key <> 'gen'")
            con.executemany("INSERT INTO meta(key, value) VALUES(?, ?)",
                            [("schema", str(SCHEMA)), ("weights", _weights_key())])
            bump_generation(con)
        con.execute(
            "CREATE TABLE IF NOT EXISTS docs(path TEXT PRIMARY KEY, kind TEXT, mtime_ns INTEGER, size INTEGER,"
            " day TEXT, session TEXT, cites TEXT, weight REAL, title TEXT, ended INTEGER, held TEXT, replaces TEXT)")
        con.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(path UNINDEXED, ord UNINDEXED, title, body, unspaced,"
            " tokenize='porter unicode61 remove_diacritics 2')")
        con.execute("CREATE TABLE IF NOT EXISTS vecs(chunk INTEGER PRIMARY KEY, path TEXT, vec BLOB)")
        # path is an unindexed FTS column: finding a note's chunks by it reads every chunk. The map finds them by key.
        con.execute("CREATE TABLE IF NOT EXISTS chunkmap(chunk INTEGER PRIMARY KEY, path TEXT NOT NULL)")
        con.execute("CREATE INDEX IF NOT EXISTS chunkmap_path ON chunkmap(path)")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


# ---- reading a file --------------------------------------------------------------------------------

def _split_fm(text: str):
    """(frontmatter, body) as ranking reads them (vault_ops._rank_front): the body is what gets chunked."""
    return vo._rank_front(text)


def chunk_text(body: str, size: int = CHUNK_CHARS) -> List[str]:
    """Paragraphs packed into chunks of at most `size` characters; a longer paragraph is cut by lines,
    then by characters. Nothing is dropped."""
    out: List[str] = []
    cur = ""
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para:
            continue
        pieces = [para]
        if len(para) > size:
            pieces = []
            buf = ""
            for line in para.split("\n"):
                while len(line) > size:
                    if buf:
                        pieces.append(buf)
                        buf = ""
                    pieces.append(line[:size])
                    line = line[size:]
                if buf and len(buf) + 1 + len(line) > size:
                    pieces.append(buf)
                    buf = ""
                buf = f"{buf}\n{line}" if buf else line
            if buf:
                pieces.append(buf)
        for piece in pieces:
            if cur and len(cur) + 2 + len(piece) > size:
                out.append(cur)
                cur = ""
            cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        out.append(cur)
    return out


def _note_weight(rel: str, text: str) -> float:
    """A note's stored weight: the scan's own rule (vault_ops._static_weight), so both paths weigh alike."""
    return vo._static_weight(rel, text)


def _cites(text: str, own: str) -> str:
    found: Set[str] = set()
    for m in _CITE_RE.finditer(text):
        found.add(m.group(1)[:8].lower())
    for m in _EPISODE_LINK_RE.finditer(text):
        found.add(m.group(1)[:8].lower())
    found.discard(own[:8].lower())
    return " ".join(sorted(found))


_EPISODE_ROOTS_FOLDED = tuple(p.casefold() for p in EPISODE_PREFIXES)
# A note that says it is an Episode is one wherever it sits, so episodes=False leaves it
# out and recall applies its excluded-project rule to it.
_FM_TYPE_LINE_RE = re.compile(r"(?mi)^type[ \t]*:(.*)$")
_FM_LIST_ITEM_RE = re.compile(r"[ \t]*-(?:[ \t]+(.*))?$")
# A junction's reparse tag (IO_REPARSE_TAG_MOUNT_POINT); other reparse points, such as cloud placeholders, are walked.
_MOUNT_POINT_TAG = 0xA0000003


def _is_episode(rel: str) -> bool:
    """Under an Episode root, compared case-insensitively (the Windows file system ignores case)."""
    return rel.replace("\\", "/").casefold().startswith(_EPISODE_ROOTS_FOLDED)


def _typed_episode(fm: str) -> bool:
    """The block's top-level `type` names episode in any YAML form: a plain or quoted
    value, one with a `# remark` after it, a `[episode, ...]` list, or indented `- episode` lines."""
    found = _FM_TYPE_LINE_RE.search(fm)
    if found is None:
        return False
    value = found.group(1).strip()
    if value.startswith("["):
        items = value[1:].split("]", 1)[0].split(",")
    elif value and not value.startswith("#"):
        items = [value]
    else:
        items = []
        for line in fm[found.end():].splitlines()[1:]:
            item = _FM_LIST_ITEM_RE.match(line)
            if item is None:
                break
            items.append(item.group(1) or "")
    words = (re.split(r"[ \t]#", raw, maxsplit=1)[0].strip().strip("\"'").strip().lower() for raw in items)
    return "episode" in words


def _linked(entry: os.DirEntry) -> bool:
    """A symlink or a Windows junction. The index never walks through one: a link into Episodes, or out of
    the vault, must not bring files in under another name."""
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)  # Python 3.12+
    if is_junction is not None:
        return bool(is_junction())
    try:
        return getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0) == _MOUNT_POINT_TAG
    except OSError:
        return True


def _note_path(key: str) -> str:
    """The file a record stands for: a folder record's key without its suffix."""
    return key[: -len(FOLDER_SUFFIX)] if key.endswith(FOLDER_SUFFIX) else key


def episode_cap() -> tuple:
    """(max bytes of episode text, max age in days) the index holds; 0 is no cap."""
    def num(name, dflt):
        try:
            return max(0.0, float(meridian_env.env_value(name) or dflt))
        except ValueError:
            return float(dflt)
    return int(num("MERIDIAN_MEM_EPISODE_MAX_MB", EPISODE_MAX_MB) * 1024 * 1024), int(num("MERIDIAN_MEM_EPISODE_MAX_DAYS", 0))


_DAY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _cap_episodes(found: Dict[str, tuple]) -> Dict[str, tuple]:
    """Leave out the episodes past the cap: newest first by the day in the file name (else its mtime), kept
    while younger than the age cap and within the size cap. Notes are never capped; files are never touched."""
    max_bytes, max_days = episode_cap()
    if not max_bytes and not max_days:
        return found

    def day(rel, v):
        m = _DAY_RE.match(rel.rsplit("/", 1)[-1])
        if m:
            return m.group(1)
        return date.fromtimestamp(v[0] / 1e9).isoformat()

    eps = sorted(((day(rel, v), rel) for rel, v in found.items() if _is_episode(rel)), reverse=True)
    oldest = (date.today() - timedelta(days=max_days)).isoformat() if max_days else ""
    total = 0
    for d, rel in eps:
        total += found[rel][1]
        if (max_days and d < oldest) or (max_bytes and total > max_bytes):
            del found[rel]
    return found


def _walk(vault: Path) -> Dict[str, tuple]:
    """rel path -> (mtime_ns, size, Path) for every file the index covers: vault_ops's universe (its skip
    dirs, no Templates, no drawings) plus Episodes/, within the episode cap (_cap_episodes). os.scandir with
    pruning, so .git and .obsidian are never entered (Path.rglob walks into them, and .git is most of a
    vault's files)."""
    out: Dict[str, tuple] = {}
    stack = [(str(vault), "")]
    while stack:
        d, rel = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                name = e.name
                try:
                    if _linked(e):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if vault_scan.skips_folder(name) or name.lower().endswith("templates"):
                            continue
                        stack.append((e.path, f"{rel}{name}/"))
                    elif name.endswith(".md") and not name.endswith(".excalidraw.md"):
                        st = e.stat(follow_symlinks=False)
                        found = (st.st_mtime_ns, st.st_size, Path(e.path))
                        out[f"{rel}{name}"] = found
                        if vo._is_folder_note(f"{rel}{name}") and not _is_episode(f"{rel}{name}"):
                            out[f"{rel}{name}{FOLDER_SUFFIX}"] = found
                except OSError:
                    continue
    return _cap_episodes(out)


# ---- refresh --------------------------------------------------------------------------------------

def _refresh_budget() -> Optional[float]:
    try:
        b = float(meridian_env.env_value("MERIDIAN_MEM_REFRESH_BUDGET_S") or 0)
    except ValueError:
        return None
    return b if b > 0 else None


def refresh(vault: Path, con: Optional[sqlite3.Connection] = None) -> Dict[str, int]:
    """Bring the index in line with the vault. Returns counts (added, changed, removed; left when a time budget,
    MERIDIAN_MEM_REFRESH_BUDGET_S, ran out before the last batch, or when a session with other weight settings
    rebuilt the index meanwhile)."""
    vault = Path(vault)
    own = con is None
    con = con or _connect(vault)
    counts = {"added": 0, "changed": 0, "removed": 0}
    try:
        seen = _walk(vault)
        have = {r[0]: (r[1], r[2]) for r in con.execute("SELECT path, mtime_ns, size FROM docs")}
        todo = [(rel, v) for rel, v in seen.items() if have.get(rel) != (v[0], v[1])]
        gone = [rel for rel in have if rel not in seen]
        if not todo and not gone:
            return counts
        # Notes first, then episodes newest first: a time-boxed build is useful before it is done.
        todo = (sorted(x for x in todo if not _is_episode(x[0]))
                + sorted((x for x in todo if _is_episode(x[0])), reverse=True))
        budget = _refresh_budget()
        t0 = time.monotonic()
        done = 0
        first = True
        spent = False
        while (first or done < len(todo)) and not spent:
            con.execute("BEGIN IMMEDIATE")
            try:
                if not _is_current(con):  # weights of two settings must not mix in one index
                    con.execute("ROLLBACK")
                    break
                # Re-read inside the lock: another process may have done the work while this one waited.
                have = {r[0]: (r[1], r[2]) for r in con.execute("SELECT path, mtime_ns, size FROM docs")}
                for rel in gone if first else ():
                    if rel in have:
                        _drop(con, rel)
                        counts["removed"] += 1
                first = False
                n = 0
                while done < len(todo) and n < _REFRESH_BATCH:
                    rel, (mt, size, md) = todo[done]
                    done += 1
                    if have.get(rel) == (mt, size):
                        continue
                    try:
                        text = md.read_text(encoding="utf-8-sig", errors="replace")
                    except OSError:
                        continue
                    if rel in have:
                        _drop(con, rel)
                        counts["changed"] += 1
                    else:
                        counts["added"] += 1
                    _add(con, rel, md, text, mt, size)
                    n += 1
                    # The budget is checked after every file, not after a batch of 200. A batch
                    # of large episodes that outran the hook's deadline was rolled back on every call; now what is
                    # done is committed and the next call goes on.
                    if budget is not None and time.monotonic() - t0 >= budget:
                        spent = True
                        break
                bump_generation(con)
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        if done < len(todo):
            counts["left"] = len(todo) - done
    finally:
        if own:
            con.close()
    return counts


def bump_generation(con: sqlite3.Connection) -> None:
    """Count every change to chunks or vectors (inside the caller's transaction): an in-process cache of the
    vectors keys on it. Row ids alone do not do: FTS5 reuses the id of a deleted last row."""
    con.execute("INSERT INTO meta(key, value) VALUES('gen', '1') ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")


def generation(con: sqlite3.Connection) -> str:
    row = con.execute("SELECT value FROM meta WHERE key='gen'").fetchone()
    return row[0] if row else "0"


def _drop(con: sqlite3.Connection, rel: str) -> None:
    con.execute("DELETE FROM vecs WHERE path=?", (rel,))
    con.execute("DELETE FROM chunks WHERE rowid IN (SELECT chunk FROM chunkmap WHERE path=?)", (rel,))
    con.execute("DELETE FROM chunkmap WHERE path=?", (rel,))
    con.execute("DELETE FROM docs WHERE path=?", (rel,))


def _add(con: sqlite3.Connection, rel: str, md: Path, text: str, mtime_ns: int, size: int) -> None:
    fm, body = _split_fm(text)
    kind = "episode" if _is_episode(rel) or _typed_episode(fm) else "note"
    if rel.endswith(FOLDER_SUFFIX) and kind == "episode":
        # A folder note typed as an episode: its folder record is kept, so refresh does not read
        # it again, but under a kind search never selects and with no text. Its episode record is the hit.
        con.execute("INSERT INTO docs(path, kind, mtime_ns, size, day, session, cites, weight, title)"
                    " VALUES(?,?,?,?,?,?,?,?,?)", (rel, WITHHELD_KIND, mtime_ns, size, "", "", "", 1.0, md.stem))
        return
    if rel.endswith(FOLDER_SUFFIX):
        kind = "folder"
        abstract, folder_map = vo._folder_note_parts(text)
        body = f"{abstract}\n\n{folder_map}".strip()
    dm = _FM_DATE_RE.search(fm)
    day = dm.group(1) if dm else ""
    sm = _FM_SESSION_RE.search(fm)
    session = sm.group(1) if sm else ""
    ended = kind != "episode" and vo._has_ended(_note_path(rel), fm)
    weight = _note_weight(rel, text) if kind == "note" else vo._STATUS_FADE if ended else 1.0
    cites = _cites(text, session) if kind == "note" else ""
    title = md.stem
    held = vo._note_day(fm, mtime_ns / 1e9).isoformat()
    replaces = "\n".join(vo._replaces(text)) if kind == "note" else ""
    con.execute("INSERT INTO docs(path, kind, mtime_ns, size, day, session, cites, weight, title, ended, held, replaces)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (rel, kind, mtime_ns, size, day, session, cites, weight, title, ended, held, replaces))
    pieces = chunk_text(body) or [""]
    for i, c in enumerate(pieces):
        head = f"{title} {unspaced_text.index_words(title)}".strip() if i == 0 else ""
        rowid = con.execute("INSERT INTO chunks(path, ord, title, body, unspaced) VALUES(?,?,?,?,?)",
                            (rel, i, head, c, unspaced_text.index_words(c))).lastrowid
        con.execute("INSERT INTO chunkmap(chunk, path) VALUES(?,?)", (rowid, rel))


def doc_count(vault: Path, kind: Optional[str] = None) -> int:
    con = _connect(vault)
    try:
        if kind:
            return con.execute("SELECT count(*) FROM docs WHERE kind=?", (kind,)).fetchone()[0]
        return con.execute("SELECT count(*) FROM docs").fetchone()[0]
    finally:
        con.close()


# ---- date words -----------------------------------------------------------------------------------

_ISO_DAY_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MD_RE = re.compile(r"(?<![\d-])(\d{1,2})[-/](\d{1,2})(?![\d-])")


def date_words(query: str, today: Optional[date] = None) -> Set[str]:
    """Days a query names: today, yesterday, YYYY-MM-DD, or MM-DD / MM/DD (the most recent such day)."""
    today = today or date.today()
    q = query.lower()
    out: Set[str] = set()
    if re.search(r"\btoday\b", q):
        out.add(today.isoformat())
    if re.search(r"\byesterday\b", q):
        out.add((today - timedelta(days=1)).isoformat())
    for y, m, d in _ISO_DAY_RE.findall(q):
        try:
            out.add(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            pass
    rest = _ISO_DAY_RE.sub(" ", q)
    for m, d in _MD_RE.findall(rest):
        try:
            cand = date(today.year, int(m), int(d))
        except ValueError:
            continue
        if cand > today:
            try:
                cand = date(today.year - 1, int(m), int(d))
            except ValueError:
                continue
        out.add(cand.isoformat())
    return out


# ---- search ---------------------------------------------------------------------------------------

def _fts_query(terms: List[str]) -> str:
    """Any of the terms. One from text without spaces is asked for by its token, as a prefix (unspaced_text)."""
    return " OR ".join(f'"{unspaced_text.index_token(t)}" *' if unspaced_text.CHAR_RE.match(t)
                       else '"' + t.replace('"', '""') + '"' for t in terms)


def _lex_rows(con, fts: str, n: int) -> list:
    """The n best-scoring chunks for an FTS query: (rowid, path, ord, bm25, body), best first (ties by rowid).
    Rowids are ranked first and only the kept rows are joined to their text: sorting every
    match with its text read about 30 MB in a fresh process and took about 270 ms on a home-sized vault with
    600 episodes, against about 45 ms this way."""
    return con.execute(
        "SELECT c.rowid, c.path, c.ord, t.s, c.body FROM (SELECT rowid AS r, bm25(chunks, 0.0, 0.0, 5.0, 1.0, 1.0) AS s"
        " FROM chunks WHERE chunks MATCH ? ORDER BY s, rowid LIMIT ?) t JOIN chunks c ON c.rowid = t.r"
        " ORDER BY t.s, t.r", (fts, n)).fetchall()


def episode_slots() -> int:
    try:
        return max(0, int(meridian_env.env_value("MERIDIAN_MEM_EPISODE_SLOTS") or EPISODE_SLOTS))
    except ValueError:
        return EPISODE_SLOTS


def search(vault: Path, query: str, *, limit: int = 6, semantic: Optional[bool] = None,
           stats: Optional[Dict[str, Any]] = None, episodes: bool = True,
           tasks_last: Optional[bool] = None, scope: Optional[List[str]] = None,
           tags: Optional[List[str]] = None, notes_below: int = 0) -> List[Dict[str, Any]]:
    """Ranked hits: dicts with path, title, snippet, passage, kind (note|folder|episode), date, session,
    cites. `scope` and `tags` are vault_ops.search's; a bad entry raises ValueError.

    notes_below (recall's notes first): after the top `limit`, up to this many more hits that are not
    episodes, in rank order: the ones episodes pushed out of the top. The pool the rerank sees grows by no
    more than the number of episodes in it, so a vault without episodes ranks exactly as it would without
    this argument."""
    vault = Path(vault)
    keep = vo._hit_filter(vault, scope, tags)
    terms = vo.search_terms(query)
    if not terms:
        return []
    limit = max(1, min(int(limit), 20))
    con = _connect(vault)
    try:
        if meridian_env.env_value("MERIDIAN_MEM_INDEX_REFRESH", "1") != "0":
            refresh(vault, con)
        kinds = ("note", "folder", "episode") if episodes else ("note", "folder")
        docs = {r[0]: {"path": r[0], "kind": r[1], "date": r[2], "session": r[3], "cites": r[4].split() if r[4] else [],
                       "weight": r[5], "title": r[6], "ended": bool(r[7]), "held": r[8]}
                for r in con.execute(
                    f"SELECT path, kind, day, session, cites, weight, title, ended, held FROM docs WHERE kind IN ({','.join('?' * len(kinds))})", kinds)}
        if not docs:
            return []
        # path -> [(score, rowid, ord, body)], best first
        lex_chunks: Dict[str, List[tuple]] = {}
        rows = _lex_rows(con, _fts_query(terms), _FTS_CANDIDATES * 4)
        for rowid, path, ord_, s, body in rows:
            if path in docs:
                lex_chunks.setdefault(path, []).append((-s, rowid, int(ord_), body))
        days = date_words(query)
        replaced = {name for (names,) in con.execute("SELECT replaces FROM docs WHERE replaces <> ''") for name in names.split("\n")}
        wants_now = vo._wants_now(query)

        def standing(p: str) -> float:
            d = docs[p]
            held = date.fromisoformat(d["held"]) if wants_now or d["kind"] != "episode" else None
            return vo._standing(_note_path(p), d["ended"], replaced, held, wants_now)

        lex: Dict[str, float] = {}
        for path, chunks in lex_chunks.items():
            chunks.sort(key=lambda c: c[0], reverse=True)
            d = docs[path]
            score = chunks[0][0] + 0.2 * sum(c[0] for c in chunks[1:3])
            score *= d["weight"]
            if d["kind"] == "episode":
                score *= EPISODE_WEIGHT
            if days and d["date"] in days:
                score *= DATE_BOOST
            lex[path] = score * standing(path)
        # Equal scores: newer first (age is a tie-break only).
        ranked = sorted(lex, key=lambda p: (lex[p], docs[p]["date"] or ""), reverse=True)
        scores: Dict[str, float] = dict(lex)

        vec_best: Dict[str, int] = {}
        fused = None
        if semantic is not False:
            try:
                import meridian_embed
                fused_scores: Dict[str, float] = {}
                fused = meridian_embed.fuse(con, vault, query, ranked, docs, "", days,
                                           depth=max(50, limit * 5), semantic=semantic,
                                           vec_best=vec_best, scores_out=fused_scores)
            except ImportError:
                fused = None
        if fused is not None:
            # The vector side hardly feels a weight, so what has ended and how things stand count on the fused score.
            scores = {p: s * standing(p) * (vo._STATUS_FADE if docs[p]["ended"] else 1.0) for p, s in fused_scores.items()}
            ranked = sorted(fused, key=scores.__getitem__, reverse=True)
        if keep is not None:
            ranked = [p for p in ranked if keep(_note_path(p))]
        ranked = _once_per_note(ranked)

        if stats is not None:
            _fill_stats(con, stats, terms, docs, kinds)

        cand = ranked[: max(limit * 3, 20)]
        displaced = min(notes_below, sum(docs[p]["kind"] == "episode" for p in cand))
        if displaced:
            pooled = set(cand)
            cand += [p for p in ranked if p not in pooled and docs[p]["kind"] != "episode"][:displaced]
        passages = {p: _passage(con, p, lex_chunks.get(p, []), vec_best.get(p)) for p in cand}
        out = [dict(docs[p], snippet=vo._excerpt(passages[p][1], terms), passage=passages[p][1]) for p in cand]
        matched = _matched_terms(con, terms, {p: passages[p][0] for p in cand})
        out = evidence_tiebreak(out, scores, matched)
        if stats is not None:
            stats["pre_partition_ranking"] = [r["path"] for r in out[: vo._PRE_PARTITION_KEEP]]
            stats["pre_partition_top"] = out[0]["path"] if out else None
        if tasks_last is None:
            tasks_last = vo._SEARCH_TASKS_LAST and not vo._task_intent(query)
        if tasks_last:
            out = vo._tasks_last(out)
        ordered = out
        out = reserve_episode_slots(out, limit, episode_slots() if episodes else 0, strength=lex, floor=slot_floor())
        if notes_below > 0:
            kept = {h["path"] for h in out}
            out += [h for h in ordered if h["kind"] != "episode" and h["path"] not in kept][:notes_below]
        for r in out:
            for inner in ("weight", "ended", "held"):
                del r[inner]
            r["path"] = _note_path(r["path"])
        if stats is not None:
            _note_paths_in_stats(stats)
        return out
    finally:
        con.close()


def _once_per_note(ranked: List[str]) -> List[str]:
    """A folder note has two records, its note and its folder; only the better ranked one stays, so
    one file never takes two places in the results."""
    seen: Set[str] = set()
    out = []
    for key in ranked:
        path = _note_path(key)
        if path not in seen:
            seen.add(path)
            out.append(key)
    return out


def _note_paths_in_stats(stats: Dict[str, Any]) -> None:
    """Folder records reported by their folder note's path in what the recall gate reads."""
    ranking = stats.get("pre_partition_ranking")
    if isinstance(ranking, list):
        stats["pre_partition_ranking"] = [_note_path(p) for p in ranking]
    if isinstance(stats.get("pre_partition_top"), str):
        stats["pre_partition_top"] = _note_path(stats["pre_partition_top"])
    matched = stats.get("matched")
    if isinstance(matched, dict):
        merged: Dict[str, List[str]] = {}
        for key, terms in matched.items():
            have = merged.setdefault(_note_path(key), [])
            have.extend(t for t in terms if t not in have)
        stats["matched"] = merged


def _passage(con, path: str, lex: List[tuple], vec_rowid: Optional[int]) -> tuple:
    """(rowids, text) of a hit's passage: its best BM25 chunk, plus its best vector chunk or else its
    second BM25 chunk when that scores at least half the best. Document order, two chunks at most."""
    picked: List[tuple] = []  # (ord, rowid, body)
    if lex:
        picked.append((lex[0][2], lex[0][1], lex[0][3]))
    if vec_rowid is not None and all(r != vec_rowid for _, r, _ in picked):
        row = con.execute("SELECT ord, body FROM chunks WHERE rowid=?", (vec_rowid,)).fetchone()
        if row:
            picked.append((int(row[0]), vec_rowid, row[1]))
    if len(picked) < 2 and len(lex) > 1 and lex[1][0] >= 0.5 * lex[0][0]:
        picked.append((lex[1][2], lex[1][1], lex[1][3]))
    if not picked:
        row = con.execute("SELECT ord, rowid, body FROM chunks WHERE rowid IN (SELECT chunk FROM chunkmap WHERE path=?)"
                          " ORDER BY ord LIMIT 1", (path,)).fetchone()
        if row:
            picked.append((int(row[0]), row[1], row[2]))
    picked.sort()
    return [r for _, r, _ in picked], PASSAGE_SEP.join((b or "").strip() for _, _, b in picked)


def _matched_terms(con, terms: List[str], rowids: Dict[str, List[int]]) -> Dict[str, Set[str]]:
    """Query terms each hit's passage matches, by the index's own tokenizer (stems included)."""
    owner = {r: p for p, rs in rowids.items() for r in rs}
    out: Dict[str, Set[str]] = {p: set() for p in rowids}
    if not owner:
        return out
    ids = ",".join(str(int(r)) for r in owner)
    for t in terms:
        for (rid,) in con.execute(f"SELECT rowid FROM chunks WHERE chunks MATCH ? AND rowid IN ({ids})", (_fts_query([t]),)):
            out[owner[rid]].add(t)
    return out


def evidence_tiebreak(hits: List[Dict[str, Any]], scores: Dict[str, float],
                      matched: Dict[str, Set[str]]) -> List[Dict[str, Any]]:
    """A note moves to just above an episode ranked over it when it carries the same evidence (its passage
    matches every query term the episode's passage matches) and scores at least TIE_BAND of the episode.
    Nothing else moves."""
    out = list(hits)
    for _ in range(len(out) * len(out) + 1):
        moved = False
        for i, e in enumerate(out):
            if e.get("kind") != "episode":
                continue
            es = scores.get(e["path"], 0.0)
            em = matched.get(e["path"], set())
            for j in range(i + 1, len(out)):
                n = out[j]
                if (n.get("kind") == "note" and matched.get(n["path"], set()) >= em
                        and scores.get(n["path"], 0.0) >= TIE_BAND * es):
                    out.insert(i, out.pop(j))
                    moved = True
                    break
            if moved:
                break
        if not moved:
            break
    return out


def slot_floor() -> float:
    try:
        return max(0.0, float(meridian_env.env_value("MERIDIAN_MEM_SLOT_FLOOR") or SLOT_FLOOR))
    except ValueError:
        return SLOT_FLOOR


def reserve_episode_slots(hits: List[Dict[str, Any]], limit: int, slots: int,
                          strength: Optional[Dict[str, float]] = None, floor: float = 0.0) -> List[Dict[str, Any]]:
    """The top `limit`, with its last places given to the best episodes below it when it holds fewer
    than `slots` episodes. Never for a limit under 3. With `strength` (a keyword score per path), an episode
    qualifies only when it scores at least `floor` of the best score in the top `limit` (a passing
    mention deep in a long session must not displace a note about the subject)."""
    top = hits[:limit]
    if limit < 3 or slots <= 0:
        return top
    have = sum(1 for h in top if h.get("kind") == "episode")
    bar = 0.0
    if strength is not None and floor > 0:
        bar = floor * max((strength.get(h["path"], 0.0) for h in top), default=0.0)
    extra = [h for h in hits[limit:] if h.get("kind") == "episode"
             and (strength is None or floor <= 0 or strength.get(h["path"], 0.0) >= bar)][: max(0, slots - have)]
    if not extra:
        return top
    keep = list(top)
    for _ in extra:
        for k in range(len(keep) - 1, -1, -1):
            if keep[k].get("kind") != "episode":
                keep.pop(k)
                break
    return keep + extra


def _fill_stats(con, stats: Dict[str, Any], terms: List[str], docs: Dict[str, Any], kinds) -> None:
    """The fields the recall gate reads, as vault_ops.search fills them: N, idf per term, matched terms per path.
    A folder note counts once, as one document, though it has a note record and a folder record.
    note_N and note_idf are N and idf over everything but episodes: recall gates a note on those, so a
    backfill of episodes cannot lower a note's confidence."""
    paths = {_note_path(p) for p in docs}
    notes = {_note_path(p) for p, d in docs.items() if d["kind"] != "episode"}

    def idf(n: int, df: int) -> float:
        return math.log(1.0 + (n - df + 0.5) / (df + 0.5)) if vo._SEARCH_IDF else 1.0

    stats.update(N=len(paths), note_N=len(notes), idf={}, note_idf={}, matched={})
    for t in terms:
        hit_paths = {_note_path(r[0]) for r in con.execute(
            "SELECT DISTINCT path FROM chunkmap WHERE chunk IN (SELECT rowid FROM chunks WHERE chunks MATCH ?)",
            (_fts_query([t]),)) if r[0] in docs}
        stats["idf"][t] = idf(len(paths), len(hit_paths))
        stats["note_idf"][t] = idf(len(notes), len(hit_paths & notes))
        for p in hit_paths:
            stats["matched"].setdefault(p, []).append(t)
