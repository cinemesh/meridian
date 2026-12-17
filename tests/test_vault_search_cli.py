"""scripts/vault_search.py prints a JSON list and fails loudly on bad input."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from _vault import REPO, note

CLI = REPO / "scripts" / "vault_search.py"


def _run(args, vault=None, **env):
    e = {k: v for k, v in os.environ.items() if k != "MERIDIAN_MEM_VAULT_PATH"}
    if vault is not None:
        e["MERIDIAN_MEM_VAULT_PATH"] = str(vault)
    e.update(env)
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, env=e, timeout=120)


def test_hits_are_a_json_list_with_paths(tmp_path):
    v = tmp_path / "v"
    note(v, "Knowledge/Planted.md", "zyglorbex calibration")
    note(v, "Knowledge/Other.md", "tomatoes")
    done = _run(["zyglorbex", "--limit", "10"], v)
    assert done.returncode == 0, done.stderr
    hits = json.loads(done.stdout)
    assert [h["path"] for h in hits] == ["Knowledge/Planted.md"]


def test_limit_zero_exits_non_zero(tmp_path):
    v = tmp_path / "v"
    v.mkdir()
    for bad in ("0", "21", "x"):
        done = _run(["q", "--limit", bad], v)
        assert done.returncode != 0 and done.stderr and not done.stdout


def test_no_vault_exits_non_zero(tmp_path):
    done = _run(["q"])
    assert done.returncode != 0 and b"vault" in done.stderr.lower()
    done = _run(["q"], tmp_path / "missing")
    assert done.returncode != 0


def test_cjk_title_on_a_cp1252_console_is_valid_json(tmp_path):
    v = tmp_path / "v"
    note(v, "Knowledge/\u77e5\u8b58\u7ba1\u7406.md", "\u77e5\u8b58\u7ba1\u7406 \u306e \u30e1\u30e2")
    done = _run(["\u77e5\u8b58\u7ba1\u7406"], v, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
    assert done.returncode == 0, done.stderr
    hits = json.loads(done.stdout.decode("cp1252"))
    assert hits[0]["path"] == "Knowledge/\u77e5\u8b58\u7ba1\u7406.md"


def test_lexical_turns_vectors_off_and_keeps_the_index(tmp_path):
    # --lexical asks for keyword ranking only, as recall gets it; with the index on, the index
    # answers (its hits carry a passage), so the CLI ranks as recall does.
    v = tmp_path / "v"
    note(v, "Knowledge/A.md", "quokka")
    done = _run(["quokka", "--lexical"], v, MERIDIAN_MEM_INDEX="1", MERIDIAN_MEM_INDEX_DIR=str(tmp_path / "idx"))
    assert done.returncode == 0, done.stderr
    hits = json.loads(done.stdout)
    assert [h["path"] for h in hits] == ["Knowledge/A.md"] and "passage" in hits[0]
    assert (tmp_path / "idx").is_dir()


def test_lexical_without_the_index_scans(tmp_path):
    v = tmp_path / "v"
    note(v, "Knowledge/A.md", "quokka")
    done = _run(["quokka", "--lexical"], v, MERIDIAN_MEM_INDEX_DIR=str(tmp_path / "idx"))
    assert done.returncode == 0, done.stderr
    hits = json.loads(done.stdout)
    assert [h["kind"] for h in hits] == ["note"] and "passage" not in hits[0]
    assert not (tmp_path / "idx").exists()
