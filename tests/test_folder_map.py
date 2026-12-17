"""The three layout references agree with scripts/vault_layout.py.

references/folder-map.md is the one table that says which room each kind of note goes to;
references/vault-schema.md and references/claude-md-template.md are the prose around it.
Commands and the skill cannot import vault_layout.py, so these checks keep the prose honest.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
REFS = REPO / "references"
FOLDER_MAP = REFS / "folder-map.md"
SCHEMA = REFS / "vault-schema.md"
TEMPLATE = REFS / "claude-md-template.md"
THREE = (FOLDER_MAP, SCHEMA, TEMPLATE)

HEADERS = ["type", "room", "path", "name", "written by"]

# Every kind of note the map must place (spec behaviour 1), spelled as the code writes it.
# `task` is the Waiting-on-you item, `generated` the Agent to-dos page, `inbox` what capture
# drops in the inbox, `source` and `source-part` the Library copies fetch writes, and `archived`
# anything moved to the archive room.
EXPECTED_TYPES = {
    "project", "idea", "person", "entity", "knowledge", "research", "adr", "hub", "topic",
    "skill", "daily", "dev-log", "meeting", "review", "health", "folder", "task", "generated",
    "deposit", "inbox", "session", "episode", "source", "source-part", "archived",
}
FOLDER_ROOMS = {"projects", "knowledge", "journal"}

OLD_NAMES = [
    "Logs/", "Daily/", "Dev Logs", "Entities/", "People/", "Ideas/", "Reviews/",
    "Knowledge/Sessions", "wiki/", "raw/", "First-Brain", "kanban",
]
PLACEHOLDERS = {"{{OWNER}}", "{{VAULT_PATH}}", "{{DATE}}"}
LOG_LINE = "## [YYYY-MM-DD] <action> | <text>"
IGNORE_LINES = ["/Sources/Episodes/", "/Sources/Library/", ".claude-runs/"]

# Typographic stand-ins for ASCII: dashes and the minus sign, curly and angle quotes and primes,
# the one-glyph ellipsis, and the no-break spaces.
BANNED = {
    **{chr(c): "typographic dash" for c in range(0x2010, 0x2016)},
    chr(0x2212): "minus sign",
    **{chr(c): "typographic quote" for c in range(0x2018, 0x2020)},
    chr(0x00AB): "angle quote", chr(0x00BB): "angle quote",
    chr(0x2032): "prime", chr(0x2033): "prime",
    chr(0x2026): "ellipsis",
    chr(0x00A0): "no-break space", chr(0x202F): "no-break space", chr(0x2007): "no-break space",
}


def _load_layout():
    spec = importlib.util.spec_from_file_location("map_vault_layout", REPO / "scripts" / "vault_layout.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


VL = _load_layout()


def _cell(text: str) -> str:
    return text.strip().strip("`").strip()


def _tables(text: str) -> list[list[str]]:
    blocks, cur = [], []
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            cur.append(line.strip())
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    return blocks


def _split(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def folder_map_rows() -> tuple[list[str], list[dict]]:
    tables = _tables(FOLDER_MAP.read_text(encoding="utf-8"))
    assert len(tables) == 1, f"folder-map.md must hold exactly one table, found {len(tables)}"
    header, sep, *body = tables[0]
    assert set(sep.replace("|", "").replace(" ", "")) <= set("-:"), "second table line is not a separator"
    names = [_cell(c) for c in _split(header)]
    rows = []
    for line in body:
        cells = _split(line)
        assert len(cells) == len(names), f"row has {len(cells)} cells, header has {len(names)}: {line}"
        rows.append(dict(zip(names, cells)))
    return names, rows


def _row_label(row: dict) -> str:
    return f"row {_cell(row['type'])!r} (room {_cell(row['room'])!r}, path {_cell(row['path'])!r})"


# 1


def test_table_rooms_and_paths_match_layout():
    names, rows = folder_map_rows()
    assert names == HEADERS
    layout = VL.LAYOUT
    bad = []
    for row in rows:
        room, path = _cell(row["room"]), _cell(row["path"]).rstrip("/")
        if room not in layout:
            bad.append(f"{_row_label(row)}: room is not a LAYOUT key")
            continue
        base = layout[room]
        if not (path == base or path.startswith(base + "/")):
            bad.append(f"{_row_label(row)}: path does not start with LAYOUT[{room!r}] = {base!r}")
    assert not bad, "\n".join(bad)


# 2


def test_each_type_has_one_row_and_folder_one_per_room():
    _, rows = folder_map_rows()
    types = [_cell(r["type"]) for r in rows]
    dupes = sorted({t for t in types if t != "folder" and types.count(t) > 1})
    assert not dupes, f"types with more than one row: {dupes}"
    folder_rooms = sorted(_cell(r["room"]) for r in rows if _cell(r["type"]) == "folder")
    assert folder_rooms == sorted(FOLDER_ROOMS), f"folder rows are in {folder_rooms}"
    missing = EXPECTED_TYPES - set(types)
    assert not missing, f"types with no row: {sorted(missing)}"


# 3


@pytest.mark.parametrize("room", ["knowledge", "journal", "sources_inbox"])
def test_a_changed_layout_value_fails_test_1_naming_the_row(monkeypatch, room):
    monkeypatch.setitem(VL.LAYOUT, room, "Elsewhere")
    with pytest.raises(AssertionError) as err:
        test_table_rooms_and_paths_match_layout()
    _, rows = folder_map_rows()
    hit = next(r for r in rows if _cell(r["room"]) == room)
    assert _row_label(hit) in str(err.value)


# 4


@pytest.mark.parametrize("path", THREE, ids=lambda p: p.name)
def test_no_old_folder_names(path):
    text = path.read_text(encoding="utf-8")
    found = [n for n in OLD_NAMES if n.casefold() in text.casefold()]
    assert not found, f"{path.name} names {found}"


# 5


def test_template_placeholders_and_rooms():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert set(re.findall(r"\{\{[^{}]*\}\}", text)) == PLACEHOLDERS
    missing = [v for v in VL.LAYOUT.values() if v not in text]
    assert not missing, f"template does not name {missing}"


# 6


def test_schema_log_format_and_ignore_lines():
    text = SCHEMA.read_text(encoding="utf-8")
    assert LOG_LINE in text
    lines = {ln.strip().strip("`") for ln in text.splitlines()}
    missing = [ig for ig in IGNORE_LINES if ig not in lines]
    assert not missing, f"schema lacks the ignore lines {missing}"
    assert "{{" not in text, "the schema has no placeholders"


# 7


@pytest.mark.parametrize("path", THREE, ids=lambda p: p.name)
def test_ascii_only(path):
    text = path.read_text(encoding="utf-8")
    hits = [
        f"line {i}: {BANNED[ch]} U+{ord(ch):04X}"
        for i, line in enumerate(text.splitlines(), 1)
        for ch in line
        if ch in BANNED
    ]
    assert not hits, f"{path.name}:\n" + "\n".join(hits)


# 7b


def test_review_and_health_names_are_date_first():
    _, rows = folder_map_rows()
    by_type = {_cell(r["type"]): _cell(r["name"]) for r in rows}
    assert by_type["review"] == "YYYY-MM-DD - Weekly Review.md"
    assert by_type["health"] == "YYYY-MM-DD - Vault Health.md"
