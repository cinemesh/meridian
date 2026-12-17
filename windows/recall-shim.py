#!/usr/bin/env python3
"""Stable entry point for Meridian's recall hook.

settings.json points here instead of at a versioned cache folder, so a plugin
update cannot leave the hook pointing at a deleted path. Fail-closed like the
hook itself: any problem exits 0 with no output.
"""
import json
import os
import runpy
import sys
from pathlib import Path

# The plugin's id, then the id it had before the rename: an install that has not moved yet keeps
# its recall, and once both are there the new one wins.
KEYS = ("meridian-memory@meridian-memory", "second-brain@second-brain")


def _claude_dir(home: Path) -> Path:
    """Claude Code's profile folder: CLAUDE_CONFIG_DIR when set (claude plugin install writes the registry
    there), else home/.claude."""
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(cfg) if cfg else home / ".claude"


def _loaded_folder(home: Path, key: str) -> Path | None:
    """The folder Claude Code loads the plugin from in place (`claude plugin list` shows it as
    readFromFolder): the path of a directory-source marketplace. Read from the JSON file Claude
    Code keeps, so the hook never spawns `claude` per prompt. None unless it holds the hook."""
    try:
        known = json.loads((_claude_dir(home) / "plugins" / "known_marketplaces.json")
                           .read_text(encoding="utf-8"))
        entry = known[key.split("@")[1]]
        if entry["source"]["source"] != "directory":
            return None
        folder = Path(entry["source"].get("path") or entry["installLocation"])
    except Exception:  # noqa: BLE001
        return None
    if not folder.is_absolute():  # "" or a relative path would resolve against the prompt's cwd
        return None
    return folder if (folder / "hooks" / "obsidian-recall.py").is_file() else None


def _install_path(home: Path, key: str) -> Path | None:
    """The registry's installPath for `key` (it can point at a stale cache), or None."""
    try:
        reg = json.loads((_claude_dir(home) / "plugins" / "installed_plugins.json")
                         .read_text(encoding="utf-8"))
        return Path(reg["plugins"][key][0]["installPath"])
    except Exception:  # noqa: BLE001
        return None


def resolve_root(home: Path) -> Path:
    """For each id in KEYS order: its loaded folder, else its installPath."""
    for key in KEYS:
        root = _loaded_folder(home, key) or _install_path(home, key)
        if root:
            return root
    raise LookupError("the plugin is not installed under any of " + ", ".join(KEYS))


def main() -> None:
    root = resolve_root(Path.home())
    hook = root / "hooks" / "obsidian-recall.py"
    sys.argv = [str(hook)]
    runpy.run_path(str(hook), run_name="__main__")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        sys.exit(0)
