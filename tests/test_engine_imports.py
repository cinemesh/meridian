"""Each module of the vault engine loads on its own: scripts/eval/recall_replay.py imports meridian_index first."""

from __future__ import annotations

import subprocess
import sys

import pytest
from _vault import REPO

ENGINE = REPO / "integrations" / "obsidian-mcp-server"


@pytest.mark.parametrize("name", sorted(p.stem for p in ENGINE.glob("*.py") if p.stem != "server"))
def test_a_module_loads_before_any_other(name, tmp_path):
    code = "import sys; sys.path.insert(0, sys.argv[1]); __import__(sys.argv[2])"
    run = subprocess.run([sys.executable, "-c", code, str(ENGINE), name], cwd=tmp_path,
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
