"""The vault layout names live in three places, pinned equal here.

scripts/vault_layout.py is the base. windows/layout.ps1 is the PowerShell copy
(runner and capture). integrations/obsidian-mcp-server/vault_layout.py is the
copy the MCP engine finds first, from its own folder; the server still runs inside
the plugin and imports scripts/ (meridian_env, the ingest guard) as well.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PS_FILE = REPO_ROOT / "windows" / "layout.ps1"
PY_FILE = REPO_ROOT / "scripts" / "vault_layout.py"
MCP_FILE = REPO_ROOT / "integrations" / "obsidian-mcp-server" / "vault_layout.py"

EXPECTED = {
    "projects": "Projects",
    "knowledge": "Knowledge",
    "journal": "Journal",
    "tasks": "Tasks",
    "tasks_human": "Tasks/Human",
    "tasks_archive": "Tasks/Archive",
    "sources_inbox": "Sources/inbox",
    "sources_sessions": "Sources/Sessions",
    "sources_episodes": "Sources/Episodes",
    "sources_library": "Sources/Library",
    "archive": "Archive",
    "bases": "_system/Bases",
    "templates": "_system/Templates",
    "schemas": "_system/schemas",
    "log_file": "log.md",
}


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ps_values(text: str) -> dict[str, str]:
    return dict(re.findall(r"^\s*(\w+)\s*=\s*'([^']*)'\s*$", text, re.M))


def test_python_values_are_the_planned_ones():
    assert _load(PY_FILE, "vault_layout_base").LAYOUT == EXPECTED


def test_mcp_copy_equals_base():
    assert _load(MCP_FILE, "vault_layout_mcp").LAYOUT == _load(PY_FILE, "vault_layout_base").LAYOUT


def test_powershell_copy_equals_base():
    assert _ps_values(PS_FILE.read_text(encoding="utf-8")) == EXPECTED


def _constant_mismatches(path: Path, name: str) -> dict[str, tuple]:
    """Uppercase constants that differ from EXPECTED in the module at path."""
    mod = _load(path, name)
    return {
        key.upper(): (getattr(mod, key.upper(), None), value)
        for key, value in EXPECTED.items()
        if getattr(mod, key.upper(), None) != value
    }


@pytest.mark.parametrize("path", [PY_FILE, MCP_FILE], ids=["base", "mcp"])
def test_constants_match_the_dict(path):
    assert _constant_mismatches(path, "consts_" + path.parent.name) == {}


def test_a_changed_constant_in_the_mcp_copy_fails(tmp_path):
    """Consumers import the uppercase names, so they must be pinned too."""
    text = MCP_FILE.read_text(encoding="utf-8")
    old = 'TEMPLATES = LAYOUT["templates"]'
    assert old in text
    mutated = tmp_path / "vault_layout.py"
    mutated.write_text(text.replace(old, 'TEMPLATES = "Templates"', 1), encoding="utf-8")
    assert _constant_mismatches(mutated, "mut_consts") == {
        "TEMPLATES": ("Templates", "_system/Templates")
    }


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_a_changed_value_in_any_copy_fails_parity(key, tmp_path):
    """The parity check itself must trip when exactly one value differs."""
    base = _load(PY_FILE, "vault_layout_base").LAYOUT
    for src in (PS_FILE, MCP_FILE):
        text = src.read_text(encoding="utf-8")
        old = f"'{EXPECTED[key]}'" if src == PS_FILE else f'"{EXPECTED[key]}"'
        assert old in text, f"{key} not found in {src.name} as {old}"
        mutated = tmp_path / src.name
        mutated.write_text(text.replace(old, old[0] + "Changed" + old[-1], 1), encoding="utf-8")
        got = (
            _ps_values(mutated.read_text(encoding="utf-8"))
            if src == PS_FILE
            else _load(mutated, "mut_" + key).LAYOUT
        )
        assert got != base


def test_setup_copies_layout_with_the_runner():
    setup = (REPO_ROOT / "windows" / "setup.ps1").read_text(encoding="utf-8")
    assert "'layout.ps1'" in setup


@pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")
def test_runner_dir_copy_loads_layout():
    """Dot-sourcing layout.ps1 from the install dir yields every key."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        shutil.copy(PS_FILE, Path(d) / "layout.ps1")
        out = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
             f". '{Path(d) / 'layout.ps1'}'; ($VaultLayout.GetEnumerator() | "
             "ForEach-Object { $_.Key + '=' + $_.Value }) -join ';'"],
            capture_output=True, text=True, timeout=60,
        )
    assert out.returncode == 0, out.stderr
    got = dict(p.split("=", 1) for p in out.stdout.strip().split(";"))
    assert got == EXPECTED
