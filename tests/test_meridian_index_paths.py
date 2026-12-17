"""The entry points a real session uses all reach the local index.

Runs scripts/vault_search.py (the shell search the benchmark arm calls) and hooks/obsidian-recall.py as
subprocesses with MERIDIAN_MEM_INDEX=1, and calls the MCP server's obsidian_search tool function, against a
throwaway vault holding a note and an episode. Search finds the episode; recall injects its matching lines; the
index file is created where MERIDIAN_MEM_INDEX_DIR says and nowhere in the vault.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MCP_DIR = ROOT / "integrations" / "obsidian-mcp-server"

NOTE = """---
type: project
date: 2026-11-20
---

# Gateway

The staging gateway listens on port 8443 since the November move.
"""

EPISODE = """---
type: episode
date: 2026-11-18
session: "abcd1234"
---

USER: which port did we put the staging gateway on, and why the walrus codename?

ASSISTANT: Port 8443; the walrus codename came from the whiteboard sketch.
"""


@pytest.fixture()
def world(tmp_path: Path):
    vault = tmp_path / "vault"
    (vault / "Projects").mkdir(parents=True)
    (vault / "Episodes").mkdir()
    (vault / "Projects" / "Gateway.md").write_text(NOTE, encoding="utf-8")
    (vault / "Episodes" / "2026-11-18-abcd1234.md").write_text(EPISODE, encoding="utf-8")
    idx = tmp_path / "index"
    env = {
        **os.environ,
        "MERIDIAN_MEM_VAULT_PATH": str(vault),
        "MERIDIAN_MEM_INDEX": "1",
        "MERIDIAN_MEM_INDEX_DIR": str(idx),
        "MERIDIAN_MEM_EMBED": "0",
        "PYTHONIOENCODING": "utf-8",
    }
    return vault, idx, env


def _run(script: str, args: list[str], env: dict, stdin: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / script), *args],
        input=stdin, capture_output=True, text=True, env=env, timeout=120,
    )


def test_vault_search_script_uses_the_index_and_finds_the_episode(world):
    vault, idx, env = world
    r = _run("scripts/vault_search.py", ["walrus codename", "--limit", "5"], env)
    assert r.returncode == 0, r.stderr
    paths = [h["path"] for h in json.loads(r.stdout)]
    assert "Episodes/2026-11-18-abcd1234.md" in paths
    assert list(idx.glob("*.sqlite")), "the index file was not created in MERIDIAN_MEM_INDEX_DIR"
    assert not list(vault.rglob("*.sqlite")), "the index must live outside the vault"


def test_vault_search_without_the_flag_never_reads_episodes(world):
    _vault, idx, env = world
    env = {**env, "MERIDIAN_MEM_INDEX": "0"}
    r = _run("scripts/vault_search.py", ["walrus codename", "--limit", "5"], env)
    assert r.returncode == 0, r.stderr
    assert all(not h["path"].startswith("Episodes/") for h in json.loads(r.stdout))
    assert not idx.exists()


def test_recall_hook_through_the_index_injects_the_episode_fact(world):
    # Recall may inject an episode's matching lines, as stored (redacted at capture).
    _vault, idx, env = world
    env = {**env, "MERIDIAN_MEM_RECALL_ENABLED": "1"}
    r = _run("hooks/obsidian-recall.py", [], env, json.dumps({"prompt": "walrus codename whiteboard sketch", "transcript_path": ""}))
    assert r.returncode == 0, r.stderr
    assert "Episodes/2026-11-18-abcd1234.md" in r.stdout and "walrus codename came from the whiteboard" in r.stdout
    assert list(idx.glob("*.sqlite")), "recall did not go through the index"


@pytest.fixture()
def restore_mcp_modules():
    """Put sys.modules back as it was: the test below imports the MCP modules afresh.

    Other test files hold a reference to the imported vault_ops and importlib.reload() it, which
    needs that same object to still sit in sys.modules. Popping it for good broke them by order.
    """
    names = ("server", "vault_ops", "meridian_index", "meridian_embed")
    saved = {m: sys.modules[m] for m in names if m in sys.modules}
    yield
    for m in names:
        sys.modules.pop(m, None)
    sys.modules.update(saved)


def test_mcp_search_tool_uses_the_index(world, monkeypatch, restore_mcp_modules):
    pytest.importorskip("mcp")
    vault, idx, env = world
    for k in ("MERIDIAN_MEM_VAULT_PATH", "MERIDIAN_MEM_INDEX", "MERIDIAN_MEM_INDEX_DIR", "MERIDIAN_MEM_EMBED"):
        monkeypatch.setenv(k, env[k])
    monkeypatch.syspath_prepend(str(MCP_DIR))
    for m in ("server", "vault_ops", "meridian_index", "meridian_embed"):
        sys.modules.pop(m, None)
    server = importlib.import_module("server")
    out = json.loads(server.obsidian_search("walrus codename", limit=5))
    assert "Episodes/2026-11-18-abcd1234.md" in [h["path"] for h in out["results"]]
    assert list(idx.glob("*.sqlite"))
