"""A dangling symlink and a symlink loop in the vault leave the scan's result
unchanged, and it still exits 0.

Creating a symlink needs a privilege some Windows accounts lack (WinError 1314). When the OS
refuses, the test is skipped with the OS's reason; it never passes without the links in place.
"""

from __future__ import annotations

import json
import sys

import pytest
from _health_vault import build_fixture, run_cli


def _link(target, link, is_dir=False):
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"this account cannot create symlinks: {exc}")


def _scan(vault):
    r = run_cli("--path", vault, "--json")
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    report = json.loads(r.stdout.decode("utf-8"))
    report.pop("vault")
    return report


def test_dangling_link_and_loop_change_nothing(tmp_path):
    vault = build_fixture(tmp_path / "v")
    before = _scan(vault)
    _link(vault / "Knowledge" / "Gone Target.md", vault / "Knowledge" / "Dangling.md")
    _link(vault / "Knowledge" / "nowhere-dir", vault / "Knowledge" / "DanglingDir", is_dir=True)
    _link(vault / "Projects", vault / "Projects" / "A" / "Loop", is_dir=True)
    _link(vault / "Knowledge" / "SelfA.md", vault / "Knowledge" / "SelfB.md")
    _link(vault / "Knowledge" / "SelfB.md", vault / "Knowledge" / "SelfA.md")
    assert (vault / "Knowledge" / "Dangling.md").is_symlink()
    after = _scan(vault)
    assert after == before


@pytest.mark.skipif(sys.platform != "win32", reason="directory junctions are a Windows feature")
def test_junction_loop_and_dangling_junction_change_nothing(tmp_path):
    """Junctions need no privilege, so the loop and dangling-folder cases run on any Windows account."""
    import _winapi

    vault = build_fixture(tmp_path / "v")
    before = _scan(vault)
    _winapi.CreateJunction(str(vault / "Projects"), str(vault / "Projects" / "A" / "Loop"))
    gone = tmp_path / "gone-dir"
    gone.mkdir()
    _winapi.CreateJunction(str(gone), str(vault / "Knowledge" / "DanglingDir"))
    gone.rmdir()
    assert (vault / "Projects" / "A" / "Loop" / "A").is_dir()
    after = _scan(vault)
    assert after == before
