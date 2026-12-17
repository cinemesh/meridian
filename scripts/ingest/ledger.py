"""The ingest ledger, with part lists.

One JSON-lines file per domain, `.claude-runs/ingest/<domain>.jsonl`, gitignored with
the rest of `.claude-runs/`. Code writes it; the fold cannot (fold.py snapshots it and
undoes any change). One writer at a time: callers hold the vault pass lock.

For each source the ledger holds the source's content hash and passage count and its
part list: `(part path, part-hash, first ^pN, last ^pN)` in outline order. A flat
source (a video, a short page) is one part, `source.md`, whose part-hash is the
content hash. On top of that it records which parts are extracted and whether the
source is folded, so a run killed after extract 2 of 5 resumes at 3, and a re-fetch
that changed one part leaves only that part pending.

Records (one per line, ASCII JSON, no timestamps so a rebuild can match):
  {"k":"source",  "source", "content-hash", "passages", "parts":[...]}
  {"k":"extract", "source", "part", "part-hash"}      part extracted at that hash
  {"k":"fold",    "source", "content-hash"}           folded at that hash
  {"k":"refetch", "source"}                           scope failure: re-fetch it
A re-register keeps old extract and fold records; they count only while their hash
equals the part's (or the source's) current hash.

A killed write leaves a torn last line. It is dropped on the next append. A bad line
anywhere else is an error.

`rebuild` recomputes the ledger from `Sources/Library/<domain>/` (hashes and `^pN`
ids read from the files), the extract files in `.claude-runs/ingest/<domain>/extracts/
<source>/` (named by `extract_name`, the interface for extract.py), and `log.md`'s
`library | <domain> | <source> |` lines (a logged source is taken as folded at the
hashes now on disk). It keeps an existing ledger's still-valid extract, fold and
refetch records. Nothing under `Sources/` is written.

Write safety follows guard.py's contract for a file that is not immutable: the ledger
path is validated, every existing folder on the way must resolve inside the vault with
no link, and the file is re-checked after it is written. Full rewrites go to an
exclusively created temp file and are moved into place. Imports nothing from
vault_ops.py or server.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from scripts.ingest.guard import _DOMAIN_RE, CLAUDE_RUNS, GuardError, _verify_under
from scripts.vault_layout import LOG_FILE, SOURCES_LIBRARY

VERSION = 1
INGEST_DIR = "ingest"

_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SOURCE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?$")
_SLUG = r"\d{2}-[A-Za-z0-9_-]+"
_PART_RE = re.compile(rf"^(?:source|{_SLUG}|{_SLUG}/{_SLUG})\.md$")
_PASSAGE_RE = re.compile(r"\^p(\d+)\s*$")
_LOG_RE = re.compile(r"^## \[[^\]]*\] library \| ([^|]+?) \| ([^|]+?) \| \+\d+ pages")


class LedgerError(ValueError):
    """A ledger operation was refused or the ledger is unreadable."""


# --- paths --------------------------------------------------------------------

def _check_domain(domain: str) -> None:
    if (not isinstance(domain, str) or not _DOMAIN_RE.match(domain)
            or domain != domain.strip()):
        raise LedgerError(f"bad domain name {domain!r}")


def _check_source(source: str) -> None:
    if not isinstance(source, str) or not _SOURCE_RE.match(source) or ".." in source:
        raise LedgerError(f"bad source name {source!r}")


def _root(vault) -> Path:
    return Path(vault).resolve()


def ledger_path(vault, domain: str) -> Path:
    """The ledger file for a domain. Creates nothing."""
    _check_domain(domain)
    return _root(vault) / CLAUDE_RUNS / INGEST_DIR / f"{domain}.jsonl"


def _verify(root: Path, path: Path) -> None:
    try:
        _verify_under(root, path)
    except GuardError as exc:
        raise LedgerError(f"ledger path passes through a link or leaves the vault: {exc}") from None


def _prepare(vault, domain: str) -> Path:
    """Return the ledger path with its folder made, after checking the folders on the way."""
    root = _root(vault)
    path = ledger_path(root, domain)
    anc = path.parent
    while not anc.exists() and anc != root:
        anc = anc.parent
    _verify(root, anc)
    missing = []
    d = path.parent
    while d != anc:
        missing.append(d)
        d = d.parent
    for d in reversed(missing):
        d.mkdir(exist_ok=True)
    _verify(root, path.parent)
    return path


# --- validation ---------------------------------------------------------------

def _check_hash(value, what: str) -> None:
    if not isinstance(value, str) or not _HASH_RE.match(value):
        raise LedgerError(f"bad {what} hash {value!r}")


def _clean_parts(parts, passages) -> list[dict]:
    if not parts:
        raise LedgerError("a source needs at least one part")
    out, seen = [], set()
    for p in parts:
        path, ph = p.get("path"), p.get("part-hash")
        first, last = p.get("first"), p.get("last")
        if not isinstance(path, str) or not _PART_RE.match(path):
            raise LedgerError(f"bad part path {path!r}")
        if path in seen:
            raise LedgerError(f"duplicate part {path!r}")
        seen.add(path)
        _check_hash(ph, "part")
        if not (isinstance(first, int) and isinstance(last, int)) or isinstance(first, bool):
            raise LedgerError(f"part {path}: first and last must be integers")
        if first > last:
            raise LedgerError(f"part {path}: first <= last required")
        out.append({"path": path, "part-hash": ph, "first": first, "last": last})
    if out[0]["first"] != 1:
        raise LedgerError("passages must start at 1")
    for a, b in zip(out, out[1:]):
        if b["first"] != a["last"] + 1:
            raise LedgerError(
                f"passages must be contiguous across parts: {a['path']} ends at "
                f"^p{a['last']}, {b['path']} starts at ^p{b['first']}")
    if out[-1]["last"] != passages:
        raise LedgerError(f"passages is {passages} but the parts end at ^p{out[-1]['last']}")
    return out


# --- file reading and writing ---------------------------------------------------

def _read_raw(vault, domain: str) -> dict:
    """Replay the file into the raw state {source: {...}}."""
    path = ledger_path(vault, domain)
    if not path.exists():
        return {}
    data = path.read_bytes()
    lines = data.split(b"\n")
    lines = lines[:-1]  # the text after the last newline is torn, even if it parses (as _append)
    state: dict = {}
    for i, raw in enumerate(lines, 1):
        try:
            rec = json.loads(raw.decode("utf-8"))
            if not isinstance(rec, dict):
                raise ValueError("not an object")
        except ValueError:
            raise LedgerError(f"{path.name}: unreadable record at line {i}") from None
        _apply(state, rec)
    return state


def _apply(state: dict, rec: dict) -> None:
    kind, src = rec.get("k"), rec.get("source")
    if kind == "source":
        old = state.get(src, {})
        state[src] = {"hash": rec["content-hash"], "passages": rec["passages"],
                      "parts": rec["parts"], "ex": dict(old.get("ex", {})),
                      "fold": old.get("fold"), "refetch": False}
    elif src in state:
        if kind == "extract":
            state[src]["ex"][rec["part"]] = rec["part-hash"]
        elif kind == "fold":
            state[src]["fold"] = rec["content-hash"]
        elif kind == "refetch":
            state[src]["refetch"] = True


def _extracted(ent: dict, part: dict) -> bool:
    return ent["ex"].get(part["path"]) == part["part-hash"]


def _records(state: dict) -> list[dict]:
    """The canonical record list for a state: what compaction and rebuild write."""
    out = []
    for src in sorted(state):
        ent = state[src]
        out.append({"v": VERSION, "k": "source", "source": src, "content-hash": ent["hash"],
                    "passages": ent["passages"], "parts": ent["parts"]})
        for p in ent["parts"]:
            if _extracted(ent, p):
                out.append({"v": VERSION, "k": "extract", "source": src, "part": p["path"],
                            "part-hash": p["part-hash"]})
        if ent["fold"] == ent["hash"]:
            out.append({"v": VERSION, "k": "fold", "source": src, "content-hash": ent["hash"]})
        if ent["refetch"]:
            out.append({"v": VERSION, "k": "refetch", "source": src})
    return out


def _line(rec: dict) -> bytes:
    return (json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            + "\n").encode("ascii")


def _append(vault, domain: str, rec: dict) -> None:
    path = _prepare(vault, domain)
    if path.exists():
        data = path.read_bytes()
        if data and not data.endswith(b"\n"):  # drop a torn last line
            keep = data.rfind(b"\n") + 1
            with path.open("r+b") as fh:
                fh.truncate(keep)
    with path.open("ab") as fh:
        fh.write(_line({"v": VERSION, **rec}))
        fh.flush()
        os.fsync(fh.fileno())
    _verify(_root(vault), path)


def _write_all(vault, domain: str, state: dict) -> None:
    path = _prepare(vault, domain)
    root = _root(vault)
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    with tmp.open("xb") as fh:
        for rec in _records(state):
            fh.write(_line(rec))
        fh.flush()
        os.fsync(fh.fileno())
    try:
        _verify(root, tmp)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _verify(root, path)


# --- public API ----------------------------------------------------------------

def load(vault, domain: str) -> dict:
    """The ledger's state: {source: {content-hash, passages, parts, folded, refetch}}.

    Each part is {path, part-hash, first, last, extracted}.
    """
    out = {}
    for src, ent in _read_raw(vault, domain).items():
        out[src] = {
            "content-hash": ent["hash"],
            "passages": ent["passages"],
            "parts": [{**p, "extracted": _extracted(ent, p)} for p in ent["parts"]],
            "folded": ent["fold"] == ent["hash"],
            "refetch": ent["refetch"],
        }
    return out


def register_source(vault, domain: str, source: str, content_hash: str, parts, passages: int):
    """Record a fetched source and its part list (in outline order).

    The same source again, unchanged, adds nothing. A changed part leaves its old
    extract record behind; it no longer counts, so only that part is pending.
    """
    _check_domain(domain)
    _check_source(source)
    _check_hash(content_hash, "content")
    clean = _clean_parts(list(parts), passages)
    cur = _read_raw(vault, domain).get(source)
    if (cur and not cur["refetch"] and cur["hash"] == content_hash
            and cur["parts"] == clean and cur["passages"] == passages):
        return
    _append(vault, domain, {"k": "source", "source": source, "content-hash": content_hash,
                            "passages": passages, "parts": clean})


def _need(vault, domain: str, source: str) -> dict:
    _check_domain(domain)
    ent = _read_raw(vault, domain).get(source)
    if ent is None:
        raise LedgerError(f"unknown source {source!r}")
    return ent


def record_extract(vault, domain: str, source: str, part_path: str, part_hash: str) -> None:
    ent = _need(vault, domain, source)
    part = next((p for p in ent["parts"] if p["path"] == part_path), None)
    if part is None:
        raise LedgerError(f"unknown part {part_path!r} in {source!r}")
    if part["part-hash"] != part_hash:
        raise LedgerError(f"part-hash for {part_path} is not the registered one")
    if ent["ex"].get(part_path) == part_hash:
        return
    _append(vault, domain, {"k": "extract", "source": source, "part": part_path,
                            "part-hash": part_hash})


def record_fold(vault, domain: str, source: str, content_hash: str) -> None:
    ent = _need(vault, domain, source)
    if ent["hash"] != content_hash:
        raise LedgerError(f"content-hash for {source!r} is not the registered one")
    left = [p["path"] for p in ent["parts"] if not _extracted(ent, p)]
    if left:
        raise LedgerError(f"{source!r} has parts pending extract: {', '.join(left)}")
    if ent["fold"] == content_hash:
        return
    _append(vault, domain, {"k": "fold", "source": source, "content-hash": content_hash})


def mark_refetch(vault, domain: str, source: str) -> None:
    """The fold failed its scope check; the raw copy must be fetched again."""
    ent = _need(vault, domain, source)
    if not ent["refetch"]:
        _append(vault, domain, {"k": "refetch", "source": source})


def pending_parts(vault, domain: str, source: str) -> list[dict]:
    """Parts still to extract, in outline order. None while a re-fetch is pending."""
    ent = _need(vault, domain, source)
    if ent["refetch"]:
        return []
    return [{**p, "extracted": False} for p in ent["parts"] if not _extracted(ent, p)]


def compact(vault, domain: str) -> None:
    """Rewrite the ledger in canonical form (drops stale records)."""
    _write_all(vault, domain, _read_raw(vault, domain))


def extract_name(part_path: str, part_hash: str) -> str:
    """File name of a part's extract inside .claude-runs/ingest/<domain>/extracts/<source>/."""
    _check_hash(part_hash, "part")
    return f"{part_path[:-3].replace('/', '__')}.{part_hash[7:19]}.md"


# --- rebuild -------------------------------------------------------------------

def _frontmatter(text: str) -> dict:
    lines = text.lstrip("﻿").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    out = {}
    for ln in lines[1:]:
        if ln.strip() == "---":
            break
        key, sep, val = ln.partition(":")
        if sep:
            out[key.strip()] = val.strip().strip("\"'")
    return out


def _ids(text: str) -> list[int]:
    ids = []
    for ln in text.splitlines():
        m = _PASSAGE_RE.search(ln)
        if m:
            ids.append(int(m.group(1)))
    return ids


def _part_span(ids: list[int], what: str) -> tuple[int, int]:
    if not ids:
        raise LedgerError(f"{what}: no ^pN passage ids")
    first, last = min(ids), max(ids)
    if sorted(ids) != list(range(first, last + 1)):
        raise LedgerError(f"{what}: passage ids are not one unbroken run")
    return first, last


def _outline(text: str) -> str:
    """The ## Outline section of a tree source.md, where its part files are named.

    Elsewhere source.md holds source text (a flat source's passages, a title), which may hold
    wikilinks or an ## Outline heading of its own; _read_source reads this only for a tree.
    """
    m = re.search(r"(?m)^## Outline[ \t]*$", text)
    if not m:
        return ""
    end = re.search(r"(?m)^#{1,2} ", text[m.end() :])
    return text[m.end() : m.end() + end.start()] if end else text[m.end() :]


def _read_source(src_dir: Path, domain: str, source: str) -> dict:
    """Parts and hashes of one library source, read from its files."""
    text = (src_dir / "source.md").read_text(encoding="utf-8")
    fm = _frontmatter(text)
    chash = fm.get("content-hash", "")
    _check_hash(chash, "content")
    prefix = re.escape(f"{SOURCES_LIBRARY}/{domain}/{source}/")
    links = []
    tree = "parts" in fm  # fetch writes parts: N for a chapter tree only
    outline = _outline(text) if tree else ""
    for m in re.finditer(rf"\[\[{prefix}([^\]#|]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]", outline):
        rel = m.group(1)
        rel = rel if rel.endswith(".md") else rel + ".md"
        if rel not in links:
            links.append(rel)
    if tree and fm["parts"] != str(len(links)):
        raise LedgerError(
            f"{source}: source.md says {fm['parts']} parts, its outline links {len(links)}"
        )
    parts = []
    if not links:
        first, last = _part_span(_ids(text), f"{source}/source.md")
        parts.append({"path": "source.md", "part-hash": chash, "first": first, "last": last})
        total = last
    else:
        total = 0
        for rel in links:
            f = src_dir / rel
            if not _PART_RE.match(rel) or not f.is_file():
                raise LedgerError(f"{source}: missing part file {rel}")
            ptext = f.read_text(encoding="utf-8")
            phash = _frontmatter(ptext).get("part-hash", "")
            _check_hash(phash, f"part {rel}")
            first, last = _part_span(_ids(ptext), f"{source}/{rel}")
            parts.append({"path": rel, "part-hash": phash, "first": first, "last": last})
            total = last
    if "passages" in fm and fm["passages"] != str(total):
        raise LedgerError(f"{source}: source.md says {fm['passages']} passages, parts end at {total}")
    return {"hash": chash, "passages": total, "parts": _clean_parts(parts, total)}


def _logged(vault, domain: str) -> set[str]:
    log = _root(vault) / LOG_FILE
    if not log.is_file():
        return set()
    done = set()
    for ln in log.read_text(encoding="utf-8").splitlines():
        m = _LOG_RE.match(ln)
        if m and m.group(1) == domain:
            done.add(m.group(2))
    return done


def rebuild(vault, domain: str) -> dict:
    """Recompute the ledger from the library, extract files and log.md; return a report."""
    _check_domain(domain)
    root = _root(vault)
    problems: list[str] = []
    try:
        old = _read_raw(root, domain)
    except LedgerError as exc:
        old = {}
        problems.append(f"old ledger ignored: {exc}")
    lib = root.joinpath(*SOURCES_LIBRARY.split("/"), domain)
    logged = _logged(root, domain)
    state: dict = {}
    dirs = sorted(d for d in lib.iterdir() if d.is_dir()) if lib.is_dir() else []
    for d in dirs:
        source = d.name
        if not (d / "source.md").is_file():
            continue
        try:
            _check_source(source)
            ent = _read_source(d, domain, source)
        except (LedgerError, OSError, UnicodeDecodeError) as exc:
            problems.append(f"{source}: {exc}")
            continue
        prev = old.get(source)
        ent.update(ex={}, fold=None, refetch=False)
        if prev:
            ent["refetch"] = prev["refetch"]
            ent["ex"] = {p["path"]: p["part-hash"] for p in ent["parts"] if _extracted(prev, p)}
            if prev["fold"] == ent["hash"]:
                ent["fold"] = ent["hash"]
        exdir = root / CLAUDE_RUNS / INGEST_DIR / domain / "extracts" / source
        for p in ent["parts"]:
            if (exdir / extract_name(p["path"], p["part-hash"])).is_file():
                ent["ex"][p["path"]] = p["part-hash"]
        if source in logged and (not prev or prev["hash"] == ent["hash"]):
            ent["fold"] = ent["hash"]
            ent["ex"] = {p["path"]: p["part-hash"] for p in ent["parts"]}
        state[source] = ent
    _write_all(root, domain, state)
    return {"sources": len(state), "problems": problems}


# --- command line ----------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ledger", description="The ingest ledger.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("rebuild", "show", "compact", "pending"):
        sp = sub.add_parser(name)
        sp.add_argument("--vault", required=True)
        sp.add_argument("--domain", required=True)
        if name == "pending":
            sp.add_argument("--source", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "rebuild":
            res = rebuild(args.vault, args.domain)
            print(json.dumps(res))
            return 1 if res["problems"] else 0
        if args.cmd == "show":
            print(json.dumps(load(args.vault, args.domain), indent=2, sort_keys=True))
        elif args.cmd == "compact":
            compact(args.vault, args.domain)
        else:
            for p in pending_parts(args.vault, args.domain, args.source):
                print(p["path"])
    except LedgerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
