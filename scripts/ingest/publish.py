r"""Publish a copy of a domain folder or a hand-written skill.

  --domain NAME     code writes the whole SKILL.md for Knowledge/<NAME>/ from a fixed template.
  --skill REL       copies Knowledge/Skills/<name>/SKILL.md (that file only) under the approval rules below.
  --unpublish NAME  removes a published copy with os.remove and os.rmdir.

Only a regular SKILL.md in a regular folder ever lands in the target: never a
junction, never other files. Nothing here writes to the vault. The target is
~/.claude/skills by default and an explicit folder in tests. Imports nothing from
vault_ops.py or server.py.

Approvals live in <config dir>/meridian/skill-approvals.tsv (columns sha256, kind,
name, approved-by, date). Only a person writes it.

Ownership: <target>/.meridian-published.tsv records each SKILL.md this module wrote
(sha256, kind, name; kind "removed" after an unpublish). Publish and unpublish refuse
a skill folder it does not list, a SKILL.md whose bytes it never wrote, and a folder
holding anything but SKILL.md.

Refusals are a superset of Claude Code 2.1.337's own patterns, which are not anchored
to a line start: frontmatter /^---\s*\n([\s\S]*?)---\s*\n?/ closes at the first ---
anywhere; shell /```!\s*\n?([\s\S]*?)\n?```/g and /(?<=^|\s)!`([^`]+)`/gm; placeholders
$ARGUMENTS and /\$(\d+)(?!\w)/. So any ```!, !`, $ARGUMENTS or $<digit> is refused.

description-pending.md (written by the fold) must be plain text on one line.
"""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import hashlib
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

from scripts.ingest.guard import GuardError, _resolve_inside, _split
from scripts.vault_layout import KNOWLEDGE

SKILL_FILE = "SKILL.md"
HUB_EXCLUDE = {"proposals.md"}  # never published
CAP = 200
DESC_CAP = 300
ALLOWED_KEYS = ("name", "description", "disable-model-invocation")
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DOMAIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 \-]*$")
_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)[ \t]*:(?:[ \t]|$)")
MANIFEST = ".meridian-published.tsv"
_SHELL = (
    (re.compile(r"!`"), "!` (inline command)"),
    (re.compile(r"```!"), "```! (command fence)"),
)
_PLACEHOLDER = ((re.compile(r"\$(?:ARGUMENTS|\d)"), "$ARGUMENTS or $<digit> (placeholder)"),)
_DESC_BANNED = (("---", "---"), ("`", "a backtick"), ('"', "a double quote"),
                ("\\", "a backslash"))


class PublishError(ValueError):
    """The publish was refused; nothing was written."""


@dataclasses.dataclass
class Result:
    name: str
    published: bool = False
    diff: str = ""
    description_pending: bool = False
    description_refused: str = ""
    ignored: list = dataclasses.field(default_factory=list)
    removed: bool = False
    left: list = dataclasses.field(default_factory=list)


# --- helpers -------------------------------------------------------------------

def default_approvals() -> Path:
    cfg = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(cfg) / "meridian" / "skill-approvals.tsv"


def default_target() -> Path:
    cfg = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(cfg) / "skills"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_approved(approvals, digest: str, kind: str, name: str) -> bool:
    try:
        lines = Path(approvals).read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return False
    for line in lines:  # a header row never matches a hex digest
        cols = line.rstrip("\r").split("\t")
        if len(cols) >= 4 and cols[0].strip().lower() == digest and cols[1] == kind \
                and cols[2] == name and cols[3].strip():
            return True
    return False


def _check_name(name: str) -> None:
    if not _NAME_RE.match(name or ""):
        raise PublishError(f"skill name must be lowercase-hyphen: {name!r}")


def _vault_file(vault, rel: str) -> Path:
    """Resolve a vault-relative path for reading; refuses links and escapes."""
    try:
        parts = _split(rel)
        path, _ = _resolve_inside(Path(vault).resolve(), parts)
    except GuardError as exc:
        raise PublishError(f"refused path {rel!r}: {exc}") from None
    return path


def _is_link(p: Path) -> bool:
    if p.is_symlink():
        return True
    isj = getattr(os.path, "isjunction", None)
    if isj and isj(p):
        return True
    if p.exists():
        return os.path.normcase(os.path.realpath(p)) != os.path.normcase(
            Path(os.path.realpath(p.parent)) / p.name)
    return False


def _target_dir(target, name: str) -> Path:
    root = Path(target)
    if _is_link(root):
        raise PublishError("target folder is a link")
    d = root / name
    if _is_link(d):
        raise PublishError(f"{d} is a link; refusing to write through it")
    return d


def _refused(text: str, rules) -> str:
    for rx, label in rules:
        if rx.search(text):
            return label
    return ""


def _owner(target, name: str) -> tuple[str, set]:
    """(kind, shas) publish recorded for name since its last unpublish; ("", set()) if none."""
    kind, shas = "", set()
    try:
        lines = (Path(target) / MANIFEST).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return kind, shas
    except OSError as exc:
        raise PublishError(f"cannot read {MANIFEST}: {exc}") from None
    for line in lines:
        cols = line.split("\t")
        if len(cols) != 3 or cols[2] != name:
            continue
        if cols[1] == "removed":
            kind, shas = "", set()
        else:
            kind = cols[1]
            shas.add(cols[0])
    return kind, shas


def _record(target, name: str, kind: str, digest: str) -> None:
    m = Path(target) / MANIFEST
    if _is_link(m) or m.is_dir():
        raise PublishError(f"{m} is not a regular file")
    with m.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(f"{digest}\t{kind}\t{name}\n")


def _claim(target, name: str, kind: str) -> str:
    """Refuse unless target/name is absent or is publish's own; return its SKILL.md text."""
    d = _target_dir(target, name)
    if not os.path.lexists(d):
        return ""
    if not d.is_dir():
        raise PublishError(f"{d} is not a folder; left alone")
    owner, shas = _owner(target, name)
    if not owner:
        raise PublishError(f"{d} was not created by publish; left alone")
    if owner != kind:
        raise PublishError(f"{d} is a published {owner}, not a {kind}; unpublish it first")
    others = sorted(p.name for p in d.iterdir() if p.name != SKILL_FILE)
    if others:
        raise PublishError(f"{d} holds other files ({', '.join(others)}); left alone")
    out = d / SKILL_FILE
    if not os.path.lexists(out):
        return ""
    if _is_link(out) or not out.is_file():
        raise PublishError(f"{out} is not a regular file")
    data = out.read_bytes()
    if _sha(data) not in shas:
        raise PublishError(f"{out} changed since publish wrote it; left alone")
    return data.decode("utf-8", errors="replace")


def _write_copy(target, name: str, kind: str, data: bytes) -> Path:
    """Record ownership, then write SKILL.md as a plain file: temp file, then replace."""
    _record(target, name, kind, _sha(data))
    d = _target_dir(target, name)
    d.mkdir(parents=True, exist_ok=True)
    if _is_link(d):
        raise PublishError(f"{d} is a link; refusing to write through it")
    out = d / SKILL_FILE
    if out.is_dir() or _is_link(out):
        raise PublishError(f"{out} is not a regular file")
    fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{SKILL_FILE}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        Path(tmp).replace(out)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)  # noqa: PTH107 - os.remove by design, never a recursive delete
    if _is_link(d) or _is_link(out):
        os.remove(out)  # noqa: PTH107 - os.remove by design, never a recursive delete
        raise PublishError("target became a link during the write")
    return out


def _diff(old: str, new: str, name: str) -> str:
    return "".join(difflib.unified_diff(
        old.splitlines(True), new.splitlines(True),
        fromfile=f"published/{name}/{SKILL_FILE}", tofile=f"new/{name}/{SKILL_FILE}"))


# --- domain --------------------------------------------------------------------

def _esc(text: str, cap: int = CAP) -> str:
    """One line of data, capped, with the characters Claude Code expands made inert."""
    text = unicodedata.normalize("NFC", " ".join(str(text).split()))
    if text.lstrip().startswith("```"):
        return ""
    text = text[:cap]
    out = []
    for ch in text:
        if ch in "!`@$":
            out.append("\\" + ch)
        elif ch == "<":
            out.append("&lt;")
        else:
            out.append(ch)
    return "".join(out)


def _frontmatter_value(text: str, key: str) -> str:
    m = re.match(r"^\ufeff?---\r?\n(.*?)\r?\n---", text, re.S)
    if not m:
        return ""
    for line in m.group(1).splitlines():
        k = _KEY_RE.match(line)
        if k and k.group(1) == key:
            raw = line.split(":", 1)[1].strip()
            if raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2:
                try:
                    return json.loads(raw) if raw[0] == '"' else raw[1:-1]
                except ValueError:
                    return raw[1:-1]
            return raw
    return ""


def _body(text: str) -> str:
    m = re.match(r"^\ufeff?---\r?\n.*?\r?\n---\r?\n?", text, re.S)
    return text[m.end():] if m else text


def _title_and_summary(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    title, summary = "", ""
    for line in _body(text).splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if not title:
                title = s.lstrip("#").strip()
            continue
        if title and not summary and not s.startswith(("```", "|", "---", "<")):
            summary = s.lstrip("-*> ").strip()
            break
    return title or path.stem, summary


def _check_desc(desc: str) -> None:
    """A description sits in Claude Code's frontmatter; refuse anything that could end it,
    run a command, take a placeholder, or be written as other bytes than were approved."""
    label = _refused(desc, _SHELL + _PLACEHOLDER)
    for bad, what in _DESC_BANNED:
        if not label and bad in desc:
            label = what
    if not label and any(unicodedata.category(c)[0] in "CZ" and c != " " for c in desc):
        label = "a newline, tab or other control or separator character"
    if label:
        raise PublishError(f"description refused: it holds {label}")


def _quote(desc: str) -> str:
    out = json.dumps(desc, ensure_ascii=False)
    if out != f'"{desc}"':  # _check_desc makes this unreachable; the sha must cover these bytes
        raise PublishError("description refused: it would not be written verbatim")
    return out


def publish_domain(vault, domain: str, target, approvals) -> Result:
    if not _DOMAIN_RE.match(domain or "") or domain.casefold() == "skills":
        raise PublishError(f"bad domain name {domain!r}")
    name = re.sub(r"-+", "-", domain.lower().replace(" ", "-")).strip("-")
    _check_name(name)
    root = Path(vault).resolve()
    folder = _vault_file(root, f"{KNOWLEDGE}/{domain}")
    if not folder.is_dir():
        raise PublishError(f"no domain folder {KNOWLEDGE}/{domain}")
    pages = []
    for p in sorted(folder.iterdir(), key=lambda q: q.name.casefold()):
        if not p.is_file() or _is_link(p) or p.suffix.lower() != ".md":
            raise PublishError(f"{KNOWLEDGE}/{domain} must hold only top-level .md files: {p.name}")
        pages.append(p)
    hub = next((p for p in pages if p.stem.casefold() == domain.casefold()), None)
    pending_path = root / ".claude-runs" / "ingest" / domain / "description-pending.md"
    hub_desc = _frontmatter_value(hub.read_text(encoding="utf-8-sig"), "description") if hub else ""
    pending = pending_path.read_text(encoding="utf-8-sig") if pending_path.is_file() else ""
    candidate = (pending or hub_desc).strip()
    refused = ""
    try:
        _check_desc(candidate)
    except PublishError as exc:  # a bad new description never replaces the approved one
        refused = str(exc)
    candidate = candidate[:DESC_CAP]
    old_text = _claim(target, name, "domain")
    old_desc = _frontmatter_value(old_text, "description")
    desc, is_pending = candidate, False
    if refused or (candidate and not is_approved(
            approvals, _sha(candidate.encode("utf-8")), "description", name)):
        why = refused or f"description not approved: sha256 {_sha(candidate.encode('utf-8'))}"
        if not old_desc:
            raise PublishError(f"{why}; nothing published yet")
        _check_desc(old_desc)
        if not is_approved(approvals, _sha(old_desc.encode("utf-8")), "description", name):
            raise PublishError(f"{why}; and the published one is no longer approved either")
        desc, is_pending = old_desc, True
    if not desc:
        raise PublishError("no description to publish")

    lines = ["---", f"name: {name}", f"description: {_quote(desc)}", "---", "",
             f"# {_esc(domain)}", "",
             "Knowledge pages in this folder. Read a page when the question needs it.", ""]
    for p in pages:
        if p.name.casefold() in HUB_EXCLUDE:
            continue
        title, summary = _title_and_summary(p)
        path = _esc(str(p).replace("\\", "/"))
        item = f"- {_esc(title) or _esc(p.stem)} | {path}"
        if summary:
            item += f" | {_esc(summary)}"
        lines.append(item)
    data = ("\n".join(lines) + "\n").encode("utf-8")
    label = _refused(data.decode("utf-8"), _SHELL)
    if label:  # _esc makes this unreachable
        raise PublishError(f"refused pattern {label} in the generated SKILL.md")
    res = Result(name=name, description_pending=is_pending, description_refused=refused, diff=_diff(old_text, data.decode(), name))
    _write_copy(target, name, "domain", data)
    res.published = True
    return res


# --- hand-written skill ----------------------------------------------------------

def _check_skill_text(text: str, folder_name: str) -> None:
    m = re.match(r"^\ufeff?---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.S)
    if not m:
        raise PublishError("frontmatter missing or not closed")
    if "---" in m.group(1):
        raise PublishError("frontmatter holds --- before its closing line; "
                           "Claude Code would close the frontmatter there")
    keys = {}
    for line in m.group(1).splitlines():  # one key: value per line at column 0, nothing else
        if not line.strip() or line.startswith("#"):
            continue
        if line[:1].isspace():
            raise PublishError(f"frontmatter line is indented: {line!r}")
        k = _KEY_RE.match(line)
        if not k:
            raise PublishError(f"frontmatter line not understood: {line!r}")
        key = k.group(1)
        if key not in ALLOWED_KEYS:
            raise PublishError(f"frontmatter key {key!r} is not allowed "
                               f"(allowed: {', '.join(ALLOWED_KEYS)})")
        if key in keys:
            raise PublishError(f"frontmatter key {key!r} appears twice")
        keys[key] = line.split(":", 1)[1].strip().strip("\"'")
    if "name" not in keys or "description" not in keys:
        raise PublishError("frontmatter needs name and description")
    if keys["name"] != folder_name:
        raise PublishError(f"frontmatter name {keys['name']!r} must equal the folder {folder_name!r}")
    label = _refused(text, _SHELL + _PLACEHOLDER)
    if label:
        raise PublishError(f"refused pattern {label}")


def publish_skill(vault, rel: str, target, approvals) -> Result:
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if len(parts) != 4 or parts[0].casefold() != KNOWLEDGE.casefold() \
            or parts[1].casefold() != "skills" or parts[3] != SKILL_FILE:
        raise PublishError(f"--skill takes {KNOWLEDGE}/Skills/<name>/{SKILL_FILE}, got {rel!r}")
    name = parts[2]
    _check_name(name)
    path = _vault_file(vault, "/".join(parts))
    folder = path.parent
    try:
        data = path.read_bytes()  # read once; these exact bytes are hashed, checked and copied
    except OSError as exc:
        raise PublishError(f"cannot read {rel}: {exc}") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PublishError("SKILL.md is not UTF-8") from None
    _check_skill_text(text, name)
    digest = _sha(data)
    old = _claim(target, name, "skill")
    res = Result(name=name, diff=_diff(old, text, name),
                 ignored=sorted(p.name for p in folder.iterdir() if p.name != SKILL_FILE))
    if not is_approved(approvals, digest, "skill", name):
        raise PublishError(f"not approved: sha256 {digest} for skill {name!r} "
                           f"is not in the approvals file\n{res.diff}")
    _write_copy(target, name, "skill", data)
    res.published = True
    return res


# --- unpublish -----------------------------------------------------------------

def unpublish(name: str, target) -> Result:
    _check_name(name)
    d = _target_dir(target, name)
    res = Result(name=name)
    if not os.path.lexists(d):
        return res
    if not d.is_dir():
        raise PublishError(f"{d} is not a folder; left alone")
    owner, shas = _owner(target, name)
    if not owner:
        raise PublishError(f"{d} was not created by publish; left alone")
    f = d / SKILL_FILE
    if os.path.lexists(f):
        if _is_link(f) or f.is_dir():
            raise PublishError(f"{f} is not a regular file; left alone")
        if _sha(f.read_bytes()) not in shas:
            raise PublishError(f"{f} changed since publish wrote it; left alone")
        os.remove(f)  # noqa: PTH107 - os.remove by design, never a recursive delete
        res.removed = True
    res.left = sorted(p.name for p in d.iterdir())
    if not res.left:
        os.rmdir(d)  # noqa: PTH106 - os.rmdir by design, never a recursive delete
    _record(target, name, "removed", "-")
    return res


# --- cli -----------------------------------------------------------------------

def _parse(argv):
    ap = argparse.ArgumentParser(prog="publish")
    ap.add_argument("--vault", required=True, help="vault root")
    ap.add_argument("--target", default=str(default_target()), help="skills folder to publish into")
    ap.add_argument("--approvals", default=str(default_approvals()), help="skill-approvals.tsv")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--domain", help="domain folder name under Knowledge/")
    mode.add_argument("--skill", help="Knowledge/Skills/<name>/SKILL.md")
    mode.add_argument("--unpublish", metavar="NAME", help="remove a published copy")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    opts = _parse(argv)
    try:
        if opts.unpublish:
            gone = unpublish(opts.unpublish, opts.target)
            print(f"unpublished {gone.name}: removed={gone.removed} left={gone.left}")
            return 0
        if opts.domain:
            done = publish_domain(opts.vault, opts.domain, opts.target, opts.approvals)
        else:
            done = publish_skill(opts.vault, opts.skill, opts.target, opts.approvals)
    except PublishError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(done.diff)
    if done.description_refused:
        print(f"{done.description_refused}; the published description stays live")
    note = " (new description pending approval)" if done.description_pending else ""
    print(f"published {done.name}{note}")
    if done.ignored:
        print(f"not copied (only {SKILL_FILE} is): {', '.join(done.ignored)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
