"""Small helpers the engine tests share: a scratch vault and a way to write notes into it."""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENGINE_DIR = REPO / "integrations" / "obsidian-mcp-server"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))
if str(REPO / "scripts") not in sys.path:
    sys.path.append(str(REPO / "scripts"))


def note(vault: Path, rel: str, body: str = "", *, mtime: float | None = None, **front) -> Path:
    """Write `rel` with frontmatter `front` (type defaults to concept) and `body`; return its path."""
    front.setdefault("type", "concept")
    head = "".join(f"{k.replace('_', '-') if k == 'ai_first' else k}: {v}\n" for k, v in front.items())
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{head}---\n\n{body}\n", encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def paths(hits) -> list:
    return [h["path"] for h in hits]


def link_dir(link: Path, target: Path, kind: str = "any") -> str:
    """Make `link` a directory link to `target`: "symlink", "junction" or "any" (a symlink, else a
    junction, which Windows lets any account make). Returns the kind made; skips the test if none."""
    import subprocess

    import pytest

    link.parent.mkdir(parents=True, exist_ok=True)
    if kind in ("symlink", "any"):
        try:
            link.symlink_to(target, target_is_directory=True)
            return "symlink"
        except OSError as exc:  # WinError 1314: this account may not create symlinks
            if kind == "symlink":
                pytest.skip(f"could not make a symlink: {exc}")
    if os.name != "nt":
        pytest.skip("junctions are a Windows feature")
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    if done.returncode != 0:
        pytest.skip(f"could not make a junction: {done.stdout} {done.stderr}")
    return "junction"
