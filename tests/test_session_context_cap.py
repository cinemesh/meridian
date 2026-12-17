"""The session-start block stays within 9,500 UTF-8 bytes.

Room lines go first, last room first; then the manual becomes a pointer. The skill root line
and the vault header always stay. The manual is never cut part way.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LOADER = REPO / "hooks" / "load_vault_context.py"
CAP = 9500


def _load():
    spec = importlib.util.spec_from_file_location("loader_cap", LOADER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def loader(tmp_path, monkeypatch):
    for key in [k for k in os.environ if k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_"))]:
        monkeypatch.delenv(key)
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    monkeypatch.setenv("MERIDIAN_MEM_ENV_FILE", str(tmp_path / "missing" / ".env"))
    return _load()


def _vault(tmp_path: Path, manual: str, rooms: int = 0) -> Path:
    v = tmp_path / "vault"
    v.mkdir()
    (v / "_CLAUDE.md").write_text(manual, encoding="utf-8")
    for i in range(rooms):
        room = v / f"Room{i:02d}"
        room.mkdir()
        (room / f"Room{i:02d}.md").write_text(
            f"---\ntype: folder\nabstract: Room number {i:02d} holds notes about topic {i:02d}\n---\n",
            encoding="utf-8")
    return v


def _block(loader, monkeypatch, vault: Path) -> str:
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(vault))
    text = loader.build_context({"cwd": str(vault)})
    assert len(text.encode("utf-8")) <= CAP
    assert text.startswith("**Skill root**: ")
    assert f"**Vault**: {vault.as_posix()}" in text
    return text


def _manual(size: int, unit: str = "rule line for the vault\n", chars: bool = False) -> str:
    """A manual of about `size` UTF-8 bytes (or characters, with chars=True)."""
    def measure(t: str) -> int:
        return len(t) if chars else len(t.encode("utf-8"))

    text = "# Vault rules\n"
    while measure(text + unit) <= size:
        text += unit
    return text + "END-OF-MANUAL"


def test_a_3kb_manual_is_loaded_whole(loader, monkeypatch, tmp_path):
    manual = _manual(3000)
    text = _block(loader, monkeypatch, _vault(tmp_path, manual))
    assert manual.strip() in text


def test_a_9kb_cjk_manual_becomes_the_pointer(loader, monkeypatch, tmp_path):
    # 9,000 characters: under the cap counted in characters, about 27 KB in UTF-8 bytes.
    unit = "\u4fdd\u5b58\u7b14\u8bb0\u65f6\u8bf7\u9075\u5b88\u89c4\u5219\n"
    manual = _manual(9000, unit=unit, chars=True)
    assert len(manual) < CAP < len(manual.encode("utf-8"))
    vault = _vault(tmp_path, manual)
    text = _block(loader, monkeypatch, vault)
    assert "END-OF-MANUAL" not in text and unit.strip() not in text
    assert "is not loaded" in text
    assert f"{vault.as_posix()}/_CLAUDE.md" in text
    assert "@../_CLAUDE.md" in text and f"{vault.as_posix()}/.claude/CLAUDE.md" in text


def test_room_lines_drop_last_first_and_the_manual_stays_whole(loader, monkeypatch, tmp_path):
    manual = _manual(7600)
    text = _block(loader, monkeypatch, _vault(tmp_path, manual, rooms=40))
    assert manual.strip() in text
    kept = [i for i in range(40) if f"Room Room{i:02d}/:" in text]
    assert kept, "some room lines fit beside the manual"
    assert len(kept) < 40, "the fixture must overflow"
    assert kept == list(range(len(kept))), "the last rooms go first"


def test_all_40_room_lines_fit_beside_a_small_manual(loader, monkeypatch, tmp_path):
    text = _block(loader, monkeypatch, _vault(tmp_path, _manual(1000), rooms=40))
    assert all(f"Room Room{i:02d}/:" in text for i in range(40))


def test_a_manual_too_big_alone_turns_to_pointer_and_rooms_come_back(loader, monkeypatch, tmp_path):
    text = _block(loader, monkeypatch, _vault(tmp_path, _manual(20000), rooms=40))
    assert "END-OF-MANUAL" not in text and "is not loaded" in text
    assert "Room Room00/:" in text


def test_apply_cap_keeps_rank_zero_parts_and_cuts_highest_rank_last_first(loader):
    part = loader.Part
    parts = [
        part(loader.KEEP, "A" * 50),
        part(loader.MANUAL, "M" * 80, fallback="pointer"),
        part(loader.ROOMS, "r1" * 10),
        part(loader.ROOMS, "r2" * 10),
    ]
    # 160 bytes: the last room goes; the manual stays whole.
    assert [p.text for p in loader.apply_cap(parts, cap=160)] == ["A" * 50, "M" * 80, "r1" * 10]
    # 90 bytes: both rooms go, the manual shrinks to its pointer, then the first room fits again.
    assert [p.text for p in loader.apply_cap(parts, cap=90)] == ["A" * 50, "pointer", "r1" * 10]
    # Below the rank-0 parts: they stay anyway.
    assert loader.render(loader.apply_cap(parts, cap=10)).startswith("A" * 50)
