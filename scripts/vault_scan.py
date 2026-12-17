"""Shared pieces for the scripts that walk a vault: what to skip, how to split
frontmatter, the user's own exclusions, and which room each note type belongs in.

Standard library only, so any scanner can import it without the MCP extras.
"""

from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path

import vault_layout

# Folders no tool reads or writes, at any depth. One rule covers the tools' own folders (Git, Obsidian, every
# coding agent, Meridian's run logs): their names start with a dot, see skips_folder. Listed here are the rest:
# what a Python or Node program leaves beside its code, what a clean-up set aside and what an export wrote.
# Compare case-folded.
BASE_EXCLUDE_DIRS = frozenset(("venv", "__pycache__", "node_modules", "_trash", "_export"))

USER_CONFIG = ".vault-config.json"

# Notes whose outgoing links are never checked: the health report lists the
# problems it found, so reading its own links back would hide them next run.
DEFAULT_LINK_SCAN_EXCLUDES = ("* - Vault Health.md",)

# The room each `type:` belongs in. Values are keys of
# vault_layout.LAYOUT; a tuple means the type is at home in each of them.
# A type missing here is not checked.
TYPE_ROOMS = {
    "project": "projects",
    "idea": "projects",
    "person": "knowledge",
    "entity": "knowledge",
    "knowledge": "knowledge",
    "research": "knowledge",
    "adr": "knowledge",
    "hub": "knowledge",
    "topic": "knowledge",
    "skill": "knowledge",
    "daily": "journal",
    "dev-log": "journal",
    "meeting": "journal",
    "review": "journal",
    "health": "journal",
    "folder": ("projects", "knowledge", "journal"),
    "task": ("tasks_human", "tasks_archive"),
    "generated": "tasks",
    "deposit": "sources_inbox",
    "inbox": "sources_inbox",
    "extract": "sources_inbox",
    "session": "sources_sessions",
    "episode": "sources_episodes",
    "source": "sources_library",
    "source-part": "sources_library",
    "archived": "archive",
}


def fold(name: str) -> str:
    return name.casefold()


def is_hidden(name: str) -> bool:
    """Dot names, AppleDouble `._x` files included."""
    return name.startswith(".")


def skips_folder(name: str) -> bool:
    """True for a folder no tool reads or writes: a dot name, or one of BASE_EXCLUDE_DIRS."""
    return is_hidden(name) or fold(name) in BASE_EXCLUDE_DIRS


def split_frontmatter(text: str):
    """Return (frontmatter, body). Frontmatter is the text between an opening
    `---` on the first line and the next `---` or `...` line, or None when the
    note has no closed block (the body is then the whole text)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip() != "---":
        return None, text
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return "".join(lines[1:i]), "".join(lines[i + 1 :])
    return None, text


def frontmatter_state(text: str) -> str:
    """'ok', 'missing' (no opening fence) or 'unclosed'."""
    if text.startswith("\ufeff"):
        text = text[1:]
    first = text.split("\n", 1)[0].rstrip()
    if first != "---":
        return "missing"
    fm, _ = split_frontmatter(text)
    return "ok" if fm is not None else "unclosed"


def _unquote(value: str) -> str:
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    return v


def _inline_list(value: str) -> list[str]:
    inner = value.strip()[1:-1]
    return [_unquote(x) for x in inner.split(",") if x.strip()]


def parse_frontmatter(fm: str | None) -> dict:
    """A small reader for the keys the scanners use: scalars, `[a, b]` lists
    and `- item` lists. Anything it cannot read is left out, never raised."""
    out: dict = {}
    if not fm:
        return out
    key = None
    for raw in fm.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        stripped = raw.strip()
        if raw[0] in " \t" or stripped.startswith("- "):
            if key is not None and stripped.startswith("-"):
                item = _unquote(stripped[1:])
                if isinstance(out.get(key), list):
                    out[key].append(item)
                elif out.get(key) in (None, ""):
                    out[key] = [item]
            continue
        if ":" not in stripped:
            key = None
            continue
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            out[key] = _inline_list(value)
        else:
            out[key] = _unquote(value)
    return out


def as_list(value) -> list[str]:
    """A key that may be a list or a comma-separated scalar."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def load_user_config(vault) -> dict:
    """The vault owner's exclusions from `.vault-config.json`. A missing file,
    bad JSON or a wrong shape gives empty lists."""
    empty = {"exclude-dirs": [], "exclude-paths": [], "exclude-link-scan": []}
    try:
        data = json.loads((Path(vault) / USER_CONFIG).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return empty
    if not isinstance(data, dict):
        return empty
    out = {}
    for key in empty:
        val = data.get(key, [])
        out[key] = [v for v in val if isinstance(v, str) and v.strip()] if isinstance(val, list) else []
    return out


def path_under(rel: str, prefix: str) -> bool:
    """Case-folded: `rel` is `prefix` itself or inside it, by whole segments."""
    r = fold(rel.replace("\\", "/").strip("/"))
    p = fold(prefix.replace("\\", "/").strip("/"))
    return bool(p) and (r == p or r.startswith(p + "/"))


def matches_glob(rel: str, patterns) -> bool:
    r = fold(rel)
    return any(fnmatch.fnmatchcase(r, fold(p)) for p in patterns)


def room_of(key: str) -> str:
    return vault_layout.LAYOUT[key]


def walk(vault, excludes, exclude_paths=()):
    """Yield (relative dir, file names, sub-dir names) for each folder the
    scan enters, skipping excluded and dot folders. Directory links are
    followed once each, so a loop ends and a dangling link is passed by."""
    root = Path(vault)
    excludes = {fold(e) for e in excludes}
    seen = set()
    stack = [""]
    while stack:
        rel = stack.pop()
        here = root / rel if rel else root
        try:
            real = os.path.realpath(here)
        except (OSError, ValueError):
            continue
        if real in seen:
            continue
        seen.add(real)
        files, dirs = [], []
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if is_hidden(name):
                continue
            child = f"{rel}/{name}" if rel else name
            try:
                if entry.is_dir():
                    if fold(name) in excludes:
                        continue
                    if any(path_under(child, p) for p in exclude_paths):
                        continue
                    dirs.append(name)
                elif entry.is_file():
                    if any(path_under(child, p) for p in exclude_paths):
                        continue
                    files.append(name)
            except OSError:
                continue
        yield rel, sorted(files), sorted(dirs)
        stack.extend(f"{rel}/{d}" if rel else d for d in reversed(sorted(dirs)))


def read_note(path) -> str:
    """Read as UTF-8 with a BOM dropped and bad bytes replaced."""
    data = Path(path).read_bytes()
    text = data.decode("utf-8", errors="replace")
    return text[1:] if text.startswith("\ufeff") else text
