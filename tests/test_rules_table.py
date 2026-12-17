"""The rules table in references/ai-first-rules.md.

The table is the contract the note-check hook and these tests read: ids R1 to R16, each with a
reason and a checker, and the rows the hook enforces are exactly R1 to R7. The rule ids
of the hook (hooks/validate_note.py) must equal those rows.
"""

from __future__ import annotations

import re

import pytest
from _rules_doc import DOC, REPO, TEMPLATE, load_module, rules_rows, section

IDS = [f"R{n}" for n in range(1, 17)]
HOOK_IDS = [f"R{n}" for n in range(1, 8)]
HOOK = REPO / "hooks" / "validate_note.py"
THEMES = ["Format", "Provenance and current truth", "The raw layer", "Tasks and next", "The log"]


def _hook_rows() -> list[str]:
    return [r["id"] for r in rules_rows() if re.search(r"\bhook\b", r["checked by"])]


def test_ids_are_r1_to_r16_unique_and_in_order():
    ids = [r["id"] for r in rules_rows()]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    assert not dupes, f"duplicate ids: {dupes}"
    assert ids == IDS


def test_every_row_has_a_rule_a_why_and_a_checker():
    empty = [(r["id"], k) for r in rules_rows() for k in ("rule", "why", "checked by") if len(r[k]) < 3]
    assert not empty, f"empty cells: {empty}"


def test_hook_rows_are_r1_to_r7():
    assert _hook_rows() == HOOK_IDS


@pytest.mark.skipif(not HOOK.exists(), reason="hooks/validate_note.py is not in this checkout, so there is no hook "
                    "to compare")
def test_hook_script_checks_exactly_the_hook_rows():
    src = HOOK.read_text(encoding="utf-8")
    found = sorted({f"R{n}" for n in re.findall(r"\bR(\d{1,2})\b", src)}, key=lambda i: int(i[1:]))
    assert found == _hook_rows()


# The 23 visible characters the hook's R4 reports on a line without CJK text (meridian's
# hooks/validate_note.py, _TYPOGRAPHIC). The three no-break spaces are named in words instead.
HOOK_R4 = {chr(c) for c in (
    0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015,
    0x2018, 0x2019, 0x201A, 0x201B, 0x201C, 0x201D, 0x201E, 0x201F,
    0x2026, 0x2212, 0x00D7, 0x00F7, 0x00B1, 0x2264, 0x2265, 0x2260, 0x2248,
)}
# What the hook passes over, as the doc must name it under ## Format.
HOOK_SKIPS = ["_CLAUDE.md", "index.md", "Home.md", "log.md", "Tasks/Agent to-dos.md", "_system/",
              "Archive/Logs", "source.md"]


def test_r4_specimen_is_the_hooks_set():
    line = next(ln for ln in DOC.read_text(encoding="utf-8").splitlines() if "R4 specimen" in ln)
    shown = {ch for ch in line if ord(ch) > 0x7F}
    assert shown == HOOK_R4, f"extra {sorted(shown - HOOK_R4)}, missing {sorted(HOOK_R4 - shown)}"


@pytest.mark.skipif(not HOOK.exists(), reason="hooks/validate_note.py is not in this checkout")
def test_hook_r4_table_is_the_specimen_set():
    hook = load_module("table_validate_note", HOOK)
    assert set(hook._TYPOGRAPHIC) == HOOK_R4


def test_r3_lets_a_title_line_come_first():
    row = next(r for r in rules_rows() if r["id"] == "R3")
    assert "`# " in row["rule"], row["rule"]


def test_format_names_what_the_hook_skips():
    text = section(DOC.read_text(encoding="utf-8"), "Format")
    missing = [s for s in HOOK_SKIPS if f"`{s}" not in text]
    assert not missing, f"## Format does not name {missing}"


def test_doc_has_one_section_per_theme_each_with_an_example():
    text = DOC.read_text(encoding="utf-8")
    missing = [t for t in THEMES if not re.search(rf"^## {re.escape(t)}[ \t]*$", text, re.M)]
    assert not missing, f"no section for {missing}"
    no_example = [t for t in THEMES if "```" not in section(text, t)]
    assert not no_example, f"sections without an example block: {no_example}"


def test_template_states_every_rule_and_points_to_the_doc():
    text = TEMPLATE.read_text(encoding="utf-8")
    missing = [i for i in IDS if not re.search(rf"\b{i}\b", text)]
    assert not missing, f"the _CLAUDE.md template does not state {missing}"
    assert "references/ai-first-rules.md" in text


def test_doc_names_no_dropped_feature():
    # Meridian dropped these; the rules must not describe them.
    text = DOC.read_text(encoding="utf-8").casefold()
    gone = ["life os", "crew", "research toolkit", "kanban", "typed edge", "typed-edge"]
    assert not [g for g in gone if g in text]
