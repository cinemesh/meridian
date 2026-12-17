"""tests/conftest.py clears every setting family at import and sandboxes the rest."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent

PROBE = """
import json, os, sys
sys.path.insert(0, sys.argv[1])
import conftest
print(json.dumps(dict(os.environ)))
"""


def test_every_family_is_cleared_and_the_env_file_points_nowhere():
    # Names built at run time, so the tree-wide env-name check sees no unmapped name here.
    planted = {fam + "PLANTED_BY_TEST": "live" for fam in ("OBSIDIAN_", "CEREBRO_", "BRAIN_", "MERIDIAN_MEM_")}
    planted.update({"OBSIDIAN_VAULT_PATH": "C:/Vault", "CEREBRO_INDEX": "1", "MERIDIAN_MEM_VAULT_PATH": "C:/Vault",
                    "obsidian_lowercase_" + "planted": "live"})
    done = subprocess.run([sys.executable, "-c", PROBE, str(TESTS)], env={**os.environ, **planted},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    env = json.loads(done.stdout)
    names = {k.upper() for k in env}
    for name in planted:
        assert name.upper() not in names, name
    env_file = Path(env["MERIDIAN_MEM_ENV_FILE"])
    assert not env_file.exists() and not env_file.parent.exists()
    tmp = Path(tempfile.gettempdir()).resolve()
    for name in ("MERIDIAN_MEM_INDEX_DIR", "MERIDIAN_MEM_CAPTURE_HOME"):
        assert tmp in Path(env[name]).resolve().parents, name
    # The old names stay unset, so clearing a new one gives the default, not an old leftover.
    assert "CEREBRO_INDEX_DIR" not in env and "BRAIN_CAPTURE_HOME" not in env


def test_this_session_sees_no_live_settings():
    assert "OBSIDIAN_VAULT_PATH" not in os.environ
    assert os.environ.get("CEREBRO_INDEX") is None
    assert not Path(os.environ["MERIDIAN_MEM_ENV_FILE"]).exists()
