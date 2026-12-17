"""vault_health.py answers when run in isolated mode, the way the capture tests call it.

`python -I` leaves the script's own folder off sys.path, so the scan must find its sibling modules
(vault_layout, vault_scan) by itself, as the other standalone scripts in scripts/ do.
"""

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "vault_health.py"


def test_an_isolated_run_on_an_empty_vault_prints_a_json_report(tmp_path):
    empty = tmp_path / "empty-vault"
    empty.mkdir()
    argv = [sys.executable, "-I", str(SCRIPT), "--path", str(empty), "--json"]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=90)
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert "counts" in report
