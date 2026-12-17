"""Link counting in vault_health skips code, and only code.

A backtick span stops at the end of its line, so a single unmatched backtick
must not hide the wikilinks that follow it.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from vault_health import _strip_code  # noqa: E402


def test_an_unmatched_backtick_leaves_later_links_visible():
    note = "it's a `broken span\nsee [[target]] for more\nand a later ` tick\n"
    kept = _strip_code(note)
    assert "[[target]]" in kept


def test_real_code_is_hidden_and_prose_links_stay():
    note = "prose [[kept]] and `[[example]]`\n```\n[[fenced]]\n```\n"
    kept = _strip_code(note)
    assert "[[kept]]" in kept
    assert "[[example]]" not in kept
    assert "[[fenced]]" not in kept
