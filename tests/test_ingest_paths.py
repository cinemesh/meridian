"""Paths an ingest opens are checked before any file system call.

Every refused spelling below names the host or folder "evil". The spy (_ingest_run_fakes.fs_spy)
wraps the file system entry points the CLI, the MCP tool and pathlib use; a call whose path holds
"evil" is recorded and stopped, so the test fails if a refused path reached the file system, and
nothing ever tries to reach a host. Models are never built here.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest
from _ingest_run_fakes import fs_spy

from scripts.ingest import ingest as IG
from scripts.ingest import local_path as LP

ROOT = Path(__file__).resolve().parents[1]
MCP_DIR = ROOT / "integrations" / "obsidian-mcp-server"
DOMAIN = "color-grading"
WIN = pytest.mark.skipif(os.name != "nt", reason="Windows path spellings")

BAD = [
    r"\\evil\share\x.pdf",
    "//evil/share/x.pdf",
    r"\/evil\share\x.pdf",
    r"/\evil\share\x.pdf",
    r"\\?\C:\evil\x.pdf",
    r"\\?\UNC\evil\share\x.pdf",
    "//?/C:/evil/x.pdf",
    r"\\.\C:\evil\x.pdf",
    r"\\.\pipe\evil",
    r"\??\C:\evil\x.pdf",
    r"\??\UNC\evil\share\x.pdf",
    r"\Device\Mup\evil\share\x.pdf",
    r"\GLOBAL??\UNC\evil\share\x.pdf",
    r"C:evil\x.pdf",
    r"evil\x.pdf",
    "evil",
    r"\evil\x.pdf",
    "/evil/x.pdf",
    "file://evil/share/x.pdf",
    r"C:\evil\x.pdf:stream",
    r"C:\evil\CON",
    r"C:\evil\nul.txt",
    r"C:\evil\COM1.pdf",
    "C:\\evil\\x\0.pdf",
]


@pytest.fixture
def spy(monkeypatch):
    return fs_spy(monkeypatch)


# --- the check itself -----------------------------------------------------------------------------


@pytest.mark.parametrize("bad", BAD)
def test_every_refused_spelling_is_refused_as_text(spy, bad):
    with pytest.raises(LP.LocalPathError):
        LP.check(bad, "--file", nt=True, realpath=lambda s: pytest.fail("realpath called"),
                 drive_type=lambda r: pytest.fail("drive type read"))
    assert spy == []


@pytest.mark.parametrize("good", [r"C:\docs\x.pdf", "C:/docs/x.pdf", r"d:\a b\c.txt"])
def test_drive_letter_paths_pass_the_text_check(good):
    assert LP.check(good, nt=True, realpath=lambda s: s, drive_type=lambda r: 3) == good


def test_a_path_whose_real_path_is_a_share_is_refused():
    with pytest.raises(LP.LocalPathError, match="leads to"):
        LP.check(r"C:\docs\link", nt=True, realpath=lambda s: r"\\evil\share\x",
                 drive_type=lambda r: 3)
    with pytest.raises(LP.LocalPathError, match="leads to"):
        LP.check(r"C:\docs\link", nt=True, realpath=lambda s: r"\\?\UNC\evil\share\x",
                 drive_type=lambda r: 3)


def test_a_path_on_a_network_drive_is_refused():
    with pytest.raises(LP.LocalPathError, match="network drive"):
        LP.check(r"Z:\docs\x.pdf", nt=True, drive_type=lambda r: 4,
                 is_link=lambda p: pytest.fail("a link was read on a network drive"),
                 readlink=lambda p: pytest.fail("a link was read on a network drive"),
                 realpath=lambda s: pytest.fail("realpath called on a network drive"))


@pytest.mark.parametrize("target", [r"\\evil\share", "//evil/share", r"\\?\UNC\evil\share",
                                    r"\??\UNC\evil\share", r"\evil", "D:evil"])
def test_a_link_on_the_way_to_a_share_is_refused_without_following_it(target):
    links = {r"c:\docs\link": target}
    with pytest.raises(LP.LocalPathError, match="link"):
        LP.check(r"C:\docs\link\sub\x.pdf", nt=True, drive_type=lambda r: 3,
                 is_link=lambda p: p.lower() in links, readlink=lambda p: links[p.lower()],
                 realpath=lambda s: pytest.fail("realpath called"))


def test_a_link_to_a_local_folder_is_followed_and_checked_again():
    links = {r"c:\docs\link": r"\\?\D:\real", r"d:\real\hop": r"..\evil-free"}
    got = LP.check(r"C:\docs\link\hop\x.pdf", nt=True, drive_type=lambda r: 3,
                   is_link=lambda p: p.lower() in links, readlink=lambda p: links[p.lower()],
                   realpath=lambda s: r"D:\evil-free\x.pdf")
    assert got == r"D:\evil-free\x.pdf"


@WIN
def test_a_real_junction_to_a_local_folder_passes(tmp_path):
    import subprocess

    real = tmp_path / "real"
    real.mkdir()
    (real / "x.md").write_text("x\n", encoding="utf-8")
    link = tmp_path / "link"
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        pytest.skip(f"no junction: {done.stderr}")
    assert Path(LP.check(link / "x.md")) == (real / "x.md").resolve()


@pytest.mark.parametrize("bad", ["//evil/x", "evil/x", "", "x"])
def test_elsewhere_only_an_absolute_path_passes(bad):
    with pytest.raises(LP.LocalPathError):
        LP.check(bad, nt=False, realpath=lambda s: s)
    assert LP.check("/srv/docs/x.pdf", nt=False, realpath=lambda s: s) == "/srv/docs/x.pdf"


@pytest.mark.parametrize("bad", [None, 7, b"C:\\x"])
def test_a_value_that_is_not_text_is_refused(bad):
    with pytest.raises(LP.LocalPathError):
        LP.check(bad, nt=True)


# --- the CLI --------------------------------------------------------------------------------------


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "Knowledge").mkdir(parents=True)
    return v


def _main(capsys, argv):
    code = IG.main(argv, hooks=IG.Hooks(extract_model=_never, fold_model=_never))
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def _never(*a, **k):
    raise AssertionError("no model is built for a refused path")


@WIN
@pytest.mark.parametrize("flag", ["--file", "--folder", "--list"])
@pytest.mark.parametrize("bad", BAD)
def test_the_cli_refuses_each_spelling_before_touching_it(spy, vault, tmp_path, capsys, flag,
                                                          bad):
    runs = tmp_path / "runs"
    code, out = _main(capsys, ["--vault", str(vault), "--domain", DOMAIN, "--runs", str(runs),
                               "--json", flag, bad, "--dry-run"])
    assert code == 2 and "error" in out, out
    assert spy == []
    assert not runs.exists()


@WIN
@pytest.mark.parametrize("bad", BAD)
def test_the_cli_refuses_each_spelling_as_the_vault_or_the_runs_folder(spy, vault, tmp_path,
                                                                       capsys, bad):
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n\ntext\n", encoding="utf-8")
    code, out = _main(capsys, ["--vault", bad, "--domain", DOMAIN, "--runs",
                               str(tmp_path / "runs"), "--json", "--file", str(doc), "--dry-run"])
    assert code == 2 and "error" in out
    code, out = _main(capsys, ["--vault", str(vault), "--domain", DOMAIN, "--runs", bad,
                               "--json", "--file", str(doc), "--dry-run"])
    assert code == 2 and "error" in out
    assert IG.main(["--status", "0" * 32, "--runs", bad]) == 2
    capsys.readouterr()
    assert spy == []


# --- the MCP tool ---------------------------------------------------------------------------------


@pytest.fixture
def srv(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    v = tmp_path / "mvault"
    (v / "Knowledge").mkdir(parents=True)
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(v))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.syspath_prepend(str(MCP_DIR))
    for name in ("server", "vault_ops", "vault_nav", "meridian_index", "meridian_embed"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    mod = importlib.import_module("server")
    calls = []
    monkeypatch.setattr(mod, "_ingest_run", lambda argv, text=None: calls.append(argv))
    mod.test_calls = calls
    return mod


@WIN
@pytest.mark.parametrize("bad", BAD)
def test_ingest_plan_refuses_each_spelling_before_touching_it(srv, spy, bad):
    out = json.loads(srv.ingest_plan(DOMAIN, [bad]))
    assert "error" in out and "refused" in out["error"], out
    assert spy == []
    assert srv.test_calls == []


@WIN
def test_ingest_plan_refuses_the_whole_list_for_one_bad_path(srv, spy, tmp_path):
    good = tmp_path / "doc.md"
    good.write_text("x\n", encoding="utf-8")
    out = json.loads(srv.ingest_plan(DOMAIN, [str(good), "https://example.org/a",
                                              r"\\evil\share\x.pdf"]))
    assert "error" in out
    assert srv.test_calls == [] and spy == []


@WIN
def test_a_folder_entry_that_links_to_a_share_is_refused_before_it_is_opened(spy, vault, tmp_path,
                                                                             capsys, monkeypatch):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.md").write_text("# A\n\ntext\n", encoding="utf-8")
    (folder / "b.md").write_text("# B\n\ntext\n", encoding="utf-8")
    entry = str(folder / "b.md").lower()
    monkeypatch.setattr(LP, "_is_link", lambda p: p.lower() == entry)
    monkeypatch.setattr(LP, "_readlink", lambda p: r"\\evil\share\b.md")
    code, out = _main(capsys, ["--vault", str(vault), "--domain", DOMAIN, "--runs",
                               str(tmp_path / "runs"), "--json", "--folder", str(folder),
                               "--dry-run"])
    assert code == 2 and "link" in out["error"], out
    assert spy == []
