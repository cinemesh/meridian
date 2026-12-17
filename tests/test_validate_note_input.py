"""The note-check hook's input, opt-outs, wiring and speed.

The hook runs as a subprocess on this interpreter; only the speed check loads it in-process, so a
slow machine's process start does not decide it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "validate_note.py"
SETTING_FAMILIES = ("OBSIDIAN_", "MERIDIAN_MEM_", "AI_FIRST_")
CLEAN = ("---\ntype: note\ndate: 2026-12-07\ntags: [fixture]\nai-first: true\n---\n\n"
         "## For future agent\nA synthetic note made for the hook tests.\n")
DASHED = CLEAN + "Prices rose \u2014 twice.\n"


def run(stdin: bytes, env_extra: dict[str, str], home: Path) -> tuple[int, str, str]:
    env = dict(os.environ)
    for name in [n for n in env if n.upper().startswith(SETTING_FAMILIES)]:
        del env[name]
    env["MERIDIAN_MEM_ENV_FILE"] = str(home / "absent" / ".env")
    env |= env_extra
    done = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, env=env,
                          timeout=60)
    return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")


def payload(**fields) -> bytes:
    return json.dumps(fields).encode("utf-8")


@pytest.fixture()
def vault(tmp_path: Path) -> Path:
    folder = tmp_path / "vault"
    (folder / "Knowledge").mkdir(parents=True)
    (folder / "Knowledge" / "dashed.md").write_text(DASHED, encoding="utf-8")
    (folder / "Knowledge" / "clean.md").write_text(CLEAN, encoding="utf-8")
    return folder


def test_tool_without_a_path_key_exits_1_naming_the_keys(vault, tmp_path):
    code, out, err = run(payload(tool_name="Write", tool_input={"content": "x"}),
                         {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path)
    assert code == 1 and out == ""
    assert len(err.strip().splitlines()) == 1 and "content" in err


@pytest.mark.parametrize("stdin", [b"not json", b"", b"[1, 2]", payload(tool_input={"file_path": "x.md"})])
def test_unreadable_input_or_no_tool_name_is_silent(vault, tmp_path, stdin):
    assert run(stdin, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path) == (0, "", "")


def test_bom_before_the_json_is_tolerated(vault, tmp_path):
    body = b"\xef\xbb\xbf" + payload(tool_name="Write",
                                    tool_input={"file_path": str(vault / "Knowledge" / "dashed.md")})
    code, out, _ = run(body, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path)
    assert code == 0 and "- R4" in out


def test_nul_in_the_path_is_silent(vault, tmp_path):
    bad = str(vault / "Knowledge") + "/a" + chr(0) + "b.md"
    body = payload(tool_name="Write", tool_input={"file_path": bad})
    assert run(body, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path) == (0, "", "")


@pytest.mark.parametrize("shape", ["filePath", "notebook_path", "top_level"])
def test_other_path_keys_are_checked(vault, tmp_path, shape):
    note = str(vault / "Knowledge" / "dashed.md")
    if shape == "top_level":
        body = payload(tool_name="create_file", tool_input={}, file_path=note)
    else:
        body = payload(tool_name="Write", tool_input={shape: note})
    code, out, _ = run(body, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path)
    assert code == 0 and "- R4" in json.loads(out)["reason"]


def test_clean_note_through_edit_is_silent(vault, tmp_path):
    body = payload(tool_name="Edit", tool_input={"file_path": str(vault / "Knowledge" / "clean.md")})
    assert run(body, {"MERIDIAN_MEM_VAULT_PATH": str(vault)}, tmp_path) == (0, "", "")


@pytest.mark.parametrize("setting", [
    {"MERIDIAN_MEM_SKIP_CHECKS": "5"},
    {"MERIDIAN_MEM_SKIP_CHECKS": "R4"},
    {"MERIDIAN_MEM_SKIP_CHECKS": "R4"},
    {"MERIDIAN_MEM_SKIP_CHECKS": " r2 , r4 "},
])
def test_skip_setting_silences_r4(vault, tmp_path, setting):
    body = payload(tool_name="Write", tool_input={"file_path": str(vault / "Knowledge" / "dashed.md")})
    assert run(body, {"MERIDIAN_MEM_VAULT_PATH": str(vault), **setting}, tmp_path) == (0, "", "")


def test_skip_setting_leaves_other_rules(vault, tmp_path):
    body = payload(tool_name="Write", tool_input={"file_path": str(vault / "Knowledge" / "dashed.md")})
    code, out, _ = run(body, {"MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_SKIP_CHECKS": "R1,6"},
                       tmp_path)
    assert code == 0 and "- R4" in out


def test_skip_setting_from_the_config_file(vault, tmp_path):
    config = tmp_path / "config.env"
    config.write_text(f"MERIDIAN_MEM_VAULT_PATH={vault}\nMERIDIAN_MEM_SKIP_CHECKS=R4\n", encoding="utf-8")
    body = payload(tool_name="Write", tool_input={"file_path": str(vault / "Knowledge" / "dashed.md")})
    assert run(body, {"MERIDIAN_MEM_ENV_FILE": str(config)}, tmp_path) == (0, "", "")


def test_hooks_json_runs_the_python_hook():
    entries = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    (post,) = entries["PostToolUse"]
    assert post["matcher"] == "Write|Edit|MultiEdit|NotebookEdit|create_file"
    (hook,) = post["hooks"]
    assert hook["timeout"] == 10
    assert hook["command"] == ('uv run --directory "${CLAUDE_PLUGIN_ROOT}" --no-project --python 3.13 python '
                               '"${CLAUDE_PLUGIN_ROOT}/hooks/validate_note.py"')


def test_no_pointer_to_the_old_hook_remains():
    gone = ("_" + "bash", "validate" + "-ai-first")
    files = [*(ROOT / "hooks").rglob("*"), *(ROOT / "tests").glob("test_validate_note_*.py")]
    for path in (p for p in files if p.is_file() and p.suffix in (".py", ".json", ".sh", ".ps1")):
        text = path.read_text(encoding="utf-8", errors="replace")
        assert not any(name in text for name in gone), path


def test_a_200_kb_note_checks_in_under_a_second(vault, monkeypatch):
    spec = importlib.util.spec_from_file_location("validate_note_under_test", HOOK)
    assert spec and spec.loader
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    line = "Ordinary prose \u2014 with [[A link]], a \u201cquote\u201d and words enough to fill it.\n"
    big = vault / "Knowledge" / "big.md"
    big.write_text(CLEAN + line * (200_000 // len(line)), encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(vault.resolve()))
    start = time.perf_counter()
    message = hook.check(str(big), "")
    took = time.perf_counter() - start
    assert "- R4" in message
    assert took < 1.0, took
