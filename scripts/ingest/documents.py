"""Documents as blocks: markdown or plain text, HTML (page chrome dropped) and PDF (outline kept).

A Doc is a title and a list of blocks: headings (level 1-6) and paragraphs (level 0, with the PDF
page they start on). render() gives the canonical markdown the content hash covers. A PDF with
two or more top-level outline entries is a tree: its level-1 blocks are chapters and level-2
blocks sections.
"""

from __future__ import annotations

import io
import re
import zlib
from dataclasses import dataclass
from html.parser import HTMLParser

from scripts.ingest.passages import canonical_markdown


@dataclass
class Block:
    level: int  # 0 paragraph, 1-6 heading
    text: str
    page: int | None = None
    num: int | None = (
        None  # a chapter's number in the full outline (PDF), kept when a range is selected
    )


@dataclass
class Doc:
    title: str
    blocks: list[Block]
    tree: bool = False
    canonical: str | None = None  # set when the source text itself is the canonical markdown


PDF_PAGE_MAX = 3000  # pages read in one fetch; --pages or --chapters selects a range under it
# what a malformed PDF raises from inside pypdf, besides pypdf's own errors
_PDF_BROKEN = (
    ValueError,
    KeyError,
    TypeError,
    IndexError,
    AttributeError,
    RecursionError,
    OverflowError,
    zlib.error,
)


class NotContent(ValueError):
    """A login or paywall page, an encrypted PDF, or nothing to keep."""


def render_block(b: Block) -> str:
    return f"{'#' * b.level} {b.text}" if b.level else b.text


def render(blocks: list[Block]) -> str:
    return canonical_markdown("\n\n".join(render_block(b) for b in blocks))


def canonical_text(doc: Doc) -> str:
    return doc.canonical if doc.canonical is not None else render(doc.blocks)


# ---- markdown and plain text ---------------------------------------------------------------------

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def text_to_doc(text: str, title: str) -> Doc:
    """Blocks split at blank lines (never inside a code fence); a heading line is its own block."""
    canon = canonical_markdown(text)
    blocks: list[Block] = []
    cur: list[str] = []
    fence = False

    def flush():
        if cur:
            blocks.append(Block(0, "\n".join(cur)))
            cur.clear()

    for line in canon.split("\n"):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence or line.lstrip().startswith("```") else _HEADING_RE.match(line)
        if m:
            flush()
            blocks.append(Block(len(m.group(1)), m.group(2)))
        elif not line.strip() and not fence:
            flush()
        else:
            cur.append(line)
    flush()
    first_h1 = next((b.text for b in blocks if b.level == 1), None)
    return Doc(title or first_h1 or "Untitled", blocks, canonical=canon)


# ---- HTML ----------------------------------------------------------------------------------------

_SKIP = {
    "script",
    "style",
    "noscript",
    "template",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "svg",
    "iframe",
    "button",
    "select",
    "textarea",
    "canvas",
    "dialog",
    "object",
    "embed",
}
_BLOCK = {
    "p",
    "div",
    "section",
    "article",
    "main",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "pre",
    "blockquote",
    "td",
    "th",
    "tr",
    "dt",
    "dd",
    "figcaption",
    "table",
    "ul",
    "ol",
    "dl",
    "br",
    "hr",
    "body",
}
_VOID = {
    "br",
    "hr",
    "img",
    "input",
    "meta",
    "link",
    "source",
    "wbr",
    "area",
    "base",
    "col",
    "embed",
    "param",
    "track",
}
_KEEP_ROOT_RE = re.compile(r"<(main|article)\b", re.I)
_PAYWALL = (
    "subscribe to continue",
    "subscribe to read",
    "sign in to continue",
    "log in to continue",
    "login to continue",
    "create an account to continue",
    "for subscribers only",
    "to continue reading",
)
_CHARSET_RE = re.compile(rb"<meta[^>]+charset=[\"']?([A-Za-z0-9_\-]+)", re.I)


class _Html(HTMLParser):
    def __init__(self, only_root: bool):
        super().__init__(convert_charrefs=True)
        self.only_root, self.root_depth, self.skip = only_root, 0, 0
        self.kinds: list[str] = []
        self.buf: list[str] = []
        self.blocks: list[Block] = []
        self.title, self.in_title, self.password = "", False, False

    def _on(self) -> bool:
        return not self.skip and (not self.only_root or self.root_depth > 0)

    def flush(self):
        kind = self.kinds[-1] if self.kinds else "p"
        raw = "".join(self.buf)
        self.buf = []
        if kind == "pre":
            text = raw.strip("\n")
            if text.strip():
                self.blocks.append(Block(0, "```\n" + text + "\n```"))
            return
        text = " ".join(raw.split())
        if not text:
            return
        if kind[0] == "h" and kind[1:].isdigit():
            self.blocks.append(Block(int(kind[1:]), text))
        elif kind == "li":
            self.blocks.append(Block(0, "- " + text))
        elif kind == "blockquote":
            self.blocks.append(Block(0, "> " + text))
        else:
            self.blocks.append(Block(0, text))

    def handle_starttag(self, tag, attrs):
        if tag == "input" and (dict(attrs).get("type") or "").lower() == "password":
            self.password = True
        if tag == "title":
            self.in_title = True
        if tag in _VOID:
            if tag == "br" and self._on():
                self.buf.append(" ")
            return
        if tag in ("main", "article"):
            self.root_depth += 1
        if tag in _SKIP:
            self.skip += 1
            return
        if tag in _BLOCK and self._on():
            self.flush()
            if tag in ("li", "pre", "blockquote") or (tag[0] == "h" and tag[1:].isdigit()):
                self.kinds.append(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in _VOID:
            return
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag in _BLOCK and self._on():
            self.flush()
            if self.kinds and self.kinds[-1] == tag:
                self.kinds.pop()
        if tag in ("main", "article"):
            self.root_depth = max(0, self.root_depth - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif self._on():
            self.buf.append(data)


def decode_html(data: bytes) -> str:
    m = _CHARSET_RE.search(data[:4096])
    enc = m.group(1).decode("ascii") if m else "utf-8"
    try:
        return data.decode(enc, errors="replace").lstrip("﻿")
    except LookupError:
        return data.decode("utf-8", errors="replace").lstrip("﻿")


def html_to_doc(page: str, fallback_title: str = "") -> Doc:
    """The page's main text as blocks; raise NotContent for a login or paywall page."""
    p = _Html(only_root=bool(_KEEP_ROOT_RE.search(page)))
    p.feed(page)
    p.close()
    p.flush()
    body = sum(len(b.text) for b in p.blocks if not b.level)
    lowered = " ".join(page.lower().split())
    if p.password or (body < 1500 and any(w in lowered for w in _PAYWALL)):
        raise NotContent("login or paywall page refused")
    if not p.blocks:
        raise NotContent("no text in the page")
    title = (
        " ".join(p.title.split())
        or next((b.text for b in p.blocks if b.level == 1), "")
        or fallback_title
    )
    return Doc(title or "Untitled", p.blocks)


# ---- PDF (pypdf, BSD-3, imported only here) ------------------------------------------------------


def _outline(reader) -> list[tuple[str, int, list]]:
    def walk(items):
        out: list = []
        for it in items:
            if isinstance(it, list):
                if out:
                    out[-1] = (out[-1][0], out[-1][1], walk(it))
                continue
            try:
                page = reader.get_destination_page_number(it)
            except Exception:  # noqa: BLE001 - a broken destination is skipped, not fatal
                continue
            if page is not None and page >= 0:
                out.append((" ".join(str(it.title).split()), page, []))
        return out

    try:
        return walk(reader.outline)
    except Exception:  # noqa: BLE001 - a PDF with an unreadable outline is read without one
        return []


def _paragraphs(text: str) -> list[str]:
    paras, cur = [], []
    for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip():
            cur.append(line.strip())
        elif cur:
            paras.append(" ".join(cur))
            cur = []
    if cur:
        paras.append(" ".join(cur))
    return paras


def pdf_to_doc(
    data: bytes,
    *,
    title: str = "",
    pages: tuple[int, int] | None = None,
    chapters: tuple[int, int] | None = None,
) -> Doc:
    """Pages and outline as blocks. pages and chapters are 1-based inclusive ranges."""
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise NotContent("reading a PDF needs pypdf (BSD-3): uv run --with pypdf ...") from e
    from pypdf.errors import PyPdfError

    try:
        return _read_pdf(PdfReader(io.BytesIO(data)), title, pages, chapters)
    except NotContent:
        raise
    except (PyPdfError, *_PDF_BROKEN) as e:
        raise NotContent(f"cannot read the PDF: {type(e).__name__}: {e}") from None


def _read_pdf(reader, title, pages, chapters) -> Doc:
    if reader.is_encrypted:
        raise NotContent("encrypted PDF refused")
    n = len(reader.pages)
    top = _outline(reader)
    lo, hi = 0, n - 1
    if chapters:
        a, b = chapters
        if not top or not 1 <= a <= b <= len(top):
            raise NotContent(f"chapters {a}-{b}: the outline has {len(top)}")
        lo = top[a - 1][1]
        hi = top[b][1] - 1 if b < len(top) else n - 1
    if pages:
        a, b = pages
        if not 1 <= a <= b <= n:
            raise NotContent(f"pages {a}-{b}: the PDF has {n}")
        lo, hi = max(lo, a - 1), min(hi, b - 1)
    if hi - lo + 1 > PDF_PAGE_MAX:
        raise NotContent(
            f"{hi - lo + 1} pages selected, over the {PDF_PAGE_MAX}-page cap: "
            "select a range with --pages or --chapters"
        )
    heads: dict[int, list[Block]] = {}
    for num, (ch_title, ch_page, kids) in enumerate(top, 1):
        if chapters and not chapters[0] <= num <= chapters[1]:
            continue
        end = max(ch_page, top[num][1] - 1 if num < len(top) else n - 1)
        if end < lo or ch_page > hi:
            continue
        # a range that starts inside a chapter still opens with that chapter's heading
        heads.setdefault(max(ch_page, lo), []).append(Block(1, ch_title, num=num))
        for s_title, s_page, _ in kids:
            if lo <= s_page <= hi:
                heads.setdefault(s_page, []).append(Block(2, s_title))
    blocks: list[Block] = []
    for i in range(lo, hi + 1):
        blocks += heads.get(i, [])
        blocks += [Block(0, t, i + 1) for t in _paragraphs(reader.pages[i].extract_text())]
    meta_title = ""
    try:
        meta_title = (reader.metadata.title or "") if reader.metadata else ""
    except Exception:  # noqa: BLE001 - metadata is optional
        pass
    if not any(b.level == 0 for b in blocks):
        raise NotContent("no text in the selected pages (scanned PDFs need OCR, a non-goal)")
    return Doc(" ".join(str(meta_title).split()) or title or "Untitled", blocks, tree=len(top) >= 2)
