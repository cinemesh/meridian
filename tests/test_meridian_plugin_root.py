"""The recall shim finds the plugin folder Claude Code actually loads.

Claude Code loads a folder-source marketplace plugin in place (`readFromFolder`), but
installed_plugins.json keeps an installPath that can point at a stale cache. The shim must
prefer the folder, then installPath, so a code update reaches the recall hook. It looks under the
plugin's id (meridian-memory@meridian-memory) first, then under the id it had before the rename
(second-brain@second-brain), so an install that has not moved yet keeps its recall.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SHIM = REPO / "windows" / "recall-shim.py"
KEY = "meridian-memory@meridian-memory"
OLD_KEY = "second-brain@second-brain"


def _load_shim():
    spec = importlib.util.spec_from_file_location("recall_shim", SHIM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _plugin(root: Path, marker: str) -> Path:
    (root / "hooks").mkdir(parents=True)
    (root / "hooks" / "obsidian-recall.py").write_text(f"print({marker!r})\n", encoding="utf-8")
    return root


def _registry(home: Path, install_path: Path | None, marketplace: dict | None, key: str = KEY,
              old: tuple | None = None):
    """Write the two JSON files Claude Code keeps. `old`, when given, is (installPath, marketplace)
    for the pre-rename id as well."""
    plug = home / ".claude" / "plugins"
    plug.mkdir(parents=True, exist_ok=True)
    plugins, known = {}, {}
    rows = [(key, install_path, marketplace)]
    if old is not None:
        rows.append((OLD_KEY, *old))
    for k, path, market in rows:
        if path is not None:
            plugins[k] = [{"scope": "user", "installPath": str(path)}]
        if market is not None:
            known[k.split("@")[1]] = market
    (plug / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": plugins}),
                                                 encoding="utf-8")
    (plug / "known_marketplaces.json").write_text(json.dumps(known), encoding="utf-8")


def _dir_market(folder: Path) -> dict:
    return {"source": {"source": "directory", "path": str(folder)}, "installLocation": str(folder)}


def test_prefers_the_loaded_folder_over_install_path(tmp_path):
    folder = _plugin(tmp_path / "clone", "from-folder")
    cache = _plugin(tmp_path / "cache", "from-cache")
    _registry(tmp_path, cache, _dir_market(folder))
    assert _load_shim().resolve_root(tmp_path) == folder


def test_falls_back_to_install_path_when_folder_is_gone(tmp_path):
    cache = _plugin(tmp_path / "cache", "from-cache")
    _registry(tmp_path, cache, _dir_market(tmp_path / "missing"))
    assert _load_shim().resolve_root(tmp_path) == cache


def test_falls_back_when_folder_is_not_a_plugin(tmp_path):
    (tmp_path / "clone").mkdir()
    cache = _plugin(tmp_path / "cache", "from-cache")
    _registry(tmp_path, cache, _dir_market(tmp_path / "clone"))
    assert _load_shim().resolve_root(tmp_path) == cache


def test_non_directory_marketplace_uses_install_path(tmp_path):
    cache = _plugin(tmp_path / "cache", "from-cache")
    folder = _plugin(tmp_path / "market", "from-folder")
    _registry(tmp_path, cache, {"source": {"source": "github", "repo": "x/y"},
                                "installLocation": str(folder)})
    assert _load_shim().resolve_root(tmp_path) == cache


def test_no_known_marketplaces_file_uses_install_path(tmp_path):
    cache = _plugin(tmp_path / "cache", "from-cache")
    _registry(tmp_path, cache, None)
    (tmp_path / ".claude" / "plugins" / "known_marketplaces.json").unlink()
    assert _load_shim().resolve_root(tmp_path) == cache


def test_nothing_resolvable_raises(tmp_path):
    with pytest.raises(Exception):
        _load_shim().resolve_root(tmp_path)


def test_shim_runs_the_hook_from_the_loaded_folder(tmp_path):
    folder = _plugin(tmp_path / "clone", "from-folder")
    cache = _plugin(tmp_path / "cache", "from-cache")
    _registry(tmp_path, cache, _dir_market(folder))
    env = {**os.environ, "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}
    r = subprocess.run([sys.executable, str(SHIM)], env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.stdout.strip() == "from-folder"


@pytest.mark.parametrize("bad", ["", "relative/clone", "."])
def test_empty_or_relative_marketplace_path_does_not_resolve_against_cwd(tmp_path, monkeypatch, bad):
    # A garbled known_marketplaces.json must not make the hook run whatever the cwd holds.
    cwd = _plugin(tmp_path / "cwd", "from-cwd")
    cache = _plugin(tmp_path / "cache", "from-cache")
    _registry(tmp_path, cache, {"source": {"source": "directory", "path": bad},
                                "installLocation": bad})
    monkeypatch.chdir(cwd)
    assert _load_shim().resolve_root(tmp_path) == cache


def test_marketplace_lists_the_plugin_at_the_marketplace_root():
    # Both resolvers (recall-shim.py, scheduled/plugin-root.ps1) take the marketplace folder as
    # the plugin root. That holds only while the plugin entry's source is "./".
    market = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entry = next(p for p in market["plugins"] if p["name"] == KEY.split("@")[0])
    assert entry["source"] == "./"


# --- the id: new first, then the old one ----------------------------------------------------------


def test_old_id_only_resolves_the_old_install(tmp_path):
    old = _plugin(tmp_path / "old-cache", "old")
    _registry(tmp_path, None, None, old=(old, None))
    assert _load_shim().resolve_root(tmp_path) == old


def test_new_id_only_resolves_the_new_install(tmp_path):
    new = _plugin(tmp_path / "new-cache", "new")
    _registry(tmp_path, new, None)
    assert _load_shim().resolve_root(tmp_path) == new


def test_both_ids_resolve_the_new_install(tmp_path):
    new = _plugin(tmp_path / "new-cache", "new")
    old = _plugin(tmp_path / "old-cache", "old")
    _registry(tmp_path, new, None, old=(old, None))
    assert _load_shim().resolve_root(tmp_path) == new


def test_both_ids_with_folder_marketplaces_resolve_the_new_folder(tmp_path):
    new = _plugin(tmp_path / "new-clone", "new")
    old = _plugin(tmp_path / "old-clone", "old")
    _registry(tmp_path, tmp_path / "gone-a", _dir_market(new),
              old=(tmp_path / "gone-b", _dir_market(old)))
    assert _load_shim().resolve_root(tmp_path) == new


def test_old_folder_is_used_while_the_new_id_has_nothing_usable(tmp_path):
    old = _plugin(tmp_path / "old-clone", "old")
    _registry(tmp_path, None, _dir_market(tmp_path / "missing"), old=(None, _dir_market(old)))
    assert _load_shim().resolve_root(tmp_path) == old


def test_the_shim_runs_the_new_install_when_both_are_there(tmp_path):
    new = _plugin(tmp_path / "new-clone", "from-new")
    old = _plugin(tmp_path / "old-clone", "from-old")
    _registry(tmp_path, new, _dir_market(new), old=(old, _dir_market(old)))
    env = {**os.environ, "USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}
    r = subprocess.run([sys.executable, str(SHIM)], env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.stdout.strip() == "from-new"


def test_the_scheduled_runner_reads_the_ids_in_the_same_order():
    # plugin-root.ps1 is the runner's twin of the shim (windows/tests/test-plugin-root.ps1 runs it).
    ps = (REPO / "windows" / "scheduled" / "plugin-root.ps1").read_text(encoding="utf-8")
    assert ps.index(KEY) < ps.index(OLD_KEY)
    assert _load_shim().KEYS == (KEY, OLD_KEY)


# --- CLAUDE_CONFIG_DIR: Claude Code's profile folder when it is set ----------------------------------------


def test_claude_config_dir_is_where_the_registry_is_read(tmp_path, monkeypatch):
    # `claude plugin install` writes the registry under CLAUDE_CONFIG_DIR when it is set, so the shim reads
    # it there and not under the home's .claude.
    moved = _plugin(tmp_path / "moved-cache", "from-config-dir")
    home = _plugin(tmp_path / "home-cache", "from-home")
    _registry(tmp_path / "moved", moved, None)
    _registry(tmp_path / "home", home, None)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "moved" / ".claude"))
    assert _load_shim().resolve_root(tmp_path / "home") == moved
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    assert _load_shim().resolve_root(tmp_path / "home") == home


def test_the_shim_runs_the_hook_found_under_claude_config_dir(tmp_path):
    moved = _plugin(tmp_path / "moved-cache", "from-config-dir")
    _registry(tmp_path / "moved", moved, None)
    env = {**os.environ, "USERPROFILE": str(tmp_path / "home"), "HOME": str(tmp_path / "home"),
           "CLAUDE_CONFIG_DIR": str(tmp_path / "moved" / ".claude")}
    r = subprocess.run([sys.executable, str(SHIM)], env=env, capture_output=True, text=True,
                       timeout=60)
    assert r.stdout.strip() == "from-config-dir"
