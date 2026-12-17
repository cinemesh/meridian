"""tests/_bash.py: the one place the suite looks for a bash to run shell scripts with.

On Windows a bare `bash` may be the WSL launcher (in System32 or WindowsApps), which reads a Windows
path as a Linux one, so the finder wants Git Bash there and gives None rather than the launcher.
"""

from __future__ import annotations

from _bash import find_bash

GIT_USR = r"C:\Program Files\Git\usr\bin\bash.exe"
GIT_BIN = r"C:\Program Files\Git\bin\bash.exe"


def which_gives(path):
    return lambda name: path if name == "bash" else None


def files(*present):
    return lambda p: p in present


def test_off_windows_it_is_the_bash_on_path_or_none():
    assert find_bash(windows=False, which=which_gives("/usr/bin/bash"), is_file=files()) == "/usr/bin/bash"
    assert find_bash(windows=False, which=which_gives(None), is_file=files(GIT_USR)) is None


def test_on_windows_the_bash_on_path_wins_when_it_is_not_the_wsl_launcher():
    on_path = r"D:\tools\Git\bin\bash.exe"
    assert find_bash(windows=True, which=which_gives(on_path), is_file=files(on_path, GIT_USR)) == on_path


def test_on_windows_the_wsl_launcher_is_passed_over_for_git_bash():
    for launcher in (r"C:\Windows\System32\bash.exe",
                     r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\bash.exe"):
        got = find_bash(windows=True, which=which_gives(launcher), is_file=files(launcher, GIT_BIN))
        assert got == GIT_BIN, launcher


def test_on_windows_git_bash_under_usr_is_tried_before_bin():
    assert find_bash(windows=True, which=which_gives(None), is_file=files(GIT_USR, GIT_BIN)) == GIT_USR


def test_on_windows_a_path_that_is_not_a_file_does_not_count():
    assert find_bash(windows=True, which=which_gives(r"C:\gone\bash.exe"), is_file=files()) is None


def test_on_windows_only_the_wsl_launcher_means_none():
    launcher = r"C:\WINDOWS\system32\bash.exe"
    assert find_bash(windows=True, which=which_gives(launcher), is_file=files(launcher)) is None


def test_this_machine_never_gets_the_wsl_launcher():
    got = find_bash()
    assert got is None or not any(d in got.lower() for d in ("system32", "windowsapps"))
