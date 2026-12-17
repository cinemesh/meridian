"""The ingest MCP tools in the vault server: ingest_plan, ingest_apply, ingest_status.

Each tool is a thin wrapper over the ingest CLI run as a child process; a fake runner stands in for
it here, so nothing is fetched and no model is called. The plan file ingest_apply reads is written
by the test under a temporary LOCALAPPDATA.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MCP_DIR = ROOT / "integrations" / "obsidian-mcp-server"
_FRESH = ("server", "vault_ops", "vault_nav", "meridian_index", "meridian_embed")
TOKEN = "0123456789abcdef" * 2


def _load(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.syspath_prepend(str(MCP_DIR))
    for name in _FRESH:
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("server")


class Runner:
    def __init__(self, reply=None, code=0, stderr=""):
        self.reply, self.code, self.stderr = reply, code, stderr
        self.calls = []

    def __call__(self, argv, text=None):
        self.calls.append((list(argv), text))
        out = self.reply if isinstance(self.reply, str) else json.dumps(self.reply or {})
        return subprocess.CompletedProcess(argv, self.code, out, self.stderr)


@pytest.fixture
def env(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    (vault / "Knowledge").mkdir(parents=True)
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(vault))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    runs = tmp_path / "appdata" / "meridian-memory" / "ingest-runs"
    return vault, runs


def _srv(monkeypatch, runner):
    srv = _load(monkeypatch)
    monkeypatch.setattr(srv, "_ingest_run", runner)
    return srv


def _plan(runs, vault, *, private=(), knowledge="Color Grading", token=TOKEN):
    p = runs / "plans" / f"{token}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"token": token, "vault": str(vault), "domain": "color-grading",
                             "knowledge": knowledge, "private": list(private)}), encoding="utf-8")


def _flags(argv):
    return argv[argv.index("scripts.ingest.ingest") + 1:]


# --- ingest_plan ----------------------------------------------------------------------------------


def test_plan_runs_the_dry_run_and_maps_each_input(monkeypatch, env, tmp_path):
    vault, runs = env
    folder = tmp_path / "docs"
    folder.mkdir()
    doc = tmp_path / "guide.pdf"
    doc.write_bytes(b"%PDF-")
    reply = {"token": TOKEN, "estimate": {"extract": 3}, "private": ["guide"], "refusals": []}
    runner = Runner(reply)
    srv = _srv(monkeypatch, runner)
    out = json.loads(srv.ingest_plan("color-grading", ["https://example.org/a", str(doc),
                                                       str(folder)],
                                     knowledge="Color Grading", title="Notes", text="pasted"))
    assert out == reply
    [(argv, text)] = runner.calls
    assert argv[:7] == ["uv", "run", "--directory", str(srv._PLUGIN_ROOT), "python", "-m",
                        "scripts.ingest.ingest"]
    flags = _flags(argv)
    assert "--dry-run" in flags and "--json" in flags and "--plan" not in flags
    assert "--background" not in flags
    pairs = list(zip(flags, flags[1:]))
    for want in [("--url", "https://example.org/a"), ("--file", str(doc)),
                 ("--folder", str(folder)), ("--title", "Notes"), ("--domain", "color-grading"),
                 ("--knowledge", "Color Grading"), ("--vault", str(vault.resolve())),
                 ("--runs", str(runs))]:
        assert want in pairs, want
    assert "--stdin" in flags and text == "pasted"


def test_plan_needs_an_input_and_text_needs_a_title(monkeypatch, env):
    runner = Runner({})
    srv = _srv(monkeypatch, runner)
    assert "error" in json.loads(srv.ingest_plan("color-grading", []))
    assert "error" in json.loads(srv.ingest_plan("color-grading", [], text="pasted"))
    assert runner.calls == []


def test_plan_reports_a_child_that_gave_no_json(monkeypatch, env):
    srv = _srv(monkeypatch, Runner("Traceback ...", code=1, stderr="boom"))
    out = json.loads(srv.ingest_plan("color-grading", ["https://example.org/a"]))
    assert "error" in out and "boom" in out["error"]


# --- ingest_apply ---------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, "", "../..", "..\\..\\x", "C:/Windows", "/etc/passwd",
                                 "A" * 32, "0" * 31, "0" * 33, "0" * 32 + "/../x",
                                 "0" * 32 + "\n", " " + "0" * 32])
def test_apply_refuses_a_token_of_any_other_form(monkeypatch, env, bad):
    runner = Runner({"pid": 1, "result": "r"})
    srv = _srv(monkeypatch, runner)
    out = json.loads(srv.ingest_apply(bad))
    assert "error" in out
    assert runner.calls == []


def test_apply_refuses_an_unknown_token(monkeypatch, env):
    runner = Runner({"pid": 1, "result": "r"})
    srv = _srv(monkeypatch, runner)
    assert "unknown" in json.loads(srv.ingest_apply(TOKEN))["error"]
    assert runner.calls == []


def test_apply_refuses_a_private_plan_without_private_ok(monkeypatch, env):
    vault, runs = env
    _plan(runs, vault, private=["guide"])
    runner = Runner({"pid": 4242, "result": "R/results/x.json", "token": TOKEN})
    srv = _srv(monkeypatch, runner)
    out = json.loads(srv.ingest_apply(TOKEN))
    assert "private" in out["error"]
    assert runner.calls == []
    out = json.loads(srv.ingest_apply(TOKEN, private_ok=True))
    assert out == {"pid": 4242, "result": "R/results/x.json"}
    flags = _flags(runner.calls[0][0])
    pairs = list(zip(flags, flags[1:]))
    assert ("--plan", TOKEN) in pairs and "--background" in flags and "--private-ok" in flags
    assert ("--knowledge", "Color Grading") in pairs and ("--domain", "color-grading") in pairs
    assert "--dry-run" not in flags


def test_apply_without_private_documents_needs_no_flag(monkeypatch, env):
    vault, runs = env
    _plan(runs, vault)
    runner = Runner({"pid": 7, "result": "r"})
    srv = _srv(monkeypatch, runner)
    assert json.loads(srv.ingest_apply(TOKEN)) == {"pid": 7, "result": "r"}
    assert "--private-ok" not in runner.calls[0][0]


def test_apply_refuses_a_plan_for_another_vault(monkeypatch, env, tmp_path):
    _, runs = env
    _plan(runs, tmp_path / "elsewhere")
    runner = Runner({"pid": 7, "result": "r"})
    srv = _srv(monkeypatch, runner)
    assert "another vault" in json.loads(srv.ingest_apply(TOKEN))["error"]
    assert runner.calls == []


@pytest.mark.parametrize("know", ["Skills", "a/b", ".."])
def test_apply_checks_the_knowledge_folder_with_the_guard(monkeypatch, env, know):
    vault, runs = env
    _plan(runs, vault, knowledge=know)
    runner = Runner({"pid": 7, "result": "r"})
    srv = _srv(monkeypatch, runner)
    assert "error" in json.loads(srv.ingest_apply(TOKEN))
    assert runner.calls == []


def test_apply_refuses_when_the_guard_could_not_be_imported(monkeypatch, env):
    vault, runs = env
    _plan(runs, vault)
    runner = Runner({"pid": 7, "result": "r"})
    srv = _srv(monkeypatch, runner)
    monkeypatch.setattr(srv, "GUARD", None)
    monkeypatch.setattr(srv, "GUARD_ERROR", "refused: writes are off (test)")
    assert json.loads(srv.ingest_apply(TOKEN)) == {"error": "refused: writes are off (test)"}
    assert runner.calls == []


# --- ingest_status --------------------------------------------------------------------------------


def test_status_returns_the_cli_answer(monkeypatch, env):
    _, runs = env
    runner = Runner({"status": "running"})
    srv = _srv(monkeypatch, runner)
    assert json.loads(srv.ingest_status(TOKEN)) == {"status": "running"}
    flags = _flags(runner.calls[0][0])
    assert list(zip(flags, flags[1:]))[:1] == [("--status", TOKEN)]
    assert ("--runs", str(runs)) in list(zip(flags, flags[1:]))
    assert "error" in json.loads(srv.ingest_status("../.."))
    assert len(runner.calls) == 1


# --- shape ------------------------------------------------------------------------------------------


def test_every_answer_is_a_json_string(monkeypatch, env):
    vault, runs = env
    _plan(runs, vault)
    srv = _srv(monkeypatch, Runner({"ok": True}))
    for raw in (srv.ingest_plan("color-grading", ["https://example.org/a"]),
                srv.ingest_apply(TOKEN), srv.ingest_apply("bad"), srv.ingest_status(TOKEN),
                srv.ingest_status(7)):
        assert isinstance(raw, str)
        json.loads(raw)


def test_annotations(monkeypatch, env):
    import asyncio

    srv = _load(monkeypatch)
    tools = {t.name: t.annotations for t in asyncio.run(srv.mcp.list_tools())}
    assert tools["ingest_plan"].readOnlyHint is True and tools["ingest_plan"].openWorldHint is True
    assert tools["ingest_status"].readOnlyHint is True
    assert tools["ingest_apply"].readOnlyHint is False


# --- the plan file and its token ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["0" * 33, "0" * 32 + "/../x", "0" * 32 + "\n", "../" + "0" * 32])
def test_status_refuses_a_token_of_any_other_form(monkeypatch, env, bad):
    runner = Runner({"status": "running"})
    srv = _srv(monkeypatch, runner)
    assert "error" in json.loads(srv.ingest_status(bad))
    assert runner.calls == []


def test_plan_passes_the_caps_through(monkeypatch, env):
    runner = Runner({"token": TOKEN})
    srv = _srv(monkeypatch, runner)
    srv.ingest_plan("color-grading", ["https://example.org/a"], max_sonnet=1_500_000,
                    max_opus=2_500_000)
    pairs = list(zip(_flags(runner.calls[0][0]), _flags(runner.calls[0][0])[1:]))
    assert ("--max-sonnet", "1500000") in pairs and ("--max-opus", "2500000") in pairs


@pytest.mark.parametrize("bad", [0, -5, True, "100", 1.5])
def test_plan_refuses_a_cap_that_is_not_a_positive_whole_number(monkeypatch, env, bad):
    runner = Runner({"token": TOKEN})
    srv = _srv(monkeypatch, runner)
    assert "error" in json.loads(srv.ingest_plan("color-grading", ["https://example.org/a"],
                                                 max_opus=bad))
    assert runner.calls == []


@pytest.mark.parametrize("vault_text", [r"\\evil\share\vault", "//evil/share/vault",
                                        r"\\?\UNC\evil\share", "relative\\evil"])
def test_apply_does_not_open_the_vault_a_plan_names(monkeypatch, env, vault_text):
    from _ingest_run_fakes import fs_spy

    _, runs = env
    _plan(runs, vault_text)
    runner = Runner({"pid": 7, "result": "r"})
    srv = _srv(monkeypatch, runner)
    seen = fs_spy(monkeypatch)
    out = json.loads(srv.ingest_apply(TOKEN))
    assert "error" in out
    assert seen == [] and runner.calls == []
