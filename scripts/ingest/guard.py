"""Write guard for the ingest pipeline.

check_write(vault, rel_path, actor) answers one question: may this actor write
this path in this vault? It returns the resolved absolute path to write, or
raises GuardError. Callers: fetch.py, fold.py and the MCP write tools.

Actors:
  fetch  creates files only inside Sources/Library/<domain>/<source>/ and never
         overwrites one (raw copies are immutable).
  fold   writes only top-level .md pages in Knowledge/<Domain>/.
  mcp    writes anywhere in the vault except Sources/Library/**, .claude-runs/**
         and .git/**.

The path is resolved before it is judged: no "..", no absolute or drive path,
no link (junction or symlink) anywhere inside the vault, names compared
case-insensitively for ASCII letters and exactly otherwise, no Windows reserved device name (CON, NUL, COM1 ...), and, for
mcp, none of .claude, .obsidian or .gitignore. This module imports nothing from
vault_ops.py or server.py.

Caller contract. check_write judges the path at one moment; a folder can be
swapped for a junction afterwards. A caller that writes must therefore:
  1. use exclusive create (open mode "x", never "w") for every file, and
     mkdir with exist_ok=False for the new source folder;
  2. re-check after the create that the file still resolves inside the vault
     without a link, and delete it and fail if not.
create_exclusive() does all three for fetch.py and fold.py. It still assumes no
hostile process has shell access to the vault (hard links are not detected).
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.vault_layout import KNOWLEDGE, SOURCES_LIBRARY

ACTORS = ("fetch", "fold", "mcp")
CLAUDE_RUNS = ".claude-runs"
GIT_DIR = ".git"
SKILLS_DOMAIN = "Skills"  # Knowledge/Skills holds hand-written skills; fold never writes there

# A domain folder name is letters, digits, spaces and hyphens.
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]*$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


_RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$"}
_RESERVED |= {f"{d}{n}" for d in ("com", "lpt") for n in "123456789¹²³"}
_CONFIG_TOP = (".claude", ".obsidian", ".gitignore")  # mcp may not write these


class GuardError(ValueError):
    """The actor may not write that path."""


def _fold(parts) -> tuple[str, ...]:
    return tuple(p.casefold() for p in parts)


def _same_name(a: str, b: str) -> bool:
    """One name, as the file system has it and as it was written. Only ASCII letters may differ in
    case: casefold also joins names NTFS keeps apart (a long s and s, the Kelvin sign and k), and
    a link spelled like that would pass for its target."""
    return a == b or (a.isascii() and b.isascii() and a.lower() == b.lower())


def _same_names(a, b) -> bool:
    a, b = tuple(a), tuple(b)
    return len(a) == len(b) and all(_same_name(x, y) for x, y in zip(a, b))


_LIB = tuple(SOURCES_LIBRARY.split("/"))
_KNOW = KNOWLEDGE


def _split(rel_path: str) -> list[str]:
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise GuardError("empty path")
    if "\x00" in rel_path:
        raise GuardError("NUL in path")
    text = rel_path.replace("\\", "/")
    if text.startswith("/") or _DRIVE_RE.match(text):
        raise GuardError(f"not a vault-relative path: {rel_path!r}")
    if text.endswith("/"):
        raise GuardError("a file path may not end in a separator")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts:
        raise GuardError("empty path")
    for p in parts:
        if p == "..":
            raise GuardError("'..' in path")
        if p.split(".", 1)[0].casefold() in _RESERVED:
            raise GuardError(f"reserved device name in path segment {p!r}")
        if ":" in p:
            raise GuardError(f"':' in path segment {p!r}")
        if p != p.rstrip(" .") or p != p.strip():
            # Windows drops trailing dots and spaces, so '.git.' means '.git'.
            raise GuardError(f"trailing dot or space in path segment {p!r}")
    return parts


_EXTENDED = "\\\\?\\"
_EXTENDED_UNC = "\\\\?\\UNC\\"


def _plain(path: Path) -> Path:
    r"""The plain form of a Windows extended path, which resolve can return while a folder on
    the way is being created: \\?\C:\... becomes C:\... and \\?\UNC\server\share\... becomes
    \\server\share\.... Nothing else is rewritten: a device path (\\.\...) or a volume GUID
    path (\\?\Volume{...}\...) keeps its form, so it never compares equal to the vault and is
    refused."""
    text = str(path)
    if text.startswith(_EXTENDED_UNC):
        return Path("\\\\" + text[len(_EXTENDED_UNC):])
    if text.startswith(_EXTENDED) and _DRIVE_RE.match(text[len(_EXTENDED):]):
        return Path(text[len(_EXTENDED):])
    return path


def _real(path) -> Path:
    return _plain(Path(path).resolve())


def _resolve_inside(vault: Path, parts: list[str]) -> tuple[Path, tuple[str, ...]]:
    """Resolve vault/parts and return (resolved path, parts relative to the resolved vault).

    Refuses a path that leaves the vault or passes through any link: the resolved
    relative path must equal the written one, ASCII letters compared without case and
    every other character exactly (see _same_name).
    """
    root = _real(vault)
    target = _real(root.joinpath(*parts))
    try:
        rel = target.relative_to(root)
    except ValueError:
        # Windows compares case-insensitively; so do we, for ASCII letters.
        if not _same_names(target.parts[: len(root.parts)], root.parts):
            raise GuardError("path resolves outside the vault") from None
        rel = Path(*target.parts[len(root.parts):])
    if not _same_names(rel.parts, parts):
        raise GuardError("path passes through a link, or spells a folder other than as the vault "
                         "has it (only ASCII letters may differ in case)")
    return target, tuple(rel.parts)


def _canon(root: Path, parts: tuple[str, ...], canonical: tuple[str, ...]) -> Path:
    """Replace the leading parts with their canonical spelling (case variants)."""
    return root.joinpath(*canonical, *parts[len(canonical):])


def check_write(vault, rel_path: str, actor: str) -> Path:
    """Return the resolved path the actor may write, or raise GuardError."""
    if actor not in ACTORS:
        raise GuardError(f"unknown actor {actor!r}")
    parts = _split(rel_path)
    root = _real(vault)
    target, rel = _resolve_inside(root, parts)
    folded = _fold(rel)

    in_lib = folded[: len(_LIB)] == _fold(_LIB)
    top = folded[0]

    if actor == "mcp":
        if in_lib:
            raise GuardError("mcp may not write Sources/Library")
        if top in (CLAUDE_RUNS.casefold(), GIT_DIR.casefold()):
            raise GuardError(f"mcp may not write {rel[0]}")
        if top in _CONFIG_TOP:
            raise GuardError(f"mcp may not write {rel[0]}")
        return target

    if actor == "fetch":
        # Sources/Library/<domain>/<source>/<file...>
        if not in_lib or len(rel) < len(_LIB) + 3:
            raise GuardError("fetch writes only inside Sources/Library/<domain>/<source>/")
        domain = rel[len(_LIB)]
        if not _DOMAIN_RE.match(domain):
            raise GuardError(f"bad domain folder name {domain!r}")
        out = _canon(root, rel, _LIB)
        if out.exists() or out.is_symlink():
            raise GuardError(f"exists: raw copies are immutable: {rel_path}")
        return out

    # fold: Knowledge/<Domain>/<page>.md, top level only
    if top != _KNOW.casefold() or len(rel) != 3:
        raise GuardError("fold writes only Knowledge/<Domain>/<page>.md")
    domain, name = rel[1], rel[2]
    if not _DOMAIN_RE.match(domain):
        raise GuardError(f"bad domain folder name {domain!r}")
    if domain.casefold() == SKILLS_DOMAIN.casefold():
        raise GuardError("fold may not write Knowledge/Skills")
    if not name.lower().endswith(".md") or len(name) <= 3:
        raise GuardError("fold writes only .md pages")
    return root / _KNOW / domain / name


def _verify_under(root: Path, path: Path) -> None:
    """Raise unless path resolves inside root with no link on the way."""
    root = _real(root)
    res = _real(path)
    try:
        rel = res.relative_to(root)
    except ValueError:
        raise GuardError("path resolves outside the vault") from None
    want = path.relative_to(root)
    if not _same_names(rel.parts, want.parts):
        raise GuardError("path passes through a link")


def create_exclusive(vault, rel_path: str, data: bytes, actor: str = "fetch") -> Path:
    """check_write, then create the file exclusively and re-check; return its path.

    Missing folders are created one level at a time, each with exist_ok=False;
    the file is opened with mode "xb". If the re-check fails the file is removed.
    """
    root = _real(vault)
    out = check_write(root, rel_path, actor)
    anc = out.parent
    while not anc.exists() and anc != root:
        anc = anc.parent
    _verify_under(root, anc)
    missing = []
    d = out.parent
    while d != anc:
        missing.append(d)
        d = d.parent
    for d in reversed(missing):
        try:
            d.mkdir(exist_ok=False)
        except FileExistsError:
            pass  # a sibling file of the same source made it first
    try:
        with out.open("xb") as fh:
            fh.write(data)
    except FileExistsError:
        raise GuardError(f"exists: raw copies are immutable: {rel_path}") from None
    try:
        _verify_under(root, out)
    except GuardError:
        out.unlink()
        raise
    return out
