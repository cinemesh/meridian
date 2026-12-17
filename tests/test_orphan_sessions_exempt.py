"""Archived session records (Knowledge/Sessions/) are never linked, by design.

The nightly archives absorbed inbox captures there; nothing is meant to link them and `index.md`
must not list them, so an orphan finding on each one would recur forever in a vault behaving as
documented. The exemption is nested (Knowledge/Sessions/), not the whole of Knowledge/.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import vault_health  # noqa: E402


def _write(vault, rel, body="body"):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: session\ndate: 2026-11-20\n---\n\n{body}\n", encoding="utf-8")


def _orphans(vault):
    notes = vault_health.load_vault(vault)
    return sorted(f for i in vault_health.check_orphans(notes) for f in i["files"])


def test_session_records_are_not_orphans(tmp_path):
    for n in (1, 2, 3):
        _write(tmp_path, f"Knowledge/Sessions/2026-11-2{n} - auto-2026-11-2{n}-abc{n}.md")
    assert _orphans(tmp_path) == []


def test_exemption_is_not_the_whole_knowledge_folder(tmp_path):
    _write(tmp_path, "Knowledge/Sessions/2026-11-21 - auto.md")
    _write(tmp_path, "Knowledge/Lonely Fact.md")
    assert _orphans(tmp_path) == ["Knowledge/Lonely Fact.md"]


def test_a_sessions_folder_elsewhere_is_still_checked(tmp_path):
    _write(tmp_path, "Projects/Sessions/stray.md")
    _write(tmp_path, "Sessions/stray2.md")
    assert _orphans(tmp_path) == ["Projects/Sessions/stray.md", "Sessions/stray2.md"]


def test_wiki_layout_nested_prefix_and_case(tmp_path):
    _write(tmp_path, "wiki/knowledge/sessions/x.md")
    _write(tmp_path, "knowledge/Sessions/y.md")
    assert _orphans(tmp_path) == []
