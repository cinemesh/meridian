"""Walking the vault's folder tree for the MCP server: one folder's children, a shallow tree, and a
folder's overview from its folder note.

These calls only read. They see the same files search sees: no machine-owned or dot folder (the
shared rule, vault_scan.skips_folder), no template folder, no drawing, and never a folder reached
through a link.
An Episode root (Sources/Episodes, or the old top-level Episodes) is shown as a folder with a count;
no call ever names the files inside it or reads a folder note there, so a listing exposes no session.
A copy of an Episode elsewhere (a note whose frontmatter says `type: episode`) is left out, as search
leaves it out.

A folder note is `<F>/<F>.md`. Its `abstract:` field is the folder's summary, and the text under its
Map heading is the folder's map. Without one, the overview builds the map from the listing.
"""

from __future__ import annotations

import functools
import os
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import vault_ops as vo
import vault_scan  # vault_ops puts scripts/ on the path

MAX_DEPTH = 3
MAX_LIMIT = 1000


class _NavError(Exception):
    """A listing request that cannot be answered; reported as {"error": message}."""


def _answer(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (_NavError, vo._Refused, RuntimeError, ValueError) as exc:
            return {"error": str(exc)}
        except OSError as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}
    return wrapper


def _bounded(value: Any, default: int, high: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(1, min(n, high))


def _hidden(name: str) -> bool:
    return vault_scan.skips_folder(name) or name.lower().endswith("templates")


def _is_note_name(name: str) -> bool:
    low = name.lower()
    return low.endswith(".md") and not low.endswith(".excalidraw.md") and not name.startswith(".")


def _join(rel: str, name: str) -> str:
    return f"{rel}/{name}" if rel else name


def _folder(path: Any) -> Tuple[Path, str, Path]:
    """(vault, folder rel, folder path) for a request; "" is the vault itself."""
    vault = vo.resolve_vault()
    if path is None or (isinstance(path, str) and path.strip() in ("", ".")):
        return vault, "", vault
    rel = vo._clean_rel(path)
    if any(_hidden(part) for part in rel.split("/")):
        raise _NavError(f"{rel}: that folder is not listed")
    target = vault / rel
    real = vo._real_rel(vault, target)
    if real.casefold() != rel.casefold():
        raise _NavError(f"{rel}: the path passes through a link; give the folder's own path")
    if not target.is_dir():
        raise _NavError(f"{rel}: no such folder in the vault")
    return vault, real, target


def _in_episodes(rel: str) -> bool:
    return bool(rel) and vo._episode_rel(rel)


def _stray_episode(vault: Path, rel: str) -> bool:
    """A note outside the Episode roots whose own frontmatter says `type: episode`: search leaves it
    out wherever it sits, and so do listings."""
    doc = vo._head(vault, rel)
    return doc is not None and doc.type == "episode"


def _children(vault: Path, rel: str, folder: Path) -> Tuple[List[str], List[str]]:
    """(folder names, note file names) shown in a folder, each sorted by name, case ignored. Inside
    an Episode root every note is kept, for its count; elsewhere an Episode copy is left out."""
    folders, notes = [], []
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return [], []
    episodes = _in_episodes(rel)
    for entry in entries:
        try:
            if vo._is_dir_link(entry) and entry.is_dir():
                continue
            if entry.is_dir(follow_symlinks=False):
                if not _hidden(entry.name):
                    folders.append(entry.name)
            elif entry.is_file(follow_symlinks=False) and _is_note_name(entry.name):
                if episodes or not _stray_episode(vault, _join(rel, entry.name)):
                    notes.append(entry.name)
        except OSError:
            continue
    return sorted(folders, key=str.casefold), sorted(notes, key=str.casefold)


def _note_count(vault: Path, rel: str, folder: Path) -> int:
    """Notes under a folder at any depth, by the listing's rules."""
    total = 0
    pending = [(rel, folder)]
    while pending:
        here_rel, here = pending.pop()
        sub, notes = _children(vault, here_rel, here)
        total += len(notes)
        pending.extend((_join(here_rel, name), here / name) for name in sub)
    return total


def _folder_note(folder: Path, rel: str) -> Optional[str]:
    """The folder note's vault-relative path, when the folder has one. A folder in an Episode root
    has none: nothing inside Episodes is read out by name or text."""
    if not rel or _in_episodes(rel):
        return None
    name = rel.rsplit("/", 1)[-1]
    path = folder / f"{name}.md"
    if path.is_file() and not path.is_symlink():
        return f"{rel}/{name}.md"
    return None


def _folder_note_parts(vault: Path, note_rel: Optional[str]) -> Tuple[str, str]:
    if note_rel is None:
        return "", ""
    data = vo._read_bytes(vault / note_rel)
    if data is None:
        return "", ""
    return vo._folder_note_parts(data.decode("utf-8", errors="replace"))


def _note_summary(vault: Path, rel: str) -> str:
    doc = vo._head(vault, rel)
    return vo._fm_text(doc.fm, "summary") if doc is not None else ""


def _entries(vault: Path, rel: str, folder: Path) -> List[Dict[str, Any]]:
    folders, notes = _children(vault, rel, folder)
    out: List[Dict[str, Any]] = []
    for name in folders:
        child_rel = _join(rel, name)
        child = folder / name
        abstract, _ = _folder_note_parts(vault, _folder_note(child, child_rel))
        out.append({"name": name, "path": child_rel, "kind": "folder", "summary": abstract,
                    "notes": _note_count(vault, child_rel, child)})
    for name in notes:
        child_rel = _join(rel, name)
        out.append({"name": name[:-3], "path": child_rel, "kind": "note",
                    "summary": _note_summary(vault, child_rel)})
    return out


@_answer
def list_folder(path: str = "", limit: int = 200) -> Dict[str, Any]:
    """The direct children of a folder: folders first, then notes, each by name. Inside an Episode
    root, a count only."""
    vault, rel, folder = _folder(path)
    limit = _bounded(limit, 200, MAX_LIMIT)
    if _in_episodes(rel):
        return {"path": rel, "episodes": True, "count": _note_count(vault, rel, folder), "entries": [],
                "truncated": False}
    entries = _entries(vault, rel, folder)
    return {"path": rel, "count": len(entries), "entries": entries[:limit],
            "truncated": len(entries) > limit}


@_answer
def tree(path: str = "", depth: int = MAX_DEPTH, limit: int = 200) -> Dict[str, Any]:
    """Names and kinds under a folder, breadth first, at most MAX_DEPTH levels and `limit` nodes. An
    Episode root is one node with its count; it is not opened."""
    vault, rel, folder = _folder(path)
    depth = _bounded(depth, MAX_DEPTH, MAX_DEPTH)
    limit = _bounded(limit, 200, MAX_LIMIT)
    if _in_episodes(rel):
        return {"path": rel, "depth": depth, "episodes": True, "count": _note_count(vault, rel, folder),
                "nodes": [], "truncated": False}
    nodes: List[Dict[str, Any]] = []
    queue = deque([(rel, folder, 1)])
    while queue:
        here_rel, here, level = queue.popleft()
        folders, notes = _children(vault, here_rel, here)
        batch = [(name, "folder") for name in folders] + [(name, "note") for name in notes]
        for name, kind in batch:
            if len(nodes) >= limit:
                return {"path": rel, "depth": depth, "nodes": nodes, "truncated": True}
            child_rel = _join(here_rel, name)
            node: Dict[str, Any] = {"name": name if kind == "folder" else name[:-3], "path": child_rel,
                                    "kind": kind, "depth": level}
            if kind == "folder" and _in_episodes(child_rel):
                node["notes"] = _note_count(vault, child_rel, here / name)
            elif kind == "folder" and level < depth:
                queue.append((child_rel, here / name, level + 1))
            nodes.append(node)
    return {"path": rel, "depth": depth, "nodes": nodes, "truncated": False}


def _map_line(entry: Dict[str, Any]) -> str:
    if entry["kind"] == "folder":
        line = f"- {entry['name']}/ ({entry['notes']} notes)"
    else:
        line = f"- [[{entry['path'][:-3]}|{entry['name']}]]"
    return f"{line}: {entry['summary']}" if entry.get("summary") else line


@_answer
def overview(path: str) -> Dict[str, Any]:
    """{path, folder_note, abstract, map} from the folder note; without one, abstract is "" and the
    map lists the children as list_folder gives them. Inside an Episode root no map is built."""
    vault, rel, folder = _folder(path)
    note_rel = _folder_note(folder, rel)
    abstract, folder_map = _folder_note_parts(vault, note_rel)
    out: Dict[str, Any] = {"path": rel, "folder_note": note_rel, "abstract": abstract, "map": folder_map,
                           "generated": False}
    if _in_episodes(rel):
        out.update(map="", episodes=True, count=_note_count(vault, rel, folder))
        return out
    if note_rel is None:
        entries = _entries(vault, rel, folder)
        out.update(map="\n".join(_map_line(e) for e in entries[:MAX_LIMIT]), generated=True,
                   truncated=len(entries) > MAX_LIMIT)
    return out
