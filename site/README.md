# Meridian documentation

The documentation site for [Meridian](https://github.com/cinemesh/meridian), the Claude Code plugin that keeps a
vault of Markdown notes as memory for your sessions.

The site is plain HTML, one stylesheet and a little JavaScript. It has no framework, loads nothing from a CDN, and
opens from `file://` as well as from any static host. Build it (below) and open `site/build/index.html` to read it.

> **The site assumes release 0.2.0.** Its install and agent-install steps clone
> `https://github.com/cinemesh/meridian` and check out the tag `v0.2.0`, its update step fetches the newest
> release tag from there, and the header and footer link to it. Those steps fail until the tag exists.

It is published at <https://cinemesh.github.io/meridian/> by `.github/workflows/pages.yml`, which builds it on
every push to `main` that touches `site/`. The built HTML is not committed.

## Layout

| Path | Holds |
|---|---|
| `src/nav.json` | the tabs, sidebar groups and page order |
| `src/pages/<slug>.md` | one page each, with `title` and `description` front matter |
| `src/diagrams/<name>.svg` | the inline diagrams, themed by CSS classes |
| `src/template.html` | the page shell |
| `src/assets/` | `site.css`, `site.js` and the favicon, copied as they are |
| `build/` | the built site, ignored by git |
| `facts.txt`, `FACTS.md` | the checkable claims and the source line behind each |

## Build

Python 3.10 or later, standard library only:

```bash
python build.py
```

Run it from this folder (`site/` in the repository). It writes `build/`: one HTML page per source page, a Markdown copy of each under `site/md/`, the search index
(`search-index.js` for `file://`, `search-index.json` for hosts), `llms.txt` and `llms-full.txt`. It stops with
`build failed` on non-ASCII punctuation, an unknown diagram or container, an unclosed fence, missing front
matter, or a page that is not listed in `src/nav.json` exactly once.

## The Markdown dialect

Besides headings, lists, tables, code fences and links (`page.md#anchor` becomes `page.html#anchor`):

```text
## Heading {#custom-id}
> [!NOTE] / [!TIP] / [!WARNING] / [!DANGER]     callouts
{{diagram name | caption}}                       an inline SVG from src/diagrams
:::cards [2|3]                                   cards: - [Title](page.md) | text | kicker
:::steps / :::lead / :::details Summary          numbered steps, lead paragraph, a fold
:::aslist Summary                                a diagram's content as a list, open on narrow screens
:::tabs with @tab Label                          tabbed blocks
```

## Checks

| Command | Checks |
|---|---|
| `python check_links.py [--base /meridian/]` | every internal link and `#anchor` in `build/`, and the links in `llms.txt`; with `--base`, links are resolved as a browser would under that path and must stay inside it |
| `python make_facts.py` | every claim in `facts.txt` and the generated tables against the Meridian repo (the parent folder, or `MERIDIAN_REPO`); writes `FACTS.md` |
| `python check_overflow.py` | content wider than the page at 390 and 1440 px, in headless Edge or Chrome |
| `python shots.py [--full] [pages]` | screenshots in light and dark at 1440 and 390 px, into `_shots/` (ignored by git) |

`shots.py` crops its 390 px shots with Pillow; it is the only check that needs a package.

## Preview

```bash
cd site && python build.py && python -m http.server -d build 8000
```

The pages use only relative links, so they work from `/`, from `/meridian/` and from `file://`.

## Licence

MIT, as Meridian.
