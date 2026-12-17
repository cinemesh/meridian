"""Which bash the tests use to run the plugin's shell scripts.

Windows ships a `bash.exe` in System32 (and a store alias in WindowsApps) that starts WSL. Handed a
Windows path, that Linux shell reports the file missing, so a test would fail for a reason that has
nothing to do with the script. On Windows the finder therefore takes Git Bash and never the launcher;
anywhere else it takes the bash on PATH. None means the machine has no usable bash, and a test that
needs one skips.
"""

from __future__ import annotations

import os
import shutil

# Where the Git for Windows installer puts bash, in the order the finder tries them.
GIT_BASH_GUESSES = (
    r"C:\Program Files\Git\usr\bin\bash.exe",
    r"C:\Program Files\Git\bin\bash.exe",
)
# A path with one of these folders in it is the WSL launcher, not a POSIX shell for Windows paths.
WSL_LAUNCHER_FOLDERS = ("system32", "windowsapps")


def _is_wsl_launcher(path: str) -> bool:
    folded = path.lower()
    return any(folder in folded for folder in WSL_LAUNCHER_FOLDERS)


def find_bash(*, windows: bool | None = None, which=shutil.which, is_file=os.path.isfile) -> str | None:
    """The bash to run, or None. `windows`, `which` and `is_file` are seams for the finder's own tests."""
    if windows is None:
        windows = os.name == "nt"
    on_path = which("bash")
    if not windows:
        return on_path
    for path in (on_path, *GIT_BASH_GUESSES):
        if path and is_file(path) and not _is_wsl_launcher(path):
            return path
    return None
