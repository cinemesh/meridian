"""Fakes for the ingest orchestrator tests: a git vault, a fake yt-dlp, and model stand-ins.

Importable as ``from _ingest_run_fakes import ...`` (tests/ has no __init__.py). Nothing here calls
a network or a model: the extract fake answers from the prompt's own passages, the fold fake writes
one page in the Knowledge folder with a citation the extracts issued. The text is our own.
"""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import textwrap
from pathlib import Path

from _ingest_sources import DOC_TEXT, VIDEO_CUES, VIDEO_ID, _snippets

DOMAIN = "color-grading"
KNOW = "Color Grading"
TODAY = "2026-12-06"
VIDEO_URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
VIDEO_SLUG = "yt-test-channel-grading-basics"
TEXT_SLUG = "bread-basics"

HUB = """---
type: hub
domain: color-grading
description: "Colour grading notes"
date: 2026-12-01
tags: [color-grading, hub]
ai-first: true
---

# Color Grading

Grading notes.

## Pages

## Sources

| Title | Channel | URL | Published | Applies to | Trust | Passages |
| --- | --- | --- | --- | --- | --- | --- |
"""


def git(vault, *args, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True,
                          check=check, env=env)


def git_vault(tmp_path, *, ignore=("/Sources/Library/", "/.claude-runs/"), name="vault") -> Path:
    """A committed git vault with the Knowledge folder's hub and a log.md."""
    v = tmp_path / name
    v.mkdir()
    git(v, "init", "-q")
    git(v, "config", "user.name", "Ingest Test")
    git(v, "config", "user.email", "ingest@test.invalid")
    git(v, "config", "core.autocrlf", "false")
    (v / ".gitignore").write_text("".join(f"{line}\n" for line in ignore) or "# none\n",
                                  encoding="utf-8")
    (v / "log.md").write_text("## [2026-12-01] library | other | older-source | +1 pages\n",
                              encoding="utf-8")
    (v / "Knowledge" / KNOW).mkdir(parents=True)
    (v / "Knowledge" / KNOW / f"{KNOW}.md").write_text(HUB, encoding="utf-8")
    git(v, "add", "-A")
    git(v, "commit", "-q", "-m", "fixture")
    return v


def tree_hashes(root: Path) -> dict:
    """sha256 of every file under root, .git included."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def text_file(tmp_path, name="bread-basics.md", text=DOC_TEXT) -> Path:
    folder = tmp_path / "inputs"
    folder.mkdir(exist_ok=True)
    p = folder / name
    p.write_text(text, encoding="utf-8")
    return p


def yt_run(version="2026.11.01"):
    """A fake yt-dlp: --version, and -J with no caption tracks (the fallback API gives the text)."""
    info = {"title": "Grading basics", "channel": "Test Channel", "duration": 200,
            "upload_date": "20260101", "subtitles": {}, "automatic_captions": {}}
    calls = []

    def run(args, timeout, cwd=None):
        calls.append(list(args))
        if "--version" in args:
            return subprocess.CompletedProcess(args, 0, version + "\n", "")
        return subprocess.CompletedProcess(args, 0, json.dumps(info), "")

    run.calls = calls
    return run


def transcript_api(cues=None):
    snips = _snippets(cues or VIDEO_CUES)
    return lambda vid: (snips, False, "en")


# --- the model stand-ins -----------------------------------------------------------------------

_EXTRACT_FROM = re.compile(r"Extract from: (.+?)\.\s*$", re.MULTILINE)
_PASSAGE = re.compile(r"^\[\^p(\d+)[^\]\n]*\]\n(.+?)(?=\n\n\[\^p|\n=== END SOURCE)", re.M | re.S)


def window_ids(prompt: str) -> list[int]:
    out = []
    for run in _EXTRACT_FROM.search(prompt).group(1).split(","):
        a, _, b = run.strip().partition("-")
        lo = int(a.strip()[2:])
        hi = int(b.strip()[2:]) if b else lo
        out += list(range(lo, hi + 1))
    return out


class CitingExtract:
    """Records every prompt; answers one claim per window passage, anchored on its first words.
    skip(n, seen) -> True leaves passage n unclaimed (seen: times it was asked before)."""

    def __init__(self, skip=None, usage=None, fail_at=None, exc=RuntimeError):
        self.prompts, self.skip, self.usage = [], skip, usage
        self.fail_at, self.exc = fail_at, exc
        self.seen: dict = {}

    def __call__(self, prompt: str):
        if self.fail_at is not None and len(self.prompts) + 1 == self.fail_at:
            raise self.exc("killed by the test")
        self.prompts.append(prompt)
        texts = {int(m.group(1)): m.group(2) for m in _PASSAGE.finditer(prompt)}
        lines = []
        for n in window_ids(prompt):
            seen = self.seen.get(n, 0)
            self.seen[n] = seen + 1
            if self.skip and self.skip(n, seen):
                continue
            words = texts[n].split()
            lines.append({"kind": "fact", "claim": f"Passage {n} makes one point worth keeping.",
                          "applies-to": "unknown", "from": f"^p{n}-^p{n}",
                          "anchor": " ".join(words[:6])})
        reply = {"items": lines, "run": "fake"}
        if self.usage is not None:
            reply["usage"] = dict(self.usage)
        return reply


_CITE = re.compile(r"\| cite: (.+)$", re.M)
_FOLDED = re.compile(r"Source being folded: \[\[Sources/Library/[^/]+/([^/\]]+)/source\]\]")


def page(cite: str, title: str, slug: str) -> str:
    return textwrap.dedent(f"""\
        ---
        type: topic
        domain: color-grading
        applies-to: unknown
        aliases: []
        sources: 1
        date: {TODAY}
        tags: [color-grading]
        ai-first: true
        ---

        # {title}

        One point the source makes, kept short. {cite}

        ## Sources

        - [[Sources/Library/color-grading/{slug}/source|{title}]]
        """)


class PageFold:
    """Records every prompt; writes Knowledge/<K>/<slug>.md citing the first issued claim.
    extra: (vault-relative path, text) also written, to plant a scope failure."""

    def __init__(self, vault, *, extra=None, usage=None, fail_at=None, exc=RuntimeError):
        self.vault, self.extra, self.usage = Path(vault), extra, usage
        self.prompts, self.fail_at, self.exc = [], fail_at, exc

    def __call__(self, prompt: str):
        if self.fail_at is not None and len(self.prompts) + 1 == self.fail_at:
            raise self.exc("killed by the test")
        self.prompts.append(prompt)
        slug = _FOLDED.search(prompt).group(1)
        cite = _CITE.search(prompt).group(1).strip()
        target = self.vault / "Knowledge" / KNOW / f"{slug}.md"
        target.write_text(page(cite, slug, slug), encoding="utf-8")
        if self.extra:
            p = self.vault / self.extra[0]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(self.extra[1], encoding="utf-8")
        return {"text": "done", "usage": dict(self.usage or {"input_tokens": 10,
                                                             "output_tokens": 5}),
                "permission_denials": [], "run": "fake"}


class FailingSession:
    """Fails every call the way a launcher model does once its session has run: a new run folder
    <runs>/<stem>-NNN holds model-output.json (a result event with usage) and exc is raised naming
    it. usage None leaves the folder without model-output.json (a session that timed out)."""

    def __init__(self, runs, stem, exc, usage=None):
        self.runs, self.stem, self.exc, self.usage = Path(runs), stem, exc, usage
        self.prompts = []

    def __call__(self, prompt: str):
        self.prompts.append(prompt)
        i = 1
        while (self.runs / f"{self.stem}-{i:03d}").exists():
            i += 1
        run = self.runs / f"{self.stem}-{i:03d}"
        run.mkdir(parents=True)
        if self.usage is not None:
            event = {"type": "result", "is_error": True, "subtype": "error_max_turns",
                     "usage": dict(self.usage)}
            (run / "model-output.json").write_text(json.dumps(event), encoding="utf-8")
        raise self.exc(f"{self.stem} session failed (exit 1), see {run}: error_max_turns")


class Touched(BaseException):
    """A refused path reached the file system (BaseException, so no handler swallows it)."""


def fs_spy(monkeypatch, marker="evil") -> list:
    """Wrap the file system entry points os, os.path, io and pathlib offer: a call whose path holds
    marker is recorded and stopped with Touched before it runs. Returns the record."""
    seen = []

    def wrap(owner, name):
        orig = getattr(owner, name)

        def f(*a, **k):
            for x in a[:2]:
                if isinstance(x, (str, os.PathLike)) and marker in os.fspath(x).lower():
                    seen.append((name, os.fspath(x)))
                    raise Touched(f"{name}({os.fspath(x)!r})")
            return orig(*a, **k)

        monkeypatch.setattr(owner, name, f)

    for name in ("stat", "lstat", "scandir", "listdir", "open"):
        wrap(os, name)
    for name in ("realpath", "isdir", "isfile", "exists", "islink", "lexists"):
        wrap(os.path, name)
    wrap(io, "open")
    wrap(builtins, "open")
    for name in ("stat", "lstat", "is_dir", "is_file", "exists", "resolve", "read_text",
                 "read_bytes", "iterdir", "open", "glob", "rglob"):
        wrap(pathlib.Path, name)
    return seen
