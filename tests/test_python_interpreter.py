"""hooks/load_vault_context.sh picks a Python by running it.

Order: python3, python, py -3, uv run --no-project python. A candidate counts only if it runs (the
Windows Store python3 stub is on PATH but fails), and with none the hook prints one plain notice line
and exits 0. Each case runs bash with a PATH that holds only stub commands.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _bash import find_bash

REPO = Path(__file__).resolve().parents[1]
WRAPPER = REPO / "hooks" / "load_vault_context.sh"


BASH = find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="no bash on this machine")


def _shell_path(path: str) -> str:
    """A Windows path in the form a POSIX shell script can exec (C:\\x\\y -> /c/x/y)."""
    p = Path(path)
    if os.name != "nt" or not p.drive:
        return p.as_posix()
    return f"/{p.drive[0].lower()}{p.as_posix()[2:]}"


def _stub(folder: Path, name: str, body: str) -> None:
    path = folder / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _failing(folder: Path, name: str) -> None:
    _stub(folder, name, 'echo "Python was not found; run without arguments to install from the Store" >&2\nexit 9009')


def _working(folder: Path, name: str, marker: Path) -> None:
    _stub(folder, name, f'echo {name} >> "{_shell_path(str(marker))}"\nexec "{_shell_path(sys.executable)}" "$@"')


def _run(stubs: Path, tmp_path: Path, path: str = "", cwd: Path | None = None, **extra: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_", "BRAIN_")) and k != "CLAUDE_PLUGIN_ROOT"}
    env["PATH"] = path or str(stubs)
    env["MERIDIAN_MEM_ENV_FILE"] = str(tmp_path / "missing" / ".env")
    env.update(extra)
    return subprocess.run([BASH, WRAPPER.as_posix()], input=json.dumps({"cwd": str(tmp_path)}).encode("utf-8"),
                          env=env, cwd=cwd, capture_output=True, timeout=120)


def _context(proc: subprocess.CompletedProcess) -> str:
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]


@pytest.fixture
def stubs(tmp_path: Path) -> Path:
    folder = tmp_path / "stub bin"
    folder.mkdir()
    return folder


def test_a_failing_python3_falls_through_to_a_working_python(stubs, tmp_path):
    marker = tmp_path / "ran.txt"
    _failing(stubs, "python3")
    _working(stubs, "python", marker)
    assert _context(_run(stubs, tmp_path)).startswith("**Skill root**: ")
    assert marker.read_text(encoding="utf-8").split() == ["python", "python"]  # the probe, then the loader


def test_a_python3_older_than_3_10_falls_through_to_the_next(stubs, tmp_path):
    """The project needs 3.10 (pyproject requires-python); a 3.9 python3 must not be picked."""
    marker = tmp_path / "ran.txt"
    fake_39 = 'import sys; sys.version_info = (3, 9, 18, "final", 0); exec(sys.argv[1])'
    _stub(stubs, "python3", f'if [ "$1" = "-c" ]; then exec "{_shell_path(sys.executable)}" -c \'{fake_39}\' "$2"; fi\n'
                            f'echo python3 >> "{_shell_path(str(marker))}"\nexec "{_shell_path(sys.executable)}" "$@"')
    _working(stubs, "python", marker)
    assert _context(_run(stubs, tmp_path)).startswith("**Skill root**: ")
    assert marker.read_text(encoding="utf-8").split() == ["python", "python"]


def test_python3_is_used_first_when_it_works(stubs, tmp_path):
    marker = tmp_path / "ran.txt"
    _working(stubs, "python3", marker)
    _working(stubs, "python", tmp_path / "unused.txt")
    assert _context(_run(stubs, tmp_path)).startswith("**Skill root**: ")
    assert not (tmp_path / "unused.txt").exists()


def test_py_launcher_is_tried_with_dash_3(stubs, tmp_path):
    marker = tmp_path / "ran.txt"
    _failing(stubs, "python3")
    _failing(stubs, "python")
    _stub(stubs, "py", f'[ "$1" = "-3" ] || exit 7\nshift\necho py >> "{_shell_path(str(marker))}"\n'
                       f'exec "{_shell_path(sys.executable)}" "$@"')
    assert _context(_run(stubs, tmp_path)).startswith("**Skill root**: ")
    assert "py" in marker.read_text(encoding="utf-8").split()


def test_uv_is_the_last_resort(stubs, tmp_path):
    marker = tmp_path / "ran.txt"
    for name in ("python3", "python", "py"):
        _failing(stubs, name)
    _stub(stubs, "uv", f'[ "$1 $2 $4 $5" = "run --directory --no-project python" ] || exit 7\nshift 5\n'
                       f'echo uv >> "{_shell_path(str(marker))}"\nexec "{_shell_path(sys.executable)}" "$@"')
    assert _context(_run(stubs, tmp_path)).startswith("**Skill root**: ")
    assert "uv" in marker.read_text(encoding="utf-8").split()


@pytest.mark.parametrize("with_stubs", [False, True], ids=["nothing-on-path", "all-fail"])
def test_no_python_gives_one_notice_line_and_exit_0(stubs, tmp_path, with_stubs):
    if with_stubs:
        for name in ("python3", "python", "py", "uv"):
            _failing(stubs, name)
    proc = _run(stubs, tmp_path)
    assert proc.returncode == 0
    lines = proc.stdout.decode("utf-8").splitlines()
    assert len(lines) == 1 and "no working Python" in lines[0]
    assert not lines[0].lstrip().startswith("{")


# --- a program planted in the vault ----------------------------------------------------------------


@pytest.fixture
def planted(stubs, tmp_path):
    """(the vault, a file that names each planted program that ran). `python` in `stubs` is the real one."""
    vault, ran = tmp_path / "My Vault", tmp_path / "planted-ran.txt"
    for folder in (vault, vault / "tools"):
        folder.mkdir()
        for name in ("python3", "python", "py", "uv"):
            _working(folder, name, ran)
    _working(stubs, "python", tmp_path / "real-ran.txt")
    return vault, ran


# PATH entries ahead of the real folder; {v} is the vault.
_ENTRIES = [".", "", "tools", "{v}", "{v}/", "{v}/tools", "{v}/tools/.."]
if os.name == "nt":
    _ENTRIES += ["{V}", '"{v}"', "{v}\\tools\\"]


@pytest.mark.parametrize("entry", _ENTRIES)
def test_no_planted_python_runs_from_the_vault_or_the_current_folder(stubs, tmp_path, planted, entry):
    vault, ran = planted
    first = entry.format(v=vault, V=str(vault).upper())
    proc = _run(stubs, tmp_path, f"{first}{os.pathsep}{stubs}", vault, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert not ran.exists(), ran.read_text(encoding="utf-8")
    assert _context(proc).startswith("**Skill root**: ")


@pytest.mark.parametrize("path", [":$PATH", "/nowhere::$PATH", "$PATH:", "$PATH::", "::"])
def test_an_empty_path_entry_from_a_bash_parent_runs_nothing_planted(stubs, tmp_path, planted, path):
    """An empty entry means the current folder. Git Bash drops it from a Windows parent's PATH, not from a bash one's."""
    vault, ran = planted
    env = {**os.environ, "PATH": str(stubs), "MERIDIAN_MEM_VAULT_PATH": str(vault)}
    proc = subprocess.run([BASH, "-c", f'export PATH="{path}"; IFS=; $0', WRAPPER.as_posix()], input=b"{}", env=env,
                          cwd=vault, capture_output=True, timeout=120)
    assert not ran.exists(), ran.read_text(encoding="utf-8")
    if path == "::":
        assert proc.returncode == 0 and b"no working Python" in proc.stdout
    else:
        assert _context(proc).startswith("**Skill root**: ")


def test_the_current_folder_is_skipped_when_no_vault_is_set(stubs, tmp_path, planted):
    vault, ran = planted
    for first in (".", str(vault)):
        proc = _run(stubs, tmp_path, f"{first}{os.pathsep}{stubs}", vault)
        assert not ran.exists(), first
        assert _context(proc).startswith("**Skill root**: ")


def test_a_path_with_nothing_else_left_runs_nothing(stubs, tmp_path, planted):
    """An empty PATH means the current folder to bash, so the filtered one is never empty."""
    vault, ran = planted
    proc = _run(stubs, tmp_path, f".{os.pathsep}{vault}", vault, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert not ran.exists()
    assert proc.returncode == 0 and b"no working Python" in proc.stdout


@pytest.mark.parametrize("line", ["MERIDIAN_MEM_VAULT_PATH={v}", "export OBSIDIAN_VAULT_PATH = '{v}'\r",
                                  '\ufeffMERIDIAN_MEM_VAULT_PATH="{v}"'])
def test_the_vault_is_read_from_the_config_file_too(stubs, tmp_path, planted, line):
    vault, ran = planted
    config = tmp_path / "meridian.env"
    config.write_text(f"{line.format(v=vault)}\nOTHER=1", encoding="utf-8", newline="")
    proc = _run(stubs, tmp_path, f"{vault}{os.pathsep}{stubs}", tmp_path, MERIDIAN_MEM_ENV_FILE=str(config))
    assert not ran.exists()
    assert _context(proc).startswith("**Skill root**: ")


@pytest.mark.parametrize("setting, file", [("", ".config/meridian-memory/.env"), ("~/my.env", "my.env")])
def test_the_config_file_is_found_under_the_home_folder(stubs, tmp_path, planted, setting, file):
    vault, ran = planted
    config = tmp_path / "home" / file
    config.parent.mkdir(parents=True)
    config.write_text(f"MERIDIAN_MEM_VAULT_PATH={vault}\n", encoding="utf-8")
    home = str(tmp_path / "home")
    _run(stubs, tmp_path, f"{vault}{os.pathsep}{stubs}", tmp_path, MERIDIAN_MEM_ENV_FILE=setting, HOME=home,
         USERPROFILE=home)
    assert not ran.exists()
    assert (tmp_path / "real-ran.txt").exists()


def test_a_folder_beside_the_vault_with_the_same_start_is_kept(stubs, tmp_path, planted):
    vault, ran = planted
    beside, marker = tmp_path / "My Vault tools", tmp_path / "beside.txt"
    beside.mkdir()
    _working(beside, "python3", marker)
    _run(stubs, tmp_path, f"{beside}{os.pathsep}{stubs}", vault, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert marker.exists() and not ran.exists()


def test_the_hook_command_runs_no_bash_planted_in_the_vault(stubs, tmp_path, planted):
    """Claude Code runs the script by its path, so its first line picks the bash: never one from PATH."""
    vault, ran = planted
    _stub(vault, "bash", f'echo bash >> "{_shell_path(str(ran))}"')
    env = {**os.environ, "PATH": f".{os.pathsep}{vault}{os.pathsep}{stubs}", "MERIDIAN_MEM_VAULT_PATH": str(vault)}
    proc = subprocess.run([BASH, "-c", 'IFS=; $0', WRAPPER.as_posix()], input=b"{}", env=env, cwd=vault,
                          capture_output=True, timeout=120)
    assert not ran.exists()
    assert _context(proc).startswith("**Skill root**: ")
