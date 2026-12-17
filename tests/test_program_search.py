"""No program is ever taken from the current folder or the vault.

A vault holds files that an agent, a sync or a shared folder wrote. Windows looks for a bare program name in
the current folder before PATH (cmd.exe for an npm shim's `node`, CreateProcess for `git`), and uv takes a
`.venv` it finds there, so each launch is tried here from a scratch vault that holds stand-ins of those names.
NoDefaultCurrentDirectoryInExePath is cleared first: a test started from Claude Code inherits it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import program_search  # noqa: E402

from scripts.ingest import launch as L  # noqa: E402

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows program lookup")
SEP = os.pathsep


def _program(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path = folder / f"{name}.cmd"
        path.write_text(f"@echo {text}\n", encoding="ascii")
    else:
        path = folder / name
        path.write_text(f"#!/bin/sh\necho {text}\n", encoding="ascii")
        path.chmod(0o755)
    return path


@pytest.fixture
def planted(tmp_path, monkeypatch):
    """The current folder is a vault holding node, git, uv and claude; the real ones are on PATH."""
    vault, real = tmp_path / "vault", tmp_path / "real"
    for name in ("node", "git", "uv", "claude"):
        _program(vault, name, "9.9.9-PLANTED")
        _program(real, name, "1.1.1")
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.chdir(vault)
    return vault, real


def test_find_program_skips_the_current_folder_and_the_vault(planted):
    vault, real = planted
    for path in (f"{real}", f".{SEP}{real}", f"{SEP}{SEP}{real}", f"{vault}{SEP}{real}",
                 f"{vault / 'x' / '..'}{SEP}{real}"):
        found = program_search.find_program("git", path, vault)
        assert found and Path(found).parent == real, path
    assert program_search.find_program("git", f".{SEP}{vault}", vault) is None
    assert program_search.find_program("no-such-program", str(real), vault) is None


def test_search_path_keeps_the_other_folders_in_order(tmp_path):
    a, b = str(tmp_path / "a"), str(tmp_path / "vault-tools")
    assert program_search.search_path(f"{a}{SEP}.{SEP}{b}{SEP}", tmp_path / "vault") == f"{a}{SEP}{b}"


@windows_only
def test_pinned_process_finds_git_on_path_not_in_the_vault(planted, tmp_path):
    """CreateProcess looks in the current folder for `git.exe`: a copy of a system program stands in for it."""
    vault, _ = planted
    shutil.copy(Path(os.environ["SYSTEMROOT"]) / "System32" / "whoami.exe", vault / "git.exe")
    code = (f"import subprocess, sys; sys.path.insert(0, {str(REPO / 'scripts')!r}); import program_search\n"
            "def version():\n"
            "    return subprocess.run(['git', '--version'], capture_output=True, text=True).stdout\n"
            "before = version(); program_search.pin_program_search(); print('git version' in before, "
            "'git version' in version())")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=vault)
    assert done.stdout.split() == ["False", "True"], done.stderr


@windows_only
def test_an_ingest_session_through_an_npm_shim_never_runs_node_from_the_vault(planted, tmp_path):
    vault, real = planted
    (real / "claude.cmd").write_text('@node "%~dp0\\cli.js" %*\n', encoding="ascii")
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "USERPROFILE", "TEMP") if k in os.environ}
    env["PATH"] = f".;{real};{env['SYSTEMROOT']}\\System32"
    launch = L.prepare("extract", vault=vault, run=tmp_path / "run", environ=env)
    assert L.cli_version(launch) == "1.1.1"
    assert L._start(launch, "x", 60).stdout.strip() == "1.1.1"


@windows_only
def test_the_compaction_hook_never_takes_powershell_from_the_vault(planted):
    vault, _ = planted
    _program(vault, "powershell", "PLANTED")
    code = (f"import sys; sys.path.insert(0, {str(REPO / 'hooks')!r}); import load_vault_context as h; "
            "print(h.find_powershell())")
    env = dict(os.environ, PATH=f".;{os.environ['PATH']}")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=vault, env=env)
    found = Path(done.stdout.strip())
    assert found.is_absolute() and vault not in found.parents, done.stdout + done.stderr


# --- uv and a .venv in the session's folder -------------------------------------------------------

NO_PROJECT = ("hooks/hooks.json", "hooks/load_vault_context.sh", ".claude-plugin/plugin.json",
              "windows/setup.ps1", "windows/migrate-layout.ps1")


def test_every_shipped_uv_run_without_a_project_names_its_folder():
    """`uv run --no-project` uses a `.venv` in the current folder or above it, so a shipped call passes
    --directory (the plugin's own folder); without one it would run a Python the vault holds."""
    for rel in NO_PROJECT:
        text = (REPO / rel).read_text(encoding="utf-8")
        if rel.endswith("plugin.json"):
            args = json.loads(text)["mcpServers"]["vault"]["args"]
            assert args[args.index("--directory") + 1] == "${CLAUDE_PLUGIN_ROOT}"
            continue
        calls = [ln for ln in text.splitlines() if "uv" in ln and " run " in ln and "--no-project" in ln
                 and not ln.lstrip().startswith(("#", "printf"))]
        assert calls, f"{rel}: no uv call found; update this test"
        for line in calls:
            assert "--directory" in line, f"{rel}: {line.strip()}"


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_the_note_check_hook_ignores_a_venv_in_the_vault(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    made = subprocess.run(["uv", "venv", "-q", "--no-project", "--python", "3.13", str(vault / ".venv")],
                          capture_output=True, text=True)
    if made.returncode:
        pytest.skip(f"no Python 3.13 for uv here: {made.stderr.strip()[:80]}")
    hooks = json.loads((REPO / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    command = hooks["PostToolUse"][0]["hooks"][0]["command"]
    args = command.replace('"${CLAUDE_PLUGIN_ROOT}/hooks/validate_note.py"', "").replace(
        '"${CLAUDE_PLUGIN_ROOT}"', "ROOT").split()
    args = [str(REPO) if a == "ROOT" else a for a in args]
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    done = subprocess.run([*args, "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True,
                          cwd=vault, env=env)
    assert done.returncode == 0, done.stderr
    assert vault.resolve() not in Path(done.stdout.strip()).resolve().parents


def test_search_path_touches_no_disk(tmp_path, monkeypatch):
    """The vault argument may still be an unchecked network path; looking at one signs in to its server."""
    def touched(*a, **k):
        raise AssertionError(f"disk read: {a}")
    for name in ("resolve", "stat", "exists", "is_dir"):
        monkeypatch.setattr(Path, name, touched)
    for name in ("stat", "lstat", "listdir", "scandir"):
        monkeypatch.setattr(os, name, touched)
    folder = str(tmp_path)
    assert program_search.search_path(folder, "\\\\evil\\share" if os.name == "nt" else "/evil") == folder


# --- every entry point uses the lookup ------------------------------------------------------------

V = "the-vault"
# Each shipped Python script that starts programs itself: its arguments, and the vault it must keep out.
PINNED = {
    "hooks/load_vault_context.py": ([], V),
    "integrations/obsidian-mcp-server/server.py": ([], V),
    "scripts/eval/recall_replay.py": (["compare", "a", "b", "--tolerances", "t"], None),  # has no vault of its own
    "scripts/fold_check.py": (["--vault", V, "--since", "x"], V),
    "scripts/ingest/fetch.py": (["--vault", V, "--check-tools"], V),
    "scripts/ingest/fold.py": (["--vault", V, "--domain", "d", "--knowledge", "k", "--source", "s", "--runs", "r"], V),
    "scripts/ingest/ingest.py": (["--vault", V, "--status", "x"], V),
    "scripts/ingest/launch.py": (["--vault", V, "--run", "r", "extract"], V),
    "scripts/migrate_layout.py": (["--path", V], V),
}
# Started only inside a script above.
LIBRARIES = {"integrations/obsidian-mcp-server/vault_ops.py"}
# Site tools: take no vault and start a headless browser by its full install path.
SITE_NO_VAULT = {"site/shots.py", "site/check_overflow.py"}
STARTS_PY = re.compile(r"^\s*(?:import|from) subprocess\b|\bos\.(?:system|popen|startfile|spawn\w+|exec[lv]\w*)\(|"
                       r"\bcreate_subprocess_", re.M)


def _shipped(pattern: str) -> dict[str, str]:
    files = subprocess.run(["git", "-C", str(REPO), "ls-files", pattern], capture_output=True, text=True, check=True)
    return {rel: (REPO / rel).read_text(encoding="utf-8-sig") for rel in files.stdout.splitlines()
            if "tests" not in rel.split("/")}


def test_the_python_list_names_every_script_that_starts_programs():
    """A new one fails here: call pin_program_search first in it, then add it to PINNED."""
    assert {rel for rel, text in _shipped("*.py").items() if STARTS_PY.search(text)} \
        == PINNED.keys() | LIBRARIES | SITE_NO_VAULT


# Runs a script as a program, with the lookup and every start replaced: whichever comes first ends it. Both raise a
# BaseException, which no `except Exception` on the way can hide.
FIRST = """
import runpy, subprocess, sys
root, rel, *argv = sys.argv[1:]
sys.path[:0] = [root, f"{root}/scripts"]
import program_search, scripts.program_search
def first(what):
    def stop(*args, **kwargs):
        raise SystemExit(" ".join([what, *map(str, args)]))
    return stop
program_search.pin_program_search = scripts.program_search.pin_program_search = first("pinned")
subprocess.Popen.__init__ = first("started")
sys.argv = [rel, *argv]
runpy.run_path(f"{root}/{rel}", run_name="__main__")
"""


@pytest.mark.parametrize("rel", PINNED)
def test_each_python_entry_point_pins_the_lookup_before_it_starts_anything(rel, tmp_path):
    if rel.endswith("server.py"):
        pytest.importorskip("mcp")
    argv, vault = PINNED[rel]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PLUGIN_ROOT"} | {"MERIDIAN_MEM_VAULT_PATH": V}
    done = subprocess.run([sys.executable, "-c", FIRST, str(REPO), rel, *argv], input="{}", capture_output=True,
                          text=True, cwd=tmp_path, env=env, timeout=120)
    assert done.stderr.splitlines()[-1:] == [f"pinned {vault}" if vault else "pinned"], done.stdout + done.stderr


# The line of each shipped PowerShell script that starts programs which turns the lookup on: loading
# brain-capture.ps1 does it, for the vault passed in.
PS_PINNED = {
    "windows/capture/brain-capture.ps1":
        "Protect-ProgramSearch $(if ($Vault) { $Vault } else { Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH' })",
    "windows/migrate-layout.ps1": r". (Join-Path $PSScriptRoot 'capture\brain-capture.ps1') -Lib -Vault $Vault",
    "windows/scheduled/run-agent.ps1":
        "& { param($v) . (Join-Path $PSScriptRoot 'brain-capture.ps1') -Lib -Vault $v } $Vault",
    "windows/scheduled/run-pass.ps1":
        ". (Join-Path $PSScriptRoot 'brain-capture.ps1') -Lib -Vault $Vault -Trigger $Trigger",
    "windows/setup.ps1": "Protect-ProgramSearch $VaultPath",
}
PS_NO_VAULT = {"scripts/ingest/run-fetch-replay.ps1"}  # a developer's check on a throwaway vault
STARTS_PS = re.compile(r"&\s*(?:git|uv|claude|powershell|taskkill|\$(?:git|uv|claude|exe))\b|ProcessStartInfo|"
                       r"Win32_Process -MethodName Create|Start-Process")
PS_FUNCTION = re.compile(r"^function [^\n]*\{[^\n]*\}[ \t]*$|^function .*?^\}", re.M | re.S)


def _ps_code(text: str) -> str:
    return re.sub(r"(?m)^\s*#.*$", "", text)


def test_the_powershell_list_names_every_script_that_starts_programs():
    found = {rel for rel, text in _shipped("*.ps1").items() if STARTS_PS.search(_ps_code(text))}
    assert found == PS_PINNED.keys() | PS_NO_VAULT


@pytest.mark.parametrize("rel", PS_PINNED)
def test_each_powershell_entry_point_pins_the_lookup_before_it_starts_anything(rel):
    body = PS_FUNCTION.sub("", _ps_code((REPO / rel).read_text(encoding="utf-8-sig")))  # what runs on its own
    lines = body.splitlines()
    assert PS_PINNED[rel] in lines, f"{rel} no longer turns the lookup on"
    early = [ln for ln in lines[:lines.index(PS_PINNED[rel])] if STARTS_PS.search(ln)]
    assert early == []


# --- the two copies of the rule -------------------------------------------------------------------

@windows_only
def test_the_powershell_and_python_copies_keep_the_same_folders(tmp_path, monkeypatch):
    """One PATH entry at a time, so a difference names its entry. Not compared: an 8.3 short name, which only
    PowerShell sees through (Python reads nothing from the disk)."""
    v = str(tmp_path / "My Vault")
    slashed, share = v.replace("\\", "/"), r"\\server\share"
    entries = [
        "", " ", ".", "..", "tools", r".\tools", "C:", "C:tools", r"\tools", "/tools", r"~\bin", r"%USERPROFILE%\bin",
        v, v.upper(), v.lower(), f'"{v}"', f" {v} ", slashed, v + "\\", v + "\\\\", v + ".", v + r"\x\..",
        v + r"\x\..\..", v + r"\..\My Vault\tools", v + r"\tools", f'"{v}\\tools"', slashed + "/tools/",
        v + "-tools", v + " tools", str(tmp_path), "C:\\", "C:/", r"C:\Windows\System32", '"C:\\Program Files\\Git\\cmd"',
        r"c:\windows", share, share + r"\tools", share + "-2", "//server/share/tools",
    ]
    vaults = ["", v, v + "\\", slashed, v.upper(), v + r"\x\..", share, "My Vault"]
    cases = [[vault, entry] for vault in vaults for entry in entries]
    cases += [[v, ";".join(entries)], [v, ""], [v, ";;"]]
    (tmp_path / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    script = (f". '{REPO / 'windows' / 'capture' / 'brain-capture.ps1'}' -Lib\n"
              "$cases = ConvertFrom-Json ([IO.File]::ReadAllText(\"$PWD\\cases.json\"))\n"
              "$kept = @(foreach ($c in $cases) { $env:PATH = $c[1]; Protect-ProgramSearch $c[0]; [string]$env:PATH })\n"
              "[IO.File]::WriteAllText(\"$PWD\\kept.json\", (ConvertTo-Json -InputObject $kept))\n"
              "[Console]::Write($env:NoDefaultCurrentDirectoryInExePath)\n")
    (tmp_path / "ask.ps1").write_text(script, encoding="utf-8-sig")
    powershell = program_search.find_program("powershell")
    done = subprocess.run([powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "ask.ps1"],
                          capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert (done.returncode, done.stdout) == (0, "1"), done.stderr
    theirs = json.loads((tmp_path / "kept.json").read_text(encoding="utf-8"))
    monkeypatch.chdir(tmp_path)  # a relative vault is one below the current folder, for both
    ours = [program_search.search_path(entry, vault) for vault, entry in cases]
    assert len(theirs) == len(cases)
    assert [(c, t, o) for c, t, o in zip(cases, theirs, ours, strict=True) if t != o] == []
    assert any(ours) and not all(ours)
