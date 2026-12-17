"""The session-start hook works from wherever the plugin is installed.

hooks.json runs hooks/load_vault_context.sh through CLAUDE_PLUGIN_ROOT; the script must be there,
executable in git, LF-only and written for bash 3.2 (macOS). The loader finds its own plugin folder
when CLAUDE_PLUGIN_ROOT is unset, in a path with spaces and non-ASCII letters, and needs nothing
beyond the standard library and the plugin's own scripts/.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WRAPPER = REPO / "hooks" / "load_vault_context.sh"
LOADER = REPO / "hooks" / "load_vault_context.py"


def test_hooks_json_runs_the_wrapper_from_the_plugin_root():
    config = json.loads((REPO / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    commands = [h["command"] for group in config["hooks"]["SessionStart"] for h in group["hooks"]]
    assert any("${CLAUDE_PLUGIN_ROOT}/hooks/load_vault_context.sh" in c for c in commands)
    assert WRAPPER.is_file() and LOADER.is_file()


def test_the_wrapper_is_executable_in_git_and_lf_only():
    staged = subprocess.run(["git", "-C", str(REPO), "ls-files", "-s", "hooks/load_vault_context.sh"],
                            capture_output=True, text=True, check=True).stdout
    assert staged.startswith("100755 "), staged
    raw = WRAPPER.read_bytes()
    assert b"\r\n" not in raw
    assert raw.startswith(b"#!/bin/bash\n")  # not `env bash`, which takes one from PATH


def test_the_wrapper_uses_bash_32_features_only():
    body = WRAPPER.read_text(encoding="utf-8")
    code = "\n".join(line for line in body.splitlines() if not line.lstrip().startswith("#"))
    banned = [r"\bmapfile\b", r"\breadarray\b", r"\bdeclare\s+-[A-Za-z]*A", r"\$\{[^}]*,,\}", r"\$\{[^}]*\^\^\}",
              r"\|&", r"&>>", r"\bcoproc\b", r"\$\{[^}]*@[QEPAUuLa]\}"]
    for pattern in banned:
        assert not re.search(pattern, code), pattern


def test_the_wrapper_needs_no_external_commands():
    """Only shell builtins before a Python is found, so a bare PATH still reaches the fallbacks."""
    body = WRAPPER.read_text(encoding="utf-8")
    for tool in ("dirname", "basename", "readlink", "realpath", "sed", "awk", "cat ", "uname", "which "):
        assert tool not in body, tool


def test_the_loader_finds_its_plugin_folder_from_a_copy(tmp_path):
    root = tmp_path / "plug in \u00e9t\u00e9"
    (root / "hooks").mkdir(parents=True)
    shutil.copy2(LOADER, root / "hooks" / LOADER.name)
    shutil.copytree(REPO / "scripts", root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_")) and k != "CLAUDE_PLUGIN_ROOT"}
    env["MERIDIAN_MEM_ENV_FILE"] = str(tmp_path / "missing" / ".env")
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run([sys.executable, "-I", "-S", str(root / "hooks" / LOADER.name)],
                          input=json.dumps({"cwd": str(tmp_path)}).encode("utf-8"), env=env,
                          capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    text = json.loads(proc.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
    assert text == f"**Skill root**: {root.resolve().as_posix()}"


def test_the_loader_imports_only_the_standard_library_and_scripts():
    imported = set(re.findall(r"(?m)^\s*(?:import|from)\s+([A-Za-z_][\w]*)", LOADER.read_text(encoding="utf-8")))
    stdlib = set(getattr(sys, "stdlib_module_names", ())) or {"json", "os", "re", "sys", "pathlib", "__future__"}
    ours = {p.stem for p in (REPO / "scripts").glob("*.py")}
    assert imported - stdlib - ours == set()
