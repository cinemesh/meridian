"""Which files the note-check hook looks at (scope and the vault setting).

Every fixture here is a note that breaks R1, so silence means the hook skipped it and a finding
means it was checked. The hook runs as a subprocess on this interpreter.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "validate_note.py"
SETTING_FAMILIES = ("OBSIDIAN_", "MERIDIAN_MEM_", "AI_FIRST_")
BROKEN = "No front matter at all.\n"


def run(file: Path | str, env_extra: dict[str, str], home: Path) -> tuple[int, str]:
    env = dict(os.environ)
    for name in [n for n in env if n.upper().startswith(SETTING_FAMILIES)]:
        del env[name]
    env["MERIDIAN_MEM_ENV_FILE"] = str(home / "absent" / ".env")
    env |= env_extra
    payload = {"tool_name": "Edit", "tool_input": {"file_path": str(file)}}
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload).encode(),
                          capture_output=True, env=env, timeout=60)
    return done.returncode, done.stdout.decode("utf-8")


def put(vault: Path, rel: str, text: str = BROKEN) -> Path:
    path = vault / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def checked(out: str) -> bool:
    return bool(out.strip()) and "- R1" in json.loads(out)["reason"]


@pytest.fixture()
def vault(tmp_path: Path) -> Path:
    folder = tmp_path / "vault"
    folder.mkdir()
    return folder


def test_note_inside_the_vault_is_checked(vault, tmp_path):
    code, out = run(put(vault, "Knowledge/n.md"), {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path)
    assert code == 0 and checked(out)


def test_new_setting_name_is_read(vault, tmp_path):
    code, out = run(put(vault, "Projects/p.md"), {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path)
    assert code == 0 and checked(out)


def test_file_outside_the_vault_is_silent(vault, tmp_path):
    outside = tmp_path / "elsewhere" / "n.md"
    outside.parent.mkdir()
    outside.write_text(BROKEN, encoding="utf-8")
    assert run(outside, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path) == (0, "")


def test_sibling_folder_sharing_the_prefix_is_outside(vault, tmp_path):
    twin = tmp_path / "vault-old" / "n.md"
    twin.parent.mkdir()
    twin.write_text(BROKEN, encoding="utf-8")
    assert run(twin, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path) == (0, "")


def test_no_vault_setting_is_silent(vault, tmp_path):
    assert run(put(vault, "Knowledge/n.md"), {}, tmp_path) == (0, "")


@pytest.mark.parametrize("where", [
    "Knowledge/n.txt",
    "_system/Templates/x.md",
    "_system/Bases/b.md",
    "log.md",
    "index.md",
    "Home.md",
    "_CLAUDE.md",
    "Tasks/Agent to-dos.md",
    "Archive/Logs/2026-12.md",
    ".obsidian/x.md",
    ".git/x.md",
    ".trash/x.md",
    ".claude/x.md",
    ".claude-runs/ledger/x.md",
    "Projects/_trash/x.md",
    "Knowledge/node_modules/x.md",
])
def test_out_of_scope_paths_are_silent(vault, tmp_path, where):
    assert run(put(vault, where), {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path) == (0, "")


@pytest.mark.parametrize("rel", ["Tasks/Human/t.md", "Archive/old.md", "Journal/2026-12-07.md"])
def test_neighbours_of_skipped_paths_are_checked(vault, tmp_path, rel):
    code, out = run(put(vault, rel), {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path)
    assert code == 0 and checked(out)


@pytest.mark.skipif(os.name != "nt", reason="drive letters and case folding are Windows behaviour")
def test_windows_spelling_of_vault_and_file_differ(vault, tmp_path):
    note = put(vault, "Knowledge/n.md")
    setting = str(vault).lower().replace("\\", "/")
    given = str(note).upper().replace("/", "\\")
    code, out = run(given, {"MERIDIAN_MEM_VAULT_PATH": setting}, tmp_path)
    assert code == 0 and checked(out)


@pytest.mark.skipif(os.name != "nt", reason="the /c/ spelling is Git Bash on Windows")
def test_msys_drive_spelling_of_the_vault(vault, tmp_path):
    note = put(vault, "Knowledge/n.md")
    drive, rest = str(vault).split(":", 1)
    setting = "/" + drive.lower() + rest.replace("\\", "/")
    code, out = run(note, {"MERIDIAN_MEM_VAULT_PATH": setting}, tmp_path)
    assert code == 0 and checked(out)


def test_vault_only_in_the_config_file(vault, tmp_path):
    config = tmp_path / "config" / ".env"
    config.parent.mkdir()
    config.write_text(f'MERIDIAN_MEM_VAULT_PATH="{vault}"\n', encoding="utf-8")
    code, out = run(put(vault, "Knowledge/n.md"), {"MERIDIAN_MEM_ENV_FILE": str(config)}, tmp_path)
    assert code == 0 and checked(out)
