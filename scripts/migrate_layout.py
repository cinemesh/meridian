"""Layout migration: move a vault from the old folders into the five rooms.

The new folder names come from vault_layout.py. The old names live only in RULES below: naming them is
this script's job. A run without --apply is a dry run: it changes nothing in the vault, prints what an
apply would do, and writes a manifest (JSON). --apply checks the vault still matches that manifest and
makes three commits:

  "Layout migration: ignore Sources/Episodes"   the ignore line, before anything verbatim moves;
  "Layout migration: five rooms (renames)"      tracked files renamed, Episodes plain-moved (ignored, never
                                              staged), .gitkeep files deleted, one new .gitkeep per empty room;
  "Layout migration: links and pages"           path-qualified wikilinks to moved notes rewritten, .base folder
                                              filters rewritten, open Tasks/Human items keyed (agent_next's
                                              rule) with placeholder due: removed, ideas marked status: idea,
                                              index.md rebuilt as a catalog, --pages files installed, one log.md
                                              entry.

A link that points into a moved folder but at no file is left alone and reported. Plain-text paths are
never rewritten (they are provenance), and nothing under Sources/Sessions or Sources/Episodes is edited:
those are moved byte for byte. A second run reports 0 to do; it also sweeps files that landed in the old
inbox after the move.

--clean-window tells whether a plain `git revert` of the migration's commits is still safe: nothing committed
since touches a path the migration changed, or lies in a room the migration created. Exit 0 when clean,
1 when not.

--reverse undoes an Apply after that window: moves everything back by the manifest (files made since in
a new room go to that room's old folder), applies the inverse link rewrites to every note, restores the
pages the Apply replaced from the pre-e124 tag, restores log.md from it with the entries written since
appended, and commits.

The wrapper windows/migrate-layout.ps1 holds the vault's pass lock around all of this.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_next as an  # noqa: E402
import program_search  # noqa: E402
import vault_layout as vl  # noqa: E402
from note_file import load_note, store_note  # noqa: E402

# ---- the mapping --------------------------------------------------------------------------------
# (kind, old, new[, pattern]); the first rule that matches a path wins.
#   file  one file, by its vault path
#   dir   every file under a folder, sub-paths kept
#   glob  the files directly in a folder whose name matches the pattern
RULES = [
    ("dir", "Episodes", vl.SOURCES_EPISODES),
    ("dir", "Logs/inbox", vl.SOURCES_INBOX),
    ("dir", "Logs", f"{vl.ARCHIVE}/Logs"),
    ("dir", "Knowledge/Sessions", vl.SOURCES_SESSIONS),
    ("glob", "Knowledge", vl.JOURNAL, "Vault Health*"),
    ("glob", "Dev Logs", vl.ARCHIVE, "*Vault maintenance*"),
    ("dir", "Dev Logs", vl.JOURNAL),
    ("dir", "Daily", vl.JOURNAL),
    ("dir", "Reviews", vl.JOURNAL),
    ("dir", "Entities", vl.KNOWLEDGE),
    ("dir", "People", vl.KNOWLEDGE),
    ("dir", "Ideas", vl.PROJECTS),
    ("dir", "Inbox", vl.PROJECTS),
    ("file", "Home.md", f"{vl.ARCHIVE}/Home (Life OS, 2026-09).md"),
    ("file", "Dashboard.md", f"{vl.ARCHIVE}/Dashboard.md"),
    ("file", "Bases/Daily.base", f"{vl.BASES}/Journal.base"),
    ("file", "Bases/Metrics.base", f"{vl.ARCHIVE}/Bases/Metrics.base"),
    ("file", "Bases/People.base", f"{vl.ARCHIVE}/Bases/People.base"),
    ("file", "Bases/Board.base", f"{vl.ARCHIVE}/Bases/Board.base"),
    ("file", "Bases/Agent next.base", f"{vl.ARCHIVE}/Bases/Agent next.base"),
    ("dir", "Bases", vl.BASES),
    ("file", "Templates/Goal.md", f"{vl.ARCHIVE}/Templates/Goal.md"),
    ("file", "Templates/Mention.md", f"{vl.ARCHIVE}/Templates/Mention.md"),
    ("dir", "Templates", vl.TEMPLATES),
]
HOME_FILE = "Home.md"  # the root page; its rule archives the old one (a new one at that path stays)
OLD_INBOX = "Logs/inbox"
IDEA_SOURCES = ("Ideas", "Inbox")
# Rooms that get one .gitkeep when the move leaves them empty.
ROOMS = (vl.PROJECTS, vl.KNOWLEDGE, vl.JOURNAL, vl.TASKS_HUMAN, vl.TASKS_ARCHIVE, vl.SOURCES_INBOX,
         vl.SOURCES_SESSIONS, vl.ARCHIVE, vl.BASES, vl.TEMPLATES)
# Moved byte for byte, never edited.
RAW = (vl.SOURCES_SESSIONS, vl.SOURCES_EPISODES)
# --reverse: where a file made after the Apply in a new room goes back to.
REVERSE_FOLDERS = [
    (vl.SOURCES_EPISODES, "Episodes"),
    (vl.SOURCES_INBOX, OLD_INBOX),
    (vl.SOURCES_SESSIONS, "Knowledge/Sessions"),
    (f"{vl.ARCHIVE}/Logs", "Logs"),
    (f"{vl.ARCHIVE}/Bases", "Bases"),
    (f"{vl.ARCHIVE}/Templates", "Templates"),
    (vl.BASES, "Bases"),
    (vl.TEMPLATES, "Templates"),
    (vl.JOURNAL, None),  # by type and name: journal_origin()
]
# Pages restored from the pre-e124 tag by --reverse, besides the bases and --pages files.
IGNORE_LINES = ("/Episodes/", f"/{vl.SOURCES_EPISODES}/")
SKIP_WALK = {".git", ".obsidian", ".claude-runs", ".trash", "node_modules"}
TEXT_SUFFIXES = (".md", ".base")
# The snapshot tag, the in-progress marker, the manifest files and the recovery refs keep the names
# the first vaults to migrate already hold: --reverse reads the tag, and separately installed copies
# of capture and the nightly runner look for the marker by this name. The "e124" in them, and the "E124:"
# in OLD_MSGS, is only a label from that time and means nothing else; a new name would cut off their way back.
PRE_TAG = "pre-e124"
PLACEHOLDER_DUE = {"", "tbd", "none", "null", "-", "n/a"}

C2_MSG = "Layout migration: ignore Sources/Episodes"
C3_MSG = "Layout migration: five rooms (renames)"
C4_MSG = "Layout migration: links and pages"
REVERSE_MSG = "Layout migration: reverse"
# The subjects an older migrator gave the same commits; --recover still reads them as the Apply's own.
OLD_MSGS = {"E124: ignore Sources/Episodes": C2_MSG, "E124: five rooms (renames)": C3_MSG,
            "E124: links and pages": C4_MSG}

# [[target#heading|alias]] and ![[...]]; a table cell escapes the pipe as \|.
WIKILINK = re.compile(r"(!?\[\[)([^\[\]|#^\n]+?)(\\?)((?:[#^][^\[\]|\n]*)?)((?:\\?\|[^\[\]\n]*)?)(\]\])")
FOLDER_FILTER = re.compile(r"""(inFolder\(\s*|file\.folder\s*==\s*)(["'])([^"'\n]*)(\2)""")


class MigrateError(RuntimeError):
    pass


# ---- the in-progress marker ---------------------------------------------------------------------
# --apply writes it into the vault's .git folder (never committed, never dirty) before it changes
# anything, and removes it after the manifest records the Apply. It holds what a rollback needs: the
# commit the Apply started from and every move. While it exists every mode except --recover refuses, so
# a re-run never commits or builds on a half-moved tree. Exit codes: --apply 1 = it stopped and rolled
# itself back, 6 = it stopped and could not (the marker stays); --recover 0 = nothing recorded,
# 5 = rolled back.
MARKER_NAME = "meridian-e124-apply.json"
# Tests and the repro runs stop the Apply at a named point: "<point>:exit" ends the process at once, as
# a kill does; "<point>:raise" raises there. Points: c2, move:N, c3, edit:N, verify, c4, manifest.
STOP_ENV = "MERIDIAN_MIGRATE_TEST_STOP"


def git_dir(vault: Path) -> Path:
    return Path(git(vault, "rev-parse", "--absolute-git-dir").strip())


def marker_path(vault: Path) -> Path:
    return git_dir(vault) / MARKER_NAME


def _checkpoint(point: str) -> None:
    spec = os.environ.get(STOP_ENV, "")
    where, _, how = spec.rpartition(":")
    if not spec or where != point:
        return
    if how == "exit":
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(9)
    raise OSError(f"test stop at {point}")


def _pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k.OpenProcess.restype = ctypes.c_void_p
    k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(0x1000, 0, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        if not k.GetExitCodeProcess(h, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def _proc_start(pid: int) -> int | None:
    """When the process started, as the OS counts it, or None when it cannot tell. With the pid it
    names one process: a pid the OS has handed to another process since has another start time."""
    if os.name != "nt":
        try:
            stat = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8")
            return int(stat.rpartition(")")[2].split()[19])
        except (OSError, ValueError, IndexError):
            return None
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k.OpenProcess.restype = ctypes.c_void_p
    k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(0x1000, 0, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        t = [ctypes.c_ulonglong() for _ in range(4)]
        if not k.GetProcessTimes(h, *(ctypes.byref(x) for x in t)):
            return None
        return t[0].value
    finally:
        k.CloseHandle(h)


def held_open(vault: Path, moved: list[str], written: list[str]) -> list[str]:
    """Files another program holds so that a rename (moved) or a write (written) would fail: Obsidian,
    an indexer, antivirus or a sync client. Windows only; each file is opened and closed at once."""
    if os.name != "nt":
        return []
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    create = k.CreateFileW
    create.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                       ctypes.c_ulong, ctypes.c_void_p]
    create.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    invalid = ctypes.c_void_p(-1).value
    delete, write_data, share_all, open_existing = 0x00010000, 0x2, 0x7, 3
    access = {rel: delete for rel in moved}
    for rel in written:
        access[rel] = access.get(rel, 0) | write_data
    bad = []
    for rel, acc in sorted(access.items()):
        p = vault / rel
        if not p.is_file():
            continue
        h = create(str(p), acc, share_all, None, open_existing, 0, None)
        if h is None or h == invalid:
            bad.append(f"{rel} (WinError {ctypes.get_last_error()})")
        else:
            k.CloseHandle(h)
    return bad


# ---- git and files ------------------------------------------------------------------------------

def git(vault: Path, *args: str, check: bool = True, stdin: str | None = None) -> str:
    env = dict(os.environ, GIT_LITERAL_PATHSPECS="1")
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(vault), *args], input=stdin,
                       capture_output=True, text=True, encoding="utf-8", env=env)
    if check and r.returncode != 0:
        raise MigrateError(f"git {' '.join(args[:3])} failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout


def git_bytes(vault: Path, *args: str, env_extra: dict | None = None, stdin: bytes | None = None) -> bytes:
    """git with bytes in and out (no newline translation); MigrateError when it fails."""
    env = dict(os.environ, GIT_LITERAL_PATHSPECS="1", **(env_extra or {}))
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(vault), *args], input=stdin,
                       capture_output=True, env=env)
    if r.returncode != 0:
        raise MigrateError(f"git {' '.join(args[:3])} failed: "
                           f"{(r.stderr or r.stdout).decode('utf-8', 'replace').strip()}")
    return r.stdout


def cat_blobs(vault: Path, specs: list[str]) -> dict[str, bytes | None]:
    """The bytes of each object ("<rev>:<path>" or a blob id), None when there is none; one git call."""
    if not specs:
        return {}
    out = git_bytes(vault, "cat-file", "--batch", stdin="".join(f"{x}\n" for x in specs).encode("utf-8"))
    res: dict[str, bytes | None] = {}
    i = 0
    for spec in specs:
        nl = out.index(b"\n", i)
        head = out[i:nl].split()
        i = nl + 1
        if len(head) != 3 or head[1] != b"blob":
            res[spec] = None
            continue
        size = int(head[2])
        res[spec] = out[i:i + size]
        i += size + 1
    return res


def hash_blobs(vault: Path, texts: dict[str, str]) -> dict[str, str]:
    """Write each text into the object store as an exact UTF-8 blob; its id by key. One git call."""
    if not texts:
        return {}
    keys = list(texts)
    with tempfile.TemporaryDirectory(prefix="meridian-layout-") as td:
        files = []
        for n, k in enumerate(keys):
            f = Path(td) / f"{n}.blob"
            f.write_bytes(texts[k].encode("utf-8"))
            files.append(str(f))
        ids = git_bytes(vault, "hash-object", "-w", "--no-filters", "--stdin-paths",
                        stdin="".join(f"{f}\n" for f in files).encode("utf-8")).decode().split()
    return dict(zip(keys, ids))


def git_ok(vault: Path, *args: str) -> bool:
    r = subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True)
    return r.returncode == 0


def tracked_files(vault: Path) -> set[str]:
    return {p for p in git(vault, "ls-files", "-z").split("\0") if p}


def walk(vault: Path, start: str = "", skip=SKIP_WALK) -> list[str]:
    """Every file under start (vault-relative, '/'-separated), skipping .git and app folders."""
    out: list[str] = []
    base = vault / start if start else vault
    if not base.is_dir():
        return out
    stack = [base]
    while stack:
        d = stack.pop()
        for p in d.iterdir():
            if p.is_dir():
                if p.name not in skip:
                    stack.append(p)
            elif p.is_file():
                out.append(p.relative_to(vault).as_posix())
    return sorted(out)


def walk_dirs(vault: Path, skip=SKIP_WALK) -> list[str]:
    """Every folder in the vault (vault-relative), as the disk spells it."""
    out: list[str] = []
    stack = [vault]
    while stack:
        d = stack.pop()
        for p in d.iterdir():
            if p.is_dir() and p.name not in skip:
                out.append(p.relative_to(vault).as_posix())
                stack.append(p)
    return out


def is_under(rel: str, folder: str) -> bool:
    return rel.casefold().startswith(folder.casefold().rstrip("/") + "/")


def dirty_paths(vault: Path) -> list[str]:
    """Changed or untracked paths, except new files in the old inbox (the sweep moves those)."""
    out = []
    for e in git(vault, "status", "--porcelain", "-z", "--untracked-files=all").split("\0"):
        if len(e) < 4:
            continue
        code, path = e[:2], e[3:]
        if code == "??" and is_under(path, OLD_INBOX):
            continue
        out.append(path)
    return out


def ignored(vault: Path, paths: list[str]) -> set[str]:
    if not paths:
        return set()
    r = subprocess.run(["git", "-C", str(vault), "check-ignore", "--no-index", "-z", "--stdin"],
                       input="\0".join(paths) + "\0", capture_output=True, text=True, encoding="utf-8")
    return {p for p in r.stdout.split("\0") if p}


def stage(vault: Path, paths: list[str]) -> None:
    if paths:
        git(vault, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
            stdin="\0".join(paths) + "\0")


def commit(vault: Path, message: str) -> str | None:
    if not git(vault, "diff", "--cached", "--name-only").strip():
        return None
    git(vault, "commit", "-q", "--no-verify", "-m", message)
    return git(vault, "rev-parse", "HEAD").strip()


def move_file(vault: Path, src: str, dst: str) -> None:
    s, d = vault / src, vault / dst
    d.parent.mkdir(parents=True, exist_ok=True)
    s.rename(d)


def prune_empty(vault: Path, folders) -> None:
    """Remove empty folders under (and including) each folder, deepest first."""
    for f in folders:
        top = vault / f
        if not top.is_dir():
            continue
        dirs = sorted((p for p in top.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True)
        for d in [*dirs, top]:
            try:
                d.rmdir()
            except OSError:
                pass
        parent = top.parent
        while parent != vault and parent.is_dir():
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent


def read_text(vault: Path, rel: str) -> str | None:
    p = vault / rel
    return load_note(p) if p.is_file() else None


# ---- mapping ------------------------------------------------------------------------------------

def destination(rel: str) -> str | None:
    """Where a vault path goes, or None when it stays."""
    low = rel.casefold()
    for rule in RULES:
        kind, old, new = rule[0], rule[1], rule[2]
        if kind == "file" and low == old.casefold():
            return new
        if kind == "dir" and low.startswith(old.casefold() + "/"):
            return new + rel[len(old):]
        if kind == "glob":
            parent, _, name = rel.rpartition("/")
            if parent.casefold() == old.casefold() and fnmatch.fnmatch(name.casefold(), rule[3].casefold()):
                return f"{new}/{name}"
    return None


def map_folder(folder: str) -> str | None:
    """The new folder for an old one (dir rules only), or None when it does not move."""
    f = folder.strip().strip("/")
    for kind, old, new, *_ in RULES:
        if kind == "dir" and (f.casefold() == old.casefold() or f.casefold().startswith(old.casefold() + "/")):
            return new + f[len(old):]
    return None


def source_tops() -> list[str]:
    tops = []
    for kind, old, *_ in RULES:
        top = old if kind != "file" else old.rpartition("/")[0]
        if top and top not in tops:
            tops.append(top)
    return tops


def link_prefixes() -> list[str]:
    """Old paths a path-qualified link can point into: a link there to nothing is reported dead."""
    out = []
    for kind, old, *rest in RULES:
        if kind == "dir":
            out.append(old.casefold() + "/")
        elif kind == "file":
            out.append(old.casefold())
        else:
            out.append(old.casefold() + "/" + rest[1].casefold())
    return out


# ---- links --------------------------------------------------------------------------------------

def _norm_target(t: str) -> str:
    return t.strip().lstrip("/").replace("\\", "/")


class Resolver:
    """Obsidian's link resolution over a set of vault paths: a path-qualified link names the path (with
    or without .md); a bare one names a file anywhere."""

    def __init__(self, paths):
        self.by_path: dict[str, str] = {}
        self.by_name: dict[str, list[str]] = {}
        for p in paths:
            self.add(p)

    def add(self, p: str) -> None:
        low = p.casefold()
        self.by_path[low] = p
        name = low.rpartition("/")[2]
        self.by_name.setdefault(name, []).append(p)
        if low.endswith(".md"):
            self.by_path.setdefault(low[:-3], p)
            self.by_name.setdefault(name[:-3], []).append(p)

    def resolve(self, target: str) -> str | None:
        t = _norm_target(target).casefold()
        if not t:
            return None
        if "/" in t:
            return self.by_path.get(t)
        hits = self.by_name.get(t)
        return hits[0] if hits else None


def rewrite_links(text: str, path_map: dict[str, str], name_map: dict[str, str], before: Resolver,
                  dead_prefixes: list[str] | None = None):
    """(new text, rewritten count, dead link targets). path_map: old path (casefold) -> new path.
    name_map: old bare name (casefold) -> new bare name, for renamed files whose old name is gone."""
    count = 0
    dead: list[str] = []

    def sub(m):
        nonlocal count
        target = m.group(2)
        t = _norm_target(target)
        if "/" in t:
            hit = before.resolve(t)
            if hit is None:
                low = t.casefold()
                if dead_prefixes is not None and any(low.startswith(p) or low + ".md" == p
                                                     for p in dead_prefixes):
                    dead.append(t)
                return m.group(0)
            new = path_map.get(hit.casefold())
            if new is None:
                return m.group(0)
            if not t.casefold().endswith((".md", ".base", ".canvas")) and new.casefold().endswith(".md"):
                new = new[:-3]
            count += 1
            return m.group(1) + new + m.group(3) + m.group(4) + m.group(5) + m.group(6)
        new_name = name_map.get(t.casefold())
        if new_name is None:
            return m.group(0)
        count += 1
        return m.group(1) + new_name + m.group(3) + m.group(4) + m.group(5) + m.group(6)

    return WIKILINK.sub(sub, text), count, dead


def rewrite_filters(text: str, folder_map) -> tuple[str, list[tuple[str, str]]]:
    edits: list[tuple[str, str]] = []

    def sub(m):
        new = folder_map(m.group(3))
        if new is None or new == m.group(3):
            return m.group(0)
        edits.append((m.group(3), new))
        return m.group(1) + m.group(2) + new + m.group(4)

    return FOLDER_FILTER.sub(sub, text), edits


def count_broken_links(vault: Path, exclude=()) -> int:
    """Wikilinks in the vault's notes that resolve to no file (path-qualified or bare). The raw layer
    (Sessions and Episodes, old or new folder) is not counted: it is moved byte for byte, so its links
    are never rewritten. Paths in exclude are not counted either: the Apply passes the --pages files,
    new content whose embeds it reports on its own."""
    files = walk(vault)
    res = Resolver(files)
    raw = (*RAW, "Knowledge/Sessions", "Episodes")
    skip = {p.casefold() for p in exclude}
    n = 0
    for rel in files:
        if not rel.casefold().endswith(TEXT_SUFFIXES) or any(is_under(rel, r) for r in raw):
            continue
        if rel.casefold() in skip:
            continue
        text = read_text(vault, rel) or ""
        for m in WIKILINK.finditer(text):
            if res.resolve(m.group(2)) is None:
                n += 1
    return n


# ---- notes --------------------------------------------------------------------------------------

def _drop_key(front: str, key: str) -> str:
    lines = front.split("\n")
    span = an._key_span(lines, key)
    if span:
        del lines[span[0]:span[1]]
    return "\n".join(lines)


def set_status_idea(text: str) -> str:
    parts = an.split_note(text)
    if parts is None:
        nl = "\r\n" if "\r\n" in text else "\n"
        bom = "\ufeff" if text.startswith("\ufeff") else ""
        return bom + "---" + nl + "status: idea" + nl + "---" + nl + text[len(bom):]
    bom, front, body, nl = parts
    if an._key_span(front.split("\n"), "status"):
        return text
    return an.join_note(bom, an.set_field(front, "status", "idea"), body, nl)


def is_placeholder_due(due, front: dict) -> bool:
    v = str(due if due is not None else "").strip().strip("\"'")
    if v.casefold() in PLACEHOLDER_DUE or "{{" in v or "<<" in v:
        return True
    return any(str(front.get(k) or "")[:10] == v[:10] for k in ("date", "created") if front.get(k))


def human_edit(vault: Path, rel: str, text: str) -> tuple[str, dict] | None:
    """Key an open owner item by agent_next's rule and drop a placeholder due:."""
    parts = an.split_note(text)
    if parts is None:
        return None
    note = an.Note(vault, vault / rel, text)
    if note.status not in an.OPEN_STATES:
        return None
    bom, front, body, nl = parts
    data = an.read_front(text)
    info = {"path": rel, "key": None, "due_removed": None}
    lines = front.split("\n")
    if not data.get("key"):
        project = an.project_stem(data.get("project")) if data.get("project") else "none"
        words = data.get("waiting") or re.sub(r"\s+\(\d+\)$", "", note.name.split(" - ", 1)[-1])
        info["key"] = an.waiting_key(project, words)
        front = an.set_field(front, "key", an.q(info["key"]))
        lines = front.split("\n")
    if an._key_span(lines, "due") and is_placeholder_due(data.get("due"), data):
        info["due_removed"] = str(data.get("due") or "")
        front = _drop_key(front, "due")
    new = an.join_note(bom, front, body, nl)
    return (new, info) if new != text else None


def first_sentence(text: str) -> str:
    parts = an.split_note(text)
    body = (parts[2] if parts else text).replace("\r\n", "\n")
    data = an.read_front(text)
    para = ""
    m = re.search(r"^##\s+For future agent\s*$\n(.*?)(?=^#{1,6}\s|\Z)", body, re.M | re.S | re.I)
    if m:
        para = next((p.strip() for p in m.group(1).split("\n\n") if p.strip()), "")
    if not para and data.get("description"):
        para = str(data["description"])
    if not para:
        para = next((ln.strip() for ln in body.split("\n")
                     if ln.strip() and not ln.lstrip().startswith(("#", "---", "!["))), "")
    para = " ".join(para.split())
    s = re.match(r"(.+?[.!?])(?:\s|$)", para)
    out = s.group(1) if s else para
    return out if len(out) <= 200 else out[:197].rstrip() + "..."


def month_of(rel: str, text: str | None) -> str:
    name = rel.rpartition("/")[2]
    m = re.match(r"(\d{4}-\d{2})-\d{2}", name)
    if m:
        return m.group(1)
    d = str(an.read_front(text or "").get("date") or "")
    return d[:7] if re.match(r"\d{4}-\d{2}", d) else "undated"


def build_index(state: dict[str, str | None], today: str) -> str:
    """index.md as a catalog: one line per Projects and Knowledge note, Journal and Sources by
    month. state maps every post-migration path to its text (None for a non-text file)."""
    def notes_in(folder):
        return sorted((p for p in state if is_under(p, folder) and p.casefold().endswith(".md")),
                      key=str.casefold)

    def by_month(paths):
        months: dict[str, int] = {}
        for p in paths:
            k = month_of(p, state[p])
            months[k] = months.get(k, 0) + 1
        return [f"- {k}: {n} note{'s' if n != 1 else ''}" for k, n in sorted(months.items())]

    out = ["---", "type: index", f"date: {today}", "tags: [index]", "ai-first: true", "---", "",
           "# Index", "", "## For future agent", "",
           "Catalog of this vault, rebuilt by the layout migration: one line per Projects and "
           "Knowledge note (its link and the first sentence of its preamble), Journal and Sources counted "
           "by month. Read a note before relying on its line.", ""]
    for title, folder in (("Projects", vl.PROJECTS), ("Knowledge", vl.KNOWLEDGE)):
        out += [f"## {title}", ""]
        for p in notes_in(folder):
            s = first_sentence(state[p] or "")
            # The MCP server's _add_index_entry writes the same bullet: "- [[note]] - summary".
            out.append(f"- [[{p[:-3]}]]" + (f" - {s}" if s else ""))
        out.append("")
    out += ["## Journal", ""] + by_month(notes_in(vl.JOURNAL)) + [""]
    out += ["## Sources", ""]
    for label, folder in (("inbox", vl.SOURCES_INBOX), ("Sessions", vl.SOURCES_SESSIONS)):
        out += [f"### {label}", ""] + by_month(notes_in(folder)) + [""]
    return "\n".join(out)


def _index_body(text: str | None) -> str:
    return re.sub(r"^date: .*$", "", text or "", count=1, flags=re.M)


def pending_task_human(vault: Path, files: list[str]) -> list[str]:
    """The pending task: human lines in the old and new inbox, as path:line: text."""
    human = []
    for rel in files:
        if not (is_under(rel, OLD_INBOX) or is_under(rel, vl.SOURCES_INBOX)) or not rel.endswith(".md"):
            continue
        text = read_text(vault, rel) or ""
        for i, ln in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
            if re.match(r"^\s*(?:[-*+]\s+)?task:\s*human\b", ln):
                human.append(f"{rel}:{i}: {ln.strip()}")
    return human


# ---- the plan -----------------------------------------------------------------------------------

def make_plan(vault: Path, pages: Path | None, today: str) -> dict:
    files = walk(vault)
    tracked = tracked_files(vault)
    before = Resolver(files)
    moves, dests, collisions = [], {}, []
    moving = set()
    keeps = [rel for rel in files if rel.rpartition("/")[2] == ".gitkeep"]
    for rel in files:
        dst = destination(rel)
        if dst is None or rel in keeps:
            continue
        if rel.casefold() == HOME_FILE.casefold() and (vault / dst).is_file():
            # The old Home is already in the archive: this Home.md is the new one (a second run).
            continue
        moving.add(rel.casefold())
        moves.append({"from": rel, "to": dst, "kind": "git" if rel in tracked else "plain"})
    dirs = {d.casefold(): d for d in walk_dirs(vault)}
    case_seen = set()
    for mv in moves:
        low = mv["to"].casefold()
        again = destination(mv["to"])
        if low in dests:
            collisions.append(f"{dests[low]} and {mv['from']} -> {mv['to']}")
        elif again is not None:
            # A target the rules would move on (it lies in an old folder): the Apply would trip over it,
            # and a second run would move it again.
            collisions.append(f"{mv['from']} -> {mv['to']} (the target moves again, to {again})")
        elif (vault / mv["to"]).exists() and low not in moving:
            collisions.append(f"{mv['from']} -> {mv['to']} (exists)")
        dests[low] = mv["from"]
        parts = mv["to"].split("/")[:-1]
        for i in range(1, len(parts) + 1):
            want = "/".join(parts[:i])
            have = dirs.get(want.casefold())
            if have is not None and have != want and want.casefold() not in case_seen:
                case_seen.add(want.casefold())
                collisions.append(f"{mv['from']} -> {mv['to']} (the folder {have} exists in another "
                                  f"case; rename it to {want} first)")

    path_map = {mv["from"].casefold(): mv["to"] for mv in moves if mv["kind"] != "delete"}
    post_of = {f: path_map.get(f.casefold(), f) for f in files}
    pre_of = {post: pre for pre, post in post_of.items()}
    # Plan section 3: every .gitkeep goes (moved folder or not); the empty-room step below keeps the one
    # an empty room already has instead of deleting it and making a new one.
    deleted = set(keeps)
    page_files = walk(pages, skip={".git"}) if pages else []
    after_names = set()
    for f in [*(post_of[f] for f in files if f not in deleted), *page_files]:
        low = f.casefold().rpartition("/")[2]
        after_names.add(low)
        if low.endswith(".md"):
            after_names.add(low[:-3])
    name_map = {}
    for mv in moves:
        if mv["kind"] == "delete":
            continue
        old_n, new_n = mv["from"].rpartition("/")[2], mv["to"].rpartition("/")[2]
        if old_n.casefold() == new_n.casefold():
            continue
        for o, n in ((old_n, new_n), (old_n[:-3], new_n[:-3]) if old_n.endswith(".md") else (None, None)):
            if o and o.casefold() not in after_names:
                name_map[o.casefold()] = n

    # Text edits, keyed by post-migration path.
    edits: dict[str, str] = {}
    rewrites, dead, base_edits, human, ideas = [], [], [], [], []
    prefixes = link_prefixes()
    for rel in files:
        if rel in deleted or not rel.casefold().endswith(TEXT_SUFFIXES):
            continue
        post = post_of[rel]
        if any(is_under(post, r) for r in RAW):
            continue
        text = read_text(vault, rel)
        if text is None:
            continue
        new, n, dl = rewrite_links(text, path_map, name_map, before, prefixes)
        dead += [{"file": post, "link": d} for d in dl]
        if n:
            rewrites.append({"file": post, "count": n})
        if post.casefold().endswith(".base") and not is_under(post, vl.ARCHIVE):
            new, fe = rewrite_filters(new, map_folder)
            if fe:
                base_edits.append({"file": post, "edits": [f"{a} -> {b}" for a, b in fe]})
        if rel.split("/", 1)[0] in IDEA_SOURCES and post.casefold().endswith(".md"):
            new2 = set_status_idea(new)
            if new2 != new:
                ideas.append(post)
                new = new2
        if is_under(post, vl.TASKS_HUMAN) and post.casefold().endswith(".md"):
            he = human_edit(vault, rel, new)
            if he:
                new = he[0]
                human.append(dict(he[1], path=post))
        if new != text:
            edits[post] = new

    # The state after the moves and edits, for the empty-room check, the pages and the index.
    state: dict[str, str | None] = {}
    for f in files:
        if f in deleted:
            continue
        p = post_of[f]
        state[p] = edits.get(p, read_text(vault, f) if f.casefold().endswith(TEXT_SUFFIXES) else None)
    page_rec = []
    for rel in page_files:
        text = load_note(pages / rel)
        if rel in state:
            existed, current = True, state[rel]
        elif rel.casefold() not in moving and (vault / rel).is_file():
            # Outside the walk (.obsidian) or otherwise on disk and staying: it exists, from the disk.
            existed, current = True, read_text(vault, rel)
        else:
            existed, current = False, None
        if existed and text is not None and current == text:
            continue
        if existed and rel == vl.LOG_FILE and text is not None and (current or "").startswith(text):
            continue  # an Apply already installed this log; entries appended since are not replaced
        # A page over a file that moves replaces it at its new path: ask git about the old one.
        if existed and pre_of.get(rel, rel) not in tracked:
            collisions.append(f"page {rel} would replace a file that is not tracked, so no rollback could "
                              "bring it back: commit it, move it out or drop it from the pages")
        page_rec.append({"path": rel, "existed": existed})
        state[rel] = text
    created = []
    keep_low = {k.casefold(): k for k in keeps}
    for room in ROOMS:
        if not any(is_under(p, room) for p in state):
            own = keep_low.get(f"{room}/.gitkeep".casefold())
            if own:
                deleted.discard(own)
            else:
                created.append(f"{room}/.gitkeep")
            state[f"{room}/.gitkeep"] = ""
    moves += [{"from": k, "to": None, "kind": "delete"} for k in keeps if k in deleted]
    index_new = build_index(state, today)
    index_change = _index_body(index_new) != _index_body(state.get("index.md"))

    gi = read_text(vault, ".gitignore") or ""
    gi_lines = {ln.strip() for ln in gi.splitlines()}
    gitignore_add = [ln for ln in IGNORE_LINES if ln not in gi_lines]

    written = [pre_of.get(p, p) for p in edits] + [pre_of.get(p["path"], p["path"]) for p in page_rec if p["existed"]]
    written += [p for p in ("index.md", vl.LOG_FILE, ".gitignore") if (vault / p).is_file()]
    held = held_open(vault, [mv["from"] for mv in moves], written)

    pending = pending_task_human(vault, files)
    n_moves = sum(1 for mv in moves if mv["kind"] != "delete")
    counts = {
        "moves": n_moves,
        "gitkeep_deleted": sum(1 for mv in moves if mv["kind"] == "delete"),
        "rewrites": sum(r["count"] for r in rewrites),
        "rewrite_files": len(rewrites),
        "dead_links": len(dead),
        "collisions": len(collisions),
        "base_edits": len(base_edits),
        "human_items": len(human),
        "ideas": len(ideas),
        "pages": len(page_rec),
        "gitkeep_created": len(created),
        "index": int(index_change),
        "gitignore": int(bool(gitignore_add)),
        "held_open": len(held),
    }
    todo = (n_moves + counts["gitkeep_deleted"] + len(edits) + len(page_rec) + len(created)
            + counts["index"] + counts["gitignore"])
    return {
        "version": 1, "vault": str(vault), "today": today,
        "head": git(vault, "rev-parse", "HEAD").strip(),
        "counts": counts, "to_do": todo,
        "moves": moves, "rewrites": rewrites, "dead": dead, "collisions": collisions,
        "bases": base_edits, "human": human, "ideas": ideas, "pages": page_rec,
        "gitkeep_created": created, "gitignore_add": gitignore_add, "held_open": held,
        "pending_task_human": pending,
        # Not written to the manifest: what --apply writes.
        "_edits": edits, "_index": index_new if index_change else None,
    }


def public(plan: dict) -> dict:
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def print_plan(plan: dict, manifest: Path) -> None:
    c = plan["counts"]
    print(f"Layout migration, dry run for {plan['vault']} (HEAD {plan['head'][:8]})")
    if plan["to_do"] == 0:
        print("0 to do: the vault is already in the five rooms.")
    by_folder: dict[str, int] = {}
    for mv in plan["moves"]:
        if mv["kind"] != "delete":
            key = f"{mv['from'].rpartition('/')[0] or '(root)'} -> {mv['to'].rpartition('/')[0] or '(root)'}"
            by_folder[key] = by_folder.get(key, 0) + 1
    print(f"moves: {c['moves']} ({sum(1 for m in plan['moves'] if m['kind'] == 'plain')} plain, "
          f"not staged)")
    for k, n in sorted(by_folder.items()):
        print(f"  {n:5d}  {k}")
    for mv in plan["moves"]:
        if mv["kind"] != "delete" and mv["from"].casefold().startswith(OLD_INBOX.casefold() + "/"):
            print(f"  inbox: {mv['from']} -> {mv['to']}")
    print(f"link rewrites: {c['rewrites']} in {c['rewrite_files']} files")
    print(f"dead links (left alone): {c['dead_links']}")
    for d in plan["dead"]:
        print(f"  {d['file']}: [[{d['link']}]]")
    print(f".gitkeep deleted: {c['gitkeep_deleted']}; created in empty rooms: {c['gitkeep_created']}")
    print(f"collisions: {c['collisions']}")
    for x in plan["collisions"]:
        print(f"  {x}")
    print(f"held open by another program: {c['held_open']}"
          + (" (close Obsidian, sync and indexers before APPLY)" if c["held_open"] else ""))
    for x in plan["held_open"]:
        print(f"  {x}")
    print(f"pending task: human lines: {len(plan['pending_task_human'])}")
    for h in plan["pending_task_human"]:
        print(f"  {h}")
    print(f"Tasks/Human open items edited: {c['human_items']}")
    for h in plan["human"]:
        due = f"; due: {h['due_removed']!r} removed" if h["due_removed"] is not None else ""
        key = f"key {h['key']}" if h["key"] else "key kept"
        print(f"  {h['path']}: {key}{due}")
    print(f".base filter edits: {c['base_edits']}")
    for b in plan["bases"]:
        print(f"  {b['file']}: {', '.join(b['edits'])}")
    print(f"ideas marked status: idea: {c['ideas']}")
    print(f"pages installed: {c['pages']}")
    for p in plan["pages"]:
        print(f"  {p['path']} ({'replaced' if p['existed'] else 'new'})")
    print(f"index.md rebuilt: {'yes' if c['index'] else 'no'}")
    print(f".gitignore lines to add: {', '.join(plan['gitignore_add']) or 'none'}")
    print(f"to do: {plan['to_do']}")
    print(f"manifest: {manifest}")


def write_manifest(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def read_manifest(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise MigrateError(f"cannot read the manifest {path}: {e}") from e


def _move_key(mv: dict) -> tuple:
    return (mv["from"].casefold(), (mv["to"] or "").casefold(), mv["kind"])


# ---- apply --------------------------------------------------------------------------------------

def apply(vault: Path, manifest: Path, pages: Path | None, today: str,
          check_open: bool = True) -> int:
    old = read_manifest(manifest)
    if old.get("applied"):
        raise MigrateError(f"{manifest} records an Apply already; run a new dry run first")
    dirty = dirty_paths(vault)
    if dirty:
        raise MigrateError("the vault has uncommitted changes (commit a snapshot first): "
                           + ", ".join(dirty[:5]))
    plan = make_plan(vault, pages, today)
    if plan["collisions"]:
        raise MigrateError("collisions: " + "; ".join(plan["collisions"]))

    def outside_inbox(moves):
        return sorted(_move_key(m) for m in moves if not is_under(m["from"], OLD_INBOX))

    if outside_inbox(plan["moves"]) != outside_inbox(old.get("moves", [])):
        raise MigrateError("the vault changed since the dry run that wrote this manifest; "
                           "run the dry run again and read its counts")
    if plan["to_do"] == 0:
        print("0 to do: the vault is already in the five rooms.")
        write_manifest(manifest, public(plan))
        return 0
    if check_open and plan["held_open"]:
        raise MigrateError("files held open by another program (close Obsidian, sync and indexers, then "
                           "run again; nothing was changed): " + ", ".join(plan["held_open"][:10]))
    base = git(vault, "rev-parse", "HEAD").strip()
    page_paths = [p["path"] for p in plan["pages"]]
    # Before the moves, only a file a page overwrites drops out of the count (at its old path when it
    # moves first). A file a page merely takes the path of, like the old Home, stays in the vault.
    moved_from = {mv["to"].casefold(): mv["from"] for mv in plan["moves"] if mv["kind"] != "delete"}
    overwritten = [moved_from.get(p["path"].casefold(), p["path"]) for p in plan["pages"] if p["existed"]]
    baseline = count_broken_links(vault, exclude=overwritten)
    tracked = tracked_files(vault)
    inv = {mv["to"]: mv["from"] for mv in plan["moves"] if mv["kind"] != "delete"}
    planned = {rel: list(hash_blobs(vault, dict(enumerate(texts))).values())
               for rel, texts in planned_writes(vault, plan, pages, today).items()}
    mark = marker_path(vault)
    write_manifest(mark, {
        "version": 1, "base": base, "manifest": str(manifest.resolve()), "pid": os.getpid(),
        "pid_start": _proc_start(os.getpid()),
        "started": dt.datetime.now().isoformat(timespec="seconds"),
        "moves": [mv for mv in plan["moves"] if mv["kind"] != "delete"],
        "deleted_untracked": [mv["from"] for mv in plan["moves"]
                              if mv["kind"] == "delete" and mv["from"] not in tracked],
        "deleted": [mv["from"] for mv in plan["moves"] if mv["kind"] == "delete"],
        # Every text the Apply writes, as blobs, in the order it writes them: --recover tells the
        # Apply's own changes from edits made after a stop by them.
        "planned": planned,
        "created": plan["gitkeep_created"],
        "pages_new": [p["path"] for p in plan["pages"] if not p["existed"]],
        # Every file the Apply writes: a kill mid-write leaves note_file's temp file beside it.
        "written": sorted({*plan["_edits"], *page_paths, *plan["gitkeep_created"], "index.md",
                           vl.LOG_FILE, ".gitignore"}),
        # Untracked files C4 edits (late inbox items): git cannot give them back, the marker can.
        "originals": {inv[p]: read_text(vault, inv[p]) for p in plan["_edits"]
                      if p in inv and inv[p] not in tracked},
    })
    try:
        commits, unresolved = _apply_steps(vault, plan, pages, today, base, baseline, page_paths,
                                           manifest)
    except BaseException as e:  # noqa: BLE001 - any stop, KeyboardInterrupt included, rolls back
        print(f"ERROR the Apply stopped: {type(e).__name__}: {e}", file=sys.stderr)
        try:
            back = recover(vault, own=True) == 5
        except BaseException as e2:  # noqa: BLE001
            print(f"ERROR the rollback failed too: {type(e2).__name__}: {e2}", file=sys.stderr)
            back = False
        if back:
            print(f"ERROR the Apply was rolled back: the vault is at {base[:12]} again, as before it "
                  "started. Fix the cause and run the dry run again.", file=sys.stderr)
            return 1
        print(f"ERROR the vault is NOT rolled back. The marker {mark} stays, so nothing else runs on "
              f"it; run: migrate_layout.py --path \"{vault}\" --recover", file=sys.stderr)
        return 6
    mark.unlink()
    c = plan["counts"]
    print(f"applied: {c['moves']} moves, {c['rewrites']} link rewrites, {c['dead_links']} dead links "
          f"left, {c['gitkeep_deleted']} .gitkeep deleted; broken links {baseline} before, not above "
          "after")
    for k in ("c2", "c3", "c4"):
        print(f"  {k}: {commits[k] or '-'}")
    if unresolved:
        print("Home embeds that resolve to nothing: " + ", ".join(unresolved))
    print(f"manifest: {manifest}")
    return 0


def planned_writes(vault: Path, plan: dict, pages: Path | None, today: str) -> dict[str, list[str]]:
    """Every text _apply_steps writes, by path, in the order it writes them (a page can replace an
    edited file); test_planned_writes_match_what_the_apply_writes keeps the two in step."""
    out: dict[str, list[str]] = {}
    if plan["gitignore_add"]:
        gi = read_text(vault, ".gitignore") or ""
        if gi and not gi.endswith("\n"):
            gi += "\n"
        out[".gitignore"] = [gi + "".join(f"{ln}\n" for ln in plan["gitignore_add"])]
    for rel, text in plan["_edits"].items():
        out.setdefault(rel, []).append(text)
    for p in plan["pages"]:
        text = load_note(pages / p["path"]) if pages else None
        if text is None:
            raise MigrateError(f"page {p['path']} is not UTF-8")
        out.setdefault(p["path"], []).append(text)
    if plan["_index"] is not None:
        out.setdefault("index.md", []).append(plan["_index"])
    c = plan["counts"]
    log_rel = vl.LOG_FILE
    log = out[log_rel][-1] if log_rel in out else (read_text(vault, log_rel) or "")
    if log and not log.endswith("\n"):
        log += "\n"
    log += (f"\n## [{today}] migrate | layout migration to the five rooms: {c['moves']} moves, {c['rewrites']} link "
            f"rewrites, {c['dead_links']} dead links left, {c['gitkeep_deleted']} .gitkeep deleted\n")
    out.setdefault(log_rel, []).append(log)
    return out


def _apply_steps(vault: Path, plan: dict, pages: Path | None, today: str, base: str,
                 baseline: int, page_paths: list[str], manifest: Path) -> tuple[dict, list[str]]:
    commits = {"base": base, "c2": None, "c3": None, "c4": None}

    # C2: the ignore line, committed before anything verbatim moves.
    if plan["gitignore_add"]:
        gi = read_text(vault, ".gitignore") or ""
        if gi and not gi.endswith("\n"):
            gi += "\n"
        store_note(vault / ".gitignore", gi + "".join(f"{ln}\n" for ln in plan["gitignore_add"]))
        stage(vault, [".gitignore"])
        commits["c2"] = commit(vault, C2_MSG)
    _checkpoint("c2")

    # C3: the moves. Plain moves (Episodes, untracked files) first; ignored ones are never staged.
    n = 0
    plain = [m for m in plan["moves"] if m["kind"] == "plain"]
    for mv in plain:
        move_file(vault, mv["from"], mv["to"])
        n += 1
        _checkpoint(f"move:{n}")
    ign = ignored(vault, [m["to"] for m in plain])
    paths = [m["to"] for m in plain if m["to"] not in ign]
    for mv in plan["moves"]:
        if mv["kind"] == "git":
            move_file(vault, mv["from"], mv["to"])
            paths += [mv["from"], mv["to"]]
        elif mv["kind"] == "delete":
            (vault / mv["from"]).unlink()
            paths.append(mv["from"])
        else:
            continue
        n += 1
        _checkpoint(f"move:{n}")
    for rel in plan["gitkeep_created"]:
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        store_note(vault / rel, "")
        paths.append(rel)
    prune_empty(vault, source_tops())
    stage(vault, paths)
    commits["c3"] = commit(vault, C3_MSG)
    _checkpoint("c3")

    # C4: links, filters, items, pages, index and the log entry.
    paths = []
    n = 0

    def put(rel: str, text: str) -> None:
        nonlocal n
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        store_note(vault / rel, text)
        paths.append(rel)
        n += 1
        _checkpoint(f"edit:{n}")

    for rel, text in plan["_edits"].items():
        put(rel, text)
    for p in plan["pages"]:
        text = load_note(pages / p["path"]) if pages else None
        if text is None:
            raise MigrateError(f"page {p['path']} is not UTF-8")
        put(p["path"], text)
    if plan["_index"] is not None:
        put("index.md", plan["_index"])
    c = plan["counts"]
    log_rel = vl.LOG_FILE
    log = read_text(vault, log_rel) or ""
    if log and not log.endswith("\n"):
        log += "\n"
    log += (f"\n## [{today}] migrate | layout migration to the five rooms: {c['moves']} moves, {c['rewrites']} link "
            f"rewrites, {c['dead_links']} dead links left, {c['gitkeep_deleted']} .gitkeep deleted\n")
    put(log_rel, log)

    # The post-state, before the last commit: every move landed, and no more broken links than before.
    _checkpoint("verify")
    moved = [mv for mv in plan["moves"] if mv["kind"] != "delete"]
    missing = [mv["to"] for mv in moved if not (vault / mv["to"]).is_file()]
    pages_low = {x.casefold() for x in page_paths}
    left = [mv["from"] for mv in moved
            if mv["from"].casefold() != mv["to"].casefold() and mv["from"].casefold() not in pages_low
            and (vault / mv["from"]).exists()]
    if missing or left:
        raise MigrateError(f"the moves did not land: {len(missing)} targets missing, {len(left)} sources "
                           f"still there ({', '.join((missing + left)[:5])})")
    after = count_broken_links(vault, exclude=page_paths)
    if after > baseline:
        raise MigrateError(f"broken links would rise from {baseline} to {after}")

    ign = ignored(vault, paths)
    stage(vault, [p for p in paths if p not in ign])
    commits["c4"] = commit(vault, C4_MSG)
    _checkpoint("c4")

    home = read_text(vault, "Home.md")
    unresolved = []
    if home is not None:
        res = Resolver(walk(vault) + [f for f in tracked_files(vault)])
        for m in WIKILINK.finditer(home):
            if m.group(1).startswith("!") and res.resolve(m.group(2)) is None:
                unresolved.append(_norm_target(m.group(2)))
    out = public(plan)
    out["applied"] = {"date": today, "commits": commits, "pages": plan["pages"],
                      "created": plan["gitkeep_created"], "unresolved_home_embeds": unresolved}
    write_manifest(manifest, out)
    _checkpoint("manifest")
    return commits, unresolved


def _new_tops(vault: Path, base: str, rels) -> list[str]:
    """For each path, its highest folder that the base commit does not have: what the Apply created."""
    have = {d.casefold() for d in git(vault, "ls-tree", "-r", "-d", "--name-only", "-z", base).split("\0")
            if d}
    tops = set()
    for rel in rels:
        parts = rel.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            f = "/".join(parts[:i])
            if f.casefold() not in have:
                tops.add(f)
                break
    return sorted(tops)


KEEP_REF = "refs/meridian/e124-recover-"


def later_commits(vault: Path, base: str) -> list[str]:
    """The commits on HEAD since the marker's base that the Apply did not make, as "hash subject".

    The Apply makes C2, C3 and C4 in that order (C2 only when the ignore line is missing), so they lead
    the range; anything else, or anything after a commit that is not one of them, is later work: a pass
    that ran between a kill and the recovery commits the half-moved tree with its own notes."""
    head = git(vault, "rev-parse", "HEAD").strip()
    if not git_ok(vault, "merge-base", "--is-ancestor", base, "HEAD"):
        return [f"{head[:12]} (HEAD is not on top of the Apply's base {base[:12]})"]
    rows = [ln.split(" ", 1) for ln in git(vault, "log", "--reverse", "--format=%H %s",
                                         f"{base}..HEAD").splitlines() if ln]
    ours, at = [C2_MSG, C3_MSG, C4_MSG], -1
    for i, (sha, subject) in enumerate(rows):
        subject = OLD_MSGS.get(subject, subject)
        n = ours.index(subject) if subject in ours else -1
        if n <= at:
            return [f"{c[:12]} {(rest or [''])[0]}" for c, *rest in rows[i:]]
        at = n
    return []


def recover(vault: Path, own: bool = False, keep_later: bool = False) -> int:
    """Roll an interrupted Apply back to the commit it started from, by its marker. 0 when no marker,
    5 when rolled back; MigrateError when it cannot (the marker then stays).

    It never resets over a commit the Apply did not make: with one on HEAD it refuses, unless
    keep_later, which first saves HEAD under refs/meridian/e124-recover-<time>."""
    mark = marker_path(vault)
    if not mark.exists():
        print("no interrupted Apply is recorded: nothing to recover")
        return 0
    mk = read_manifest(mark)
    pid = mk.get("pid")
    if not own and pid and _pid_alive(int(pid)):
        start = mk.get("pid_start")
        if start is None:
            raise MigrateError(
                f"a process with pid {pid} is still running, and {mark} does not record when the "
                "Apply's process started: if it is not the migrator (python), the OS gave its pid to "
                "another process; run this again in a minute. If it is the migrator, let it finish "
                "or end it, then run --recover")
        if _proc_start(int(pid)) == start:
            raise MigrateError(f"the Apply that wrote {mark} is still running (pid {pid}, started when "
                               "the marker says): let it finish or end it, then run --recover")
        # Otherwise the OS gave the dead Apply's pid to another process: nothing of ours runs.
    base = mk["base"]
    later = later_commits(vault, base)
    kept = ""
    if later and not keep_later:
        raise MigrateError(
            f"refusing to roll back: {len(later)} commit(s) on HEAD were not made by the stopped Apply "
            f"({'; '.join(later[:5])}{'; ...' if len(later) > 5 else ''}). A pass that ran after the "
            f"stop commits the half-moved tree with its own work, and a reset to {base[:12]} would drop "
            "it. Nothing was changed; the marker stays. To roll back and keep that work under a ref, "
            f"run: migrate_layout.py --path \"{vault}\" --recover --keep-later. After the next Apply, "
            "take each note back from the ref it prints (git show --stat <ref>, then git checkout <ref> "
            "-- <path>).")
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if later:
        kept = KEEP_REF + stamp
        git(vault, "update-ref", kept, "HEAD")
        print(f"kept HEAD under {kept}: {len(later)} later commit(s) ({'; '.join(later[:5])}). "
              f"See them with git -C \"{vault}\" show --stat {kept}")
    # The whole work tree, before anything changes: edits made after the stop (Obsidian, capture
    # appending to a committed inbox file) are uncommitted, and the reset below would drop them.
    wt_ref = save_worktree(vault, WT_REF + stamp)
    if wt_ref:
        print(f"saved the work tree as the stop left it under {wt_ref} (the stopped Apply's own changes "
              f"too): git -C \"{vault}\" show --stat {wt_ref}; one file back with git -C \"{vault}\" "
              f"checkout {wt_ref} -- <path>")
    edits, clash, foreign, recreated = later_edits(vault, mk)
    lock = git_dir(vault) / "index.lock"
    if lock.exists():
        lock.unlink()
        print("removed a stale .git/index.lock, left by the stopped Apply's git")
    # 0. A file made after the stop at a path the Apply moved a note away from (Obsidian re-creating
    #    today's daily note) is new, not an edit: it steps aside so the original can move back, and
    #    comes back beside it under another name (step 5b). Its bytes are in memory and in the ref.
    for rel in recreated:
        (vault / rel).unlink()
    on_base = lambda p: git_ok(vault, "cat-file", "-e", f"{base}:{p}")  # noqa: E731
    # 1. What the Apply wrote at paths that were free: its new pages and keep files. A new page can sit
    #    where a moved file was (Home.md): if that file has not moved yet, the file there is the original.
    src_to = {mv["from"].casefold(): mv["to"] for mv in mk["moves"]}
    for rel in [*mk.get("pages_new", []), *mk.get("created", [])]:
        if not (vault / rel).is_file():
            continue
        to = src_to.get(rel.casefold())
        if to is not None and not (vault / to).is_file():
            continue
        (vault / rel).unlink()
    # 2. Every move back, last first.
    back = 0
    for mv in reversed(mk["moves"]):
        src, dst = vault / mv["to"], vault / mv["from"]
        if not src.is_file():
            continue
        if mv["from"].casefold() == mv["to"].casefold():
            if src.resolve().name != dst.name:
                src.rename(dst)
                back += 1
            continue
        if dst.exists():
            continue
        move_file(vault, mv["to"], mv["from"])
        back += 1
    # 3. Untracked files C4 edited get their old bytes from the marker.
    for rel, text in (mk.get("originals") or {}).items():
        if text is not None and (vault / rel).is_file():
            store_note(vault / rel, text)
    # 3b. Temp files a kill left mid-write: note_file.store_note writes .<name>.<random>.tmp beside the
    #     note and renames it into place.
    for rel in mk.get("written", []):
        name = rel.rpartition("/")[2]
        d = (vault / rel).parent
        if d.is_dir():
            for t in d.glob(f".{glob.escape(name)}.*.tmp"):
                if t.is_file():
                    t.unlink()
    # 4. Tracked files and the commits: back to the base.
    git(vault, "reset", "-q", "--hard", base)
    for rel in mk.get("deleted_untracked", []):
        if not (vault / rel).exists():
            (vault / rel).parent.mkdir(parents=True, exist_ok=True)
            store_note(vault / rel, "")
    # 5. New capture output in an inbox the Apply created goes to the old inbox.
    swept = 0
    if not on_base(vl.SOURCES_INBOX):
        for rel in walk(vault, vl.SOURCES_INBOX):
            dst = OLD_INBOX + rel[len(vl.SOURCES_INBOX):]
            if not (vault / dst).exists():
                move_file(vault, rel, dst)
                swept += 1
    targets = [mv["to"] for mv in mk["moves"]] + mk.get("created", []) + mk.get("pages_new", [])
    prune_empty(vault, _new_tops(vault, base, targets))
    # 5b. The edits made after the stop, back on the pre-Apply files.
    beside = {rel: _free_beside(vault, rel, stamp) for rel in recreated}
    for rel, data in [*edits.items(), *((beside[r], b) for r, b in recreated.items())]:
        (vault / rel).parent.mkdir(parents=True, exist_ok=True)
        tmp = (vault / rel).with_name(f".{(vault / rel).name}.e124-recover.tmp")
        tmp.write_bytes(data)
        tmp.replace(vault / rel)
    # 6. Check, then clear. Paths the Apply never touched, and the edits put back, are not its own.
    head = git(vault, "rev-parse", "HEAD").strip()
    mine = set(edits) | set(foreign) | set(beside.values())
    dirty = [x for x in dirty_paths(vault) if x not in mine]
    absent = [mv["from"] for mv in mk["moves"] if not (vault / mv["from"]).exists()]
    if head != base or dirty or absent:
        raise MigrateError(f"the rollback is incomplete (HEAD {head[:12]}, base {base[:12]}; "
                           f"{len(dirty)} changed paths, {len(absent)} files not back: "
                           f"{', '.join((dirty + absent)[:5])}). The marker {mark} stays"
                           + (f"; the work tree as the stop left it is under {wt_ref}" if wt_ref else "")
                           + ".")
    mf = Path(mk.get("manifest") or "")
    if mk.get("manifest") and mf.is_file():
        data = read_manifest(mf)
        if data.pop("applied", None) is not None or "rolled_back" not in data:
            data["rolled_back"] = dt.datetime.now().isoformat(timespec="seconds")
            write_manifest(mf, data)
    mark.unlink()
    print(f"recovered: the interrupted Apply is rolled back; the vault is at {base[:12]} as before it "
          f"started ({back} files moved back" + (f", {swept} new inbox files to {OLD_INBOX}" if swept
                                                 else "") + ")"
          + (f"; the later commits are kept under {kept}" if kept else ""))
    if edits:
        print(f"re-applied {len(edits)} edit(s) made after the stop, uncommitted: "
              + ", ".join(sorted(edits)[:10]) + (" ..." if len(edits) > 10 else ""))
    if clash:
        print(f"not re-applied: {len(clash)} edit(s) made after the stop clash with the Apply's own "
              f"change, so the pre-Apply file is back; each edit is in {wt_ref}: "
              + "; ".join(clash[:10]) + (" ..." if len(clash) > 10 else ""))
    if beside:
        print(f"{len(beside)} file(s) were made after the stop where the Apply had moved a note away; "
              "the original note is back at its path and the new file is beside it, uncommitted (both "
              f"are also in {wt_ref}): "
              + "; ".join(f"{r} -> {b}" for r, b in sorted(beside.items())[:10])
              + (" ..." if len(beside) > 10 else ""))
    if foreign:
        print(f"{len(foreign)} path(s) are not the Apply's and were left as they are (commit or move "
              "them): " + ", ".join(sorted(foreign)[:10]) + (" ..." if len(foreign) > 10 else ""))
    return 5


def _free_beside(vault: Path, rel: str, stamp: str) -> str:
    """A free path next to rel: "<stem> (recovered <stamp>)<suffix>", numbered when that is taken."""
    folder, _, name = rel.rpartition("/")
    stem, suffix = (name.rsplit(".", 1)[0], "." + name.rsplit(".", 1)[1]) if "." in name[1:] else (name, "")
    n = 1
    while True:
        cand = f"{stem} (recovered {stamp}{'' if n == 1 else f' {n}'}){suffix}"
        out = f"{folder}/{cand}" if folder else cand
        if not (vault / out).exists():
            return out
        n += 1


WT_REF = "refs/meridian/e124-recover-wt-"


def save_worktree(vault: Path, ref: str) -> str | None:
    """Commit the whole work tree (tracked changes and untracked files, not ignored ones) with a
    temporary index, on top of HEAD, under ref. The real index and the files are not touched. None
    when there is nothing to save."""
    if not git(vault, "status", "--porcelain", "--untracked-files=all").strip():
        return None
    with tempfile.TemporaryDirectory(prefix="meridian-layout-") as td:
        env = {"GIT_INDEX_FILE": str(Path(td) / "index")}
        git_bytes(vault, "read-tree", "HEAD", env_extra=env)
        git_bytes(vault, "add", "-A", env_extra=env)
        tree = git_bytes(vault, "write-tree", env_extra=env).decode().strip()
        c = git_bytes(vault, "commit-tree", tree, "-p", "HEAD", "-m",
                      "Layout migration --recover: the work tree as the stopped Apply left it",
                      env_extra=env).decode().strip()
    git(vault, "update-ref", ref, c)
    return ref


def _merge3(vault: Path, ours: bytes, base: bytes, theirs: bytes) -> bytes | None:
    """git merge-file: theirs' change from base, on top of ours; None when the two clash."""
    with tempfile.TemporaryDirectory(prefix="meridian-layout-") as td:
        f = {}
        for k, b in (("ours", ours), ("base", base), ("theirs", theirs)):
            f[k] = Path(td) / k
            f[k].write_bytes(b)
        r = subprocess.run(["git", "-C", str(vault), "merge-file", "-p", "-q", str(f["ours"]),
                            str(f["base"]), str(f["theirs"])], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def later_edits(vault: Path, mk: dict) -> tuple[dict[str, bytes], list[str], list[str],
                                                dict[str, bytes]]:
    """Read before the rollback: what changed after the stop, by someone other than the Apply.

    Each changed path holds either a text the Apply put there (its pre-Apply bytes, moved, or one of
    the planned texts) or someone else's edit. An edit comes back as (pre-Apply path, bytes to write
    after the rollback): the pre-Apply text plus the edit, by a plain append or a three-way merge.
    Returns (edits, clashes, foreign, recreated): clashes cannot merge and are only named (the work-tree
    ref has them); foreign paths are not the Apply's at all (a new note) and are left as they are;
    recreated files sit where the Apply had moved a note away: they are new
    files, never edits of that note, and go beside it."""
    base = mk["base"]
    to_from = {mv["to"]: mv["from"] for mv in mk["moves"]}
    froms = {mv["from"] for mv in mk["moves"]}
    planned = mk.get("planned") or {}
    deleted = set(mk.get("deleted", [])) | set(mk.get("deleted_untracked", []))
    created = set(mk.get("created", [])) | set(mk.get("pages_new", []))
    originals = mk.get("originals") or {}
    temp = {((vault / r).parent, r.rpartition("/")[2]) for r in mk.get("written", [])}
    footprint = set(to_from) | froms | set(planned) | deleted | created
    from_to = {mv["from"]: mv["to"] for mv in mk["moves"]}
    in_base = set(git(vault, "ls-tree", "-r", "--name-only", "-z", base).split("\0"))
    in_head = set(git(vault, "ls-tree", "-r", "--name-only", "-z", "HEAD").split("\0"))

    def moved_away(rel: str) -> bool:
        to = from_to.get(rel)
        if to is None or to.casefold() == rel.casefold():
            return False
        return (vault / to).exists() or (rel in in_base and rel not in in_head)

    recreated: dict[str, bytes] = {}
    changed = []
    for e in git(vault, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames").split("\0"):
        if len(e) >= 4:
            changed.append((e[:2], e[3:]))
    old_of = {rel: to_from.get(rel, rel) for _, rel in changed}
    blobs = cat_blobs(vault, sorted({f"{base}:{o}" for o in old_of.values()}
                                    | {b for _, rel in changed for b in planned.get(rel, [])}))
    sweep = not git_ok(vault, "cat-file", "-e", f"{base}:{vl.SOURCES_INBOX}")
    edits: dict[str, bytes] = {}
    clash: list[str] = []
    foreign: list[str] = []
    for code, rel in changed:
        old = old_of[rel]
        name = rel.rpartition("/")[2]
        if name.startswith(".") and name.endswith(".tmp") and any(
                (vault / rel).parent == d and name.startswith(f".{n}.") for d, n in temp):
            continue  # a temp file the kill left mid-write: step 3b deletes it
        if rel not in footprint and sweep and is_under(rel, vl.SOURCES_INBOX) and code == "??":
            continue  # new capture output: step 5 sweeps it to the old inbox
        p = vault / rel
        now = p.read_bytes() if p.is_file() else None
        orig = blobs.get(f"{base}:{old}")
        if orig is None and old in originals and originals[old] is not None:
            orig = originals[old].encode("utf-8")
        apply_texts = [blobs.get(b) for b in planned.get(rel, [])]
        apply_texts = [t for t in apply_texts if t is not None]
        if rel not in footprint:
            if now is None or orig is None:
                if orig is None:
                    foreign.append(rel)  # a new file: it stays where it is
                else:
                    clash.append(f"{rel} (deleted after the stop; it is back)")
            elif now != orig:
                edits[old] = now
            continue
        if now is None:
            if rel in froms or rel in deleted or (rel in to_from and not apply_texts):
                continue  # moved away, or deleted by the Apply
            clash.append(f"{rel} (deleted after the stop; the pre-Apply file is back)")
            continue
        if now in apply_texts:
            continue  # the Apply's own (a page installed where a moved note was)
        if moved_away(rel):
            recreated[rel] = now  # a new file where the note was; the note itself moved
            continue
        if (orig is not None and now == orig) or (rel in created and now == b""):
            continue  # the Apply's own
        if orig is None:
            if rel in to_from and old not in originals:
                continue  # an untracked file moved back as it is, edit and all
            clash.append(f"{rel} (a file the Apply created, edited after the stop)")
            continue
        merged = None
        for b in [*reversed(apply_texts), orig]:
            if now.startswith(b):
                merged = orig + now[len(b):]
                break
        if merged is None and not apply_texts:
            merged = now  # the Apply writes nothing here: the edit is the whole change
        if merged is None:
            for b in reversed(apply_texts):
                merged = _merge3(vault, orig, b, now)
                if merged is not None:
                    break
        if merged is None:
            clash.append(rel if old == rel else f"{rel} (pre-Apply path {old})")
        elif merged != orig:
            edits[old] = merged
    return edits, clash, foreign, recreated


# ---- the clean window ---------------------------------------------------------------------------

def _applied(manifest: Path) -> dict:
    m = read_manifest(manifest)
    a = m.get("applied")
    if not a or not a.get("commits", {}).get("c4"):
        raise MigrateError(f"{manifest} records no Apply")
    return m


def clean_window(vault: Path, manifest: Path) -> tuple[bool, list[str]]:
    m = _applied(manifest)
    commits = m["applied"]["commits"]
    start, c4 = commits["base"], commits["c4"]
    changed = {p.casefold() for p in
               git(vault, "diff", "--name-only", "--no-renames", "-z", start, c4).split("\0") if p}
    later = [p for p in git(vault, "log", f"{c4}..HEAD", "--name-only", "--no-renames", "--format=",
                            "-z").replace("\n", "\0").split("\0") if p]
    later += dirty_paths(vault)
    # The rooms the Apply created: target folders the start commit does not have (one ls-tree).
    rooms = set(_new_tops(vault, start, [mv["to"] for mv in m["moves"] if mv["kind"] != "delete"]))
    hits = sorted({p for p in later if p.casefold() in changed or any(is_under(p, r) for r in rooms)})
    return not hits, hits


# ---- reverse ------------------------------------------------------------------------------------

def journal_origin(vault: Path, rel: str) -> str:
    name = rel.rpartition("/")[2]
    kind = str(an.read_front(read_text(vault, rel) or "").get("type") or "").casefold()
    if name.casefold().startswith("vault health"):
        return "Knowledge"
    if kind == "daily" or re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name):
        return "Daily"
    if kind in ("review", "weekly-review", "weekly"):
        return "Reviews"
    return "Dev Logs"


def reverse_target(vault: Path, rel: str) -> str | None:
    for new, old in REVERSE_FOLDERS:
        if is_under(rel, new):
            sub = rel[len(new) + 1:]
            if old is None:
                return f"{journal_origin(vault, rel)}/{sub}"
            return f"{old}/{sub}"
    return None


def inverse_folder(folder: str) -> str | None:
    f = folder.strip().strip("/")
    for new, old in REVERSE_FOLDERS:
        if f.casefold() == new.casefold() or f.casefold().startswith(new.casefold() + "/"):
            return (old or "Daily") + f[len(new):]
    return None


def reverse(vault: Path, manifest: Path, pre_ref: str) -> int:
    m = _applied(manifest)
    dirty = [p for p in dirty_paths(vault)]
    if dirty:
        raise MigrateError("the vault has uncommitted changes (commit a snapshot first): "
                           + ", ".join(dirty[:5]))
    commits = m["applied"]["commits"]
    ref = pre_ref if git_ok(vault, "rev-parse", "-q", "--verify", f"{pre_ref}^{{commit}}") \
        else commits["base"]
    c4 = commits["c4"]
    ref_has = lambda p: git_ok(vault, "cat-file", "-e", f"{ref}:{p}")  # noqa: E731
    blob = lambda r, p: git(vault, "rev-parse", "-q", "--verify", f"{r}:{p}", check=False).strip()  # noqa: E731

    # Human items and ideas C4 edited (key, due, status: idea) go back to their pre-e124 text in step 3,
    # unless they changed since the Apply: then they keep the edit. The tree is clean, so HEAD is disk.
    back_to = {mv["to"]: mv["from"] for mv in m["moves"] if mv["kind"] != "delete"}
    restore_edited: list[str] = []
    kept_edited: list[str] = []
    for rel in sorted({h["path"] for h in m["human"]} | set(m["ideas"])):
        if blob("HEAD", rel) and blob("HEAD", rel) == blob(c4, rel):
            restore_edited.append(back_to.get(rel, rel))
        elif blob("HEAD", rel):
            kept_edited.append(rel)

    head_before = git(vault, "rev-parse", "HEAD").strip()

    # 0. Files the Apply created: new pages and keep files. A new page can sit where an old file used to be
    #    (Home.md). Once that old file is back there (an earlier run, or a run that was killed after step 1)
    #    the file at the path is the old one, and it stays: it is deleted only while it is still C4's page.
    old_at = {mv["from"].casefold(): mv["to"] for mv in m["moves"] if mv["kind"] != "delete"}
    for p in m["applied"].get("pages", []):
        if p["existed"] or not (vault / p["path"]).is_file():
            continue
        archived = old_at.get(p["path"].casefold())
        if archived and not (vault / archived).exists() and blob("HEAD", p["path"]) != blob(c4, p["path"]):
            continue
        (vault / p["path"]).unlink()
    for rel in m["applied"].get("created", []):
        if (vault / rel).is_file():
            (vault / rel).unlink()

    # 1. Move back by the manifest, then whatever else sits in a room the Apply created.
    moved: list[tuple[str, str]] = []
    skipped: list[str] = []
    taken: set[str] = set()
    for mv in reversed(m["moves"]):
        if mv["kind"] == "delete" or not (vault / mv["to"]).is_file():
            continue
        if (vault / mv["from"]).exists():
            skipped.append(f"{mv['to']} (its old path {mv['from']} is taken)")
            taken.add(mv["to"])
            continue
        move_file(vault, mv["to"], mv["from"])
        moved.append((mv["to"], mv["from"]))
    for rel in walk(vault):
        dst = reverse_target(vault, rel)
        if dst is None or rel in taken:
            continue
        if (vault / dst).exists():
            skipped.append(f"{rel} (its old-folder path {dst} is taken)")
            continue
        move_file(vault, rel, dst)
        moved.append((rel, dst))
    prune_empty(vault, [new for new, _ in REVERSE_FOLDERS] + [vl.SOURCES_EPISODES.rpartition("/")[0],
                                                              vl.BASES.rpartition("/")[0]])

    # 2. Inverse link and filter rewrites on every note, including notes edited since.
    files = walk(vault)
    path_map = {new.casefold(): old for new, old in moved}
    name_map = {}
    for new, old in moved:
        nn, on = new.rpartition("/")[2], old.rpartition("/")[2]
        if nn.casefold() != on.casefold():
            name_map[nn.casefold()] = on
            if nn.endswith(".md") and on.endswith(".md"):
                name_map[nn[:-3].casefold()] = on[:-3]
    before = Resolver([*files, *(new for new, _ in moved)])
    for rel in files:
        if not rel.casefold().endswith(TEXT_SUFFIXES):
            continue
        if is_under(rel, "Knowledge/Sessions") or is_under(rel, "Episodes"):
            continue
        text = read_text(vault, rel)
        if text is None:
            continue
        new, _, _ = rewrite_links(text, path_map, name_map, before)
        if rel.casefold().endswith(".base"):
            new, _ = rewrite_filters(new, inverse_folder)
        if new != text:
            store_note(vault / rel, new)

    # 3. What the moves and the inverse rewrites cannot give back comes from the pre-e124 tag, and each
    #    one is named: index.md (C4 rebuilt it), every page C4 replaced, each moved .base whose filters
    #    C4 rewrote (the inverse folder map is not one-to-one), and the Human items and ideas above. A note C4 only touched for links (Home.md, _CLAUDE.md) is not restored:
    #    step 2 inverted its links, and edits made since the Apply stay.
    c3 = commits.get("c3") or commits["base"]
    restore: dict[str, str | None] = {"index.md": "index.md"}
    replaced = {p["path"].casefold() for p in m["applied"].get("pages", []) if p["existed"]}
    for p in m["applied"].get("pages", []):
        if p["existed"]:
            restore[p["path"]] = p["path"]
    for mv in m["moves"]:
        if mv["kind"] == "delete":
            continue
        # A moved .base C4 rewrote, or a moved file a page replaced (the inbox README): step 1 has put
        # C4's text back at the old path, and only the pre-e124 tag has the original.
        if not (mv["from"].endswith(".base") or mv["to"].casefold() in replaced):
            continue
        if blob(c3, mv["to"]) != blob(c4, mv["to"]):
            restore[mv["from"]] = mv["to"]
    for rel in restore_edited:
        restore[rel] = None
    # log.md is rebuilt in step 4 from the tag plus the entries written since the Apply; restoring it
    # here would throw those entries away before step 4 reads them.
    restore.pop(vl.LOG_FILE, None)
    # A new page that took an old file's path (Home.md): if no file is there, an earlier run lost it.
    for p in m["applied"].get("pages", []):
        if not p["existed"] and p["path"].casefold() in old_at and not (vault / p["path"]).exists():
            restore[p["path"]] = None
    label = pre_ref if ref == pre_ref else ref[:12]
    said: list[str] = []
    for rel, post in sorted(restore.items()):
        if ref_has(rel):
            git(vault, "checkout", ref, "--", rel)
            line = f"restored from {label}: {rel}"
        elif (vault / rel).is_file():
            (vault / rel).unlink()
            line = f"removed (not in {label}): {rel}"
        else:
            continue
        if post and blob(head_before, post) and blob(head_before, post) != blob(c4, post):
            line += f"; your edits since the Apply are in {head_before[:12]}"
        said.append(line)
    # The keep files the Apply deleted, where nothing has taken their place.
    for mv in m["moves"]:
        if mv["kind"] == "delete" and not (vault / mv["from"]).exists() and ref_has(mv["from"]):
            git(vault, "checkout", ref, "--", mv["from"])

    # 4. log.md from the tag, plus the entries written since the Apply.
    log_rel = vl.LOG_FILE
    now = read_text(vault, log_rel) or ""
    at_c4 = git(vault, "show", f"{c4}:{log_rel}", check=False)
    old_log = git(vault, "show", f"{ref}:{log_rel}", check=False) if ref_has(log_rel) else ""
    seen = set(_log_blocks(at_c4))
    later = [b for b in _log_blocks(now) if b not in seen]
    if old_log or later:
        text = old_log
        for b in later:
            if text and not text.endswith("\n"):
                text += "\n"
            text += "\n" + b.strip("\n") + "\n"
        store_note(vault / log_rel, text)

    git(vault, "add", "-A")
    sha = commit(vault, REVERSE_MSG)
    print(f"reverse: {len(moved)} files moved back, pages restored from {ref[:12]}; commit {sha or '-'}")
    for s in said:
        print(f"  {s}")
    for s in skipped:
        print(f"  not moved: {s}")
    for rel in kept_edited:
        print(f"  kept its key/status edit (changed since the Apply): {rel}")
    return 0


def _log_blocks(text: str) -> list[str]:
    """log.md split into its '## [date] ...' entries (the text before the first entry is dropped)."""
    blocks, cur = [], None
    for ln in text.replace("\r\n", "\n").split("\n"):
        if ln.startswith("## ["):
            if cur is not None:
                blocks.append("\n".join(cur).rstrip("\n"))
            cur = [ln]
        elif cur is not None:
            cur.append(ln)
    if cur is not None:
        blocks.append("\n".join(cur).rstrip("\n"))
    return blocks


def check_bases(vault: Path) -> list[str]:
    """Folder filters in the live bases that name a folder which does not exist."""
    bad = []
    for rel in walk(vault, vl.BASES):
        if not rel.endswith(".base"):
            continue
        for mm in FOLDER_FILTER.finditer(read_text(vault, rel) or ""):
            if not (vault / mm.group(3)).is_dir():
                bad.append(f"{rel}: {mm.group(3)}")
    return bad


# ---- CLI ----------------------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Migrate a vault into the five rooms "
                                             "(dry run unless --apply)")
    ap.add_argument("--path", required=True, help="the vault")
    ap.add_argument("--manifest", help="manifest file (default: <vault>/.claude-runs/"
                                       "e124-manifest-<time>.json for a dry run)")
    ap.add_argument("--pages", help="a folder of pages to install at the same vault paths (in the "
                                    "last commit)")
    ap.add_argument("--today", default=dt.date.today().isoformat())
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="apply the manifest's dry run")
    mode.add_argument("--clean-window", action="store_true",
                      help="exit 0 when a plain revert of the migration's commits is still safe, 1 "
                           "when not")
    mode.add_argument("--reverse", action="store_true", help="undo an Apply by its manifest")
    mode.add_argument("--recover", action="store_true",
                      help="roll back an Apply that was stopped partway (exit 5), by the marker it "
                           "left in .git; exit 0 when there is none. It deletes a stale "
                           ".git/index.lock, so run it through windows/migrate-layout.ps1 (which holds "
                           "the locks), or when no pass or other git runs in the vault. It refuses "
                           "when HEAD holds commits the Apply did not make")
    ap.add_argument("--keep-later", action="store_true",
                    help="with --recover: keep commits made after the stop under "
                         "refs/meridian/e124-recover-<time>, then roll back")
    ap.add_argument("--skip-open-check", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--pre-ref", default=PRE_TAG, help="the snapshot tag (default pre-e124)")
    a = ap.parse_args(argv)
    program_search.pin_program_search(a.path)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    vault = Path(a.path).resolve()
    pages = Path(a.pages).resolve() if a.pages else None
    try:
        if not git_ok(vault, "rev-parse", "--is-inside-work-tree"):
            raise MigrateError(f"{vault} is not a git work tree")
        if a.keep_later and not a.recover:
            raise MigrateError("--keep-later goes with --recover only")
        if a.recover:
            return recover(vault, keep_later=a.keep_later)
        if marker_path(vault).exists():
            raise MigrateError(f"an Apply was stopped partway on this vault ({marker_path(vault)}); "
                               "nothing else runs until it is rolled back: migrate_layout.py --path "
                               f"\"{vault}\" --recover")
        if a.clean_window or a.reverse or a.apply:
            if not a.manifest:
                raise MigrateError("--manifest is required")
            mf = Path(a.manifest)
            if a.apply:
                return apply(vault, mf, pages, a.today, check_open=not a.skip_open_check)
            if a.reverse:
                return reverse(vault, mf, a.pre_ref)
            clean, hits = clean_window(vault, mf)
            if clean:
                print("clean: nothing committed since the Apply touches a path it changed")
                return 0
            print(f"not clean: {len(hits)} paths changed since the Apply overlap it")
            for h in hits:
                print(f"  {h}")
            return 1
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        mf = Path(a.manifest) if a.manifest else vault / ".claude-runs" / f"e124-manifest-{stamp}.json"
        plan = make_plan(vault, pages, a.today)
        write_manifest(mf, public(plan))
        print_plan(plan, mf)
        return 0
    except MigrateError as e:
        print(f"ERROR {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
