"""A write raced by a folder swapped for a link never writes, changes or
deletes a file where the link leads (outside the vault, or inside Sources/Library or Episodes).

Each test swaps a folder at one exact step of a write, the way a process racing the engine could:
just before the temp file is made, just before or just after its rename, or after a move copied its
note. A file named like the note already sits where the link leads ("victim"), so a delete or an
overwrite there would show."""

from __future__ import annotations

import importlib
import json
import os
import pathlib
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MCP_DIR = ROOT / "integrations" / "obsidian-mcp-server"
_FRESH = ("server", "vault_ops", "vault_nav", "meridian_index", "meridian_embed")
NOTE = b"---\ntype: note\n---\n\nold words\n"
VICTIM = b"victim bytes, not the engine's\n"
LONG_S = "Epi\u017fodes"  # casefolds to "episodes"; NTFS keeps it a separate name


def _load(monkeypatch):
    pytest.importorskip("mcp")
    monkeypatch.syspath_prepend(str(MCP_DIR))
    for name in _FRESH:
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("server")


def _put(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _files(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _unlink_dir(link: Path) -> None:
    try:
        link.rmdir()  # a junction, or a folder symlink on Windows
    except OSError:
        link.unlink()  # a folder symlink on POSIX


class _Swap:
    """Turn `folder` into a link to `to` (once), keeping the real folder as `<folder>-away`."""

    def __init__(self, folder: Path, to: Path):
        self.folder, self.to = folder, to
        self.away = folder.with_name(folder.name + "-away")
        self.done = False

    def __call__(self) -> None:
        if self.done:
            return
        from _vault import link_dir

        self.folder.rename(self.away)
        link_dir(self.folder, self.to)
        self.done = True

    def undo(self) -> None:
        if self.done:
            _unlink_dir(self.folder)
            self.away.rename(self.folder)
            self.done = False

    @property
    def real(self) -> Path:
        return self.away if self.done else self.folder


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    root.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(root))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    _put(root, "Sources/Library/d/keep.md", b"library\n")
    _put(root, "Sources/Episodes/2026-12-01-aaaa1111.md", b"---\ntype: episode\n---\n\nword for word\n")
    _put(root, "Knowledge/A/src.md", NOTE)
    _put(root, "Knowledge/R/kept.md", b"kept\n")
    _put(root, "Knowledge/R/a.md", NOTE)
    (root / "Sources" / "inbox").mkdir(parents=True)
    return root


def _led(vault: Path, tmp_path: Path, kind: str) -> Path:
    led = tmp_path / "outside" if kind == "outside" else vault / "Sources" / "Library" / "d"
    led.mkdir(parents=True, exist_ok=True)
    return led


def _tool(srv, tool: str):
    """(folder rel the write lands in, note file name, call)."""
    if tool == "capture":
        name = f"{date.today().isoformat()} - hello world.md"
        return "Sources/inbox", name, lambda: srv.obsidian_capture("hello world")
    if tool == "save":
        return "Knowledge/R", "n9.md", lambda: srv.obsidian_save_note("n9", "secret body", path="Knowledge/R/n9.md")
    if tool == "move":
        return "Knowledge/R", "dst.md", lambda: srv.obsidian_move_note("Knowledge/A/src.md", "Knowledge/R/dst.md")
    return "Knowledge/R", "a.md", lambda: srv.obsidian_replace_text("Knowledge/R/a.md", "old words", "new words")


def _is_temp(path) -> bool:
    return Path(path).name.endswith(".tmp")


def _around_rename(monkeypatch, before=None, after=None) -> None:
    """Run `before` just before, and `after` just after, the rename that puts a temp file in place."""
    method = "rename" if os.name == "nt" else "hardlink_to"
    for name in {method, "replace"}:
        real = getattr(pathlib.Path, name)

        def wrapped(self, target, _real=real, _name=name):
            temp = target if _name == "hardlink_to" else self
            if before and _is_temp(temp):
                before()
            out = _real(self, target)
            if after and _is_temp(temp):
                after()
            return out

        monkeypatch.setattr(pathlib.Path, name, wrapped)


def _at_create(monkeypatch, vo, swap) -> None:
    real = vo.tempfile.mkstemp

    def racing(*args, **kwargs):
        swap()
        return real(*args, **kwargs)

    monkeypatch.setattr(vo.tempfile, "mkstemp", racing)


# ---- a swap right after the rename deletes nothing -------------------------------------------

@pytest.mark.parametrize("kind", ["outside", "library"])
@pytest.mark.parametrize("tool", ["save", "capture", "move", "edit"])
def test_a_swap_after_the_rename_deletes_nothing_where_the_link_led(vault, monkeypatch, tmp_path, tool, kind):
    srv = _load(monkeypatch)
    folder_rel, name, call = _tool(srv, tool)
    led = _led(vault, tmp_path, kind)
    _put(led, name, NOTE if tool == "edit" else VICTIM)
    before = _files(led)
    swap = _Swap(vault / folder_rel, led)
    _around_rename(monkeypatch, after=swap)
    out = json.loads(call())
    assert swap.done, "the race never ran"
    assert _files(led) == before, out
    # The rename names the folder the handle check passed, so the note is there, whole.
    assert "error" not in out, out
    landed = (swap.real / name).read_bytes()
    assert (b"new words" if tool == "edit" else b"type:") in landed
    assert not [p for p in _files(swap.real) if p.endswith(".tmp")]


# ---- races before the temp file and before the rename ----------------------

@pytest.mark.parametrize("kind", ["outside", "library"])
@pytest.mark.parametrize("tool", ["save", "capture", "move", "edit"])
def test_a_swap_before_the_temp_file_writes_nothing_where_the_link_led(vault, monkeypatch, tmp_path, tool, kind):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    folder_rel, name, call = _tool(srv, tool)
    led = _led(vault, tmp_path, kind)
    _put(led, name, NOTE if tool == "edit" else VICTIM)
    before = _files(led)
    swap = _Swap(vault / folder_rel, led)
    _at_create(monkeypatch, vo, swap)
    out = json.loads(call())
    assert swap.done, "the race never ran"
    assert str(out.get("error", "")).startswith("refused"), out
    assert _files(led) == before
    if tool == "move":
        assert (vault / "Knowledge" / "A" / "src.md").read_bytes() == NOTE


@pytest.mark.parametrize("tool", ["save", "capture", "move", "edit"])
def test_a_swap_before_the_rename_writes_nothing_where_the_link_led(vault, monkeypatch, tmp_path, tool):
    srv = _load(monkeypatch)
    folder_rel, name, call = _tool(srv, tool)
    led = _led(vault, tmp_path, "outside")
    _put(led, name, NOTE if tool == "edit" else VICTIM)
    before = _files(led)
    swap = _Swap(vault / folder_rel, led)
    _around_rename(monkeypatch, before=swap)
    call()
    assert swap.done, "the race never ran"
    assert _files(led) == before


@pytest.mark.parametrize("tool", ["save", "edit"])
def test_the_rename_names_the_checked_folder_not_the_written_one(tmp_path, monkeypatch, tool):
    # The vault is reached through a link. Re-pointed at the Library for the moment of the rename,
    # the written path would lead there; the checked real folder does not.
    from _vault import link_dir

    real_vault = tmp_path / "brain"
    _put(real_vault, "Knowledge/R/kept.md", b"kept\n")
    _put(real_vault, "Knowledge/R/a.md", NOTE)
    lib = real_vault / "Sources" / "Library" / "d"
    (lib / "Knowledge" / "R").mkdir(parents=True)
    entry = tmp_path / "vault-link"
    link_dir(entry, real_vault)
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(entry))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "0")
    srv = _load(monkeypatch)
    state = {"n": 0}

    def repoint(to: Path) -> None:
        _unlink_dir(entry)
        link_dir(entry, to)
        state["n"] += 1

    _around_rename(monkeypatch, before=lambda: repoint(lib), after=lambda: repoint(real_vault))
    _, name, call = _tool(srv, tool)
    out = json.loads(call())
    assert state["n"] == 2, "the race never ran"
    assert "error" not in out, out
    assert _files(lib / "Knowledge") == {}
    landed = (real_vault / "Knowledge" / "R" / name).read_bytes()
    assert (b"new words" if tool == "edit" else b"secret body") in landed


def test_folders_made_for_a_refused_write_are_removed(vault, monkeypatch):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    monkeypatch.setattr(vo, "_same_place", lambda a, b: False)  # every handle check now fails
    out = json.loads(srv.obsidian_save_note("deep", "body", path="Knowledge/New/Deeper/deep.md"))
    assert str(out.get("error", "")).startswith("refused"), out
    assert not (vault / "Knowledge" / "New").exists()


# ---- a Unicode case-fold look-alike cannot lead a write into Episodes ------------------

def test_a_long_s_look_alike_raced_into_episodes_is_refused(vault, monkeypatch):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    look = vault / "Sources" / LONG_S
    try:
        look.mkdir()
    except FileExistsError:
        pytest.skip("this file system folds the long s into s")
    episodes = vault / "Sources" / "Episodes"
    before = _files(episodes)
    swap = _Swap(look, episodes)
    _at_create(monkeypatch, vo, swap)
    out = json.loads(srv.obsidian_save_note("raced", "secret", path=f"Sources/{LONG_S}/raced.md"))
    assert swap.done, "the race never ran"
    assert str(out.get("error", "")).startswith("refused"), out
    assert _files(episodes) == before


# ---- a move's source side and its undo act only through a checked handle ---------------------

def _after_copy(monkeypatch, vo, fn) -> None:
    real = vo._create_with_dirs

    def copied(*args, **kwargs):
        out = real(*args, **kwargs)
        fn()
        return out

    monkeypatch.setattr(vo, "_create_with_dirs", copied)


def test_a_move_whose_source_folder_is_raced_deletes_nothing_outside(vault, monkeypatch, tmp_path):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    outside = tmp_path / "outside"
    _put(outside, "src.md", NOTE)  # identical bytes, as a backup or sync copy of the vault has
    swap = _Swap(vault / "Knowledge" / "A", outside)
    _after_copy(monkeypatch, vo, swap)
    out = json.loads(srv.obsidian_move_note("Knowledge/A/src.md", "Knowledge/B/dst.md"))
    assert swap.done, "the race never ran"
    assert "error" in out, out
    assert _files(outside) == {"src.md": NOTE}
    assert (swap.real / "src.md").read_bytes() == NOTE
    assert not (vault / "Knowledge" / "B").exists(), "the copy and its folder go again"


def test_an_undone_move_deletes_nothing_where_a_raced_destination_led(vault, monkeypatch, tmp_path):
    srv = _load(monkeypatch)
    vo = sys.modules["vault_ops"]
    outside = tmp_path / "outside"
    _put(outside, "dst.md", NOTE)  # identical to the copy the move made
    swap = _Swap(vault / "Knowledge" / "R", outside)

    def race():
        swap()
        _put(vault, "Knowledge/A/src.md", NOTE + b"late edit\n")  # the move now cancels

    _after_copy(monkeypatch, vo, race)
    out = json.loads(srv.obsidian_move_note("Knowledge/A/src.md", "Knowledge/R/dst.md"))
    assert swap.done, "the race never ran"
    assert "changed" in out.get("error", ""), out
    assert _files(outside) == {"dst.md": NOTE}
    assert (vault / "Knowledge" / "A" / "src.md").read_bytes().endswith(b"late edit\n")


# ---- log.md with a second name (a hard link) gets no line ------------------------------

def test_a_hard_linked_log_gets_no_line(vault, monkeypatch, tmp_path):
    srv = _load(monkeypatch)
    victim = _put(tmp_path, "victim.txt", VICTIM)
    try:
        os.link(victim, vault / "log.md")
    except OSError as exc:
        pytest.skip(f"cannot make a hard link here: {exc}")
    out = json.loads(srv.obsidian_save_note("hl", "body", path="Knowledge/hl.md"))
    assert out.get("saved") == "Knowledge/hl.md", out
    assert "error" in out["log"], out
    assert victim.read_bytes() == VICTIM


def test_a_plain_log_still_gets_its_line(vault, monkeypatch):
    srv = _load(monkeypatch)
    out = json.loads(srv.obsidian_save_note("ok", "body", path="Knowledge/ok.md"))
    assert "error" not in out["log"], out
    assert "Knowledge/ok.md" in (vault / "log.md").read_text(encoding="utf-8")
