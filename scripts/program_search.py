"""Where a program may be found: PATH only, never the current folder or the vault.

Windows looks for a bare program name in the current folder before PATH, and the current folder is often the
vault, whose files an agent, a sync or a shared folder can write. The PowerShell twin is Protect-ProgramSearch in
windows/capture/brain-capture.ps1; tests/test_program_search.py compares the two. The session loader applies the
rule in hooks/load_vault_context.sh, before it has a Python.

Standard library only, and it reads no settings: the confined launcher (scripts/ingest/launch.py) uses it too.
"""

from __future__ import annotations

import os
from pathlib import Path

# Set to anything, it makes cmd.exe (an npm shim's `node`) and CreateProcess skip the current folder.
NO_CURRENT_DIR = "NoDefaultCurrentDirectoryInExePath"


def _is_absolute(folder: str) -> bool:
    if os.name != "nt":
        return folder.startswith("/")
    drive, rest = os.path.splitdrive(folder)
    return drive.startswith(("\\\\", "//")) or bool(drive and rest[:1] in ("\\", "/"))


def _spelled(folder: str | Path) -> str:
    """`folder` absolute, in one spelling, with a closing separator. Reads nothing from the disk."""
    return os.path.normcase(os.path.abspath(folder)).rstrip("\\/") + os.sep  # noqa: PTH100 - resolve() reads it


def search_path(path: str, vault: str | Path = "") -> str:
    """`path` (a PATH value) without its relative and empty entries and without any folder in `vault`.
    Compared as text: `vault` may not be checked yet, and touching a network path signs in to its server."""
    root = _spelled(vault) if str(vault) else ""
    kept = []
    for entry in path.split(os.pathsep):
        folder = entry.strip().strip('"')
        if not _is_absolute(folder):
            continue
        if root and _spelled(folder).startswith(root):
            continue
        kept.append(entry)
    return os.pathsep.join(kept)


def find_program(name: str, path: str | None = None, vault: str | Path = "") -> str | None:
    """The full path of the program `name` on `path` (default: PATH), never from the current folder or
    `vault`. shutil.which is not used: before Python 3.12 it always tries the current folder first."""
    path = os.environ.get("PATH", "") if path is None else path
    endings = [""]
    if os.name == "nt":
        known = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        endings = known if not name.lower().endswith(tuple(e.lower() for e in known)) else [""]
    for folder in search_path(path, vault).split(os.pathsep):
        for ending in endings if folder else ():
            found = Path(folder.strip().strip('"'), name + ending)
            if found.is_file() and os.access(found, os.X_OK):
                return str(found)
    return None


def pin_program_search(vault: str | Path = "") -> None:
    """For this process and what it starts: no program comes from the current folder or `vault`.
    A script that starts programs calls it first."""
    os.environ[NO_CURRENT_DIR] = "1"
    os.environ["PATH"] = search_path(os.environ.get("PATH", ""), vault)
