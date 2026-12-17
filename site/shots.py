#!/usr/bin/env python3
"""Screenshot site pages with headless Edge (or Chrome), in light and dark, at 1440 and 390 px wide.

    python shots.py                 # every page
    python shots.py index recall    # some pages
    python shots.py --full index    # full-page height (taller window)

Writes _shots/<page>-<theme>-<width>.png (the folder is gitignored). The theme is forced with a
?theme= query that site.js does not read; instead each shot loads a copy of the page with the
theme attribute set, kept in _shots/tmp/.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "build"
OUT = ROOT / "_shots"
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def browser() -> str:
    for b in BROWSERS:
        if Path(b).exists():
            return b
    sys.exit("no Edge or Chrome found")


def themed_copy(page: str, theme: str) -> Path:
    """A copy of the page beside the site's assets, with the theme fixed and localStorage ignored."""
    src = (SITE / f"{page}.html").read_text(encoding="utf-8")
    src = src.replace('data-theme="system"', f'data-theme="{theme}"', 1)
    src = re.sub(r"<script>\(function\(\)\{try\{var t=localStorage.*?</script>", "", src, count=1, flags=re.S)
    src = src.replace('<script src="site.js" defer></script>',
                      '<script>try{localStorage.setItem("meridian-theme","%s")}catch(e){}</script>'
                      '<script src="site.js" defer></script>' % theme)
    tmp = SITE / f"_shot_{page}_{theme}.html"
    tmp.write_text(src, encoding="utf-8")
    return tmp


def main() -> None:
    args = sys.argv[1:]
    full = "--full" in args
    args = [a for a in args if a != "--full"]
    pages = args or sorted(p.stem for p in SITE.glob("*.html") if not p.stem.startswith("_shot_"))
    OUT.mkdir(exist_ok=True)
    exe = browser()
    prof = OUT / "profile"
    for page in pages:
        for theme in ("light", "dark"):
            tmp = themed_copy(page, theme)
            try:
                for width in (1440, 390):
                    height = (6000 if width == 390 else 4200) if full else (900 if width == 1440 else 844)
                    png = OUT / f"{page}-{theme}-{width}.png"
                    target, win = tmp, width
                    if width < 500:
                        # headless windows are at least ~480 px wide: lay the page out in an iframe of the
                        # real width, then crop the shot to it
                        target = SITE / f"_shot_frame_{page}_{theme}.html"
                        target.write_text(
                            f'<!DOCTYPE html><html><body style="margin:0;background:#888">'
                            f'<iframe src="{tmp.name}" style="display:block;width:{width}px;height:{height}px;border:0">'
                            f'</iframe></body></html>', encoding="utf-8")
                        win = 520
                    cmd = [exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                           f"--user-data-dir={prof}", f"--window-size={win},{height}",
                           "--force-device-scale-factor=1", "--virtual-time-budget=1500",
                           f"--screenshot={png}", target.as_uri()]
                    subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
                    if target is not tmp:
                        target.unlink(missing_ok=True)
                        if png.exists():
                            from PIL import Image
                            with Image.open(png) as im:
                                im.crop((0, 0, width, im.height)).save(png)
                    print(("ok   " if png.exists() else "FAIL ") + png.name)
            finally:
                tmp.unlink(missing_ok=True)
    shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()
