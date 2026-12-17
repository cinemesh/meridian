"""The redaction misses JSON-quoted keys, CLI password flags, curl -u, Azure keys, a
PEM block with no END line and webhook URLs, in both lists (brain-capture.ps1 and meridian_redact.py).

The cases live in windows/capture/tests/fixtures/redact-shapes.json, which the PowerShell test reads too.
Here: every case through the Python list, and every case through both lists with the outputs compared
(behaviour, not just the rule text that tests/test_meridian_recall_facts.py compares).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))
SHAPES = json.loads((REPO / "windows" / "capture" / "tests" / "fixtures" / "redact-shapes.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("text,secret", SHAPES["redact"])
def test_python_redacts_the_shape(text, secret):
    import meridian_redact
    out = meridian_redact.redact(text)
    assert secret not in out and "[REDACTED]" in out, out


@pytest.mark.parametrize("text", SHAPES["keep"])
def test_python_keeps_ordinary_text(text):
    import meridian_redact
    assert meridian_redact.redact(text) == text


@pytest.mark.skipif(not shutil.which("powershell"), reason="Windows PowerShell only")
def test_powershell_and_python_give_the_same_text(tmp_path):
    import meridian_redact
    texts = [c[0] for c in SHAPES["redact"]] + SHAPES["keep"]
    src = tmp_path / "in.json"
    src.write_text(json.dumps(texts), encoding="utf-8")
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"$env:USERPROFILE='{tmp_path}'; $env:MERIDIAN_MEM_CAPTURE_HOME='{tmp_path / 'home'}'; "
        f". '{REPO / 'windows' / 'capture' / 'brain-capture.ps1'}' -Lib; "
        f"$t = [IO.File]::ReadAllText('{src}', [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json; "
        "$o = @($t | ForEach-Object { Protect-Text ([string]$_) }); "
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        "ConvertTo-Json -InputObject $o -Compress"
    )
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == [meridian_redact.redact(t) for t in texts]
