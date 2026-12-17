"""A vault fresh from bootstrap_vault.py has no finding above
info, and every finding carries the fields the health command reads.
"""

from __future__ import annotations

import json
import subprocess
import sys

from _health_vault import SCRIPTS, run_cli


def _fresh(tmp_path, *extra):
    vault = tmp_path / "Fresh"
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "bootstrap_vault.py"), "--path", str(vault), "--name", "Fixture Owner",
         *extra],
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    return vault


def _report(vault):
    r = run_cli("--path", vault, "--json")
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout.decode("utf-8"))


def test_a_fresh_vault_has_nothing_above_info(tmp_path):
    report = _report(_fresh(tmp_path))
    assert report["total_notes"] > 0
    above = [i for i in report["issues"] if i["severity"] != "info"]
    assert above == [], above


def test_fresh_findings_carry_the_fields_the_command_reads(tmp_path):
    report = _report(_fresh(tmp_path))
    for issue in report["issues"]:
        assert {"type", "severity", "message", "path"} <= set(issue), issue
