"""Structural health scan of a vault: what is broken in its shape, found by code alone.

    python scripts/vault_health.py --path <vault> [--json]

Checks, one label each in the report's `counts`: wanted notes, missing attachments, dangling
block anchors, orphans, frontmatter, tags, rooms, duplicates, empty folders and template
leftovers. The scan reads the vault and nothing else: it never writes a note, never reads an
index file and never calls a model. Progress goes to stderr; stdout holds the report alone.
Exit 0 once the scan has run, findings or not; 2 for bad arguments or a missing folder.
"""

from __future__ import annotations

import argparse
import difflib
import json
import posixpath
import re
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import unquote

# Run as a script, even under `python -I`: the sibling modules sit in this folder.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import vault_layout
import vault_scan

LABELS = (
    "wanted_note",
    "missing_attachment",
    "dangling_anchor",
    "orphan",
    "frontmatter",
    "tag",
    "room",
    "duplicate",
    "empty_folder",
    "template_leftover",
)
SEVERITY = {
    "wanted_note": "warning",
    "missing_attachment": "warning",
    "dangling_anchor": "warning",
    "orphan": "info",
    "frontmatter": "warning",
    "tag": "warning",
    "room": "info",
    "duplicate": "warning",
    "empty_folder": "info",
    "template_leftover": "warning",
}
_RANK = {"error": 0, "warning": 1, "info": 2}

# File types a link may point at besides notes. A dotted title outside this
# list (`[[Release 2.1]]`) is read as a note name.
ATTACHMENT_SUFFIXES = frozenset(
    "png jpg jpeg gif svg webp bmp tif tiff ico heic avif "
    "pdf txt csv tsv json yaml yml xml html htm "
    "mp3 wav m4a ogg flac aac mp4 webm mov mkv avi "
    "doc docx xls xlsx ppt pptx odt ods zip canvas base excalidraw".split()
)

_WIKI = re.compile(r"(!?)\[\[([^\[\]\n]*)\]\]")
_MDLINK = re.compile(r"!?\[[^\]\n]*\]\(\s*<?([^()<>\n]+?)>?(?:\s+[\"'][^\"'\n]*[\"'])?\s*\)")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_FENCE = re.compile(r"(`{3,}|~{3,})")
_TICKS = re.compile(r"`+")
_BLOCK_ID = re.compile(r"(?:^|(?<=\s))\^([\w-]+)", re.M)
_TAG_OK = re.compile(r"[\w/-]+")
_NOT_WORD = re.compile(r"[\W_]+")
_SPACE = re.compile(r"\s+")
# `<` and `>` cannot be in a file name, so `[[<note>]]` is a syntax example in prose
_PLACEHOLDER = re.compile(r"<[^<>]*>")
_SHOW = 120


def _key(text: str) -> str:
    """Comparison form of a name: NFC, case-folded."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def _short(text: str) -> str:
    return text if len(text) <= _SHOW else text[: _SHOW - 3] + "..."


# ---- reading the vault -------------------------------------------------------------------------


@dataclass
class Note:
    rel: str
    text: str
    fm: dict
    fm_state: str
    body: str
    template: bool = False
    link_scan: bool = True
    _links: list | None = field(default=None, repr=False)
    _ids: set | None = field(default=None, repr=False)

    @property
    def stem(self) -> str:
        return self.rel.rsplit("/", 1)[-1][:-3]

    @property
    def folder(self) -> str:
        return self.rel.rsplit("/", 1)[0] if "/" in self.rel else ""

    def links(self) -> list:
        """(kind, target) pairs outside code: kind 'wiki' or 'md'."""
        if self._links is None:
            visible = _strip_code(self.text)
            found = [("wiki", m.group(2)) for m in _WIKI.finditer(visible)]
            found += [("md", m.group(1)) for m in _MDLINK.finditer(visible)]
            self._links = found
        return self._links

    def block_ids(self) -> set:
        if self._ids is None:
            self._ids = {m.casefold() for m in _BLOCK_ID.findall(self.text)}
        return self._ids


@dataclass
class _Scan:
    notes: dict
    files: list
    folders: dict


def _is_template(rel: str) -> bool:
    parts = rel.split("/")[:-1]
    return any(vault_scan.fold(p) == "templates" for p in parts) or vault_scan.path_under(
        rel, vault_layout.LAYOUT["templates"]
    )


def _scan(vault, excludes=None) -> _Scan:
    vault = Path(vault)
    config = vault_scan.load_user_config(vault)
    skip = set(vault_scan.BASE_EXCLUDE_DIRS) | set(config["exclude-dirs"]) | set(excludes or ())
    link_globs = list(vault_scan.DEFAULT_LINK_SCAN_EXCLUDES) + config["exclude-link-scan"]
    notes, files, folders = {}, [], {}
    for rel_dir, names, subdirs in vault_scan.walk(vault, skip, config["exclude-paths"]):
        folders[rel_dir] = (names, subdirs)
        for name in names:
            rel = f"{rel_dir}/{name}" if rel_dir else name
            if not name.lower().endswith(".md"):
                files.append(rel)
                continue
            try:
                text = vault_scan.read_note(vault / rel)
            except OSError as exc:
                print(f"skipped {rel}: {exc}", file=sys.stderr)
                continue
            fm_text, body = vault_scan.split_frontmatter(text)
            notes[rel] = Note(
                rel=rel,
                text=text,
                fm=vault_scan.parse_frontmatter(fm_text),
                fm_state=vault_scan.frontmatter_state(text),
                body=body,
                template=_is_template(rel),
                link_scan=not vault_scan.matches_glob(rel, link_globs),
            )
    return _Scan(notes, files, folders)


def load_vault(vault, excludes=None) -> dict:
    """Notes by vault-relative path (forward slashes). `excludes` adds folder
    names to skip on top of the base list and the vault's own config."""
    return _scan(vault, excludes).notes


# ---- code is not prose -------------------------------------------------------------------------


def _strip_spans(line: str) -> str:
    """Drop inline code. A span closes on a run of the same number of
    backticks on the same line; an unmatched run is plain text."""
    out, i = [], 0
    while True:
        m = _TICKS.search(line, i)
        if m is None:
            out.append(line[i:])
            return "".join(out)
        width = len(m.group())
        close = next((c for c in _TICKS.finditer(line, m.end()) if len(c.group()) == width), None)
        if close is None:
            out.append(line[i : m.end()])
            i = m.end()
            continue
        out.append(line[i : m.start()] + " ")
        i = close.end()


def _strip_code(text: str) -> str:
    """The text with fenced blocks and inline code spans blanked out, newlines kept."""
    out, fence = [], None
    for line in text.splitlines(keepends=True):
        lead = line.lstrip()
        m = _FENCE.match(lead)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1] and not lead[m.end():].strip():
                fence = None
            out.append("\n" if line.endswith("\n") else "")
            continue
        if m and not (m.group(1)[0] == "`" and "`" in lead[m.end():]):
            fence = (m.group(1)[0], len(m.group(1)))
            out.append("\n" if line.endswith("\n") else "")
            continue
        out.append(_strip_spans(line))
    return "".join(out)


# ---- resolving links ---------------------------------------------------------------------------


def _split_target(raw: str) -> tuple[str, str]:
    target = raw.split("|", 1)[0].rstrip("\\").strip()
    name, _, anchor = target.partition("#")
    return name.strip(), anchor.strip()


def _suffix(name: str) -> str:
    last = name.replace("\\", "/").rsplit("/", 1)[-1]
    return last.rsplit(".", 1)[-1].lower() if "." in last else ""


class Resolver:
    """Finds the note or file a link means, the way the vault app does: by name, by path, by the
    shortest unique tail of a path (whole segments), or by alias; case-folded, NFC equal to NFD."""

    def __init__(self, notes: dict, files=(), folders=()):
        self.folder_keys = {_key(d) for d in folders if d}
        self.by_stem = defaultdict(list)
        self.by_alias = defaultdict(list)
        self.note_key = {}
        for rel in sorted(notes, key=lambda r: (r.count("/"), r)):
            note = notes[rel]
            self.note_key[rel] = _key(rel[:-3])
            self.by_stem[_key(note.stem)].append(rel)
            for alias in vault_scan.as_list(note.fm.get("aliases")) + vault_scan.as_list(note.fm.get("alias")):
                self.by_alias[_key(alias)].append(rel)
        self.file_keys = {_key(f) for f in files}
        self.files_by_name = defaultdict(list)
        for f in files:
            self.files_by_name[_key(f.rsplit("/", 1)[-1])].append(_key(f))

    def note(self, name: str) -> str | None:
        t = name.replace("\\", "/").strip().lstrip("/")
        if t.startswith("./"):
            t = t[2:]
        if t[-3:].lower() == ".md":
            t = t[:-3]
        if not t:
            return None
        k = _key(t)
        if "/" not in k:
            hits = self.by_stem.get(k) or self.by_alias.get(k)
            return hits[0] if hits else None
        for rel in self.by_stem.get(k.rsplit("/", 1)[-1], ()):
            rk = self.note_key[rel]
            if rk == k or rk.endswith("/" + k):
                return rel
        return None

    def folder(self, name: str) -> bool:
        """A `[[Folder/]]` link: true when it names a scanned folder, by path or whole-segment tail."""
        t = name.replace("\\", "/").strip()
        if not t.endswith("/"):
            return False
        k = _key(t.strip("/"))
        return bool(k) and any(fk == k or fk.endswith("/" + k) for fk in self.folder_keys)

    def has_file(self, name: str, folder: str = "") -> bool:
        t = name.replace("\\", "/").strip()
        if folder and not t.startswith("/"):
            near = posixpath.normpath(f"{folder}/{t}")
            if not near.startswith("..") and _key(near) in self.file_keys:
                return True
        k = _key(posixpath.normpath(t.lstrip("/")) if t.strip("/") else "")
        if not k or k.startswith(".."):
            return False
        if k in self.file_keys:
            return True
        tail = k.rsplit("/", 1)[-1]
        return any(fk == k or fk.endswith("/" + k) for fk in self.files_by_name.get(tail, ()))


def _note_edges(notes: dict, resolver: Resolver):
    """Yield (source, target) for each resolved note link outside code, self-links included."""
    for rel, note in notes.items():
        if note.template or not note.link_scan:
            continue
        for kind, raw in note.links():
            if kind != "wiki":
                continue
            name, _ = _split_target(raw)
            if not name or _suffix(name) in ATTACHMENT_SUFFIXES:
                continue
            target = resolver.note(name)
            if target is not None:
                yield rel, target


# ---- checks ------------------------------------------------------------------------------------


def _issue(kind: str, message: str, path: str, files=None) -> dict:
    out = {"type": kind, "severity": SEVERITY[kind], "message": message, "path": path}
    if files is not None:
        out["files"] = files
    return out


def check_links(notes: dict, resolver: Resolver) -> list:
    """Wanted notes, missing attachments and dangling block anchors, one finding per target."""
    wanted, missing, dangling = defaultdict(set), defaultdict(set), defaultdict(set)
    shown = {}
    for rel, note in notes.items():
        if note.template or not note.link_scan:
            continue
        for kind, raw in note.links():
            if kind == "md":
                target = unquote(raw.strip())
                if _SCHEME.match(target) or target.startswith(("#", "//")):
                    continue
                target = target.split("#", 1)[0].split("?", 1)[0]
                if _suffix(target) in ATTACHMENT_SUFFIXES and not resolver.has_file(target, note.folder):
                    k = ("md", _key(target))
                    missing[k].add(rel)
                    shown.setdefault(k, target)
                continue
            name, anchor = _split_target(raw)
            if _PLACEHOLDER.search(name):
                continue
            if not name:
                if anchor.startswith("^") and anchor[1:].casefold() not in note.block_ids():
                    k = (rel, anchor[1:])
                    dangling[k].add(rel)
                    shown.setdefault(k, f"#{anchor}")
                continue
            if _suffix(name) in ATTACHMENT_SUFFIXES:
                if not resolver.has_file(name):
                    k = ("wiki", _key(name))
                    missing[k].add(rel)
                    shown.setdefault(k, name)
                continue
            target = resolver.note(name)
            if target is None:
                if resolver.folder(name):
                    continue
                k = _key(name)
                wanted[k].add(rel)
                shown.setdefault(k, name)
                continue
            if anchor.startswith("^") and anchor[1:].casefold() not in notes[target].block_ids():
                k = (target, anchor[1:])
                dangling[k].add(rel)
                shown.setdefault(k, f"{name}#{anchor}")
    out = []
    for k, srcs in wanted.items():
        files = sorted(srcs)
        out.append(_issue("wanted_note", f"[[{_short(shown[k])}]] links to no note", files[0], files))
    for k, srcs in missing.items():
        files = sorted(srcs)
        out.append(_issue("missing_attachment", f"{_short(shown[k])} is not in the vault", files[0], files))
    for (target, block), srcs in dangling.items():
        files = sorted(srcs)
        msg = f"[[{_short(shown[(target, block)])}]]: {target} holds no ^{block}"
        out.append(_issue("dangling_anchor", msg, files[0], files))
    return out


def _system_names() -> set:
    return {"_claude.md", "index.md", "home.md", vault_scan.fold(vault_layout.LAYOUT["log_file"])}


def _is_system_file(rel: str) -> bool:
    return "/" not in rel and vault_scan.fold(rel) in _system_names()


def _orphan_exempt(rel: str) -> bool:
    if vault_scan.fold(rel).startswith("wiki/"):
        rel = rel[5:]
    if _is_system_file(rel):
        return True
    lay = vault_layout.LAYOUT
    roots = {lay["journal"], lay["tasks"], f"{lay['knowledge']}/Sessions"}
    for key in ("sources_inbox", "sources_sessions", "sources_episodes", "sources_library", "templates", "bases"):
        roots.add(lay[key].split("/", 1)[0])
    return any(vault_scan.path_under(rel, r) for r in roots)


def check_orphans(notes: dict, resolver: Resolver | None = None) -> list:
    """Notes with no link in and none out (self-links do not count), outside the exempt rooms."""
    resolver = resolver or Resolver(notes)
    linked = set()
    for src, dst in _note_edges(notes, resolver):
        if src != dst:
            linked.update((src, dst))
    out = []
    for rel in sorted(notes):
        if rel in linked or notes[rel].template or _orphan_exempt(rel):
            continue
        out.append(_issue("orphan", "no note links here and it links to none", rel, [rel]))
    return out


def check_frontmatter(notes: dict) -> list:
    out = []
    for rel, note in sorted(notes.items()):
        if note.template or _is_system_file(rel) or note.fm_state == "ok":
            continue
        what = "has no frontmatter" if note.fm_state == "missing" else "frontmatter is never closed"
        out.append(_issue("frontmatter", what, rel))
    return out


def _tag_ok(tag: str) -> bool:
    return bool(_TAG_OK.fullmatch(tag)) and not tag.isdigit()


def check_tags(notes: dict) -> list:
    out = []
    for rel, note in sorted(notes.items()):
        if note.template:
            continue
        for tag in vault_scan.as_list(note.fm.get("tags")):
            if not _tag_ok(tag):
                out.append(_issue("tag", f"tag '{_short(tag)}' needs letters, digits, _ - / only, not all digits", rel))
    return out


def check_rooms(notes: dict) -> list:
    lay = vault_layout.LAYOUT
    out = []
    for rel, note in sorted(notes.items()):
        kind = note.fm.get("type")
        if note.template or not isinstance(kind, str) or vault_scan.path_under(rel, lay["archive"]):
            continue
        rooms = vault_scan.TYPE_ROOMS.get(kind.strip().casefold())
        if rooms is None:
            continue
        keys = rooms if isinstance(rooms, tuple) else (rooms,)
        homes = [lay[k] for k in keys]
        if not any(vault_scan.path_under(rel, h) for h in homes):
            out.append(_issue("room", f"type: {kind} belongs in {' or '.join(homes)}", rel))
    return out


def _title_key(stem: str) -> str:
    return _NOT_WORD.sub(" ", _key(stem)).strip()


def _same_text(a: str, b: str) -> bool:
    if a == b:
        return True
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return m.real_quick_ratio() >= 0.9 and m.quick_ratio() >= 0.9 and m.ratio() >= 0.9


def check_duplicates(notes: dict) -> list:
    """Notes with the same normalised title and closely matching text."""
    groups = defaultdict(list)
    for rel, note in notes.items():
        if not note.template:
            groups[_title_key(note.stem)].append(rel)
    out = []
    for rels in groups.values():
        if len(rels) < 2:
            continue
        rels.sort()
        texts = {r: _SPACE.sub(" ", _key(notes[r].body)).strip()[:20000] for r in rels}
        seen = set()
        for i, a in enumerate(rels):
            if a in seen:
                continue
            same = [a] + [b for b in rels[i + 1 :] if b not in seen and _same_text(texts[a], texts[b])]
            if len(same) > 1:
                seen.update(same)
                out.append(_issue("duplicate", f"{len(same)} notes share this title and text", same[0], same))
    return out


def check_empty_folders(folders: dict) -> list:
    """Folders with no file anywhere below them; the layout's own rooms are left alone."""
    keep = set()
    for key, value in vault_layout.LAYOUT.items():
        if key == "log_file":
            continue
        parts = value.split("/")
        keep.update(vault_scan.fold("/".join(parts[: i + 1])) for i in range(len(parts)))

    filled = {}

    def has_files(rel: str) -> bool:
        if rel not in filled:
            names, subdirs = folders[rel]
            kids = (f"{rel}/{d}" if rel else d for d in subdirs)
            filled[rel] = bool(names) or any(has_files(k) for k in kids if k in folders)
        return filled[rel]

    out, reported = [], set()
    for rel in sorted(folders):
        if not rel or has_files(rel) or vault_scan.fold(rel) in keep:
            continue
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if parent in reported:
            reported.add(rel)
            continue
        reported.add(rel)
        out.append(_issue("empty_folder", "folder holds no files", rel))
    return out


def check_template_leftovers(notes: dict) -> list:
    out = []
    for rel, note in sorted(notes.items()):
        if note.template:
            continue
        visible = _strip_code(note.text)
        if "{{" in visible or "<%" in visible:
            out.append(_issue("template_leftover", "template syntax ({{ or <%) left in the note", rel))
    return out


# ---- report ------------------------------------------------------------------------------------


def run_health_check(vault) -> dict:
    vault = Path(vault)
    scan = _scan(vault)
    notes = scan.notes
    resolver = Resolver(notes, scan.files, scan.folders)
    issues = (
        check_links(notes, resolver)
        + check_orphans(notes, resolver)
        + check_frontmatter(notes)
        + check_tags(notes)
        + check_rooms(notes)
        + check_duplicates(notes)
        + check_empty_folders(scan.folders)
        + check_template_leftovers(notes)
    )
    order = {label: i for i, label in enumerate(LABELS)}
    issues.sort(key=lambda i: (_RANK[i["severity"]], order[i["type"]], i["path"], i["message"]))
    counts = {label: 0 for label in LABELS}
    for issue in issues:
        counts[issue["type"]] += 1
    return {
        "vault": str(vault),
        "scanned": date.today().isoformat(),
        "total_notes": len(notes),
        "total_issues": len(issues),
        "counts": counts,
        "issues": issues,
    }


def render_text(report: dict) -> str:
    lines = [
        f"Vault health: {report['vault']}",
        f"Scanned {report['scanned']}: {report['total_notes']} notes, {report['total_issues']} findings",
        "",
    ]
    lines += [f"  {label}: {n}" for label, n in report["counts"].items() if n]
    if report["issues"]:
        lines.append("")
    for issue in report["issues"]:
        where = ", ".join(issue.get("files") or [issue["path"]])
        lines.append(f"[{issue['severity']}] {issue['type']}: {issue['message']} ({where})")
    return "\n".join(lines)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Report what is structurally wrong in a vault.")
    parser.add_argument("--path", required=True, help="the vault folder")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    vault = Path(args.path).expanduser()
    if not vault.is_dir():
        print(f"vault_health: not a folder: {vault}", file=sys.stderr)
        return 2
    print(f"Scanning {vault}", file=sys.stderr)
    report = run_health_check(vault)
    print(f"{report['total_notes']} notes, {report['total_issues']} findings", file=sys.stderr)
    if args.json:
        # ASCII on purpose: the runner reads this through a console code page
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
