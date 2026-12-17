"""scripts/ingest/fetch.py. Fixtures only: no network, no real vault, no ~/.claude.

yt-dlp is a fake runner, youtube-transcript-api a fake fetcher, the web a fake resolver and opener.
"""

import http.client
import json
import os
import re
import socket
import urllib.error
from pathlib import Path

import pytest

from scripts.ingest import fetch as F
from scripts.ingest.documents import Block, Doc
from scripts.ingest.redact import redact
from scripts.vault_layout import SOURCES_LIBRARY

FIX = Path(__file__).parent / "fixtures" / "ingest"
SYNTH_HASH = "sha256:33c56b5b5ebda66036601c53d836d1f463cb8c7d622c20285b08f10769a1d07e"
URL = "https://www.youtube.com/watch?v=abcDEF12345"
DENO = (
    "WARNING: [youtube] abcDEF12345: n challenge solving failed: Some formats may be missing. "
    "Ensure you have a "
    "supported JavaScript runtime and challenge solver script distribution installed (deno). See "
    "https://github.com/yt-dlp/yt-dlp/wiki/EJS for details\n"
)
TODAY = "2026-12-06"
PASSAGE_ID = re.compile(
    r"(?m)\^p(\d+)\s*$"
)  # a block id ends its line (the ledger reads them so)


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    return v


def _lib(vault, domain="color-grading"):
    return vault / SOURCES_LIBRARY / domain


def _fm(text):
    head = text.split("\n---\n", 1)[0]
    out = {}
    for line in head.splitlines()[1:]:
        k, _, v = line.partition(": ")
        out[k] = json.loads(v) if v.startswith('"') else v
    return out


def _files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


class _Proc:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _ytdlp(info=None, vtt=None, name="abcDEF12345.en-GB.vtt", dl_rc=0, write=True):
    info = (
        info
        if info is not None
        else json.loads((FIX / "ytdlp-info-en-gb.json").read_text(encoding="utf-8"))
    )
    vtt = vtt if vtt is not None else (FIX / "human-en-gb.vtt").read_bytes()
    calls, cwds = [], []

    def run(args, timeout, cwd=None):
        calls.append(list(args))
        cwds.append((cwd, sorted(f.name for f in Path(cwd).iterdir()) if cwd else None))
        if "-J" in args:
            return _Proc(0, json.dumps(info), DENO)
        if write:
            out = Path(args[args.index("-o") + 1]).parent
            (out / name).write_bytes(vtt)
        return _Proc(dl_rc, "", DENO)

    run.calls, run.cwds = calls, cwds
    return run


# ---- YouTube: track choice, deno warning, cue table, hash -------------------------------------


def test_youtube_human_en_gb_with_deno_warning(vault):
    run = _ytdlp()
    res = F.fetch_youtube(vault, "color-grading", URL, run=run, today=TODAY)
    folder = _lib(vault) / "yt-test-channel-node-trees-explained"
    assert res["source"] == f"{SOURCES_LIBRARY}/color-grading/yt-test-channel-node-trees-explained"
    assert _files(folder) == ["cues.tsv", "source.md"]
    dl = run.calls[1]
    assert "--write-subs" in dl and "--write-auto-subs" not in dl
    assert dl[dl.index("--sub-langs") + 1] == "en-GB"
    src = (folder / "source.md").read_text(encoding="utf-8")
    fm = _fm(src)
    assert (fm["transcript"], fm["language"], fm["content-hash"]) == ("human", "en-GB", SYNTH_HASH)
    assert (fm["cues"], fm["passages"], fm["video-id"], fm["published"]) == (
        "4",
        "2",
        "abcDEF12345",
        "2023-12-02",
    )
    assert fm["duration"] == "22:23" and fm["fetched"] == TODAY
    body = src.split("\n---\n", 1)[1]
    assert "[00:00](https://youtu.be/abcDEF12345?t=0) So, the first node" in body
    assert body.rstrip().endswith(
        "[1:02:03](https://youtu.be/abcDEF12345?t=3723) Save the tree. ^p2"
    )
    tsv = (folder / "cues.tsv").read_bytes()
    assert tsv.startswith(b"start_ms\tend_ms\ttext\n500\t2000\t") and b"\r" not in tsv
    assert res["cues"] == 4 and res["content-hash"] == SYNTH_HASH


def test_youtube_auto_track_when_no_human_english(vault):
    info = json.loads((FIX / "ytdlp-info-en-gb.json").read_text(encoding="utf-8"))
    info["subtitles"] = {"fr": info["subtitles"]["en-GB"]}
    vtt = (FIX / "auto-en-rolling.vtt").read_bytes()
    run = _ytdlp(info, vtt, name="abcDEF12345.en.vtt")
    F.fetch_youtube(vault, "color-grading", URL, run=run, today=TODAY)
    dl = run.calls[1]
    assert "--write-auto-subs" in dl and dl[dl.index("--sub-langs") + 1] == "en"
    fm = _fm(
        (_lib(vault) / "yt-test-channel-node-trees-explained" / "source.md").read_text(
            encoding="utf-8"
        )
    )
    assert (fm["transcript"], fm["language"], fm["cues"]) == ("auto", "en", "3")


def test_youtube_transcript_api_fallback(vault):
    info = json.loads((FIX / "ytdlp-info-en-gb.json").read_text(encoding="utf-8"))
    info["subtitles"], info["automatic_captions"] = {}, {"fr": [{}]}
    got = {}

    def api(video_id):
        got["id"] = video_id
        return (
            [
                {"text": "Hello  there.", "start": 0.0, "duration": 1.5},
                {"text": "General\nKenobi.", "start": 1.5, "duration": 2.0},
            ],
            True,
            "en",
        )

    run = _ytdlp(info)
    F.fetch_youtube(vault, "color-grading", URL, run=run, transcript_api=api, today=TODAY)
    assert got["id"] == "abcDEF12345" and len(run.calls) == 1  # no subtitle download
    folder = _lib(vault) / "yt-test-channel-node-trees-explained"
    fm = _fm((folder / "source.md").read_text(encoding="utf-8"))
    assert (fm["transcript"], fm["language"], fm["cues"]) == ("auto", "en", "2")
    assert (folder / "cues.tsv").read_text(encoding="utf-8").splitlines()[
        2
    ] == "1500\t3500\tGeneral Kenobi."


def test_youtube_no_transcript_stops(vault):
    info = json.loads((FIX / "ytdlp-info-en-gb.json").read_text(encoding="utf-8"))
    info["subtitles"], info["automatic_captions"] = {}, {}

    def api(video_id):
        raise RuntimeError("TranscriptsDisabled")

    with pytest.raises(F.FetchError, match="no transcript"):
        F.fetch_youtube(
            vault, "color-grading", URL, run=_ytdlp(info), transcript_api=api, today=TODAY
        )
    assert not (vault / "Sources").exists()


@pytest.mark.parametrize(
    "kw,match", [({"dl_rc": 1}, "exit 1"), ({"write": False}, "no subtitle file")]
)
def test_youtube_download_failure_is_fatal(vault, kw, match):
    with pytest.raises(F.FetchError, match=match):
        F.fetch_youtube(vault, "color-grading", URL, run=_ytdlp(**kw), today=TODAY)
    assert not (vault / "Sources").exists()


@pytest.mark.parametrize(
    "url",
    [
        "https://youtu.be/abcDEF12345",
        "https://www.youtube.com/shorts/abcDEF12345",
        "https://m.youtube.com/watch?v=abcDEF12345&t=10s",
    ],
)
def test_youtube_url_forms(url):
    assert F.youtube_id(url) == "abcDEF12345"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/watch?v=abcDEF12345",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/@channel",
        "ftp://youtu.be/abcDEF12345",
        "file://youtu.be/abcDEF12345",
        "javascript://youtu.be/abcDEF12345",
    ],
)
def test_not_a_video_url(url):
    assert F.youtube_id(url) is None


# ---- documents: hash across CRLF, BOM and chrome; anchors stable on re-run -----------------------

DOC = (
    "# Setup notes\n\nFirst paragraph about nodes.  \nIt continues here.\n\n"
    "## Output\n\nRec.709 Gamma 2.4.\n"
)


@pytest.mark.parametrize("variant", ["lf", "crlf", "bom", "bom+crlf", "trailing"])
def test_text_hash_equal_across_crlf_bom(vault, variant):
    text = DOC
    if "crlf" in variant:
        text = text.replace("\n", "\r\n")
    if "bom" in variant:
        text = "\ufeff" + text
    if variant == "trailing":
        text = text.replace("\n", "   \n") + "\n\n\n"
    res = F.fetch_text(
        vault, "color-grading", text, title="Setup notes", slug="setup-notes", today=TODAY
    )
    base = F.fetch_text(
        vault, "color-grading", DOC, title="Setup notes", slug="setup-notes-2", today=TODAY
    )
    assert res["content-hash"] == base["content-hash"]


def _web(pages):
    def resolve(host, port, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", port))]

    def opener(req, timeout):
        body, ctype = pages[req.full_url]

        class R:
            headers = {"Content-Type": ctype}

            def __init__(self):
                self._b = body

            def read(self, n=-1):
                b, self._b = (self._b, b"") if n < 0 else (self._b[:n], self._b[n:])
                return b

            def geturl(self):
                return req.full_url

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

        return R()

    return {"resolve": resolve, "opener": opener}


def test_html_hash_ignores_page_chrome(vault):
    web = _web(
        {
            "https://example.com/a": ((FIX / "page.html").read_bytes(), "text/html; charset=utf-8"),
            "https://example.com/b": ((FIX / "page-plain.html").read_bytes(), "text/html"),
        }
    )
    a = F.fetch_url(vault, "color-grading", "https://example.com/a", today=TODAY, **web)
    b = F.fetch_url(
        vault, "color-grading", "https://example.com/b", slug="plain", today=TODAY, **web
    )
    assert a["content-hash"] == b["content-hash"]
    src = (vault / a["source"] / "source.md").read_text(encoding="utf-8")
    for chrome in ("tracking", "Subscribe", "Popular posts", "Copyright", "Home", "color: red"):
        assert chrome not in src
    assert "- Canon: Canon Gamut, Canon Log 3. ^p3" in src
    assert "Rec.709 Gamma 2.4 & nothing else. ^p5" in src
    assert _fm(src)["title"] == "Manual colour management" and a["source"].endswith(
        "/example-com-manual-colour-management"
    )


def test_login_or_paywall_page_refused(vault):
    web = _web({"https://example.com/login": ((FIX / "login.html").read_bytes(), "text/html")})
    with pytest.raises(F.FetchError, match="login or paywall"):
        F.fetch_url(vault, "color-grading", "https://example.com/login", today=TODAY, **web)
    assert not (vault / "Sources").exists()


def test_private_url_refused_before_any_request(vault):
    def opener(req, timeout):
        raise AssertionError("no request may be made")

    with pytest.raises(F.FetchError, match="private"):
        F.fetch_url(
            vault, "color-grading", "http://192.168.1.20/manual.html", opener=opener, today=TODAY
        )


def test_hard_wrapped_long_paragraph_is_split(vault):
    words = " ".join(f"Step {i} sets the lift." for i in range(120))  # about 2,800 characters
    wrapped = "\n".join(words[i : i + 70] for i in range(0, len(words), 70))
    res = F.fetch_text(
        vault, "color-grading", f"Notes\n\n{wrapped}\n", title="Wrapped", today=TODAY
    )
    assert res["passages"] >= 3  # "Notes" plus the long paragraph in at least two pieces
    src = (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    assert max(len(line) for line in src.splitlines()) < 1600


def test_anchors_stable_on_rerun(tmp_path):
    long_para = " ".join(f"Sentence number {i} explains a step of the grade." for i in range(80))
    text = f"# Guide\n\nIntro line.\n\n{long_para}\n\n- item one\n- item two\n\nClosing.\n"
    outs = []
    for name in ("a", "b"):
        v = tmp_path / name
        v.mkdir()
        res = F.fetch_text(v, "color-grading", text, title="Guide", slug="guide", today=TODAY)
        outs.append((v / res["source"] / "source.md").read_bytes())
    assert outs[0] == outs[1]
    body = outs[0].decode("utf-8")
    ids = PASSAGE_ID.findall(body)
    assert (
        ids == [str(i) for i in range(1, len(ids) + 1)] and len(ids) >= 6
    )  # the long paragraph is split
    assert max(len(line) for line in body.splitlines()) < 1600


# ---- redaction: pasted text and local files; parity with capture at the pinned commit ---------


def test_redaction_parity_at_pinned_commit():
    fx = json.loads((FIX / "redaction-parity.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}", fx["commit"]) and len(fx["cases"]) >= 100
    bad = [(i, o, redact(i)) for i, o in fx["cases"] if redact(i) != o]
    assert bad == []


def test_pasted_text_and_local_file_redacted(vault, tmp_path):
    secret = "Wint3r-is-coming-42"
    res = F.fetch_text(
        vault, "ops", f"Notes\n\nThe password={secret} rotates.\n", title="Notes", today=TODAY
    )
    src = (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    assert secret not in src and "password=[REDACTED] rotates." in src
    f = tmp_path / "setup.md"
    f.write_text(f"# Setup\n\nexport API_KEY={secret}\n", encoding="utf-8")
    res = F.fetch_file(vault, "ops", f, today=TODAY)
    src = (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    assert secret not in src and res["source"].endswith("/setup")


# ---- the source folder: new, never shared, read-only ----------------------------


def test_existing_source_folder_refused(vault):
    (_lib(vault) / "setup-notes").mkdir(parents=True)
    with pytest.raises(F.FetchError, match="exists"):
        F.fetch_text(vault, "color-grading", DOC, title="Setup notes", today=TODAY)
    assert _files(_lib(vault) / "setup-notes") == []


def test_slug_collision_never_writes_into_the_other_source(vault):
    first = F.fetch_text(
        vault,
        "color-grading",
        DOC,
        title="x",
        slug="yt-test-channel-node-trees-explained",
        today=TODAY,
    )
    folder = vault / first["source"]
    before = (folder / "source.md").read_bytes()
    with pytest.raises(F.FetchError, match="exists"):
        F.fetch_youtube(vault, "color-grading", URL, run=_ytdlp(), today=TODAY)
    assert _files(folder) == ["source.md"] and (folder / "source.md").read_bytes() == before


def test_raw_files_are_read_only(vault):
    res = F.fetch_youtube(vault, "color-grading", URL, run=_ytdlp(), today=TODAY)
    for p in (vault / res["source"]).rglob("*"):
        if p.is_file():
            assert not os.access(p, os.W_OK)
            with pytest.raises(PermissionError):
                p.open("ab")


def test_failed_write_leaves_no_folder(vault, monkeypatch):
    real = F.create_exclusive

    def flaky(v, rel, data, actor="fetch"):
        if rel.endswith("cues.tsv"):
            raise OSError("disk full")
        return real(v, rel, data, actor)

    monkeypatch.setattr(F, "create_exclusive", flaky)
    with pytest.raises(OSError):
        F.fetch_youtube(vault, "color-grading", URL, run=_ytdlp(), today=TODAY)
    assert list(_lib(vault).iterdir()) == []


@pytest.mark.parametrize(
    "slug", ["../x", "a/b", "Bad Slug", "", "-x", "x" * 101, "2024-01-05-notes"]
)
def test_bad_source_slug_refused(vault, slug):
    with pytest.raises(F.FetchError, match="slug"):
        F.fetch_text(vault, "color-grading", DOC, title="t", slug=slug, today=TODAY)


def test_derived_names_are_slugs_without_dates():
    assert (
        F.slugify("The BEST Node Tree for ANY Camera! PRO Colorist (BBC, Netflix, Amazon)")
        == "the-best-node-tree-for-any-camera-pro-colorist-bbc-netflix-amazon"
    )
    assert not re.search(r"\d{4}-\d{2}-\d{2}", F.slugify("Release 2024-01-05 notes"))
    assert (
        F.slugify("Colour Grading") == "colour-grading"
        and len(F.slugify("word " * 60)) <= F.SLUG_MAX
    )
    # the pilot's folder name comes out of the same rule
    assert (
        F.slugify(
            "yt Darren Mostyn The BEST Node Tree for ANY Camera! "
            "PRO Colorist (BBC, Netflix, Amazon)"
        )
        == "yt-darren-mostyn-the-best-node-tree-for-any-camera-pro-colorist-bbc-netflix-amazon"
    )


# ---- chapter trees ---------------------------------------------------------------------------


def _tree_doc():
    def para(t, page):
        return Block(0, t, page)

    return Doc(
        "Resolve Manual",
        [
            Block(1, "Getting Started"),
            Block(2, "Projects"),
            para("Projects hold timelines.", 1),
            Block(2, "Media Pool"),
            para("The media pool lists clips.", 2),
            para("Bins group clips.", 2),
            Block(1, "Color Page"),
            para("The color page has nodes.", 3),
            Block(2, "Nodes"),
            para("Serial nodes run in order.", 3),
            Block(2, "Primaries"),
            para("Lift, gamma, gain.", 4),
            Block(1, "Delivery"),
            para("Render settings.", 5),
            para("Queue the job.", 6),
        ],
        tree=True,
    )


def _check_tree(vault, res, want_files, want_passages):
    folder = vault / res["source"]
    assert _files(folder) == want_files
    src = (folder / "source.md").read_text(encoding="utf-8")
    fm = _fm(src)
    assert int(fm["passages"]) == want_passages and int(fm["parts"]) == len(want_files) - 1
    assert "^p" not in src.split("\n---\n", 1)[1]
    ids = []
    for part in res["parts"]:
        assert f"[[{res['source']}/{part['path'][:-3]}" in src
        text = (folder / part["path"]).read_text(encoding="utf-8")
        assert _fm(text)["part-hash"] == part["part-hash"] and part["part-hash"].startswith(
            "sha256:"
        )
        got = [int(n) for n in PASSAGE_ID.findall(text)]
        assert got and (got[0], got[-1]) == (part["first"], part["last"])
        ids += got
    assert ids == list(range(1, want_passages + 1))  # unique per source, numbered in outline order
    assert len({p["part-hash"] for p in res["parts"]}) == len(res["parts"])
    return src


TREE_FILES = [
    "01-getting-started/01-projects.md",
    "01-getting-started/02-media-pool.md",
    "02-color-page/01-color-page.md",
    "02-color-page/02-nodes.md",
    "02-color-page/03-primaries.md",
    "03-delivery/01-delivery.md",
    "source.md",
]


def test_tree_from_outline(vault):
    res = F.fetch_document(
        vault,
        "color-grading",
        _tree_doc(),
        slug="resolve-manual",
        origin={"file": "m.pdf"},
        today=TODAY,
    )
    src = _check_tree(vault, res, TREE_FILES, 8)
    assert "(p. 5) Render settings. ^p7" in (
        vault / res["source"] / "03-delivery/01-delivery.md"
    ).read_text("utf-8")
    assert res["content-hash"] == _fm(src)["content-hash"]


def test_part_split_at_cap(vault, monkeypatch):
    # canonical sizes: heading + first paragraph 50 characters, two paragraphs 69, so 75 holds two
    # blocks a part
    monkeypatch.setattr(F, "PART_MAX", 75)
    doc = Doc(
        "Big",
        [Block(1, "Only Chapter")]
        + [Block(0, f"Paragraph {i} is about twenty-five.", 1) for i in range(6)],
        tree=True,
    )
    res = F.fetch_document(vault, "color-grading", doc, slug="big", origin={}, today=TODAY)
    assert _files(vault / res["source"]) == [
        "01-only-chapter/01-only-chapter.md",
        "01-only-chapter/02-only-chapter-2.md",
        "01-only-chapter/03-only-chapter-3.md",
        "01-only-chapter/04-only-chapter-4.md",
        "source.md",
    ]
    assert [(p["first"], p["last"]) for p in res["parts"]] == [(1, 1), (2, 3), (4, 5), (6, 6)]


def _pdf(pages, outline):
    """A minimal PDF: one Helvetica line per entry, and an outline of (title, page, children)."""

    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objs, n = {}, len(pages)
    page_ids = [5 + 2 * i for i in range(n)]
    nxt = [5 + 2 * n]
    for i, lines in enumerate(pages):
        ops = "BT /F1 11 Tf 14 TL 72 740 Td " + " ".join(f"({esc(t)}) Tj T*" for t in lines) + " ET"
        s = ops.encode("latin-1")
        objs[page_ids[i] + 1] = b"<< /Length %d >>\nstream\n" % len(s) + s + b"\nendstream"
        objs[page_ids[i]] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R"
            f" >> >> /Contents {page_ids[i] + 1} 0 R >>"
        ).encode()

    def build(items, parent):
        ids = list(range(nxt[0], nxt[0] + len(items)))
        nxt[0] += len(items)
        for k, (title, page, kids) in enumerate(items):
            d = f"<< /Title ({esc(title)}) /Parent {parent} 0 R"
            d += f" /Dest [{page_ids[page]} 0 R /XYZ 0 792 0]"
            d += f" /Prev {ids[k - 1]} 0 R" if k else ""
            d += f" /Next {ids[k + 1]} 0 R" if k < len(ids) - 1 else ""
            if kids:
                c = build(kids, ids[k])
                d += f" /First {c[0]} 0 R /Last {c[-1]} 0 R /Count {len(c)}"
            objs[ids[k]] = (d + " >>").encode()
        return ids

    top = build(outline, 4)
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R /Outlines 4 0 R >>"
    objs[2] = (
        f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] /Count {n} >>".encode()
    )
    objs[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    objs[4] = (
        f"<< /Type /Outlines /First {top[0]} 0 R /Last {top[-1]} 0 R /Count {len(top)} >>".encode()
    )
    out, offs = bytearray(b"%PDF-1.4\n"), {}
    for num in sorted(objs):
        offs[num] = len(out)
        out += f"{num} 0 obj\n".encode() + objs[num] + b"\nendobj\n"
    xref, size = len(out), max(objs) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offs[i]:010d} 00000 n \n".encode() for i in range(1, size))
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


PDF_PAGES = [
    ["Projects hold timelines and media.", "Open the project manager first."],
    ["The media pool lists every clip.", "Bins group the clips."],
    ["Serial nodes run in order.", "Each node does one job."],
    ["Lift, gamma and gain set the primaries."],
    ["Render settings live on the deliver page."],
    ["Queue the job and render it."],
]
PDF_OUTLINE = [
    ("Getting Started", 0, [("Projects", 0, []), ("Media Pool", 1, [])]),
    ("Color Page", 2, [("Nodes", 2, []), ("Primaries", 3, [])]),
    ("Delivery", 4, []),
]


@pytest.fixture
def manual_pdf(tmp_path):
    pytest.importorskip("pypdf")
    p = tmp_path / "Resolve Manual.pdf"
    p.write_bytes(_pdf(PDF_PAGES, PDF_OUTLINE))
    return p


def test_three_chapter_pdf_gives_the_tree(vault, manual_pdf):
    res = F.fetch_file(vault, "color-grading", manual_pdf, today=TODAY)
    files = [
        "01-getting-started/01-projects.md",
        "01-getting-started/02-media-pool.md",
        "02-color-page/01-nodes.md",
        "02-color-page/02-primaries.md",
        "03-delivery/01-delivery.md",
        "source.md",
    ]
    _check_tree(vault, res, files, 6)
    part = (vault / res["source"] / "02-color-page/02-primaries.md").read_text(encoding="utf-8")
    assert "(p. 4) Lift, gamma and gain set the primaries. ^p4" in part
    again = F.fetch_file(vault, "color-grading", manual_pdf, slug="resolve-manual-2", today=TODAY)
    assert again["content-hash"] == res["content-hash"] and again["parts"] == res["parts"]


def test_pdf_chapter_and_page_ranges(vault, manual_pdf):
    res = F.fetch_file(vault, "color-grading", manual_pdf, chapters=(2, 2), today=TODAY)
    assert _files(vault / res["source"]) == [
        "02-color-page/01-nodes.md",
        "02-color-page/02-primaries.md",
        "source.md",
    ]
    res = F.fetch_file(
        vault, "color-grading", manual_pdf, pages=(5, 6), slug="manual-p5", today=TODAY
    )
    assert (
        _files(vault / res["source"]) == ["03-delivery/01-delivery.md", "source.md"]
        and res["passages"] == 2
    )


def test_cli_text_from_stdin(vault, monkeypatch, capsys):
    import io

    monkeypatch.setattr(
        "sys.stdin", io.TextIOWrapper(io.BytesIO(DOC.encode("utf-8")), encoding="utf-8")
    )
    rc = F.main(
        [
            "--vault",
            str(vault),
            "--domain",
            "Color Grading",
            "--stdin",
            "--title",
            "Setup notes",
            "--today",
            TODAY,
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert (
        rc == 0
        and out["source"] == f"{SOURCES_LIBRARY}/color-grading/setup-notes"
        and out["passages"] == 2
    )


# ---- Yt-dlp reads no config, runs in a fresh folder, gets the canonical URL -----


def test_ytdlp_ignores_config_runs_in_a_fresh_folder_with_the_canonical_url(
    vault, tmp_path, monkeypatch
):
    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / "yt-dlp.conf").write_text("--exec calc\n--write-auto-subs\n--sub-langs all\n")
    monkeypatch.chdir(planted)
    run = _ytdlp()
    F.fetch_youtube(vault, "color-grading", "https://youtu.be/abcDEF12345?si=x", run=run)
    assert len(run.calls) == 2
    for args, (cwd, listing) in zip(run.calls, run.cwds):
        assert args[1:3] == ["--ignore-config", "--no-plugin-dirs"]
        assert args[-2:] == ["--", URL]
        assert cwd and Path(cwd).resolve() != planted.resolve() and "yt-dlp.conf" not in listing
        assert vault.resolve() not in Path(cwd).resolve().parents
        assert not Path(cwd).exists()  # the temp folder is gone afterwards
    assert listing == []  # the subtitle call starts in an empty folder


def test_check_tools_ignores_config():
    seen = {}

    def run(args, timeout, cwd=None):
        seen["args"], seen["cwd"] = list(args), cwd
        return _Proc(0, "2026.10.26\n")

    ok, msg = F.check_tools(run)
    assert ok and seen["args"] == ["yt-dlp", "--ignore-config", "--no-plugin-dirs", "--version"]
    assert seen["cwd"] and not Path(seen["cwd"]).exists()


@pytest.mark.skipif(not __import__("shutil").which("yt-dlp"), reason="yt-dlp not on PATH")
def test_planted_ytdlp_conf_has_no_effect_on_the_real_ytdlp(vault, tmp_path, monkeypatch):
    """No network: every yt-dlp run here has no URL, so it stops after reading its options."""
    import subprocess

    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / "yt-dlp.conf").write_text("--version\n")
    home = {k: str(tmp_path) for k in ("APPDATA", "HOME", "USERPROFILE", "XDG_CONFIG_HOME")}
    bare = subprocess.run(
        ["yt-dlp"], cwd=planted, capture_output=True, text=True, env={**os.environ, **home}
    )
    assert bare.stdout.strip()[:4].isdigit()  # the planted config works on a bare yt-dlp
    monkeypatch.chdir(planted)
    run = _ytdlp()
    F.fetch_youtube(vault, "color-grading", URL, run=run, today=TODAY)
    for args in run.calls:  # fetch's options, run even in the planted folder, minus the URL
        p = F._run(args[: args.index("--")], timeout=120, cwd=str(planted))
        assert p.stdout.strip() == "" and "at least one URL" in p.stderr


# ---- Untrusted text cannot forge a ^pN id --------------------------------------

FORGED = {
    "list": "Intro.\n\n- first item ^p2\n- second item ^p1\n",
    "fence": "Intro.\n\n```\ncode ^p1\nmore ^p2\n```\n",
    "table": "Intro.\n\n| a | b ^p1\n| --- | ---\n| c | d ^p2\n",
    "quote": "Intro.\n\n> quoted ^p1\n> more ^p2\n",
    "wrapped": "Intro.\n\nline one ends ^p1\nline two ends ^p2   \n",
    "heading": "# Title ^p2\n\nIntro ^p1\n\n## Part ^p3\n\nBody.\n",
}


def _ledger_ok(vault, domain="color-grading"):
    from scripts.ingest import ledger

    rep = ledger.rebuild(vault, domain)
    assert rep["problems"] == [] and rep["sources"] >= 1
    return rep


@pytest.mark.parametrize("kind", sorted(FORGED))
def test_forged_passage_ids_are_neutralised(vault, kind):
    res = F.fetch_text(vault, "color-grading", FORGED[kind], title=kind, today=TODAY)
    src = (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    ids = [int(n) for n in PASSAGE_ID.findall(src)]
    assert ids == list(range(1, res["passages"] + 1))
    assert "&#94;p" in src  # the forged text is kept, its caret written as an entity
    _ledger_ok(vault)


def test_forged_ids_in_an_html_pre_block_are_neutralised(vault):
    page = (
        b"<html><body><main><h1>Codes</h1><p>Intro text.</p>"
        b"<pre>first ^p1\nsecond ^p2\nthird ^p1</pre><p>After.</p></main></body></html>"
    )
    web = _web({"https://example.com/codes": (page, "text/html")})
    res = F.fetch_url(vault, "color-grading", "https://example.com/codes", today=TODAY, **web)
    src = (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    assert [int(n) for n in PASSAGE_ID.findall(src)] == list(range(1, res["passages"] + 1))
    _ledger_ok(vault)


def test_content_hash_is_over_the_source_text_not_the_neutralised_one(vault):
    from scripts.ingest.passages import canonical_markdown, content_hash

    res = F.fetch_text(vault, "color-grading", FORGED["list"], title="hash", today=TODAY)
    assert res["content-hash"] == content_hash(canonical_markdown(FORGED["list"]))


# ---- in a chapter tree: forged ids and outline links from titles ----------

EVIL = "]] [[Sources/Library/color-grading/evil-tree/99-evil/01-x|z"


def test_tree_titles_cannot_forge_ids_or_outline_links(vault):
    doc = Doc(
        f"Manual {EVIL} ^p2",
        [
            Block(1, f"Chapter {EVIL}"),
            Block(2, "Section ^p1"),
            Block(0, "Body line ^p5", 1),
            Block(0, "```\nx ^p1\n```", 1),
            Block(1, "Second | chapter [draft]"),
            Block(0, "More text.", 2),
        ],
        tree=True,
    )
    res = F.fetch_document(vault, "color-grading", doc, slug="evil-tree", origin={}, today=TODAY)
    folder = vault / res["source"]
    src = (folder / "source.md").read_text(encoding="utf-8")
    assert src.count("[[") == len(res["parts"])  # the outline links, and no forged one
    assert "[[Sources/Library/color-grading/evil-tree/99-evil" not in src
    assert "Second - chapter (draft)" in src
    ids = []
    for part in res["parts"]:
        ids += [int(n) for n in PASSAGE_ID.findall((folder / part["path"]).read_text("utf-8"))]
    assert ids == list(range(1, res["passages"] + 1))
    _ledger_ok(vault)


def test_flat_source_title_cannot_forge_an_outline_link(vault):
    res = F.fetch_text(vault, "color-grading", "Just one line.\n", title=f"T {EVIL}", slug="flat")
    src = (vault / res["source"] / "source.md").read_text(encoding="utf-8")
    assert "[[" not in src
    _ledger_ok(vault)


def test_video_title_cannot_forge_an_outline_link(vault):
    info = json.loads((FIX / "ytdlp-info-en-gb.json").read_text(encoding="utf-8"))
    info["title"] = "Nodes [[Sources/Library/color-grading/vid/99-evil/01-x|z]] ^p9"
    F.fetch_youtube(vault, "color-grading", URL, slug="vid", run=_ytdlp(info), today=TODAY)
    src = (_lib(vault) / "vid" / "source.md").read_text(encoding="utf-8")
    assert "[[" not in src
    _ledger_ok(vault)


# ---- PDF page cap; pypdf and urllib errors are FetchError ------------------------


def test_pdf_page_cap(vault, manual_pdf, monkeypatch):
    from scripts.ingest import documents

    assert documents.PDF_PAGE_MAX == 3000
    monkeypatch.setattr(documents, "PDF_PAGE_MAX", 4)
    with pytest.raises(F.FetchError, match="4-page cap"):
        F.fetch_file(vault, "color-grading", manual_pdf, today=TODAY)
    assert not (vault / "Sources").exists()
    F.fetch_file(vault, "color-grading", manual_pdf, pages=(1, 4), slug="p", today=TODAY)
    F.fetch_file(vault, "color-grading", manual_pdf, chapters=(1, 2), slug="c", today=TODAY)


@pytest.mark.parametrize("kind", ["garbage", "truncated", "header-only"])
def test_unreadable_pdf_is_a_fetch_error(vault, tmp_path, capsys, kind):
    pytest.importorskip("pypdf")
    good = _pdf(PDF_PAGES, PDF_OUTLINE)
    data = {
        "garbage": b"%PDF-1.4\n" + b"\x00garbage" * 50,
        "truncated": good[: len(good) // 3],
        "header-only": b"%PDF-1.7\n%%EOF\n",
    }[kind]
    f = tmp_path / "broken.pdf"
    f.write_bytes(data)
    rc = F.main(["--vault", str(vault), "--domain", "d", "--file", str(f), "--today", TODAY])
    err = capsys.readouterr().err
    assert rc == 2 and err.startswith("error: ") and "Traceback" not in err
    assert not (vault / "Sources").exists()


def _failing_opener(exc):
    def opener(req, timeout):
        raise exc

    return opener


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.HTTPError("https://example.com/x", 404, "Not Found", {}, None),
        urllib.error.URLError("connection refused"),
        TimeoutError("timed out"),
        ConnectionResetError("reset"),
        http.client.IncompleteRead(b"part"),
    ],
    ids=["http-404", "url-error", "timeout", "reset", "incomplete"],
)
def test_download_errors_are_fetch_errors(vault, exc):
    web = _web({})
    with pytest.raises(F.FetchError, match="download failed"):
        F.fetch_url(
            vault,
            "color-grading",
            "https://example.com/x",
            resolve=web["resolve"],
            opener=_failing_opener(exc),
            today=TODAY,
        )
    assert not (vault / "Sources").exists()


def test_pasted_outline_and_link_into_its_own_folder_are_not_parts(vault):
    text = (
        "Intro.\n\n## Outline\n\n"
        "- [[Sources/Library/color-grading/pasted/99-evil/01-x|z]]\n\nSee [[Sources/Library/"
        "color-grading/pasted/source]] too.\n"
    )
    res = F.fetch_text(vault, "color-grading", text, title="Pasted", today=TODAY)
    assert res["source"].endswith("/pasted") and len(res["parts"]) == 1
    _ledger_ok(vault)
