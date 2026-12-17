"""fetch: copy one source into Sources/Library/<domain>/<source>/.

    python -m scripts.ingest.fetch --vault V --domain D (--url U | --file F | --stdin)
        [--title T] [--slug S] [--licence personal-local|open|unknown]
        [--pages A-B] [--chapters A-B]
    python -m scripts.ingest.fetch --check-tools

What lands, once and read-only (Layout):
  source.md                     frontmatter (content-hash, passages, ...), passages ending ^pN
  cues.tsv                      video only: start_ms, end_ms, text
  <NN-chapter>/<NN-section>.md  long documents only; source.md then holds the outline

Rules: the caption track comes from yt-dlp -J (deno warnings are not fatal) with its cue table; a content
hash; chapter trees, with ^pN unique per source and a part-hash per part; redaction of pasted text and
local files; and fetch safety (url_safety.py).

Every write goes through guard.py. The source folder is made new (mkdir exist_ok=False), so a
slug collision never writes into another source's folder; files are created with
create_exclusive; a failed run removes what it wrote. A re-fetch needs the old folder deleted
first, under the pass lock (not done here).

The result (printed as JSON) carries the part list the ledger registers: (path, part-hash,
first, last). A flat source is one part, source.md, whose part-hash is the content hash.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import http.client
import json
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from scripts import program_search
from scripts.ingest.captions import (
    choose_track,
    cue_text,
    cues_tsv,
    dedupe,
    from_snippets,
    parse_vtt,
)
from scripts.ingest.cite import clock
from scripts.ingest.documents import (
    Block,
    Doc,
    NotContent,
    canonical_text,
    decode_html,
    html_to_doc,
    pdf_to_doc,
    render,
    render_block,
    text_to_doc,
)
from scripts.ingest.guard import GuardError, _verify_under, check_write, create_exclusive
from scripts.ingest.passages import canonical_markdown, content_hash, cue_passages, split_long
from scripts.ingest.redact import redact
from scripts.ingest.url_safety import CAPS, UnsafeURL, download
from scripts.vault_layout import SOURCES_LIBRARY

PART_MAX = 200_000  # characters of canonical text per part file
SLUG_MAX = 96
NAME_MAX = 40  # chapter and section slugs
YTDLP_MIN = "2026.10.26"
YTDLP_TIMEOUT_S = 300
# no yt-dlp.conf from the working directory, the user or the install, and no plugins
YTDLP_SAFE = ("--ignore-config", "--no-plugin-dirs")
LICENCES = ("personal-local", "open", "unknown")

_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,98}[a-z0-9])?$")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ORDERED_RE = re.compile(r"^\d+[.)] ")
# a line ending like a passage id: source text that would forge one
_FORGED_ID_RE = re.compile(r"(?m)\^(p\d+\s*)$")
_LINK_CHARS = str.maketrans({"[": "(", "]": ")", "|": "-"})
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


class FetchError(RuntimeError):
    """The source was not fetched; nothing was left in the library."""


# ---- names ---------------------------------------------------------------------------------------


def slugify(text: str, cap: int = SLUG_MAX) -> str:
    """Lowercase ASCII words joined by hyphens, at most cap characters.

    A date-shaped run loses its hyphens: meridian_index reads 2024-01-05 in a name as a date.
    """
    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")
    slug = _DATE_RE.sub(lambda m: m.group(0).replace("-", ""), slug)
    if len(slug) > cap:
        cut = slug[: cap + 1]
        slug = cut[: cut.rfind("-")] if "-" in cut[1:] else slug[:cap]
    return slug.strip("-") or "untitled"


def _check_slug(slug: str) -> str:
    if (
        not isinstance(slug, str)
        or not _SLUG_RE.match(slug)
        or "--" in slug
        or _DATE_RE.search(slug)
    ):
        raise FetchError(
            f"bad source slug {slug!r}: lowercase letters, digits and single hyphens, at most 100, "
            "no date-shaped run"
        )
    return slug


def _check_licence(licence: str) -> None:
    if licence not in LICENCES:
        raise FetchError(f"licence must be one of {', '.join(LICENCES)}")


def _domain(domain: str) -> str:
    if not domain or not domain.strip():
        raise FetchError("no domain")
    return slugify(domain, 60)


def youtube_id(url: str) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    vid = None
    if host == "youtu.be":
        vid = parts.path.strip("/").split("/")[0]
    elif host in _YT_HOSTS:
        if parts.path == "/watch":
            vid = (parse_qs(parts.query).get("v") or [""])[0]
        elif parts.path.startswith(("/shorts/", "/live/", "/embed/")):
            vid = parts.path.split("/")[2]
    return vid if vid and _VIDEO_ID_RE.match(vid) else None


# ---- frontmatter and rendering -------------------------------------------------------------------


def _frontmatter(fields: dict) -> str:
    lines = ["---"]
    for k, v in fields.items():
        if v is None:
            continue
        lines.append(
            f"{k}: {v}" if isinstance(v, int) else f"{k}: {json.dumps(str(v), ensure_ascii=False)}"
        )
    return "\n".join(lines + ["---", ""])


def _inert(text: str) -> str:
    """Text with no line ending in ^pN: the caret becomes &#94;, which Obsidian shows as ^."""
    return _FORGED_ID_RE.sub(r"&#94;\1", text)


def _title(text: str) -> str:
    """A title that cannot open or close a wikilink in source.md (the ledger reads its links)."""
    return text.translate(_LINK_CHARS)


def _passage(b: Block, n: int) -> str:
    text = _inert((f"(p. {b.page}) " if b.page else "") + b.text)
    multi = "\n" in text or text.startswith(("```", "|", ">"))
    # Obsidian: a block id ends a paragraph's line; lists, quotes, tables and code get a line
    return f"{text}\n\n^p{n}" if multi else f"{text} ^p{n}"


def _split_blocks(blocks: list[Block]) -> list[Block]:
    out = []
    for b in blocks:
        structured = b.text.startswith(("```", "|", ">", "- ", "* ", "+ ")) or _ORDERED_RE.match(
            b.text
        )
        if b.level or structured:
            out.append(b)
        else:  # a plain paragraph, hard-wrapped or not
            out += [Block(0, t, b.page) for t in split_long(b.text)]
    return out


def _body(blocks: list[Block], first: int) -> tuple[str, int]:
    """Blocks as markdown, ^pN on each paragraph from first; returns (text, next number)."""
    out, n = [], first
    for b in blocks:
        if b.level:
            out.append(_inert(render_block(b)))
        else:
            out.append(_passage(b, n))
            n += 1
    return "\n\n".join(out) + "\n", n


# ---- chapter trees --------------------------------------------------------------------------


def _tree(doc: Doc) -> list[tuple[str, str, list[Block], str, str]]:
    """(chapter folder, file stem, blocks, chapter, section) per part file, in outline order."""
    chapters: list[list] = []  # [number, title, [[section title, blocks], ...]]
    seq = 0
    for b in _split_blocks(doc.blocks):
        if b.level == 1:
            seq = b.num if b.num is not None else seq + 1
            chapters.append([seq, b.text, [[b.text, [b]]]])
            continue
        if not chapters:
            chapters.append([0, doc.title, [[doc.title, []]]])
        secs = chapters[-1][2]
        if b.level == 2:
            if secs[-1][1] and not any(x.level == 0 for x in secs[-1][1]):
                secs[-1][0] = b.text  # the chapter heading opens its first section
                secs[-1][1].append(b)
            else:
                secs.append([b.text, [b]])
        else:
            secs[-1][1].append(b)
    parts = []
    for num, ch_title, secs in chapters:
        folder = f"{num:02d}-{slugify(ch_title, NAME_MAX)}"
        k = 0
        for s_title, blocks in secs:
            if not any(x.level == 0 for x in blocks):
                continue
            chunks: list[list[Block]] = [[]]
            for b in blocks:
                if chunks[-1] and len(render(chunks[-1] + [b])) > PART_MAX:
                    chunks.append([])
                chunks[-1].append(b)
            for j, chunk in enumerate(chunks, 1):
                k += 1
                stem = slugify(s_title, NAME_MAX) + (f"-{j}" if j > 1 else "")
                parts.append((folder, f"{k:02d}-{stem}", chunk, ch_title, s_title))
    if any(len(p[0].split("-", 1)[0]) > 2 or len(p[1].split("-", 1)[0]) > 2 for p in parts):
        raise FetchError(
            "more than 99 chapters or sections: select a range with --chapters or --pages"
        )
    return parts


# ---- writing -------------------------------------------------------------------------------------


def _folder(root: Path, domain: str, slug: str) -> Path:
    return root.joinpath(*SOURCES_LIBRARY.split("/"), domain, slug)


def _ensure_new(vault, domain: str, slug: str) -> None:
    folder = _folder(Path(vault).resolve(), domain, slug)
    if folder.exists() or folder.is_symlink():
        raise FetchError(
            f"source folder exists: {SOURCES_LIBRARY}/{domain}/{slug} "
            "(another source has this slug, or "
            "this is a re-fetch: delete the old folder first, under the pass lock)"
        )


def write_source(vault, domain: str, slug: str, files: list[tuple[str, bytes]]) -> str:
    """Make the source folder new, write files into it read-only; on failure undo the writes."""
    root = Path(vault).resolve()
    base = f"{SOURCES_LIBRARY}/{domain}/{slug}"
    try:
        check_write(root, f"{base}/source.md", "fetch")
    except GuardError as e:
        raise FetchError(f"guard: {e}") from None
    _ensure_new(root, domain, slug)
    folder = _folder(root, domain, slug)
    anc, missing = folder.parent, []
    while not anc.exists():
        missing.append(anc)
        anc = anc.parent
    _verify_under(root, anc)
    for d in reversed(missing):
        d.mkdir(exist_ok=True)  # Sources/Library/<domain> is shared by every source of the domain
    try:
        folder.mkdir(exist_ok=False)
    except FileExistsError:
        raise FetchError(f"source folder exists: {base}") from None
    written: list[Path] = []
    try:
        _verify_under(root, folder)
        for rel, data in files:
            written.append(create_exclusive(root, f"{base}/{rel}", data, "fetch"))
    except BaseException:
        for p in reversed(written):
            p.unlink()
        for d in sorted((d for d in folder.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
            d.rmdir()
        folder.rmdir()
        raise
    for p in written:
        p.chmod(stat.S_IREAD)
    return base


def _today(today) -> str:
    return today or _dt.date.today().isoformat()


def fetch_document(
    vault,
    domain: str,
    doc: Doc,
    *,
    slug: str,
    origin: dict,
    licence: str = "personal-local",
    kind: str = "document",
    today=None,
) -> dict:
    """A document source: flat source.md, or a chapter tree (doc.tree, or text over PART_MAX)."""
    domain, slug = _domain(domain), _check_slug(slug)
    _check_licence(licence)
    _ensure_new(vault, domain, slug)
    canon = canonical_text(doc)
    chash = content_hash(canon)
    head = {
        "type": "source",
        "kind": kind,
        "title": _title(doc.title),
        **origin,
        "fetched": _today(today),
        "licence": licence,
        "content-hash": chash,
    }
    base = f"{SOURCES_LIBRARY}/{domain}/{slug}"
    if not doc.tree and len(canon) <= PART_MAX:
        body, nxt = _body(_split_blocks(doc.blocks), 1)
        if nxt == 1:
            raise FetchError("no text to keep")
        text = _frontmatter({**head, "passages": nxt - 1}) + "\n" + body
        write_source(vault, domain, slug, [("source.md", text.encode("utf-8"))])
        return {
            "source": base,
            "content-hash": chash,
            "passages": nxt - 1,
            "parts": [{"path": "source.md", "part-hash": chash, "first": 1, "last": nxt - 1}],
        }
    files, parts, outline, n = [], [], [], 1
    last_ch = None
    for folder, stem, blocks, ch_title, s_title in _tree(doc):
        rel = f"{folder}/{stem}.md"
        body, nxt = _body(blocks, n)
        phash = content_hash(render(blocks))
        fm = {
            "type": "source-part",
            "source": f"[[{base}/source]]",
            "chapter": _title(ch_title),
            "section": _title(s_title),
            "part-hash": phash,
            "first": f"^p{n}",
            "last": f"^p{nxt - 1}",
        }
        files.append((rel, (_frontmatter(fm) + "\n" + body).encode("utf-8")))
        parts.append({"path": rel, "part-hash": phash, "first": n, "last": nxt - 1})
        if ch_title != last_ch:
            outline.append(_inert(f"- {_title(ch_title)}"))
            last_ch = ch_title
        outline.append(f"  - [[{base}/{rel[:-3]}|{_title(s_title)}]] (passages {n}-{nxt - 1})")
        n = nxt
    if n == 1:
        raise FetchError("no text to keep")
    src = (
        _frontmatter({**head, "passages": n - 1, "parts": len(parts)})
        + f"\n# {_inert(_title(doc.title))}\n\n## Outline\n\n"
        + "\n".join(outline)
        + "\n"
    )
    write_source(vault, domain, slug, [("source.md", src.encode("utf-8"))] + files)
    return {"source": base, "content-hash": chash, "passages": n - 1, "parts": parts}


def _redacted_text(text: str) -> str:
    return canonical_markdown(redact(canonical_markdown(text)))


def fetch_text(
    vault,
    domain: str,
    text: str,
    *,
    title: str,
    slug: str | None = None,
    licence: str = "personal-local",
    today=None,
) -> dict:
    """Pasted text (redacted first)."""
    doc = text_to_doc(_redacted_text(text), title)
    return fetch_document(
        vault,
        domain,
        doc,
        slug=slugify(title) if slug is None else slug,
        origin={},
        licence=licence,
        kind="text",
        today=today,
    )


def fetch_file(
    vault,
    domain: str,
    path,
    *,
    slug: str | None = None,
    title: str | None = None,
    licence: str = "personal-local",
    pages=None,
    chapters=None,
    today=None,
) -> dict:
    """A local .md, .txt, .html or .pdf file (redacted first)."""
    p = Path(path)
    suffix = p.suffix.lower()
    kind = {
        ".md": "text",
        ".markdown": "text",
        ".txt": "text",
        ".html": "html",
        ".htm": "html",
        ".pdf": "pdf",
    }.get(suffix)
    if kind is None:
        raise FetchError(f"file type {suffix or '(none)'} is not fetched")
    if p.stat().st_size > CAPS[kind]:
        raise FetchError(f"{p.name} is over the {CAPS[kind]}-byte cap")
    data = p.read_bytes()
    try:
        if kind == "pdf":
            doc = pdf_to_doc(data, title=title or p.stem, pages=pages, chapters=chapters)
            doc.blocks = [Block(b.level, redact(b.text), b.page, b.num) for b in doc.blocks]
        elif kind == "html":
            doc = html_to_doc(redact(decode_html(data)), title or p.stem)
        else:
            doc = text_to_doc(
                _redacted_text(data.decode("utf-8-sig", errors="replace")), title or ""
            )
            if not title and not any(b.level == 1 for b in doc.blocks):
                doc.title = p.stem
    except NotContent as e:
        raise FetchError(str(e)) from None
    origin = {
        "file": p.name,
        "pages": f"{pages[0]}-{pages[1]}" if pages else None,
        "chapters": f"{chapters[0]}-{chapters[1]}" if chapters else None,
    }
    return fetch_document(
        vault,
        domain,
        doc,
        slug=slugify(p.stem) if slug is None else slug,
        origin=origin,
        licence=licence,
        today=today,
    )


def fetch_url(
    vault,
    domain: str,
    url: str,
    *,
    slug: str | None = None,
    licence: str = "personal-local",
    pages=None,
    chapters=None,
    resolve=None,
    opener=None,
    run=None,
    transcript_api=None,
    today=None,
) -> dict:
    """A web page, a PDF or text URL, or a YouTube video."""
    if youtube_id(url):
        return fetch_youtube(
            vault,
            domain,
            url,
            slug=slug,
            licence=licence,
            run=run,
            transcript_api=transcript_api,
            today=today,
        )
    try:
        d = download(url, resolve=resolve, opener=opener)
    except UnsafeURL as e:
        raise FetchError(str(e)) from None
    except (OSError, http.client.HTTPException) as e:  # HTTPError, URLError, timeouts, resets
        raise FetchError(f"download failed: {type(e).__name__}: {e}") from None
    try:
        if d.kind == "pdf":
            doc = pdf_to_doc(
                d.data, title=Path(urlsplit(url).path).stem, pages=pages, chapters=chapters
            )
        elif d.kind == "html":
            doc = html_to_doc(decode_html(d.data), urlsplit(url).path.rsplit("/", 1)[-1])
        else:
            doc = text_to_doc(d.data.decode("utf-8-sig", errors="replace"), "")
    except NotContent as e:
        raise FetchError(str(e)) from None
    host = (urlsplit(d.final_url).hostname or "").removeprefix("www.")
    origin = {
        "url": d.final_url,
        "pages": f"{pages[0]}-{pages[1]}" if pages else None,
        "chapters": f"{chapters[0]}-{chapters[1]}" if chapters else None,
    }
    return fetch_document(
        vault,
        domain,
        doc,
        slug=slug if slug is not None else slugify(f"{host} {doc.title}"),
        origin=origin,
        licence=licence,
        kind="web",
        today=today,
    )


# ---- YouTube ----------------------------------------------------------------------------


def _run(args, timeout, cwd=None):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=cwd,
    )


def _transcript_api(video_id: str):
    """The last caption source: youtube-transcript-api (MIT, a plugin dependency; unofficial, fallback only)."""
    from youtube_transcript_api import YouTubeTranscriptApi

    t = YouTubeTranscriptApi().fetch(video_id, languages=["en"])
    return list(t), bool(t.is_generated), t.language_code


def _ytdlp(run, args, what: str, cwd: str):
    try:
        p = run(args, timeout=YTDLP_TIMEOUT_S, cwd=cwd)
    except subprocess.TimeoutExpired:
        raise FetchError(f"yt-dlp {what} timed out") from None
    except FileNotFoundError:
        raise FetchError("yt-dlp is not on PATH (fetch.py --check-tools)") from None
    if p.returncode != 0:  # warnings on stderr (the deno n-challenge one included) are not failures
        last = (p.stderr or "").strip().splitlines()[-1:] or [""]
        raise FetchError(f"yt-dlp {what} failed (exit {p.returncode}): {last[0]}")
    return p


def fetch_youtube(
    vault,
    domain: str,
    url: str,
    *,
    slug: str | None = None,
    licence: str = "personal-local",
    run=None,
    transcript_api=None,
    today=None,
    ytdlp: str = "yt-dlp",
) -> dict:
    vid = youtube_id(url)
    if not vid:
        raise FetchError(f"not a YouTube video URL: {url!r}")
    run = run or _run
    domain = _domain(domain)
    _check_licence(licence)
    url = f"https://www.youtube.com/watch?v={vid}"  # yt-dlp gets the canonical URL only
    with tempfile.TemporaryDirectory() as tmp:  # an empty working folder: no yt-dlp.conf in it
        cmd = [ytdlp, *YTDLP_SAFE, "--skip-download", "--no-playlist"]
        info = json.loads(_ytdlp(run, [*cmd, "-J", "--", url], "-J", tmp).stdout)
        title = info.get("title") or vid
        channel = info.get("channel") or info.get("uploader") or ""
        slug = _check_slug(slugify(f"yt {channel} {title}") if slug is None else slug)
        _ensure_new(vault, domain, slug)
        track = choose_track(info)  # auto en only when there is no human en or en-* track
        if track:
            kind, lang = track
            subs = "--write-subs" if kind == "human" else "--write-auto-subs"
            out = str(Path(tmp) / "%(id)s.%(ext)s")
            opts = [subs, "--sub-langs", lang, "--sub-format", "vtt", "-o", out, "--", url]
            _ytdlp(run, [*cmd, *opts], "subtitles", tmp)
            vtts = sorted(Path(tmp).glob("*.vtt"))
            if not vtts:
                raise FetchError(f"yt-dlp wrote no subtitle file for {kind} {lang}")
            cues = dedupe(parse_vtt(vtts[0].read_text(encoding="utf-8", errors="replace")))
        else:
            try:
                snippets, generated, lang = (transcript_api or _transcript_api)(vid)
            except Exception as e:  # noqa: BLE001 - any failure of the fallback means no transcript
                raise FetchError(
                    f"no transcript: no English caption track, and the fallback failed ({e})"
                ) from None
            kind = "auto" if generated else "human"
            cues = dedupe(from_snippets(snippets))
    if not cues:
        raise FetchError("no transcript: the caption track is empty")
    text = cue_text(cues)
    chash = content_hash(text)
    passages = cue_passages(cues)
    dur = int(info.get("duration") or 0)
    up = str(info.get("upload_date") or "")
    head = {
        "type": "source",
        "kind": "video",
        "url": f"https://www.youtube.com/watch?v={vid}",
        "video-id": vid,
        "title": _title(title),
        "channel": _title(channel) or None,
        "published": f"{up[:4]}-{up[4:6]}-{up[6:8]}" if len(up) == 8 else None,
        "duration": clock(dur * 1000) if dur else None,
        "fetched": _today(today),
        "transcript": kind,
        "language": lang,
        "licence": licence,
        "content-hash": chash,
        "cues": len(cues),
        "passages": len(passages),
    }
    body = "\n\n".join(
        f"[{clock(ms)}](https://youtu.be/{vid}?t={ms // 1000}) {t} ^p{i}"
        for i, (ms, t) in enumerate(passages, 1)
    )
    src = _frontmatter(head) + "\n" + body + "\n"
    base = write_source(
        vault,
        domain,
        slug,
        [("source.md", src.encode("utf-8")), ("cues.tsv", cues_tsv(cues).encode("utf-8"))],
    )
    return {
        "source": base,
        "content-hash": chash,
        "passages": len(passages),
        "cues": len(cues),
        "transcript": kind,
        "language": lang,
        "parts": [{"path": "source.md", "part-hash": chash, "first": 1, "last": len(passages)}],
    }


# ---- command line --------------------------------------------------------------------------------


def check_tools(run=None) -> tuple[bool, str]:
    try:
        with tempfile.TemporaryDirectory() as tmp:
            p = (run or _run)(["yt-dlp", *YTDLP_SAFE, "--version"], timeout=60, cwd=tmp)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False, "yt-dlp not found"
    ver = (p.stdout or "").strip()
    ok = p.returncode == 0 and tuple(int(x) for x in re.findall(r"\d+", ver)[:3]) >= tuple(
        int(x) for x in YTDLP_MIN.split(".")
    )
    return ok, f"yt-dlp {ver or '?'} (minimum {YTDLP_MIN})"


def _range(text: str | None):
    if not text:
        return None
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", text.strip())
    if not m:
        raise argparse.ArgumentTypeError(f"bad range {text!r}: use A or A-B")
    a = int(m.group(1))
    return (a, int(m.group(2) or a))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fetch", description="Copy one source into Sources/Library.")
    ap.add_argument("--vault")
    ap.add_argument("--domain")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--url")
    src.add_argument("--file")
    src.add_argument("--stdin", action="store_true", help="pasted text on stdin (needs --title)")
    ap.add_argument("--title")
    ap.add_argument("--slug")
    ap.add_argument("--licence", default="personal-local", choices=LICENCES)
    ap.add_argument("--pages", type=_range)
    ap.add_argument("--chapters", type=_range)
    ap.add_argument("--today", help=argparse.SUPPRESS)
    ap.add_argument("--check-tools", action="store_true")
    a = ap.parse_args(argv)
    program_search.pin_program_search(a.vault or "")
    if a.check_tools:
        ok, msg = check_tools()
        print(msg)
        return 0 if ok else 1
    if not (a.vault and a.domain and (a.url or a.file or a.stdin)):
        ap.error("--vault, --domain and one of --url, --file, --stdin are required")
    try:
        if a.url:
            res = fetch_url(
                a.vault,
                a.domain,
                a.url,
                slug=a.slug,
                licence=a.licence,
                pages=a.pages,
                chapters=a.chapters,
                today=a.today,
            )
        elif a.file:
            res = fetch_file(
                a.vault,
                a.domain,
                a.file,
                slug=a.slug,
                title=a.title,
                licence=a.licence,
                pages=a.pages,
                chapters=a.chapters,
                today=a.today,
            )
        else:
            if not a.title:
                ap.error("--stdin needs --title")
            res = fetch_text(
                a.vault,
                a.domain,
                sys.stdin.read(),
                title=a.title,
                slug=a.slug,
                licence=a.licence,
                today=a.today,
            )
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
