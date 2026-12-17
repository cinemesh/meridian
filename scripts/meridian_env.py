"""Where Meridian's Python code gets its settings, and the table of env names old and new.

Every Python caller asks this module for a setting instead of reading os.environ itself, so the
move to the MERIDIAN_MEM_ names happens in one place. A setting can be given under its new name
or under the name it had before the rename; the new name wins, and the process env wins over the
config file.

It also picks the folders whose names changed with the rename (capture, data), so the hooks and
the index agree on them with the PowerShell side.

Standard library only: the MCP server imports this file under `uv run --no-project`.
Nothing here writes the env, creates a folder or moves a file.
"""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "ENV_MAP", "PREFIX", "capture_home", "config_dir", "data_dir", "env_file", "env_value",
    "vault_path",
]

PREFIX = "MERIDIAN_MEM_"

# Old name -> Meridian name. The rule: PREFIX plus what follows the old family word.
# tests/test_env.py checks that every name the code uses has a row here, and that the PowerShell
# twin's table (windows/capture/brain-capture.ps1, $MeridianEnvBefore) holds only rows of this one.
ENV_MAP: dict[str, str] = {
    # Plugin, recall and search knobs.
    "OBSIDIAN_AGENT_NEXT_STALE_DAYS": "MERIDIAN_MEM_AGENT_NEXT_STALE_DAYS",
    "OBSIDIAN_AGENT_TODOS_PAGE": "MERIDIAN_MEM_AGENT_TODOS_PAGE",
    "OBSIDIAN_BG_AGENT_ENABLED": "MERIDIAN_MEM_BG_AGENT_ENABLED",
    "OBSIDIAN_BOOKKEEPING": "MERIDIAN_MEM_BOOKKEEPING",
    "OBSIDIAN_COMMANDS_DIR": "MERIDIAN_MEM_COMMANDS_DIR",
    "OBSIDIAN_ENV_FILE": "MERIDIAN_MEM_ENV_FILE",
    "OBSIDIAN_FOLDERS": "MERIDIAN_MEM_FOLDERS",
    "OBSIDIAN_INDEX_STALE_WARN_PCT": "MERIDIAN_MEM_INDEX_STALE_WARN_PCT",
    "OBSIDIAN_POST_WRITE_CMD": "MERIDIAN_MEM_POST_WRITE_CMD",
    "OBSIDIAN_POST_WRITE_TIMEOUT": "MERIDIAN_MEM_POST_WRITE_TIMEOUT",
    "OBSIDIAN_RECALL_CARD": "MERIDIAN_MEM_RECALL_CARD",
    "OBSIDIAN_RECALL_CARD_FACTS": "MERIDIAN_MEM_RECALL_CARD_FACTS",
    "OBSIDIAN_RECALL_DEADLINE_S": "MERIDIAN_MEM_RECALL_DEADLINE_S",
    "OBSIDIAN_RECALL_DUP": "MERIDIAN_MEM_RECALL_DUP",
    "OBSIDIAN_RECALL_ENABLED": "MERIDIAN_MEM_RECALL_ENABLED",
    "OBSIDIAN_RECALL_EPISODE_FILTER": "MERIDIAN_MEM_RECALL_EPISODE_FILTER",
    "OBSIDIAN_RECALL_FACTUAL_BONUS": "MERIDIAN_MEM_RECALL_FACTUAL_BONUS",
    "OBSIDIAN_RECALL_HINT": "MERIDIAN_MEM_RECALL_HINT",
    "OBSIDIAN_RECALL_HINT_MIN_MORE": "MERIDIAN_MEM_RECALL_HINT_MIN_MORE",
    "OBSIDIAN_RECALL_HINT_MIN_NOTES": "MERIDIAN_MEM_RECALL_HINT_MIN_NOTES",
    "OBSIDIAN_RECALL_MATCH_SHARE": "MERIDIAN_MEM_RECALL_MATCH_SHARE",
    "OBSIDIAN_RECALL_MAX_CHARS": "MERIDIAN_MEM_RECALL_MAX_CHARS",
    "OBSIDIAN_RECALL_MAX_NOTES": "MERIDIAN_MEM_RECALL_MAX_NOTES",
    "OBSIDIAN_RECALL_MAX_SOURCES": "MERIDIAN_MEM_RECALL_MAX_SOURCES",
    "OBSIDIAN_RECALL_MIN_IDF": "MERIDIAN_MEM_RECALL_MIN_IDF",
    "OBSIDIAN_RECALL_STANDING_BONUS": "MERIDIAN_MEM_RECALL_STANDING_BONUS",
    "OBSIDIAN_RECALL_STEM": "MERIDIAN_MEM_RECALL_STEM",
    "OBSIDIAN_RECALL_SUBJECTS": "MERIDIAN_MEM_RECALL_SUBJECTS",
    "OBSIDIAN_RECALL_TASK_WORDS": "MERIDIAN_MEM_RECALL_TASK_WORDS",
    "OBSIDIAN_SCAN_CACHE_CHARS": "MERIDIAN_MEM_SCAN_CACHE_CHARS",
    "OBSIDIAN_SEARCH_DEWEIGHT": "MERIDIAN_MEM_SEARCH_DEWEIGHT",
    "OBSIDIAN_SEARCH_ENTITY_BOOST": "MERIDIAN_MEM_SEARCH_ENTITY_BOOST",
    "OBSIDIAN_SEARCH_IDF": "MERIDIAN_MEM_SEARCH_IDF",
    "OBSIDIAN_SEARCH_LENGTHNORM": "MERIDIAN_MEM_SEARCH_LENGTHNORM",
    "OBSIDIAN_SEARCH_LOG_WEIGHT": "MERIDIAN_MEM_SEARCH_LOG_WEIGHT",
    "OBSIDIAN_SEARCH_MAX_FILES": "MERIDIAN_MEM_SEARCH_MAX_FILES",
    "OBSIDIAN_SEARCH_STATUS_FADE": "MERIDIAN_MEM_SEARCH_STATUS_FADE",
    "OBSIDIAN_SEARCH_TASKS_LAST": "MERIDIAN_MEM_SEARCH_TASKS_LAST",
    "OBSIDIAN_SEARCH_WHOLEWORD": "MERIDIAN_MEM_SEARCH_WHOLEWORD",
    "OBSIDIAN_VAULT_PATH": "MERIDIAN_MEM_VAULT_PATH",
    # The local index.
    "CEREBRO_CHUNK_CHARS": "MERIDIAN_MEM_CHUNK_CHARS",
    "CEREBRO_EMBED": "MERIDIAN_MEM_EMBED",
    "CEREBRO_EMBED_MODEL": "MERIDIAN_MEM_EMBED_MODEL",
    "CEREBRO_EPISODE_MAX_DAYS": "MERIDIAN_MEM_EPISODE_MAX_DAYS",
    "CEREBRO_EPISODE_MAX_MB": "MERIDIAN_MEM_EPISODE_MAX_MB",
    "CEREBRO_EPISODE_SLOTS": "MERIDIAN_MEM_EPISODE_SLOTS",
    "CEREBRO_EPISODE_WEIGHT": "MERIDIAN_MEM_EPISODE_WEIGHT",
    "CEREBRO_INDEX": "MERIDIAN_MEM_INDEX",
    "CEREBRO_INDEX_DIR": "MERIDIAN_MEM_INDEX_DIR",
    "CEREBRO_INDEX_REFRESH": "MERIDIAN_MEM_INDEX_REFRESH",
    "CEREBRO_MODEL_DIR": "MERIDIAN_MEM_MODEL_DIR",
    "CEREBRO_REFRESH_BUDGET_S": "MERIDIAN_MEM_REFRESH_BUDGET_S",
    "CEREBRO_SLOT_FLOOR": "MERIDIAN_MEM_SLOT_FLOOR",
    "CEREBRO_TEST_ROOT": "MERIDIAN_MEM_TEST_ROOT",
    "CEREBRO_TIE_BAND": "MERIDIAN_MEM_TIE_BAND",
    # Capture and the scheduled passes.
    "BRAIN_CAPTURE_CHILD": "MERIDIAN_MEM_CAPTURE_CHILD",
    "BRAIN_CAPTURE_CLAUDE": "MERIDIAN_MEM_CAPTURE_CLAUDE",
    "BRAIN_CAPTURE_HOME": "MERIDIAN_MEM_CAPTURE_HOME",
    "BRAIN_CAPTURE_IDLE_HOURS": "MERIDIAN_MEM_CAPTURE_IDLE_HOURS",
    "BRAIN_CAPTURE_NOW": "MERIDIAN_MEM_CAPTURE_NOW",
    "BRAIN_CAPTURE_PROJECTS": "MERIDIAN_MEM_CAPTURE_PROJECTS",
    "BRAIN_CAPTURE_SPAWN_LOG": "MERIDIAN_MEM_CAPTURE_SPAWN_LOG",
    "BRAIN_CAPTURE_SWEEP_PIECES": "MERIDIAN_MEM_CAPTURE_SWEEP_PIECES",
    "BRAIN_CAPTURE_TEST": "MERIDIAN_MEM_CAPTURE_TEST",
    "BRAIN_PASS_ISOLATED": "MERIDIAN_MEM_PASS_ISOLATED",
    "BRAIN_PASS_SPAWN_LOG": "MERIDIAN_MEM_PASS_SPAWN_LOG",
    "BRAIN_PROTECTED_VAULTS": "MERIDIAN_MEM_PROTECTED_VAULTS",
    "BRAIN_TEST_REAL_PROFILE": "MERIDIAN_MEM_TEST_REAL_PROFILE",
    # Named outside the three families; listed by hand.
    "AI_FIRST_SKIP_CHECKS": "MERIDIAN_MEM_SKIP_CHECKS",
}

_OLD_FOR = {new: old for old, new in ENV_MAP.items()}

_CONFIG_DIR = (".config", "meridian-memory")
_CAPTURE_NEW = (".claude", "meridian-memory", "capture")
_CAPTURE_OLD = (".claude", "brain-capture")
_DATA_NEW = "meridian-memory"
_DATA_OLD = "cerebro"
_QUOTES = ('"', "'")


def _names(name: str) -> tuple[str, ...]:
    """The names to look under for `name`: the Meridian one first, then the old one."""
    if name in ENV_MAP:
        return (ENV_MAP[name], name)
    if name in _OLD_FOR:
        return (name, _OLD_FOR[name])
    return (name,)


def _first_set(source, spellings: tuple[str, ...]) -> str:
    """The first non-blank value in `source` under one of `spellings`, stripped; else ""."""
    for spelling in spellings:
        text = (source.get(spelling) or "").strip()
        if text:
            return text
    return ""


def config_dir() -> Path:
    """The settings folder, whether or not it exists."""
    return Path.home().joinpath(*_CONFIG_DIR)


def env_file() -> Path:
    """The config file: an override from the process env, or `.env` in the settings folder."""
    chosen = _first_set(os.environ, _names("MERIDIAN_MEM_ENV_FILE"))
    return Path(chosen).expanduser() if chosen else config_dir().joinpath(".env")


def _unquoted(text: str) -> str:
    if len(text) > 1 and text[0] in _QUOTES and text.endswith(text[0]):
        return text[1:-1]
    return text


def _file_values(path: Path) -> dict[str, str]:
    """KEY=value pairs from a dotenv-style file, read as plain text and never run.

    Unreadable means empty: a missing file or a folder gives {}. A line that is not UTF-8 is
    skipped alone, so one stray byte in a comment does not hide the rest of the file.
    """
    found: dict[str, str] = {}
    try:
        body = path.read_bytes()
    except (OSError, ValueError):
        return found
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]
    for raw in body.splitlines():
        try:
            row = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            continue
        if row.startswith("export "):
            row = row[len("export "):]
        key, equals, value = row.partition("=")
        key = key.strip()
        if row.startswith("#") or not equals or not key:
            continue
        found[key] = _unquoted(value.strip())
    return found


def env_value(name: str, default: str = "") -> str:
    """The setting `name` (old or new spelling), stripped; `default` if it is set nowhere.

    Order: process env new, process env old, config file new, config file old. Blank is unset.
    The file is read only when the process env has no value.
    """
    spellings = _names(name)
    return (
        _first_set(os.environ, spellings)
        or _first_set(_file_values(env_file()), spellings)
        or default
    )


def vault_path() -> str:
    """The vault folder as configured, or "" when none is set."""
    return env_value("MERIDIAN_MEM_VAULT_PATH")


def capture_home() -> Path:
    """The capture folder: ledger, locks, run log and rules files all live here.

    Order: the env override (new name, then old); else the folder that holds ledger/ (new, then
    old); else the old folder if it exists; else the new one. Keyed on ledger/, so a new folder
    that holds only a rules file cannot take over from the folder the ledger is in. The PowerShell
    twin is Get-CapHome in windows/capture/brain-capture.ps1. Like the twin, it reads the override
    from the process env only, never the config file, so both always pick the same folder.
    """
    given = _first_set(os.environ, _names("MERIDIAN_MEM_CAPTURE_HOME"))
    if given:
        return Path(given)
    new = Path.home().joinpath(*_CAPTURE_NEW)
    old = Path.home().joinpath(*_CAPTURE_OLD)
    for folder in (new, old):
        if folder.joinpath("ledger").is_dir():
            return folder
    return old if old.is_dir() else new


def data_dir(leaf: str) -> Path:
    """A rebuildable cache folder (`index`, `models`) under the local app data folder.

    Chosen per folder: the new one if it exists, else the old one if it exists, else the new one.
    The env overrides for each folder are the caller's.
    """
    base = os.environ.get("LOCALAPPDATA", "").strip()
    root = Path(base) if base else Path.home() / ".cache"
    new = root / _DATA_NEW / leaf
    old = root / _DATA_OLD / leaf
    if new.is_dir() or not old.is_dir():
        return new
    return old
