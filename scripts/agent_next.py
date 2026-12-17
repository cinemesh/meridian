#!/usr/bin/env python3
"""agent_next.py - one `next:` per project note, a generated "Agent to-dos" page, and the migration.

Agents used to keep open work as one file each under Tasks/Agent/, and the folder piled up. The model
now: each project note carries a single current next step in its frontmatter, overwritten as work
moves on:

    next: "Wire the exporter, then run the tests"
    next_updated: 2026-12-05
    next_source: "session 1a2b3c4d"

Subcommands:

    page     rebuild the read-only "Agent to-dos" page from every note's `next:` plus the "Next steps"
             of each project note's linked repo (`repo:` frontmatter -> docs/IMPLEMENTATION.md)
    set      write or clear one note's next fields (for sessions that have a shell)
    migrate  move the open files in the agent task folder onto `next:` (dry run unless --apply)
    waiting  "Waiting on you": `add` creates one owner item; `apply` reads the inbox's `waiting:` and
             `done:` lines (and the legacy human-task line) and creates, matches and closes the items

Folder names are arguments, never baked in: --page, --agent-dir, --archive-dir, --inbox, --human-dir.
The page defaults to `<the vault's tasks folder>/Agent to-dos.md`. Notes are read and written byte-exact
(note_file).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import meridian_env  # noqa: E402
from note_file import load_note, store_note  # noqa: E402

NEXT_KEYS = ("next", "next_updated", "next_source")
PAGE_NAME = "Agent to-dos.md"
DEFAULT_STALE_DAYS = 14
FINISHED = {"done", "complete", "completed", "cancelled", "canceled", "archived", "abandoned",
            "superseded", "shipped", "closed", "finished", "retired"}
SKIP_DIRS = {"archive", "templates", "template", "_trash", "inbox", "node_modules"}
MAX_ITEMS_PER_REPO = 5
MAX_TEXT = 240
STILL_NEEDED_DAYS = 30   # an owner item open longer than this is flagged "still needed?"
WAITING_GUARD = 10       # more open owner items than this asks the nightly to merge duplicates
SLUG_WORDS = 8           # the key's slug: the first 8 words of the text
FUZZY_WORDS = 5          # a done: closes the one open item of its project whose slug shares this many words
NAME_WORDS = 6           # a new item's file name: "<project stem> - <first 6 words>"
APPLIED_RECORD = ".claude-runs/waiting-applied.jsonl"


# ---- frontmatter ------------------------------------------------------------------------------

def split_note(text: str):
    """(bom, front, body, nl) or None when the text has no frontmatter. front has no fences."""
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    t = text[len(bom):]
    nl = "\r\n" if "\r\n" in t else "\n"
    t = t.replace("\r\n", "\n")
    if not t.startswith("---\n"):
        return None
    end = t.find("\n---\n", 3)
    if end < 0:
        if t.endswith("\n---"):
            end = len(t) - 4
        else:
            return None
    return bom, t[4:end], t[end + 5:], nl


def join_note(bom: str, front: str, body: str, nl: str) -> str:
    t = "---\n" + front + "\n---\n" + body
    return bom + (t.replace("\n", "\r\n") if nl == "\r\n" else t)


def _simple_front(front: str) -> dict:
    out = {}
    for ln in front.split("\n"):
        m = re.match(r"^([A-Za-z0-9_-]+):[ \t]*(.*?)[ \t]*$", ln)
        if m:
            out[m.group(1)] = m.group(2).strip("\"'")
    return out


def read_front(text: str) -> dict:
    """The frontmatter as a dict of plain values (dates as strings); {} when absent or broken."""
    parts = split_note(text)
    if not parts:
        return {}
    try:
        data = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return _simple_front(parts[1])
    if not isinstance(data, dict):
        return {}
    return {str(k): _plain(v) for k, v in data.items()}


def _plain(v):
    if isinstance(v, (dt.date, dt.datetime)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    return v


def _key_span(lines: list[str], key: str):
    """(start, end) of a top-level key in frontmatter lines, including indented continuation lines."""
    for i, ln in enumerate(lines):
        if re.match(r"^" + re.escape(key) + r":(\s|$)", ln):
            j = i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or lines[j] == ""):
                if lines[j] == "" and (j + 1 >= len(lines) or not lines[j + 1].startswith((" ", "\t"))):
                    break
                j += 1
            return i, j
    return None


def set_field(front: str, key: str, value: str) -> str:
    """Set or append one top-level key to a pre-rendered YAML value (the caller quotes it)."""
    lines = front.split("\n")
    span = _key_span(lines, key)
    new = f"{key}: {value}"
    if span:
        lines[span[0]:span[1]] = [new]
    else:
        lines.append(new)
    return "\n".join(lines)


def q(value: str) -> str:
    """A double-quoted YAML scalar (JSON strings are valid YAML) on one line."""
    return json.dumps(re.sub(r"\s+", " ", str(value)).strip(), ensure_ascii=False)


def set_next_fields(text: str, nxt: str, date: str, source: str | None) -> str:
    parts = split_note(text)
    if not parts:
        raise ValueError("note has no frontmatter")
    bom, front, body, nl = parts
    lines = front.split("\n")
    at = None
    for key in NEXT_KEYS:
        span = _key_span(lines, key)
        if span:
            at = span[0] if at is None else min(at, span[0])
    for key in NEXT_KEYS:  # remove every old copy, then insert the three together
        span = _key_span(lines, key)
        if span:
            del lines[span[0]:span[1]]
            if at is not None and span[0] < at:
                at -= span[1] - span[0]
    new = [f"next: {q(nxt)}", f"next_updated: {date}"]
    if source:
        new.append(f"next_source: {q(source)}")
    if at is None or at > len(lines):
        at = len(lines)
    lines[at:at] = new
    return join_note(bom, "\n".join(lines), body, nl)


def clear_next_fields(text: str) -> str:
    parts = split_note(text)
    if not parts:
        return text
    bom, front, body, nl = parts
    lines = front.split("\n")
    for key in NEXT_KEYS:
        span = _key_span(lines, key)
        if span:
            del lines[span[0]:span[1]]
    return join_note(bom, "\n".join(lines), body, nl)


# ---- the vault --------------------------------------------------------------------------------

class Note:
    def __init__(self, vault: Path, path: Path, text: str):
        self.path = path
        self.rel = path.relative_to(vault).as_posix()
        self.link = self.rel[:-3]
        self.text = text
        self.front = read_front(text)
        self.name = path.stem

    def get(self, key: str) -> str:
        v = self.front.get(key)
        return "" if v is None or isinstance(v, (list, dict)) else str(v).strip()

    @property
    def status(self) -> str:
        return self.get("status").lower()

    @property
    def aliases(self) -> list[str]:
        a = self.front.get("aliases")
        return [str(x) for x in a] if isinstance(a, list) else ([str(a)] if a else [])


def iter_notes(vault: Path, extra_skip: set[str] | None = None):
    """Every note outside dot folders, templates, archives and the inbox."""
    skip = SKIP_DIRS | (extra_skip or set())
    for p in sorted(vault.rglob("*.md")):
        parts = p.relative_to(vault).parts[:-1]
        if any(x.startswith(".") or x.lower() in skip for x in parts):
            continue
        text = load_note(p)
        if text is None:
            continue
        yield Note(vault, p, text)


def tasks_folder(vault: Path) -> str:
    for cand in ("Tasks", "wiki/tasks", "tasks"):
        if (vault / cand).is_dir():
            return cand
    return ""


def link_target(value: str) -> str:
    m = re.search(r"\[\[([^\]|#]+)", value)
    return (m.group(1) if m else value).strip().removesuffix(".md")


class Index:
    """Resolves a link, path or name to one note: by path, then by file name or alias."""

    def __init__(self, notes: list[Note]):
        self.notes = notes
        self.by_link = {n.link.casefold(): n for n in notes}
        self.by_name: dict[str, list[Note]] = {}
        for n in notes:
            for key in [n.name, *n.aliases]:
                self.by_name.setdefault(key.casefold(), []).append(n)

    def resolve(self, ref: str) -> Note | None:
        ref = link_target(ref)
        if not ref:
            return None
        hit = self.by_link.get(ref.casefold())
        if hit:
            return hit
        cands = self.by_name.get(ref.split("/")[-1].casefold(), [])
        return cands[0] if len(cands) == 1 else None


# ---- the page ---------------------------------------------------------------------------------

def _strip_md(s: str) -> str:
    s = re.sub(r"\*\*|__|`", "", s)
    s = re.sub(r"\[([^\]]+)\]\((?:[^)]*)\)", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def _cut(s: str, n: int = MAX_TEXT) -> str:
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(",;:") + "..."


def repo_dir(value) -> Path | None:
    """The local folder a `repo:` value names. The value is free text: a path, then maybe a note."""
    vals = value if isinstance(value, list) else [value]
    for v in vals:
        if not v:
            continue
        s = str(v).strip().strip("`")
        cands = [s]
        for sep in (" (", ";", ",", " - ", " # "):
            if sep in s:
                cands.append(s.split(sep, 1)[0])
        for c in cands:
            c = c.strip().strip("`\"'")
            if not c:
                continue
            try:
                p = Path(c).expanduser()
                if p.is_dir():
                    return p
            except OSError:
                continue
    return None


def implementation_next_steps(repo: Path) -> tuple[list[str], Path | None]:
    f = repo / "docs" / "IMPLEMENTATION.md"
    text = load_note(f) if f.is_file() else None
    if text is None:
        return [], None
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    level = None
    skipping = False
    for ln in lines:
        h = re.match(r"^(#{1,6})\s*(.*?)\s*#*\s*$", ln)
        if h:
            if level is not None and len(h.group(1)) <= level:
                break
            if level is None and re.match(r"^(?:\d+[.)]\s*)?(next steps?|next up|up next|next)\b", h.group(2), re.I):
                level = len(h.group(1))
            continue
        if level is None:
            continue
        m = re.match(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+(?:\[( |x|X)\]\s+)?(.*\S)\s*$", ln)
        if m:
            skipping = bool(m.group(1) and m.group(1) in "xX")
            if not skipping:
                out.append(m.group(2))
        elif out and not skipping and ln.startswith("  ") and ln.strip():
            out[-1] += " " + ln.strip()  # a wrapped bullet continues on the indented lines below it
        elif not ln.strip():
            continue
        else:
            skipping = True
    return [_cut(_strip_md(x), 240) for x in out[:MAX_ITEMS_PER_REPO]], f


def _age_days(date_s: str, today: dt.date, fallback: Path | None = None) -> int | None:
    try:
        return (today - dt.date.fromisoformat(date_s[:10])).days
    except ValueError:
        pass
    if fallback is not None:
        try:
            return (today - dt.datetime.fromtimestamp(fallback.stat().st_mtime).date()).days
        except OSError:
            return None
    return None


def _days(n: int | None) -> str:
    return "age unknown" if n is None else f"{n} day{'' if n == 1 else 's'}"


def collect(vault: Path, today: dt.date, stale_days: int, page_rel: str):
    """[(note, [item dict])] sorted by note name; item = text, age, stale, kind, detail."""
    groups = []
    for n in iter_notes(vault):
        if n.rel == page_rel or n.status in FINISHED:
            continue
        items = []
        nxt = n.get("next")
        if nxt:
            upd = n.get("next_updated") or n.get("updated")
            age = _age_days(upd, today, n.path)
            src = n.get("next_source")
            items.append({"kind": "next", "text": _cut(_strip_md(nxt)), "age": age,
                          "detail": f"updated {upd[:10]}" if upd else "date unknown",
                          "source": src})
        if n.get("type").lower() == "project" or n.get("repo"):
            repo = repo_dir(n.front.get("repo"))
            if repo:
                steps, f = implementation_next_steps(repo)
                age = _age_days("", today, f) if f else None
                for s in steps:
                    items.append({"kind": "repo", "text": s, "age": age,
                                  "detail": "repo docs/IMPLEMENTATION.md", "source": ""})
        for it in items:
            it["stale"] = it["age"] is not None and it["age"] > stale_days
        if items:
            groups.append((n, items))
    groups.sort(key=lambda g: g[0].name.casefold())
    return groups


def render_waiting(items: list[dict]) -> list[str]:
    """The "Waiting on you" section: open owner items by project, with age and a still-needed flag."""
    out = ["## Waiting on you", "",
           f"{len(items)} open. Only code creates and closes these (`agent_next.py waiting`); "
           f"an item open over {STILL_NEEDED_DAYS} days asks: still needed?", ""]
    by_project: dict[str, list[dict]] = {}
    for it in items:
        by_project.setdefault(it["project"], []).append(it)
    for project in sorted(by_project, key=str.casefold):
        out += [f"### {project if project == 'none' else f'[[{project}]]'}", ""]
        for it in sorted(by_project[project], key=lambda x: x["date"]):
            why = f"requested: {q(it['requested'])}" if it["requested"] else (
                f"reason: {it['reason']}" if it["reason"] else "no reason given")
            flag = (f" - still needed? (open over {STILL_NEEDED_DAYS} days)"
                    if it["age"] is not None and it["age"] > STILL_NEEDED_DAYS else "")
            out.append(f"- [[{it['link']}|{it['name']}]]: {it['text']} ({why}, {_days(it['age'])}){flag}")
        out.append("")
    if not items:
        out += ["Nothing waits on you.", ""]
    return out


def render_page(groups, today: dt.date, stale_days: int, waiting: list[dict] | None = None) -> str:
    n_items = sum(len(i) for _, i in groups)
    n_stale = sum(1 for _, i in groups for it in i if it["stale"])
    waiting = waiting or []
    out = [
        "---", "type: generated", "generated: true", "do-not-edit: true", f"date: {today.isoformat()}",
        "tags: [generated, agent-todos]", "ai-first: true", "---", "",
        "## For future agent", "",
        "GENERATED PAGE. Do not edit: the next build overwrites it. It is rebuilt by the nightly pass "
        "(`scripts/agent_next.py page`). \"Waiting on you\" lists the open owner items (one file each, "
        "created and closed only by `agent_next.py waiting`). The agent to-dos come from each note's "
        "`next:` frontmatter plus the \"Next steps\" section of the linked repo's "
        "`docs/IMPLEMENTATION.md`. To change an entry, change its source: the note's `next:` (one per "
        "project, overwritten as work moves on) or the repo doc. Entries "
        f"older than {stale_days} days are marked STALE; nothing is moved or removed.", "",
        f"As of {today.isoformat()}: {len(waiting)} waiting on you; {len(groups)} "
        f"project{'' if len(groups) == 1 else 's'}, "
        f"{n_items} item{'' if n_items == 1 else 's'}, {n_stale} stale.", "",
    ]
    out += render_waiting(waiting)
    out += ["## Agent to-dos", ""]
    if not groups:
        out += ["No open next steps.", ""]
    for n, items in groups:
        out += [f"### [[{n.link}|{n.name}]]", ""]
        for it in items:
            label = "next" if it["kind"] == "next" else "repo next"
            meta = f"{it['detail']}, {_days(it['age'])}"
            if it["source"]:
                meta += f", source: {it['source']}"
            out.append(f"- {label}: {it['text']} ({meta})" + (f" - STALE (over {stale_days} days)" if it["stale"] else ""))
        out.append("")
    return "\n".join(out)


def default_page(vault: Path) -> str:
    env = meridian_env.env_value("MERIDIAN_MEM_AGENT_TODOS_PAGE")
    if env:
        return env
    folder = tasks_folder(vault)
    return f"{folder}/{PAGE_NAME}" if folder else PAGE_NAME


def cmd_page(a) -> int:
    vault = Path(a.path).expanduser().resolve()
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
    stale = a.stale_days if a.stale_days is not None else int(
        meridian_env.env_value("MERIDIAN_MEM_AGENT_NEXT_STALE_DAYS", str(DEFAULT_STALE_DAYS)))
    page_rel = (a.page or default_page(vault)).replace("\\", "/")
    groups = collect(vault, today, stale, page_rel)
    human_dir = (a.human_dir or default_human_dir(vault)).replace("\\", "/").strip("/")
    waiting = [{**it, "age": _age_days(it["date"], today, it["path"])}
               for it in load_waiting(vault, human_dir) if it["status"] == "open"]
    text = render_page(groups, today, stale, waiting)
    target = vault / page_rel
    old = load_note(target) if target.is_file() else None
    if old == text:
        print(f"agent-next: {page_rel} unchanged ({len(groups)} projects)")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    store_note(target, text)
    n_items = sum(len(i) for _, i in groups)
    n_stale = sum(1 for _, i in groups for it in i if it["stale"])
    print(f"agent-next: wrote {page_rel} ({len(groups)} projects, {n_items} items, {n_stale} stale)")
    return 0


# ---- set --------------------------------------------------------------------------------------

def cmd_set(a) -> int:
    vault = Path(a.path).expanduser().resolve()
    today = a.today or dt.date.today().isoformat()
    note = Index(list(iter_notes(vault))).resolve(a.note)
    if not note:
        print(f"agent-next: no single note matches {a.note!r}", file=sys.stderr)
        return 1
    if split_note(note.text) is None:
        print(f"agent-next: {note.rel} has no frontmatter; add a frontmatter block first", file=sys.stderr)
        return 1
    if not a.clear and not a.text:
        print("agent-next: --text or --clear is required", file=sys.stderr)
        return 2
    if not a.clear and not a.source:
        print("agent-next: --source is required (the session, inbox item or note the step came from)",
              file=sys.stderr)
        return 2
    # Newer wins: the date is the item's source date. An equal or newer held step stays, except that the
    # source that wrote it may advance or clear its own step on the same day.
    date = a.date or today
    try:
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", date) or dt.date.fromisoformat(date) > dt.date.fromisoformat(today):
            raise ValueError(date)
    except ValueError:
        print(f"agent-next: --date must be a real YYYY-MM-DD date, not after {today}: {date!r}", file=sys.stderr)
        return 2
    held_raw = note.get("next_updated")[:10] if note.get("next") else ""
    held = held_raw if re.fullmatch(r"\d{4}-\d\d-\d\d", held_raw) else ""  # a held non-date is unknown
    same_source = bool(a.source) and a.source == note.get("next_source")
    if held and not a.force and (date < held or (date == held and not same_source)):
        print(f"agent-next: refused: {note.rel} holds a step dated {held} "
              f"({'older than that' if date < held else 'same day, written by another source'}: {date}); "
              f"kept: {note.get('next')!r}. Use --force only on the owner's own words.", file=sys.stderr)
        return 3
    if note.get("next"):
        print(f"agent-next: replacing {note.get('next')!r} (dated {held or 'unknown'})")
    if a.clear:
        store_note(note.path, clear_next_fields(note.text))
        print(f"agent-next: cleared next on {note.rel}")
        return 0
    store_note(note.path, set_next_fields(note.text, a.text, date, a.source))
    print(f"agent-next: set next on {note.rel}")
    return 0


# ---- migrate ----------------------------------------------------------------------------------

E_TOKEN = re.compile(r"\bE\d+[a-z]?\b")
DONE_WORD = re.compile(r"\b(done|complete[d]?|finished|closed|shipped|merged|resolved)\b", re.I)
NOT_DONE = re.compile(r"\b(not (yet )?(done|complete[d]?|finished)|awaiting|pending|waits?|todo|still open)\b", re.I)


def _links_in(value) -> list[str]:
    if isinstance(value, list):
        return [x for v in value for x in _links_in(v)]
    if isinstance(value, dict):
        return [x for v in value.values() for x in _links_in(v)]
    return [str(value)] if value else []


def _deep_get(d, keys: set[str]):
    if isinstance(d, dict):
        for k, v in d.items():
            if str(k).lower() in keys:
                yield v
            yield from _deep_get(v, keys)
    elif isinstance(d, list):
        for v in d:
            yield from _deep_get(v, keys)


BULLET = re.compile(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
HEADING = re.compile(r"^##+\s*(.*?)\s*$")
DONE_ITEM = re.compile(
    r"^\(?\s*done\b|\bdone per\b|^(?:item|step|task)s?\s*\d+\s*(?:is |are |was )?done\b|^done\b", re.I)
OPEN_MARK = re.compile(
    r"still open|first step|next step|on \"?go\"?|waiting on|remaining|stays open|still to\b|to do:|open:|"
    r"ask the owner|\boffer\b|needs? (?:the|an|a) ", re.I)
STANDING = re.compile(r"standing (?:commitment|rule|instruction)", re.I)


def _sections(body: str) -> list[tuple[str, str]]:
    """[(heading text, content)] for every ## section of a note body."""
    out: list[tuple[str, str]] = []
    head, buf = None, []
    for ln in body.split("\n"):
        m = HEADING.match(ln)
        if m:
            if head is not None:
                out.append((head, "\n".join(buf)))
            head, buf = m.group(1), []
        elif head is not None:
            buf.append(ln)
    if head is not None:
        out.append((head, "\n".join(buf)))
    return out


OPENISH = re.compile(r"\bopen\b|still|not yet|remaining|todo|to do|waiting|pending|\bnext\b|\bthen\b", re.I)


def looks_done(step: str) -> bool:
    return bool(DONE_ITEM.search(step) or (DONE_WORD.search(step) and not OPENISH.search(step)))


def _open_bullets(content: str, done: dict | None) -> list[str]:
    items = []
    for ln in content.split("\n"):
        m = BULLET.match(ln)
        if not m:
            continue
        step = _strip_md(m.group(1))
        if looks_done(step) or any(re.search(r"\b" + t + r"\b", step) for t in (done or {})):
            continue
        items.append(_cut(step))
    return items


def _open_sentence(content: str) -> str:
    paras = [p for p in re.split(r"\n\s*\n", content) if p.strip() and not BULLET.match(p.strip().split("\n")[0])]
    for para in paras:
        flat = _strip_md(" ".join(para.split()))
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z\"(])", flat):
            if OPEN_MARK.search(sent) and not looks_done(sent):
                return _cut(re.sub(r"\s*\(task: agent\)", "", sent))
    return ""


def pick_step(task_text: str, title: str, done: dict | None = None) -> dict:
    """The task's CURRENT next step: the open item of its latest dated Status section, else the first
    open What-to-do item. Returns text, more, source, date, needs_read and cancel (a reason or "")."""
    parts = split_note(task_text)
    body = parts[2] if parts else task_text
    res = {"text": "", "more": 0, "source": "", "date": "", "needs_read": True, "cancel": ""}
    pre = body.split("## What to do", 1)[0]  # a standing rule is named in the task's own preamble
    stand = STANDING.search(pre)
    if stand:
        sent = next((x for x in re.split(r"(?<=[.!?])\s+", " ".join(pre.split())) if STANDING.search(x)), "")
        res["cancel"] = "standing rule, not a next step: " + _cut(_strip_md(sent), 160)
        return res
    secs = _sections(body)
    dated = []
    for i, (head, content) in enumerate(secs):
        m = re.match(r"status\b", head, re.I)
        d = re.search(r"\d{4}-\d\d-\d\d", head)
        if m:
            dated.append((d.group(0) if d else "", i, head, content))
    if dated:
        sdate, _, _, content = max(dated, key=lambda x: (x[0], x[1]))
        res["source"] = f"Status {sdate}" if sdate else "Status"
        res["date"] = sdate
        bullets = _open_bullets(content, done)
        if bullets:
            res.update(text=bullets[0], more=len(bullets) - 1,
                       needs_read=bool(DONE_WORD.search(bullets[0])) or bullets[0].endswith("..."))
            return res
        sent = _open_sentence(content)
        if sent:
            res.update(text=sent, needs_read=True)
            return res
        first = _cut(_strip_md(" ".join(content.split())), 120)
        res["cancel"] = f"latest {res['source']} lists no open item: {first}"
        return res
    res["source"] = "What to do (may be stale)"
    chunk = next((c for h, c in secs if re.match(r"(what to do|next steps?|steps|to do)\b", h, re.I)), body)
    bullets = _open_bullets(chunk, done)
    if bullets:
        res.update(text=bullets[0], more=len(bullets) - 1)
        return res
    sent = _open_sentence(chunk)
    if sent:
        res["text"] = sent
        return res
    flat = [ln for ln in chunk.split("\n") if ln.strip() and not ln.lstrip().startswith(("#", ">", "|"))]
    if flat and not any(BULLET.match(x) for x in flat):
        res["text"] = _cut(_strip_md(flat[0]))
        return res
    if flat:
        res["cancel"] = "every What to do item reads as done: " + _cut(_strip_md(flat[0]), 100)
        return res
    res["text"] = _cut(title)
    return res


def title_prefix(name: str) -> str:
    return re.split(r"\s+[-\u2013\u2014]\s+|\s*\(E\d", name, 1)[0].strip()


def find_cancel_reason(task_name: str, target: Note, idx: Index) -> str | None:
    if target.status in FINISHED:
        return f"project note status: {target.status}"
    for v in _deep_get(target.front, {"superseded_by", "supersededby", "replaced_by", "renamed_to"}):
        for link in _links_in(v):
            return f"superseded by [[{link_target(link)}]]"
    for other in idx.notes:
        if other is target:
            continue
        for v in _deep_get(other.front, {"supersedes", "replaces", "renamed_from"}):
            for link in _links_in(v):
                hit = idx.resolve(link)
                if hit is target:
                    return f"superseded by [[{other.link}]]"
    return None


def e_evidence(task_name: str, target: Note) -> tuple[dict, list]:
    """({E-number: evidence line} for the title's E-numbers the note shows done, all the E-numbers).

    The project's own E-numbers (its name or aliases) never count: that is the project status's job."""
    own = {t for s in [target.name, *target.aliases] for t in E_TOKEN.findall(s)}
    toks = [t for t in E_TOKEN.findall(task_name) if t not in own]
    done = {}
    for tok in toks:
        for ln in target.text.splitlines():
            if re.search(r"\b" + tok + r"\b", ln) and DONE_WORD.search(ln) and not NOT_DONE.search(ln):
                done[tok] = _cut(_strip_md(ln.strip().lstrip("-*# ")), 110)
                break
    return done, toks


class Plan:
    def __init__(self, task: Note):
        self.task = task
        self.action = ""       # migrate | cancel | unmapped | skip
        self.target: Note | None = None
        self.via = ""
        self.reason = ""
        self.next_text = ""
        self.more = 0
        self.date = ""
        self.write_next = False
        self.partial: list[str] = []
        self.source = ""
        self.needs_read = False
        self.evidence = ""


def task_date(t: Note) -> str:
    for k in ("updated", "date"):
        v = t.get(k)
        if re.match(r"\d{4}-\d\d-\d\d", v):
            return v[:10]
    return dt.datetime.fromtimestamp(t.path.stat().st_mtime).strftime("%Y-%m-%d")


def build_plans(vault: Path, agent_dir: str, idx: Index) -> list[Plan]:
    d = vault / agent_dir
    plans = []
    if not d.is_dir():
        return plans
    for f in sorted(d.glob("*.md")):
        text = load_note(f)
        if text is None:
            continue
        t = Note(vault, f, text)
        p = Plan(t)
        plans.append(p)
        if t.status in ("done", "cancelled", "canceled", "migrated"):
            p.action, p.reason = "skip", f"status {t.status}; tasks-tidy archives it"
            continue
        proj = t.front.get("project")
        for link in _links_in(proj):
            hit = idx.resolve(link)
            if hit:
                p.target, p.via = hit, "project field"
                break
        if not p.target:
            hit = idx.resolve(title_prefix(t.name))
            if hit and hit.get("type").lower() in ("project", "entity", ""):
                p.target, p.via = hit, "title"
        if not p.target:
            body = split_note(text)
            for m in re.finditer(r"\[\[([^\]|#]+)", body[2] if body else text):
                hit = idx.resolve(m.group(1))
                if hit and hit.get("type").lower() == "project":
                    p.target, p.via = hit, "body link"
                    break
        if not p.target:
            p.action, p.reason = "unmapped", "no project field, title prefix or linked project note matches"
            continue
        if split_note(p.target.text) is None:
            p.action, p.reason = "unmapped", f"target [[{p.target.link}]] has no frontmatter"
            continue
        p.date = task_date(t)
        why = find_cancel_reason(t.name, p.target, idx)
        done, toks = e_evidence(t.name, p.target)
        pick = pick_step(text, t.name, done)
        p.source, p.more = pick["source"], pick["more"]
        e_all = bool(toks) and len(done) == len(toks)
        inferred = False  # a cancel from the project note's own status or a supersede link is firm
        if not why and e_all and not (pick["source"].startswith("Status") and not pick["cancel"]):
            # E-numbers shown done count only when the task's latest Status lists no open work
            why, inferred = "; ".join(f"{k} shown done in [[{p.target.link}]]: {v}" for k, v in done.items()), True
        if not why and pick["cancel"]:
            why, inferred = pick["cancel"], True
        if why:
            p.action, p.reason, p.evidence, p.needs_read = "cancel", why, why, inferred
            continue
        p.action = "migrate"
        p.partial = [f"{k} shown done: {v}" for k, v in done.items()]
        p.next_text, p.needs_read = pick["text"], pick["needs_read"]
        if pick["date"]:
            p.date = pick["date"]  # newer wins on the date of the item's source
        p.evidence = pick["source"] + "".join("; " + x for x in p.partial)
    # one next: per note: newest task wins, and only when newer than what the note already holds
    by_target: dict[str, list[Plan]] = {}
    for p in plans:
        if p.action == "migrate":
            by_target.setdefault(p.target.rel, []).append(p)
    for group in by_target.values():
        group.sort(key=lambda p: (p.date, p.task.name))
        held = group[0].target.get("next_updated") if group[0].target.get("next") else ""
        newest = group[-1]  # only the newest task can write, and only if newer than the note's own
        if not held or newest.date > held:
            newest.write_next = True
    return plans


def archive_dest(vault: Path, archive_dir: str, name: str) -> str:
    rel, i = f"{archive_dir}/{name}.md", 2
    while (vault / rel).exists():
        rel, i = f"{archive_dir}/{name} ({i}).md", i + 1
    return rel


def rewrite_links(vault: Path, old: str, new: str) -> None:
    rx = re.compile(r"\[\[" + re.escape(old) + r"(?=[\]|#])")
    for p in vault.rglob("*.md"):
        if any(x.startswith(".") or x == "_trash" for x in p.relative_to(vault).parts[:-1]):
            continue
        text = load_note(p)
        if text is None or "[[" + old not in text:
            continue
        upd = rx.sub(lambda _m: "[[" + new, text)
        if upd != text:
            store_note(p, upd)


def apply_plan(vault: Path, archive_dir: str, p: Plan, today: str) -> str:
    t = p.task
    dest = archive_dest(vault, archive_dir, t.name)
    dest_link = dest[:-3]
    if p.action == "migrate" and p.write_next:
        text = load_note(p.target.path)
        more = f" (+{p.more} more step{'s' if p.more != 1 else ''} in the archived task)" if p.more else ""
        store_note(p.target.path, set_next_fields(
            text, p.next_text + more, p.date, f"migrated from [[{dest_link}]]"))
        p.target.text = load_note(p.target.path)
        p.target.front = read_front(p.target.text)
    parts = split_note(t.text)
    bom, front, body, nl = parts if parts else ("", "", t.text, "\n")
    status = "migrated" if p.action == "migrate" else "cancelled"
    kept = f"not written: [[{p.target.link}]] holds a newer step; this file is the only record of this one"
    reason = (("migrated to the project note's next: field" if p.write_next else kept)
              if p.action == "migrate" else p.reason)
    front = set_field(front, "status", status)
    front = set_field(front, "archived", today)
    front = set_field(front, "archived-reason", q(reason))
    front = set_field(front, "migrated-to", q(f"[[{p.target.link}]]"))
    if p.action == "migrate" and p.write_next:
        pointer = f"> Migrated {today} to the `next:` field of [[{p.target.link}]]. Kept here as the record.\n\n"
    elif p.action == "migrate":
        pointer = f"> Archived {today}, {kept}.\n\n"
    else:
        pointer = f"> Cancelled {today}: {p.reason}. Kept here as the record.\n\n"
    store_note(t.path, join_note(bom, front, pointer + body.lstrip("\n"), nl))
    (vault / dest).parent.mkdir(parents=True, exist_ok=True)
    t.path.replace(vault / dest)
    rewrite_links(vault, t.rel[:-3], dest_link)
    return dest_link


def cmd_migrate(a) -> int:
    if a.apply and a.dry_run:
        print("agent-next: --apply and --dry-run are mutually exclusive", file=sys.stderr)
        return 2
    vault = Path(a.path).expanduser().resolve()
    today = a.today or dt.date.today().isoformat()
    agent_dir = a.agent_dir.strip("/")
    archive_dir = a.archive_dir.strip("/")
    idx = Index(list(iter_notes(vault)))
    plans = build_plans(vault, agent_dir, idx)
    mode = "APPLY" if a.apply else "dry run"
    print(f"migrate ({mode}) agent-dir={agent_dir} archive-dir={archive_dir} today={today}")
    counts = {"migrate": 0, "cancel": 0, "unmapped": 0, "skip": 0}
    for p in plans:
        counts[p.action] += 1
        name = p.task.name
        if p.action == "migrate":
            keep = "" if p.write_next else " [not written: the note holds a newer step, or a newer task for it wins]"
            more = f" (+{p.more} more)" if p.more else ""
            part = "".join(f"\n           partial evidence: {x}" for x in p.partial)
            flag = "  NEEDS-OWNER" if (p.needs_read or not p.write_next) else ""
            print(f"MIGRATE  {name}  ->  [[{p.target.link}]]  (via {p.via})\n"
                  f"           next: {p.next_text!r}{more}  from {p.source}, dated {p.date}{keep}{flag}{part}")
        elif p.action == "cancel":
            flag = "  NEEDS-OWNER" if p.needs_read else ""
            print(f"CANCEL   {name}  ->  [[{p.target.link}]]  (via {p.via}){flag}\n           reason: {p.reason}")
        elif p.action == "unmapped":
            print(f"UNMAPPED {name}  ({p.reason}; left untouched)")
        else:
            print(f"SKIP     {name}  ({p.reason})")
    print(f"summary: {len(plans)} files: {counts['migrate']} migrate, {counts['cancel']} cancel, "
          f"{counts['unmapped']} unmapped, {counts['skip']} skipped"
          + ("" if a.apply else " (dry run: nothing written; re-run with --apply)"))
    if a.table:
        def cell(s: str) -> str:
            return " ".join(str(s).split()).replace("|", "/")
        print("\n| Task | Action | Proposed next | Evidence | Needs owner |\n|---|---|---|---|---|")
        for p in plans:
            nxt = p.next_text if p.action == "migrate" else ""
            ev = p.evidence if p.action in ("migrate", "cancel") else p.reason
            if p.action == "migrate" and not p.write_next:
                ev += " (not written: a newer step is held)"
            flag = "yes" if (p.needs_read or p.action == "unmapped"
                             or (p.action == "migrate" and not p.write_next)) else "no"
            print(f"| {cell(p.task.name)} | {p.action.upper()} | {cell(nxt)} | {cell(ev)} | {flag} |")
    if a.apply:
        for p in plans:
            if p.action in ("migrate", "cancel"):
                apply_plan(vault, archive_dir, p, today)
    return 0


# ---- waiting on you ---------------------------------------------------------------------------
# What only the owner can do: one small file each in the human folder. Code creates, matches and closes
# them; the model only writes lines into inbox items (`waiting:`, `done:`), and a live session calls
# `waiting add`. An item's key is `<project note stem>|<slug>`: the stem, not the path, so a project note
# that moves keeps its items.

def waiting_slug(text: str) -> str:
    """The text lowercased, letters and digits only, the first SLUG_WORDS words joined by '-'."""
    return "-".join(re.findall(r"[^\W_]+", str(text).lower())[:SLUG_WORDS])


def project_stem(ref) -> str:
    """The note stem a project link, path or name points at; "none" when there is none."""
    stem = link_target(str(ref or "")).replace("\\", "/").split("/")[-1].strip()
    return stem or "none"


def waiting_key(project, text: str) -> str:
    return f"{project_stem(project)}|{waiting_slug(text)}"


def _key_words(key: str) -> set[str]:
    return {w for w in key.split("|", 1)[-1].split("-") if w}


def default_human_dir(vault: Path) -> str:
    folder = tasks_folder(vault)
    return f"{folder}/Human" if folder else "Human"


OPEN_STATES = {"", "open", "waiting", "blocked", "todo", "in-progress"}


def default_archive_dir(vault: Path) -> str:
    folder = tasks_folder(vault)
    return f"{folder}/Archive" if folder else "Archive"


def load_waiting(vault: Path, human_dir: str, archive_dir: str | None = None) -> list[dict]:
    """Every item file in the human folder, open or not, plus the owner items tasks-tidy has archived
    (always closed): a later done: for an archived item must find it, not a sibling."""
    items = []
    for folder, archived in ((human_dir, False), (archive_dir, True)):
        d = vault / folder if folder else None
        if d is None or not d.is_dir():
            continue
        items += _load_items(vault, d, archived)
    return items


def _load_items(vault: Path, d: Path, archived: bool) -> list[dict]:
    items = []
    for p in sorted(d.glob("*.md")):
        text = load_note(p)
        if text is None:
            continue
        n = Note(vault, p, text)
        if archived and n.get("owner").lower() != "human":
            continue
        status = n.status if n.status not in OPEN_STATES else ("archived" if archived else "open")
        key = n.get("key")
        project = project_stem(n.get("project")) if n.get("project") else (
            key.split("|", 1)[0] if "|" in key else "none")
        words = n.get("waiting") or re.sub(r"\s+\(\d+\)$", "", n.name.split(" - ", 1)[-1])
        items.append({"path": p, "rel": n.rel, "link": n.link, "name": n.name, "status": status,
                      "key": key or waiting_key(project, words), "project": project, "text": _cut(words),
                      "date": n.get("date")[:10], "requested": n.get("requested"), "reason": n.get("reason")})
    return items


def _unquote(s: str) -> tuple[str, str]:
    """(the quoted or bare value at the start of s, the rest of the line after a quoted value)."""
    s = s.strip()
    m = re.match(r'^"((?:[^"\\]|\\.)*)"\s*(.*)$', s)
    if m:
        return m.group(1).replace('\\"', '"').strip(), m.group(2)
    m = re.match(r"^'([^']*)'\s*(.*)$", s)
    if m:
        return m.group(1).strip(), m.group(2)
    return s.strip("\"'").strip(), ""


# Lower case only, and only on a bullet or on an indented line under one: prose such as "Done: ..." is not
# a line the capture wrote.
MARK = re.compile(r"^(waiting|done|requested|reason|task):\s*(.*)$")
ITEM_BULLET = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")
FROM_LINE = re.compile(r"^[ \t]+from:\s*\^t(\d+)\b")


def _why(kind: str, value: str) -> str:
    """A requested: value is the owner's words; a reason: is only ever "blocked"."""
    v = _unquote(value)[0]
    if kind == "reason":
        return "blocked" if re.match(r"blocked\b", v, re.I) else ""
    return v


def parse_waiting_lines(text: str, fname: str) -> list[dict]:
    """The waiting/done entries of one inbox file, in file order, each with the project stem of the
    bullet that carries it and its source turn (`<file>:<line>`)."""
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    start = 0
    if lines and lines[0] == "---":
        end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
        start = end + 1 if end is not None else 0
    out: list[dict] = []
    carrier, carrier_indent, last = None, 0, None
    # A carrier's `from: ^t<first>-^t<last>` line gives its entries their Episode turn,
    # whether it comes before or after their marker lines.
    anchor, ours = None, []
    for i in range(start, len(lines)):
        ln, no = lines[i], i + 1
        b = ITEM_BULLET.match(ln)
        if (b and (carrier is None or len(b.group(1)) <= carrier_indent)) or (
                not b and ln.strip() and not ln.startswith((" ", "\t"))):
            anchor, ours = None, []
        f = FROM_LINE.match(ln) if carrier and not b else None
        if f:
            anchor = int(f.group(1))
            for e in ours:
                e["anchor"] = anchor
            continue
        content = b.group(2) if b else ln.strip()
        m = MARK.match(content.strip()) if (b or (carrier and ln[:1] in (" ", "\t"))) else None
        if m:
            kind, rest = m.group(1), m.group(2)
            if b and (carrier is None or len(b.group(1)) <= carrier_indent):
                # a marker on a top-level bullet carries itself: its own link, else none
                carrier, carrier_indent, last = b.group(2), len(b.group(1)), None
            own = b.group(2) if b and "[[" in b.group(2) else carrier
            link = re.search(r"\[\[[^\]]+\]\]", own) if own else None
            project = project_stem(link.group(0)) if link else "none"
            entry = None
            if kind == "waiting":
                t, tail = _unquote(rest)
                bare = re.search(r"\s(?=(?:requested|reason):)", rest)
                if not rest.strip().startswith(('"', "'")) and bare:  # an unquoted text stops there
                    t, tail = rest[:bare.start()].strip(), rest[bare.start():]
                entry = {"kind": "waiting", "text": t, "requested": "", "reason": ""}
                for inline in re.finditer(r"\b(requested|reason):\s*(.*)$", tail):
                    entry[inline.group(1)] = _why(inline.group(1), inline.group(2))
            elif kind == "done":
                entry = {"kind": "done", "text": _unquote(rest)[0]}
            elif kind == "task":
                h = re.match(r"^human\b\s*(.*)$", rest.strip(), re.I)
                if h:  # the legacy human-task line: a waiting item the owner asked for, in their words
                    w = _unquote(h.group(1))[0]
                    entry = {"kind": "waiting", "text": w, "requested": w, "reason": ""}
            elif kind in ("requested", "reason") and last is not None and last["kind"] == "waiting":
                if not last["requested"] and not last["reason"]:
                    last[kind] = _why(kind, rest)
                continue
            last = None
            if entry and waiting_slug(entry["text"]):
                entry.update(project=project, turn=f"{fname}:{no}", line=no, anchor=anchor)
                out.append(entry)
                ours.append(entry)
                last = entry
            continue
        if b and (carrier is None or len(b.group(1)) <= carrier_indent):
            carrier, carrier_indent, last = b.group(2), len(b.group(1)), None
        elif ln.strip() and not ln.startswith((" ", "\t")):
            carrier, last = None, None
    return out


def _safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|#^\[\]]', " ", s)
    return re.sub(r"\s+", " ", s).strip().rstrip(". ")


def _new_item_rel(human_dir: str, project: str, text: str, taken: set[str], vault: Path) -> str:
    words = " ".join(re.findall(r"\S+", text)[:NAME_WORDS])
    base = _safe_name(f"{project} - {words}")[:120].rstrip(". ") or "item"
    rel, i = f"{human_dir}/{base}.md", 2
    while rel.casefold() in taken or (vault / rel).exists():
        rel, i = f"{human_dir}/{base} ({i}).md", i + 1
    return rel


def render_item(project: str, text: str, key: str, date: str, source: str, requested: str,
                reason: str) -> str:
    why = f"requested: {q(requested)}" if requested else (f"reason: {reason}" if reason else "")
    proj = q(f"[[{project}]]") if project != "none" else "none"
    front = ["---", "type: task", "owner: human", "status: open", f"date: {date}", f"project: {proj}",
             f"waiting: {q(text)}", f"source: {q(source)}", f"key: {q(key)}"]
    front += [why] if why else []
    front += ["tags: [task, waiting-on-you]", "ai-first: true", "---", ""]
    body = ["## For future agent", "",
            "Waiting on the owner: only they can do this. Created by `agent_next.py waiting` from "
            f"{source}. Code closes it when a `done:` line for it arrives; do not create, edit or close "
            "this file by hand.", "", "## What", "", text, ""]
    return "\n".join(front + body)


def close_item(text: str, today: str, source: str, done_text: str) -> str:
    parts = split_note(text)
    if not parts:
        return text
    bom, front, body, nl = parts
    front = set_field(front, "status", "done")
    front = set_field(front, "closed", today)
    front = set_field(front, "closed-by", q(source))
    body = body.rstrip("\n") + f"\n\n> Closed {today} by `done: {q(done_text)}` from {source}.\n"
    return join_note(bom, front, body, nl)


def append_log(vault: Path, log_rel: str, line: str) -> None:
    p = vault / log_rel
    old = load_note(p) if p.is_file() else None
    if old is None:
        p.parent.mkdir(parents=True, exist_ok=True)
        store_note(p, line + "\n")
        return
    nl = "\r\n" if "\r\n" in old else "\n"
    store_note(p, old.rstrip("\r\n") + nl + nl + line + nl)


def load_applied(vault: Path) -> set[str]:
    p = vault / APPLIED_RECORD
    seen: set[str] = set()
    text = load_note(p) if p.is_file() else None
    for ln in (text or "").splitlines():
        try:
            seen.add(json.loads(ln)["line"])
        except (ValueError, KeyError, TypeError):
            continue
    return seen


def record_applied(vault: Path, row: dict) -> None:
    p = vault / APPLIED_RECORD
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _inbox_files(vault: Path, inbox: str) -> list[tuple[str, str, str]]:
    """[(date, name, text)] of the unabsorbed inbox files: by their date:, then by file name."""
    d = vault / inbox
    out = []
    if not d.is_dir():
        return out
    for p in d.glob("*.md"):
        if p.name.lower() == "readme.md":
            continue
        text = load_note(p)
        if text is None:
            continue
        date = str(read_front(text).get("date") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
            m = re.match(r"(\d{4}-\d\d-\d\d)", p.name)
            date = m.group(1) if m else ""
        out.append((date, p.name, text))
    return sorted(out, key=lambda x: (x[0], x[1]))


class Waiting:
    """The owner items, the applied-lines record and the writes, for one run (dry or not)."""

    def __init__(self, vault: Path, human_dir: str, log_rel: str, today: str, dry: bool,
                 archive_dir: str | None = None):
        self.vault, self.human_dir, self.log_rel, self.today, self.dry = vault, human_dir, log_rel, today, dry
        self.items = load_waiting(vault, human_dir, archive_dir)
        self.taken = {it["rel"].casefold() for it in self.items}
        self.counts = {"created": 0, "closed": 0, "skipped": 0, "unmatched": 0}

    def open_items(self) -> list[dict]:
        return [it for it in self.items if it["status"] == "open"]

    def find(self, key: str, status_open: bool) -> list[dict]:
        k = key.casefold()
        return [it for it in self.items if it["key"].casefold() == k and (it["status"] == "open") == status_open]

    def log(self, msg: str) -> None:
        line = f"## [{self.today}] waiting | {msg}"
        print(f"LOG      {line}")
        if not self.dry:
            append_log(self.vault, self.log_rel, line)

    def create(self, project: str, text: str, date: str, source: str, requested: str, reason: str) -> dict:
        key = waiting_key(project, text)
        rel = _new_item_rel(self.human_dir, project, text, self.taken, self.vault)
        self.taken.add(rel.casefold())
        if not self.dry:
            (self.vault / rel).parent.mkdir(parents=True, exist_ok=True)
            store_note(self.vault / rel, render_item(project, text, key, date, source, requested, reason))
        it = {"path": self.vault / rel, "rel": rel, "link": rel[:-3], "name": Path(rel).stem, "status": "open",
              "key": key, "project": project, "text": _cut(text), "date": date, "requested": requested,
              "reason": reason}
        self.items.append(it)
        self.counts["created"] += 1
        return it

    def close(self, it: dict, source: str, done_text: str) -> None:
        if not self.dry:
            store_note(it["path"], close_item(load_note(it["path"]) or "", self.today, source, done_text))
        it["status"] = "done"
        self.counts["closed"] += 1

    def guard(self) -> None:
        n = len(self.open_items())
        if n > WAITING_GUARD and self.counts["created"]:
            self.log(f"{n} open: merge duplicates")


def apply_entry(w: Waiting, e: dict, source: str, date: str) -> str:
    key = waiting_key(e["project"], e["text"])
    if e["kind"] == "waiting":
        held = w.find(key, True)
        if held:
            w.counts["skipped"] += 1
            return f"SKIP     waiting {q(e['text'])}: already open as {held[0]['rel']}"
        it = w.create(e["project"], e["text"], date, source, e["requested"], e["reason"])
        return f"CREATE   {it['rel']} (key {key})"
    hit = w.find(key, True)
    if hit:
        w.close(hit[0], source, e["text"])
        return f"CLOSE    {hit[0]['rel']} (equal key)"
    closed = w.find(key, False)  # done, cancelled, or archived by tasks-tidy
    if closed:
        w.counts["skipped"] += 1
        return f"SKIP     done {q(e['text'])}: already closed ({closed[0]['rel']})"
    # The fuzzy match looks at the closed items too: a done: that fits a closed item as well as an open
    # sibling is ambiguous and closes nothing; one that fits only a closed item is a no-op.
    words = _key_words(key)
    cands = [it for it in w.items if it["project"].casefold() == e["project"].casefold()
             and len(words & _key_words(it["key"])) >= FUZZY_WORDS]
    if len(cands) == 1 and cands[0]["status"] != "open":
        w.counts["skipped"] += 1
        return f"SKIP     done {q(e['text'])}: fits only a closed item ({cands[0]['rel']})"
    if len(cands) == 1:
        w.close(cands[0], source, e["text"])
        return f"CLOSE    {cands[0]['rel']} (shares {FUZZY_WORDS}+ words)"
    w.counts["unmatched"] += 1
    w.log(f"unmatched done: {q(e['text'])}")
    return f"UNMATCHED done {q(e['text'])} ({len(cands)} candidates in {e['project']})"


def _waiting_paths(a, vault: Path) -> tuple[str, str]:
    human = (a.human_dir or default_human_dir(vault)).replace("\\", "/").strip("/")
    return human, a.log.replace("\\", "/").strip("/")


def _archive_path(a, vault: Path) -> str:
    return (a.archive_dir or default_archive_dir(vault)).replace("\\", "/").strip("/")


def cmd_waiting_apply(a) -> int:
    vault = Path(a.vault).expanduser().resolve()
    today = a.today or dt.date.today().isoformat()
    human_dir, log_rel = _waiting_paths(a, vault)
    inbox = a.inbox.replace("\\", "/").strip("/")
    if not (vault / inbox).is_dir():  # a wrong --inbox must not pass for a quiet "created 0"
        print(f"WARN inbox folder not found: {inbox} (in {vault}); nothing applied")
        return 1
    w = Waiting(vault, human_dir, log_rel, today, a.dry_run, _archive_path(a, vault))
    applied = load_applied(vault)
    for date, name, text in _inbox_files(vault, inbox):
        # A capture extract names its Episode; the nightly deletes the extract once it is absorbed, so an
        # item from one cites the Episode turn of its bullet's from: line.
        episode = link_target(str(read_front(text).get("episode") or ""))
        for e in parse_waiting_lines(text, name):
            src = (f"[[{episode}#^t{e['anchor']}]]" if episode and e.get("anchor")
                   else f"{inbox}/{name}, line {e['line']}")
            rid = f"{waiting_key(e['project'], e['text'])}|{e['turn']}"
            if rid in applied:
                w.counts["skipped"] += 1
                print(f"SKIP     {e['kind']} {q(e['text'])}: applied before ({e['turn']})")
                continue
            msg = apply_entry(w, e, src, date or today)
            print(msg)
            applied.add(rid)
            if not a.dry_run:
                record_applied(vault, {"line": rid, "kind": e["kind"], "result": msg.split()[0].lower(),
                                       "applied": today})
    w.guard()
    c = w.counts
    print(f"waiting: created {c['created']}, closed {c['closed']}, skipped {c['skipped']}, "
          f"unmatched {c['unmatched']}; {len(w.open_items())} open"
          + (" (dry run: nothing written)" if a.dry_run else ""))
    return 0


def cmd_waiting_add(a) -> int:
    vault = Path(a.vault).expanduser().resolve()
    today = a.today or dt.date.today().isoformat()
    human_dir, log_rel = _waiting_paths(a, vault)
    text = re.sub(r"\s+", " ", a.text or "").strip()
    if not waiting_slug(text):
        print("agent-next: --text must say what waits on the owner", file=sys.stderr)
        return 2
    date = a.date or today
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
        print(f"agent-next: --date must be YYYY-MM-DD: {date!r}", file=sys.stderr)
        return 2
    project = "none"
    if project_stem(a.project) != "none":
        note = Index(list(iter_notes(vault))).resolve(a.project)
        project = note.name if note else project_stem(a.project)
    w = Waiting(vault, human_dir, log_rel, today, a.dry_run)
    held = w.find(waiting_key(project, text), True)
    if held:
        print(f"agent-next: already open as {held[0]['rel']}; nothing created")
        return 0
    it = w.create(project, text, date, a.source, a.requested or "", a.reason or "")
    print(f"agent-next: created {it['rel']} (key {it['key']})" + (" (dry run)" if a.dry_run else ""))
    w.guard()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pg = sub.add_parser("page", help="rebuild the generated Agent to-dos page")
    pg.add_argument("--path", required=True, help="vault root")
    pg.add_argument("--page", help="page path inside the vault (default: <tasks folder>/Agent to-dos.md)")
    pg.add_argument("--stale-days", type=int, help=f"flag items older than this (default {DEFAULT_STALE_DAYS})")
    pg.add_argument("--today", help="YYYY-MM-DD (tests)")
    pg.add_argument("--human-dir", help="the owner items folder inside the vault, listed under Waiting on you "
                    "(default: <tasks folder>/Human)")
    wt = sub.add_parser("waiting", help="Waiting on you: create, match and close the owner's items by code")
    wsub = wt.add_subparsers(dest="wcmd", required=True)
    wa = wsub.add_parser("add", help="create one owner item (a live session's only way to make one)")
    wp = wsub.add_parser("apply", help="apply the inbox's waiting:/done: lines")
    for p in (wa, wp):
        p.add_argument("--vault", "--path", dest="vault", required=True, help="vault root")
        p.add_argument("--human-dir", help="owner items folder inside the vault (default: <tasks folder>/Human)")
        p.add_argument("--log", default="log.md", help="ops log inside the vault for unmatched and guard lines")
        p.add_argument("--dry-run", action="store_true", help="print what would change, write nothing")
        p.add_argument("--today", help="YYYY-MM-DD (tests)")
    wp.add_argument("--inbox", required=True, help="the inbox folder inside the vault (must exist)")
    wp.add_argument("--archive-dir", help="where tasks-tidy archives closed items; read so a later done: "
                    "for one is a no-op (default: <tasks folder>/Archive)")
    wa.add_argument("--project", required=True, help='project note link, path or name ("none" for none)')
    wa.add_argument("--text", required=True, help="what waits on the owner, one line")
    wa.add_argument("--source", required=True, help="the session or note it came from")
    wa.add_argument("--date", help="date of the source (default: today)")
    why = wa.add_mutually_exclusive_group(required=True)
    why.add_argument("--requested", help="the owner's own words asking for it")
    why.add_argument("--reason", choices=["blocked"], help="the work is blocked on the owner")
    st = sub.add_parser("set", help="set or clear one note's next fields")
    st.add_argument("--path", required=True)
    st.add_argument("--note", required=True, help="note path, link or name")
    st.add_argument("--text")
    st.add_argument("--source")
    st.add_argument("--clear", action="store_true")
    st.add_argument("--date", help="date of the item's source (default: today); an equal or newer "
                    "held next_updated wins")
    st.add_argument("--force", action="store_true", help="overwrite regardless: the owner's own words only")
    st.add_argument("--today")
    mg = sub.add_parser("migrate", help="move open agent task files onto next: (dry run by default)")
    mg.add_argument("--path", required=True)
    mg.add_argument("--agent-dir", default="Tasks/Agent")
    mg.add_argument("--archive-dir", default="Tasks/Archive")
    mg.add_argument("--dry-run", action="store_true", help="the default: print the plan, write nothing")
    mg.add_argument("--apply", action="store_true")
    mg.add_argument("--table", action="store_true", help="also print a markdown table of every proposal")
    mg.add_argument("--today")
    for out in filter(lambda s: hasattr(s, "reconfigure"), (sys.stdout, sys.stderr)):
        out.reconfigure(encoding="utf-8", errors="replace")
    a = ap.parse_args(argv)
    if a.cmd == "waiting":
        return {"add": cmd_waiting_add, "apply": cmd_waiting_apply}[a.wcmd](a)
    return {"page": cmd_page, "set": cmd_set, "migrate": cmd_migrate}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
