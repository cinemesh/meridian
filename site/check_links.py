"""Check every internal link and anchor in the built site.

Reads build/*.html, collects each page's element ids, and checks every href and src that is not
an outside URL: the file must exist under build/, and a #fragment must be an id on the target page.
Also checks the relative links in build/llms.txt. Prints each broken link and exits 1 if any.

Usage: python check_links.py [--base /meridian/]

With --base, each link is resolved as a browser would from https://host<base><page>, and must stay under
the base and name a file in the build: this is how the site is served on GitHub Pages.
"""

from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

SITE = Path(__file__).resolve().parent / "build"
OUTSIDE = ("http://", "https://", "mailto:", "data:", "javascript:")
HOST = "https://example.invalid"


def under_base(base: str, page: str, href: str) -> str | None:
    """The file name a link reaches when the site is served under base, or None if it leaves the base."""
    path = unquote(urlsplit(urljoin(HOST + base + page, href)).path)
    return path[len(base):] if path.startswith(base) else None


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.links: list[tuple[str, int]] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "template"):
            self._skip += 1
        a = dict(attrs)
        ident = a.get("id")
        if ident:
            self.ids.add(ident)
        if self._skip:
            return
        for key in ("href", "src"):
            v = a.get(key)
            if v is not None:
                self.links.append((v, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag in ("script", "template") and self._skip:
            self._skip -= 1


def main(base: str) -> int:
    pages: dict[str, Page] = {}
    for f in sorted(SITE.glob("*.html")):
        if f.name.startswith("_shot_"):
            continue
        p = Page()
        p.feed(f.read_text(encoding="utf-8"))
        pages[f.name] = p
    bad: list[str] = []
    checked = 0
    for name, p in pages.items():
        for href, line in p.links:
            if href.startswith(OUTSIDE):
                continue
            checked += 1
            parts = urlsplit(href)
            target = unquote(parts.path) or name
            if base:
                target = under_base(base, name, href) or ""
                if not target:
                    bad.append(f"{name}:{line}: {href} -> leaves the base path {base}")
                    continue
            frag = unquote(parts.fragment)
            path = (SITE / target).resolve()
            if not path.exists():
                bad.append(f"{name}:{line}: {href} -> missing file {target}")
                continue
            if frag:
                tp = pages.get(path.name) if path.suffix == ".html" else None
                if tp is None:
                    bad.append(f"{name}:{line}: {href} -> anchor on a non-page")
                elif frag not in tp.ids:
                    bad.append(f"{name}:{line}: {href} -> no id '{frag}' in {path.name}")
    llms = SITE / "llms.txt"
    if llms.exists():
        for m in re.finditer(r"\]\(([^)\s]+)\)", llms.read_text(encoding="utf-8")):
            href = m.group(1)
            if href.startswith(OUTSIDE):
                continue
            checked += 1
            target = under_base(base, "llms.txt", href) if base else unquote(urlsplit(href).path)
            if not target or not (SITE / target).exists():
                bad.append(f"llms.txt: {href} -> missing file")
    for b in bad:
        print(b)
    print(f"{len(pages)} pages, {checked} internal links checked, {len(bad)} broken")
    return 1 if bad else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    base_path = ""
    if args[:1] == ["--base"] and len(args) == 2:
        base_path = "/" + args[1].strip("/") + "/"
    elif args:
        sys.exit("usage: python check_links.py [--base /meridian/]")
    sys.exit(main(base_path))
