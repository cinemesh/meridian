"""R4 holds in every text that instructs an agent.

Commands, SKILL.md, everything under references/ and the rendered runner prompts use ASCII
punctuation: no typographic dashes or quotes, no one-glyph ellipsis, no math signs, no no-break
spaces. As R4 says, a line with CJK text keeps its own punctuation (a no-break space still counts)
and wikilink targets are skipped. The rules doc may show the banned characters on exactly one line,
marked as the R4 specimen.
"""

from __future__ import annotations

import re

import pytest
from _rules_doc import DOC, REPO, have_powershell, rendered_prompts

SPECIMEN_MARK = "R4 specimen"

DASHES = {chr(c) for c in range(0x2010, 0x2016)} | {chr(0x2212)}
QUOTES = {chr(c) for c in range(0x2018, 0x2020)} | {chr(0x00AB), chr(0x00BB), chr(0x2032), chr(0x2033)}
ELLIPSIS = {chr(0x2026)}
MATH = {chr(c) for c in (0x2264, 0x2265, 0x2260, 0x00D7, 0x00F7, 0x00B1, 0x2248)}
SPACES = {chr(0x00A0), chr(0x202F), chr(0x2007)}
CJK_EXEMPT = DASHES | QUOTES | ELLIPSIS | MATH
BANNED = CJK_EXEMPT | SPACES
CJK = re.compile("[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]")
WIKILINK_TARGET = re.compile(r"\[\[[^\]|#^]*")


def r4_hits(text: str, *, specimen_ok: bool = False) -> list[str]:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        if specimen_ok and SPECIMEN_MARK in line:
            continue
        scan = WIKILINK_TARGET.sub("[[", line)
        banned = SPACES if CJK.search(scan) else BANNED
        hits += [f"line {n}: U+{ord(ch):04X}" for ch in scan if ch in banned]
    return hits


def _files() -> list:
    found = sorted((REPO / "commands").rglob("*.md")) + [REPO / "SKILL.md"]
    found += sorted(p for p in (REPO / "references").rglob("*") if p.is_file())
    return found


@pytest.mark.parametrize("path", _files(), ids=lambda p: p.relative_to(REPO).as_posix())
def test_instruction_file_is_ascii(path):
    hits = r4_hits(path.read_text(encoding="utf-8"), specimen_ok=path == DOC)
    assert not hits, "\n".join(hits)


def test_doc_has_exactly_one_marked_specimen_line():
    marked = [ln for ln in DOC.read_text(encoding="utf-8").splitlines() if SPECIMEN_MARK in ln]
    assert len(marked) == 1, f"{len(marked)} lines carry the specimen mark"


# The instruction sources are ASCII to the byte (CLAUDE.md conventions); the doc's specimen line is the one
# exception, and the doc is checked above.
ASCII_SOURCES = ["tests/_rules_doc.py", "tests/test_rules_table.py", "tests/test_rules_parity.py",
              "tests/test_type_table.py", "tests/test_instruction_ascii.py", "tests/test_source_is_data.py",
              "references/claude-md-template.md", "references/folder-map.md", "scripts/bootstrap_vault.py"]


@pytest.mark.parametrize("rel", ASCII_SOURCES)
def test_an_instruction_source_is_ascii(rel):
    data = (REPO / rel).read_bytes()
    bad = [n for n, line in enumerate(data.splitlines(), 1) if any(b > 0x7F for b in line)]
    assert not bad, f"{rel}: non-ASCII bytes on lines {bad}"


@pytest.mark.skipif(not have_powershell(), reason="the runner's prompts are rendered by Windows PowerShell")
@pytest.mark.parametrize("mode", ["morning", "nightly", "weekly", "health"])
def test_runner_prompt_is_ascii(mode):
    hits = r4_hits(rendered_prompts()[mode])
    assert not hits, "\n".join(hits)


# The checker itself, on synthetic lines.


@pytest.mark.parametrize("line, clean", [
    ("plain - ASCII -- with \"quotes\" and ...", True),
    ("a long " + chr(0x2014) + " dash", False),
    (chr(0x201C) + "curly" + chr(0x201D), False),
    ("wait" + chr(0x2026), False),
    ("x " + chr(0x2265) + " 3", False),
    ("no" + chr(0x00A0) + "break", False),
    (chr(0x4E2D) + chr(0x6587) + chr(0x2014) + chr(0x300C) + "ok" + chr(0x300D), True),
    (chr(0x4E2D) + chr(0x6587) + chr(0x00A0), False),
    ("see [[Caf" + chr(0x00E9) + " " + chr(0x2014) + " notes|the notes]]", True),
])
def test_r4_checker(line, clean):
    assert (not r4_hits(line)) is clean
