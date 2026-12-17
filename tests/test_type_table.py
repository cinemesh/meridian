"""The rules doc's note types match the folder map and what the code writes.

The doc's `## Note types` table and references/folder-map.md must list the same types in the same
rooms, and each room is a key of scripts/vault_layout.py's LAYOUT. Every `type:` that a command,
a bootstrap template, a runner prompt or capture writes must be one of those types.
"""

from __future__ import annotations

import re

import pytest
from _rules_doc import (
    REPO,
    cell,
    folder_map_rows,
    have_powershell,
    load_module,
    rendered_prompts,
    type_rows,
)

LAYOUT = load_module("types_vault_layout", REPO / "scripts" / "vault_layout.py").LAYOUT

# The find command shows `type: none` for a hit that has no type; it is a label, not a type it writes.
NOT_WRITTEN = {"none"}
# In a prompt a written type ends its clause ("type: review, date: ...", "(type: extract)"); prose such
# as "the note's type: names its schema" goes on with another word and is not a type.
TYPE_VALUE = re.compile(r"\btype:\s*\"?([a-z][a-z0-9-]*)\"?(?=[,;:.)\n]|$)")


def _doc_pairs() -> set[tuple[str, str]]:
    return {(cell(r["type"]), cell(r["room"])) for r in type_rows()}


def _doc_types() -> set[str]:
    return {t for t, _ in _doc_pairs()}


def test_doc_types_equal_the_folder_map_types():
    fm = {cell(r["type"]) for r in folder_map_rows()}
    assert _doc_types() == fm, f"only in the doc: {sorted(_doc_types() - fm)}; only in the map: {sorted(fm - _doc_types())}"


def test_doc_rooms_match_the_folder_map_and_are_layout_keys():
    bad = sorted(room for _, room in _doc_pairs() if room not in LAYOUT)
    assert not bad, f"rooms that are not LAYOUT keys: {bad}"
    fm = {(cell(r["type"]), cell(r["room"])) for r in folder_map_rows()}
    assert _doc_pairs() == fm, f"only in the doc: {sorted(_doc_pairs() - fm)}; only in the map: {sorted(fm - _doc_pairs())}"


def test_every_row_says_its_extra_keys():
    empty = [cell(r["type"]) for r in type_rows() if not r["extra keys"].strip()]
    assert not empty, f"rows with an empty extra-keys cell (write 'none' if there are none): {empty}"


def _command_types() -> set[str]:
    found = set()
    for p in sorted((REPO / "commands").rglob("*.md")):
        found |= set(re.findall(r"`type:\s*([a-z][a-z0-9-]*)`", p.read_text(encoding="utf-8")))
    return found - NOT_WRITTEN


def _template_types() -> set[str]:
    boot = load_module("bootstrap_vault_types", REPO / "scripts" / "bootstrap_vault.py")
    texts = [v for k, v in vars(boot).items() if k.endswith("_TEMPLATE") and isinstance(v, str)]
    assert texts, "bootstrap_vault.py has no *_TEMPLATE constants"
    return {m.group(1) for t in texts for m in re.finditer(r"^type:\s*\"?([a-z][a-z0-9-]*)", t, re.M)}


def _capture_types() -> set[str]:
    src = (REPO / "windows" / "capture" / "brain-capture.ps1").read_text(encoding="utf-8")
    return set(re.findall(r"'type: ([a-z][a-z0-9-]*)'", src))


def test_types_commands_write_are_known():
    found = _command_types()
    assert {"adr", "dev-log", "deposit"} <= found, sorted(found)
    assert not found - _doc_types(), sorted(found - _doc_types())


def test_types_bootstrap_templates_write_are_known():
    found = _template_types()
    assert not found - _doc_types(), sorted(found - _doc_types())


def test_types_capture_writes_are_known():
    found = _capture_types()
    assert {"episode", "extract"} <= found, sorted(found)
    assert not found - _doc_types(), sorted(found - _doc_types())


@pytest.mark.skipif(not have_powershell(), reason="the runner's prompts are rendered by Windows PowerShell")
def test_types_runner_prompts_write_are_known():
    found = {m.group(1) for p in rendered_prompts().values() for m in TYPE_VALUE.finditer(p)}
    assert {"review", "health"} <= found, sorted(found)
    assert not found - _doc_types(), sorted(found - _doc_types())


@pytest.mark.parametrize("text, found", [
    ("Frontmatter: type: review, date: YYYY-MM-DD", {"review"}),
    ("An extract (type: extract) is cited", {"extract"}),
    ("The note's type: names its schema", set()),
])
def test_prompt_type_matcher(text, found):
    assert {m.group(1) for m in TYPE_VALUE.finditer(text)} == found
