"""Redaction for pasted text and local files: the capture's rules, through the existing
Python port.

integrations/obsidian-mcp-server/meridian_redact.py already ports brain-capture.ps1's $RedactRules
and entropy catch-all, checked rule for rule by tests/test_meridian_recall_facts.py. It is loaded by
file path because the MCP server folder is not a package.
tests/fixtures/ingest/redaction-parity.json pins the outputs at a capture tag.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_PORT = (
    Path(__file__).resolve().parents[2]
    / "integrations"
    / "obsidian-mcp-server"
    / "meridian_redact.py"
)
_spec = importlib.util.spec_from_file_location("_ingest_meridian_redact", _PORT)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def redact(text: str) -> str:
    return _mod.redact(text)
