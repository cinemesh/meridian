#!/usr/bin/env python3
"""Find content wider than the page at 390 and 1440 px, with headless Edge (or Chrome).

For each page, loads a copy pinned to the width (all the site's breakpoints are 700 px and up, so a
pinned 390 px page gets the phone rules even in a wider headless window), then lists every visible
element whose right edge passes the width and that no scrolling or clipping ancestor contains.
Prints one line per problem and exits 1 if any.

    python check_overflow.py            # every page
    python check_overflow.py index faq  # some pages
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

from shots import SITE, browser

PROBE = """<script>
window.addEventListener('load', function () { setTimeout(function () {
  var W = %d, bad = [];
  function clipped(el) {
    for (var p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      var s = getComputedStyle(p);
      if (s.overflowX !== 'visible' || s.position === 'fixed') return true;
    }
    return false;
  }
  document.querySelectorAll('body *').forEach(function (el) {
    var s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.position === 'fixed') return;
    var r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0 || r.right <= W + 1) return;
    if (clipped(el)) return;
    var id = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
      (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\\s+/).join('.') : '');
    bad.push(id + ' right=' + Math.round(r.right) + ' "' + (el.textContent || '').trim().slice(0, 40) + '"');
  });
  document.body.setAttribute('data-overflow', JSON.stringify({sw: document.documentElement.scrollWidth, bad: bad.slice(0, 8)}));
}, 300); });
</script>"""


def check(exe: str, page: str, width: int) -> list[str]:
    src = (SITE / f"{page}.html").read_text(encoding="utf-8")
    pin = f"<style>html{{width:{width}px!important;max-width:{width}px!important;overflow-x:visible!important}}</style>"
    src = src.replace("</head>", pin + "</head>", 1).replace("</body>", PROBE % width + "</body>", 1)
    tmp = SITE / f"_shot_overflow_{page}.html"
    tmp.write_text(src, encoding="utf-8")
    try:
        out = subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-first-run",
                              f"--window-size={max(width, 520)},900", "--virtual-time-budget=3000",
                              "--dump-dom", tmp.as_uri()],
                             capture_output=True, text=True, encoding="utf-8", timeout=90).stdout
    finally:
        tmp.unlink(missing_ok=True)
    m = re.search(r'data-overflow="([^"]*)"', out)
    if not m:
        return [f"{page} @{width}: probe did not run"]
    data = json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&"))
    return [f"{page} @{width}: {b}" for b in data["bad"]]


def main() -> int:
    exe = browser()
    pages = sys.argv[1:] or sorted(p.stem for p in SITE.glob("*.html") if not p.stem.startswith("_shot_"))
    problems = []
    for page in pages:
        for width in (390, 1440):
            problems += check(exe, page, width)
    for p in problems:
        print(p)
    print(f"{len(pages)} pages x 2 widths, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
