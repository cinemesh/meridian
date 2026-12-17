"""Meridian is for work: no social/creator features ship (decision 2026-10-26)."""
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BANNED = re.compile(r"x-read|x-pulse|x_read|x_pulse|Content/LinkedIn|Content/X\b|Content/Blog|Content Calendar")
SKIP = {".git", "dist", "tests", "__pycache__", ".pytest_cache"}


def _shipped_files():
    # What ships is what git tracks (not .venv, caches or scratch files).
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    for rel in filter(None, out.split("\0")):
        p = REPO / rel
        if p.is_file() and not (set(Path(rel).parts) & SKIP):
            yield p


def test_no_social_references_in_shipped_files():
    hits = []
    for p in _shipped_files():
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if BANNED.search(line):
                hits.append(f"{p.relative_to(REPO)}:{n}: {line.strip()[:100]}")
    assert not hits, "\n".join(hits)


def test_creator_preset_is_gone_and_work_preset_has_no_content_folder():
    sys.path.insert(0, str(REPO / "scripts"))
    import bootstrap_vault as bv
    assert "creator" not in bv.PRESETS
    for key, preset in bv.PRESETS.items():
        assert not any(f.startswith("Content") for f in preset["folders"]), key


def test_bootstrapped_default_vault_has_no_content_folder(tmp_path):
    v = tmp_path / "v"
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "bootstrap_vault.py"), "--path", str(v), "--name", "Test User"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    assert not (v / "Content").exists()
    assert not list(v.rglob("*Content Calendar*"))
