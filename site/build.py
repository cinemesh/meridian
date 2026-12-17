#!/usr/bin/env python3
"""Build the Meridian docs site.

    python build.py            # writes build/ from src/

Reads src/nav.json (tabs, groups, page order), src/pages/<slug>.md (the pages), src/diagrams/<name>.svg
(inline diagrams) and src/assets/ (one CSS file, one JS file). Writes plain HTML pages, a search index,
a Markdown copy of every page and llms.txt into build/. Standard library only; no network.

The Markdown is a small dialect, enough for these pages and nothing more:

    ## Heading {#optional-id}        headings h2 to h4; ids are made from the text when not given
    - item / 1. item                 lists; indent continuation lines to nest blocks inside an item
    | a | b |                        pipe tables (header row, then a |---| row)
    ```lang                          fenced code with a copy button and light highlighting
    > [!NOTE] text                   callouts: NOTE, TIP, WARNING, DANGER
    :::cards [3]                     cards, one per line: - [Title](page.md) | text | kicker
    :::details Summary               an accordion
    :::tabs ... @tab Label           tabs, one @tab line per tab
    :::steps                         a numbered list drawn as steps
    {{diagram name | caption}}       an inline SVG from src/diagrams/name.svg
    `code` **bold** *em* [link](page.md#anchor)
"""

from __future__ import annotations

import html
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
OUT = ROOT / "build"

CALLOUTS = {"NOTE": "Note", "TIP": "Tip", "WARNING": "Warning", "DANGER": "Danger"}
LANG_LABEL = {
    "powershell": "PowerShell", "text": "Text", "python": "Python", "json": "JSON", "ini": ".env",
    "yaml": "YAML", "markdown": "Markdown", "bash": "Shell",
}


class BuildError(Exception):
    pass


# ---------------------------------------------------------------- inline


def slugify(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).lower()
    text = re.sub(r"[`*]", "", text)
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "section"


def page_href(target: str) -> str:
    """page.md#x -> page.html#x; a link into md/ (the raw copies) and other links unchanged."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith(("#", "md/")):
        return target
    path, _, frag = target.partition("#")
    if path.endswith(".md"):
        path = path[:-3] + ".html"
    return path + ("#" + frag if frag else "")


def inline(text: str) -> str:
    codes: list[str] = []

    def keep_code(m: re.Match) -> str:
        codes.append("<code>" + html.escape(m.group(1), quote=False) + "</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = html.escape(text, quote=False)

    def link(m: re.Match) -> str:
        label, target = m.group(1), m.group(2)
        href = page_href(target)
        ext = re.match(r"^https?:", href)
        attrs = ' rel="noopener"' if ext else ""
        cls = ' class="ext"' if ext else ""
        return f'<a href="{html.escape(href)}"{cls}{attrs}>{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)([^*]+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


# ---------------------------------------------------------------- code highlighting

HL = {
    "powershell": [
        ("c", r"#[^\n]*"),
        ("s", r'"(?:[^"`\n]|`.)*"|\'[^\'\n]*\''),
        ("v", r"\$[A-Za-z_][\w:]*"),
        ("k", r"(?<![\w-])-[A-Za-z][A-Za-z0-9]*"),
    ],
    "bash": [
        ("c", r"#[^\n]*"),
        ("s", r'"[^"\n]*"|\'[^\'\n]*\''),
        ("k", r"(?<![\w-])--?[A-Za-z][\w-]*"),
    ],
    "text": [],
    "markdown": [("k", r"^#{1,6} [^\n]*"), ("c", r"\[\[[^\]\n]+\]\]")],
    "json": [("s", r'"(?:[^"\\\n]|\\.)*"'), ("k", r"\b(?:true|false|null)\b|-?\b\d+(?:\.\d+)?\b")],
    "ini": [("c", r"#[^\n]*"), ("v", r"^[A-Z][A-Z0-9_]*(?==)")],
    "yaml": [("c", r"#[^\n]*"), ("v", r"^\s*[\w-]+(?=:)"), ("s", r'"[^"\n]*"')],
    "python": [("c", r"#[^\n]*"), ("s", r'"[^"\n]*"|\'[^\'\n]*\'')],
}


def highlight(code: str, lang: str) -> str:
    rules = HL.get(lang, [])
    if not rules:
        return html.escape(code, quote=False)
    rx = re.compile("|".join(f"(?P<{n}{i}>{p})" for i, (n, p) in enumerate(rules)), re.M)
    out, pos = [], 0
    for m in rx.finditer(code):
        out.append(html.escape(code[pos:m.start()], quote=False))
        kind = m.lastgroup[0]
        out.append(f'<span class="t-{kind}">{html.escape(m.group(0), quote=False)}</span>')
        pos = m.end()
    out.append(html.escape(code[pos:], quote=False))
    return "".join(out)


# ---------------------------------------------------------------- blocks


class Page:
    def __init__(self, slug: str):
        self.slug = slug
        self.ids: set[str] = set()
        self.toc: list[tuple[int, str, str]] = []
        self.sections: list[dict] = []  # for the search index
        self.diagrams = 0

    def new_id(self, base: str) -> str:
        cand, n = base, 2
        while cand in self.ids:
            cand = f"{base}-{n}"
            n += 1
        self.ids.add(cand)
        return cand


BLOCK_START = re.compile(r"^(:::|```|#{2,4} |> |\|| *(?:[-*]|\d+\.) |\{\{diagram )")
LIST_ITEM = re.compile(r"^( *)([-*]|\d+\.) (.*)$")


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def find_container_end(lines: list[str], start: int) -> int:
    depth = 0
    for j in range(start, len(lines)):
        s = lines[j].strip()
        if s.startswith(":::") and s != ":::":
            depth += 1
        elif s == ":::":
            depth -= 1
            if depth == 0:
                return j
    raise BuildError(f"unclosed ::: container starting: {lines[start]!r}")


def render_blocks(lines: list[str], page: Page) -> str:
    out: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()
        if not s:
            i += 1
            continue
        if s.startswith(":::"):
            j = find_container_end(lines, i)
            name, _, args = s[3:].strip().partition(" ")
            out.append(render_container(name, args.strip(), lines[i + 1:j], page))
            i = j + 1
            continue
        if s.startswith("```"):
            lang = s[3:].strip() or "text"
            j = i + 1
            ind = indent_of(line)
            while j < n and lines[j].strip() != "```":
                j += 1
            if j >= n:
                raise BuildError(f"{page.slug}: unclosed code fence")
            body = "\n".join(l[ind:] if indent_of(l) >= ind else l.lstrip() for l in lines[i + 1:j])
            out.append(render_code(body, lang))
            i = j + 1
            continue
        m = re.match(r"^(#{2,4}) (.+?)(?: \{#([a-z0-9-]+)\})?$", s)
        if m:
            level = len(m.group(1))
            title = m.group(2)
            hid = page.new_id(m.group(3) or slugify(title))
            inner = inline(title)
            if level <= 3:
                page.toc.append((level, hid, inner))
            page.sections.append({"heading": re.sub(r"<[^>]+>", "", inner), "anchor": hid, "text": []})
            out.append(
                f'<h{level} id="{hid}">{inner}<a class="anchor" href="#{hid}" aria-label="Link to this section">#</a></h{level}>'
            )
            i += 1
            continue
        if s.startswith("{{diagram "):
            m = re.match(r"^\{\{diagram ([a-z0-9-]+)(?: \| (.+))?\}\}$", s)
            if not m:
                raise BuildError(f"{page.slug}: bad diagram line {s!r}")
            out.append(render_diagram(m.group(1), m.group(2) or "", page))
            i += 1
            continue
        if s.startswith(">"):
            j = i
            quote = []
            while j < n and lines[j].strip().startswith(">"):
                quote.append(re.sub(r"^\s*> ?", "", lines[j]))
                j += 1
            out.append(render_quote(quote, page))
            i = j
            continue
        if s.startswith("|") and i + 1 < n and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            j = i
            rows = []
            while j < n and lines[j].strip().startswith("|"):
                rows.append(lines[j].strip())
                j += 1
            out.append(render_table(rows, page))
            i = j
            continue
        m = LIST_ITEM.match(line)
        if m:
            i = render_list(lines, i, out, page)
            continue
        para = [s]
        j = i + 1
        while j < n and lines[j].strip() and not BLOCK_START.match(lines[j].strip()) and not LIST_ITEM.match(lines[j]):
            para.append(lines[j].strip())
            j += 1
        text = " ".join(para)
        add_text(page, text)
        out.append(f"<p>{inline(text)}</p>")
        i = j
    return "\n".join(out)


def add_text(page: Page, text: str) -> None:
    plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    plain = plain.replace("**", "").replace("`", "")
    if not page.sections:
        page.sections.append({"heading": "", "anchor": "", "text": []})
    page.sections[-1]["text"].append(plain)


def render_list(lines: list[str], i: int, out: list[str], page: Page) -> int:
    first = LIST_ITEM.match(lines[i])
    base = len(first.group(1))
    ordered = first.group(2)[0].isdigit()
    items: list[list[str]] = []
    n = len(lines)
    while i < n:
        m = LIST_ITEM.match(lines[i])
        if not m or len(m.group(1)) != base or m.group(2)[0].isdigit() != ordered:
            break
        cont = base + len(m.group(2)) + 1
        body = [m.group(3)]
        j = i + 1
        while j < n:
            l = lines[j]
            if not l.strip():
                k = j + 1
                while k < n and not lines[k].strip():
                    k += 1
                if k < n and indent_of(lines[k]) > base:
                    body.extend([""] * (k - j))
                    j = k
                    continue
                break
            if indent_of(l) > base:
                body.append(l[min(cont, indent_of(l)):])
                j += 1
                continue
            break
        items.append(body)
        i = j
        while i < n and not lines[i].strip():
            k = i + 1
            if k < n and LIST_ITEM.match(lines[k]) and len(LIST_ITEM.match(lines[k]).group(1)) == base:
                i = k
                break
            break
    tag = "ol" if ordered else "ul"
    parts = []
    for body in items:
        has_blocks = any(BLOCK_START.match(b.strip()) or LIST_ITEM.match(b) for b in body[1:] if b.strip()) or "" in body
        if not has_blocks:
            text = " ".join(b.strip() for b in body)
            add_text(page, text)
            parts.append(f"<li>{inline(text)}</li>")
        else:
            parts.append(f"<li>{render_blocks(body, page)}</li>")
    out.append(f"<{tag}>" + "".join(parts) + f"</{tag}>")
    return i


def render_code(body: str, lang: str) -> str:
    label = LANG_LABEL.get(lang, lang)
    return (
        f'<div class="code"><div class="code-head"><span>{html.escape(label)}</span>'
        f'<button class="copy" type="button" aria-label="Copy code">Copy</button></div>'
        f'<pre><code class="lang-{html.escape(lang)}">{highlight(body, lang)}</code></pre></div>'
    )


def render_quote(quote: list[str], page: Page) -> str:
    m = re.match(r"^\[!(NOTE|TIP|WARNING|DANGER)\]\s*(.*)$", quote[0].strip())
    if not m:
        return f"<blockquote>{render_blocks(quote, page)}</blockquote>"
    kind = m.group(1)
    body = ([m.group(2)] if m.group(2) else []) + quote[1:]
    return (
        f'<div class="callout callout-{kind.lower()}" role="note"><div class="callout-label">{CALLOUTS[kind]}</div>'
        f'<div class="callout-body">{render_blocks(body, page)}</div></div>'
    )


def split_row(row: str) -> list[str]:
    row = row.strip()[1:-1]
    cells, cur, in_code = [], "", False
    for ch in row:
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def render_table(rows: list[str], page: Page) -> str:
    head = split_row(rows[0])
    body = [split_row(r) for r in rows[2:]]
    for r in body:
        add_text(page, " ".join(r))
    th = "".join(f"<th>{inline(c)}</th>" for c in head)
    trs = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body)
    wide = ' class="wide"' if len(head) >= 4 else ""
    return f'<div class="table-wrap"><table{wide}><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


def render_diagram(name: str, caption: str, page: Page) -> str:
    f = SRC / "diagrams" / f"{name}.svg"
    if not f.exists():
        raise BuildError(f"{page.slug}: no diagram {name}")
    svg = f.read_text(encoding="utf-8").strip()
    page.diagrams += 1
    cap = f"<figcaption>{inline(caption)}</figcaption>" if caption else ""
    return f'<figure class="diagram" data-diagram="{name}"><div class="diagram-scroll">{svg}</div>{cap}</figure>'


def render_container(name: str, args: str, inner: list[str], page: Page) -> str:
    if name == "cards":
        cols = args if args in ("2", "3") else "2"
        cards = []
        for l in inner:
            l = l.strip()
            if not l:
                continue
            m = re.match(r"^- \[([^\]]+)\]\(([^)]+)\)\s*\|\s*([^|]+?)\s*(?:\|\s*(.+))?$", l)
            if not m:
                raise BuildError(f"{page.slug}: bad card line {l!r}")
            title, href, text, kicker = m.groups()
            k = f'<span class="card-kicker">{inline(kicker)}</span>' if kicker else ""
            cards.append(
                f'<a class="card" href="{html.escape(page_href(href))}">{k}<span class="card-title">{inline(title)}</span>'
                f'<span class="card-text">{inline(text)}</span></a>'
            )
        return f'<div class="cards cols-{cols}">' + "".join(cards) + "</div>"
    if name == "aslist":
        return (
            f'<details class="acc as-list"><summary>{inline(args or "The diagram as a list")}</summary>'
            f'<div class="acc-body">{render_blocks(inner, page)}</div></details>'
        )
    if name == "details":
        return (
            f'<details class="acc"><summary>{inline(args)}</summary>'
            f'<div class="acc-body">{render_blocks(inner, page)}</div></details>'
        )
    if name == "tabs":
        tabs: list[tuple[str, list[str]]] = []
        for l in inner:
            m = re.match(r"^\s*@tab (.+)$", l)
            if m:
                tabs.append((m.group(1).strip(), []))
            elif tabs:
                tabs[-1][1].append(l)
        if not tabs:
            raise BuildError(f"{page.slug}: tabs with no @tab")
        base = page.new_id("tabs")
        heads, panels = [], []
        for k, (label, body) in enumerate(tabs):
            sel = "true" if k == 0 else "false"
            heads.append(
                f'<button type="button" role="tab" id="{base}-t{k}" aria-controls="{base}-p{k}" '
                f'aria-selected="{sel}" tabindex="{0 if k == 0 else -1}">{inline(label)}</button>'
            )
            hidden = "" if k == 0 else " hidden"
            panels.append(
                f'<div role="tabpanel" id="{base}-p{k}" aria-labelledby="{base}-t{k}"{hidden}>{render_blocks(body, page)}</div>'
            )
        return f'<div class="tabs"><div class="tab-list" role="tablist">{"".join(heads)}</div>{"".join(panels)}</div>'
    if name == "steps":
        body = render_blocks(inner, page)
        return '<div class="steps">' + body + "</div>"
    if name == "lead":
        return '<div class="lead">' + render_blocks(inner, page) + "</div>"
    raise BuildError(f"{page.slug}: unknown container {name!r}")


# ---------------------------------------------------------------- pages


def read_page(slug: str) -> tuple[dict, str]:
    f = SRC / "pages" / f"{slug}.md"
    if not f.exists():
        raise BuildError(f"missing page source {f}")
    text = f.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise BuildError(f"{slug}: no front matter")
    meta = {}
    for l in m.group(1).splitlines():
        k, _, v = l.partition(":")
        meta[k.strip()] = v.strip()
    for key in ("title", "description"):
        if key not in meta:
            raise BuildError(f"{slug}: front matter needs {key}")
    return meta, m.group(2)


def check_ascii(slug: str, text: str) -> None:
    bad = re.findall("[\u2010-\u2015\u2018-\u201f\u2026\u2212\u00d7\u00f7\u00b1\u2264\u2265\u2260\u2248\u00a0\u202f\u2007]", text)
    if bad:
        raise BuildError(f"{slug}: non-ASCII punctuation {sorted(set(bad))!r}")


def md_copy(meta: dict, body: str) -> str:
    def diag(m: re.Match) -> str:
        return f"[Diagram: {m.group(2) or m.group(1)}]"

    body = re.sub(r"^\{\{diagram ([a-z0-9-]+)(?: \| (.+))?\}\}$", diag, body, flags=re.M)
    return f"# {meta['title']}\n\n> {meta['description']}\n\n{body.strip()}\n"


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def build() -> None:
    nav = json.loads((SRC / "nav.json").read_text(encoding="utf-8"))
    site = nav["site"]
    order: list[tuple[dict, dict, str]] = []  # (tab, group, slug)
    for tab in nav["tabs"]:
        for group in tab["groups"]:
            for slug in group["pages"]:
                order.append((tab, group, slug))
    slugs = [s for _, _, s in order]
    if len(set(slugs)) != len(slugs):
        raise BuildError("a page is listed twice in nav.json")
    extra = {p.stem for p in (SRC / "pages").glob("*.md")} - set(slugs)
    if extra:
        raise BuildError(f"pages not in nav.json: {sorted(extra)}")

    metas = {s: read_page(s) for s in slugs}
    template = (SRC / "template.html").read_text(encoding="utf-8")

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "md").mkdir(parents=True)
    for a in (SRC / "assets").iterdir():
        shutil.copy2(a, OUT / a.name)

    index_records = []
    llms = [f"# {site['name']}\n", f"> {site['tagline']}\n", "## Pages\n"]
    full = []
    diagram_total = 0
    for pos, (tab, group, slug) in enumerate(order):
        meta, body = metas[slug]
        check_ascii(slug, meta["title"] + meta["description"] + body)
        page = Page(slug)
        content = render_blocks(body.splitlines(), page)
        diagram_total += page.diagrams

        # sidebar for this tab
        side = []
        for g in tab["groups"]:
            items = []
            for s in g["pages"]:
                cur = ' aria-current="page" class="active"' if s == slug else ""
                items.append(f'<li><a href="{s}.html"{cur}>{esc(metas[s][0]["title"])}</a></li>')
            open_ = g is group
            gid = "g-" + slugify(g["title"])
            side.append(
                f'<div class="nav-group{" open" if open_ else ""}"><button type="button" class="nav-group-title" '
                f'aria-expanded="{"true" if open_ else "false"}" aria-controls="{gid}">{esc(g["title"])}'
                f'<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg></button>'
                f'<ul id="{gid}">{"".join(items)}</ul></div>'
            )
        active_attr = ' class="active" aria-current="true"'
        tabs_html = "".join(
            f'<a href="{t["groups"][0]["pages"][0]}.html"{active_attr if t is tab else ""}>{esc(t["title"])}</a>'
            for t in nav["tabs"]
        )
        toc = "".join(
            f'<li class="toc-{lvl}"><a href="#{hid}">{re.sub(r"<a .*?</a>", "", txt)}</a></li>' for lvl, hid, txt in page.toc
        )
        # previous / next within the tab
        tab_pages = [s for t, _, s in order if t is tab]
        k = tab_pages.index(slug)
        prev_html = next_html = ""
        if k > 0:
            p = tab_pages[k - 1]
            prev_html = f'<a class="pn prev" href="{p}.html"><span>Previous</span>{esc(metas[p][0]["title"])}</a>'
        if k + 1 < len(tab_pages):
            q = tab_pages[k + 1]
            next_html = f'<a class="pn next" href="{q}.html"><span>Next</span>{esc(metas[q][0]["title"])}</a>'

        md = md_copy(meta, body)
        (OUT / "md" / f"{slug}.md").write_text(md, encoding="utf-8", newline="\n")
        md_embed = md.replace("</", "<\\/")
        page_title = meta["title"] if slug != "index" else site["name"] + " - " + meta["title"]
        out = (
            template.replace("{{page_title}}", esc(page_title if slug == "index" else f"{meta['title']} - {site['name']}"))
            .replace("{{description}}", esc(meta["description"]))
            .replace("{{tabs}}", tabs_html)
            .replace("{{sidebar}}", "".join(side))
            .replace("{{crumb}}", esc(tab['title']) if group['title'] == tab['title']
                     else f"{esc(tab['title'])} <span>/</span> {esc(group['title'])}")
            .replace("{{title}}", esc(meta["title"]))
            .replace("{{subtitle}}", inline(meta["description"]))
            .replace("{{toc}}", toc)
            .replace("{{toc_hidden}}", "" if page.toc else " hidden")
            .replace("{{prevnext}}", prev_html + next_html)
            .replace("{{md_href}}", f"md/{slug}.md")
            .replace("{{version}}", esc(site["version"]))
            .replace("{{repo}}", esc(site["repo"]))
            .replace("{{slug}}", slug)
            .replace("{{content}}", content)
            .replace("{{md}}", md_embed)
        )
        (OUT / f"{slug}.html").write_text(out, encoding="utf-8", newline="\n")

        for sec in page.sections:
            text = " ".join(sec["text"])
            index_records.append({
                "p": slug, "t": meta["title"], "tab": tab["title"], "h": sec["heading"], "a": sec["anchor"],
                "x": text[:700],
            })
        llms.append(f"- [{meta['title']}](md/{slug}.md): {meta['description']}")
        full.append(md)

    (OUT / "search-index.js").write_text(
        "window.MERIDIAN_INDEX=" + json.dumps(index_records, separators=(",", ":")) + ";\n", encoding="utf-8"
    )
    (OUT / "search-index.json").write_text(json.dumps(index_records, separators=(",", ":")), encoding="utf-8")
    (OUT / "llms.txt").write_text("\n".join(llms) + "\n", encoding="utf-8", newline="\n")
    (OUT / "llms-full.txt").write_text("\n\n".join(full), encoding="utf-8", newline="\n")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"built {len(order)} pages, {diagram_total} diagram figures, {len(index_records)} search records -> {OUT}")


if __name__ == "__main__":
    try:
        build()
    except BuildError as e:
        print(f"build failed: {e}", file=sys.stderr)
        sys.exit(1)
