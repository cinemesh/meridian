"""The suite must give the same answer under the live settings env as under a bare shell.

Claude Code puts the `env` block of settings.json into every shell it starts, so a pytest run from a Claude
session inherits CEREBRO_INDEX=1, OBSIDIAN_SEARCH_WHOLEWORD=1, OBSIDIAN_VAULT_PATH and friends. With
CEREBRO_INDEX=1 the scan-only tests ran on the local index instead and failed (old_scoring, tasks_rank x2),
and every index the tests built landed in the real %LOCALAPPDATA%\\cerebro\\index. tests/conftest.py now clears
the OBSIDIAN_, CEREBRO_ and BRAIN_ variables before any test module loads (and their MERIDIAN_MEM_ names); a test that wants one sets it. The live env is
tried under both spellings, since the code reads either.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# What a user's settings.json env block typically sets, plus a capture home a test must never read.
LIVE_ENV = {
    "OBSIDIAN_VAULT_PATH": r"C:\Example\Vault",
    "OBSIDIAN_RECALL_ENABLED": "1",
    "OBSIDIAN_SEARCH_WHOLEWORD": "1",
    "CEREBRO_INDEX": "1",
    "MERIDIAN_MEM_VAULT_PATH": r"C:\Example\Vault",
    "MERIDIAN_MEM_RECALL_ENABLED": "1",
    "MERIDIAN_MEM_SEARCH_WHOLEWORD": "1",
    "MERIDIAN_MEM_INDEX": "1",
}


def test_scan_tests_pass_under_the_live_settings_env(tmp_path):
    lad = tmp_path / "localappdata"
    lad.mkdir()
    env = {**os.environ, **LIVE_ENV, "LOCALAPPDATA": str(lad), "MERIDIAN_MEM_CAPTURE_HOME": str(tmp_path / "nohome"),
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("CEREBRO_INDEX_DIR", None)
    env.pop("MERIDIAN_MEM_INDEX_DIR", None)
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "tests/test_meridian_search.py", "tests/test_meridian_tasks_rank.py",
                        "tests/test_meridian_hermetic_env.py::test_conftest_clears_the_user_env"],
                       cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600)
    assert p.returncode == 0, p.stdout[-4000:] + p.stderr[-2000:]
    for folder in ("meridian-memory", "cerebro"):
        assert not (lad / folder).exists(), "a test built its index in the real LOCALAPPDATA"


def test_conftest_clears_the_user_env():
    # The live values never reach a test. (Some test modules set a placeholder OBSIDIAN_VAULT_PATH when
    # they load; that is theirs, not the user's.) Run in a child under LIVE_ENV by the test above, and in the suite
    # after every test that ran before it, so a test that drops the sandbox for the rest of the run fails here.
    for k, v in LIVE_ENV.items():
        assert os.environ.get(k) != v, k
    sandboxed = ("MERIDIAN_MEM_INDEX_DIR", "MERIDIAN_MEM_CAPTURE_HOME")
    # An index a test turns on without naming a folder goes to a throwaway one, never LOCALAPPDATA; recall reads
    # an empty capture home, never the user's capture-exclude.txt.
    tmp = Path(tempfile.gettempdir()).resolve()
    for k in sandboxed:
        assert tmp in Path(os.environ[k]).resolve().parents, (k, os.environ[k])
    assert "CEREBRO_INDEX_DIR" not in os.environ and "BRAIN_CAPTURE_HOME" not in os.environ
    assert not (Path(os.environ["MERIDIAN_MEM_CAPTURE_HOME"]) / "capture-exclude.txt").exists()
