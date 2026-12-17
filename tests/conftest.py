"""Shared test setup: no test sees the settings of the machine it runs on.

A Claude Code session passes its settings env block to every shell it starts, so a pytest run from
one would inherit the live vault path, the index switch and the capture home. At import, before any
test module loads, every variable of the four setting families is removed, the config file is
pointed at a path that does not exist, and the index folder and capture home are throwaway folders
under the temp directory. A test that wants a setting sets it itself.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_FAMILIES = ("OBSIDIAN_", "CEREBRO_", "BRAIN_", "MERIDIAN_MEM_")
# A test input, not a setting: the file of private terms tests/test_no_private_names.py reads.
_KEEP = {"MERIDIAN_MEM_TEST_PRIVATE_TERMS"}

for _name in [n for n in os.environ if n.upper().startswith(_FAMILIES) and n.upper() not in _KEEP]:
    del os.environ[_name]

# Claude Code's profile folder when it is moved: a test that wants one sets it, so no default reaches the real one.
os.environ.pop("CLAUDE_CONFIG_DIR", None)

_SANDBOX = Path(tempfile.mkdtemp(prefix="meridian-tests-"))
os.environ["MERIDIAN_MEM_ENV_FILE"] = str(_SANDBOX / "no-such-folder" / ".env")
# Under the Meridian names only: the old ones were cleared above, so a test that clears one of these gets the
# default, never a leftover old value.
os.environ["MERIDIAN_MEM_INDEX_DIR"] = str(_SANDBOX / "index")
os.environ["MERIDIAN_MEM_CAPTURE_HOME"] = str(_SANDBOX / "capture-home")


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    """(vault_ops, an empty vault it is pointed at) for the engine tests."""
    import importlib

    importlib.import_module("_vault")  # puts the engine and scripts/ on sys.path
    vault_ops = importlib.import_module("vault_ops")
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(vault))
    return vault_ops, vault


@pytest.fixture(autouse=True)
def _launcher_sees_no_user_scope(monkeypatch):
    """The protected-vault set reads the Windows User-scope env and the known-folder profile,
    which no sandbox can redirect. Every test starts with both empty; a test that needs one patches
    scripts.ingest.launch._user_scope_env or ._known_profile itself."""
    from scripts.ingest import launch

    monkeypatch.setattr(launch, "_user_scope_env", lambda name: "")
    monkeypatch.setattr(launch, "_known_profile", lambda: "")
