"""A folder note whose frontmatter says `type: episode` is an episode, so its folder
record must never be a hit. Recall searches with episodes=False and must not see it; with
episodes=True the episode record alone stands for the note."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))

WORD = "zebraquartz"
FOLDER_NOTE = "Proj/Proj.md"


@pytest.fixture()
def ci():
    import meridian_index as m
    return m


@pytest.fixture()
def brain(tmp_path, monkeypatch):
    import vault_ops as vo
    root = tmp_path / "brain"
    page = root / FOLDER_NOTE
    page.parent.mkdir(parents=True)
    page.write_text(
        f'---\ntype: episode\ndate: 2026-11-20\nabstract: "{WORD} folder"\n---\n\n'
        f"# Proj\n\n{WORD} talk from a session\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(vo._VAULT_ENV, str(root))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    return root


def _hits(ci, brain, episodes):
    return [(h["path"], h["kind"]) for h in ci.search(brain, WORD, episodes=episodes, semantic=False)]


def test_recall_search_without_episodes_does_not_return_it(ci, brain):
    assert _hits(ci, brain, episodes=False) == []


def test_search_with_episodes_returns_it_once_as_an_episode(ci, brain):
    assert _hits(ci, brain, episodes=True) == [(FOLDER_NOTE, "episode")]


def test_a_second_refresh_reads_nothing(ci, brain):
    ci.refresh(brain)
    assert ci.refresh(brain) == {"added": 0, "changed": 0, "removed": 0}
