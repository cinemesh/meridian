"""SKILL.md checks.

The manual is read by a session before it touches the vault, so every name it cites
must exist, its shape is fixed, and it stays short and plain ASCII. Each checker below
is also run on a small made-up text, so a broken checker cannot pass the real file.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
MANUAL = REPO / "SKILL.md"
SERVER = REPO / "integrations" / "obsidian-mcp-server" / "server.py"

DESCRIPTION = (
    "Manual for the owner's Meridian vault: the seven rooms and which note goes where, "
    "what recall injects and what the Sources/Episodes record holds, what the nightly pass "
    "folds in, which files only code may write, and the index of commands and MCP tools. "
    "Load it before any work that touches the vault."
)

SECTIONS = [
    "Rooms and memory",
    "Hands off",
    "Before the first write",
    "Filing a note",
    "Next steps and owner items",
    "Ingest",
    "Index of commands and tools",
]

FORBIDDEN = [
    "Logs/", "migrate_log", "commands/obsidian-", "wiki/", "raw/", "First-Brain", "Dev Logs",
    "Daily/", "People/", "Entities/",
]

REQUIRED = ["10,000", "@../_CLAUDE.md", "Sources/Episodes", "agent_next.py waiting add"]

# Typographic dashes and quotes, the one-glyph ellipsis, and no-break spaces.
NOT_ASCII_LOOKALIKES = re.compile("[\u2010-\u2015\u2018-\u201f\u2026\u00a0\u202f\u2007]")

MAX_LINES = 250


# ---- checkers -----------------------------------------------------------------------------


def split_front(text: str) -> tuple[dict, str]:
    """Frontmatter mapping and the body after it; raises ValueError when absent."""
    if not text.startswith("---\n"):
        raise ValueError("no frontmatter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ValueError("frontmatter not closed")
    meta = yaml.safe_load(text[4:end])
    if not isinstance(meta, dict):
        raise ValueError("frontmatter is not a mapping")
    return meta, text[end + 5:]


def level_two_headings(body: str) -> list[str]:
    """`## ` headings outside fenced code blocks, in order."""
    found, fenced = [], False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced and line.startswith("## "):
            found.append(line[3:].strip())
    return found


def slash_commands(text: str) -> set[str]:
    return set(re.findall(r"/meridian-memory:([a-z0-9-]+)", text))


def tool_names(text: str) -> set[str]:
    return set(re.findall(r"\b(?:obsidian|ingest)_[a-z_]+\b", text))


def section(body: str, heading: str) -> str:
    """The text under one `## ` heading, up to the next one outside a code fence; raises when
    absent."""
    out, inside, fenced = [], False, False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip() == heading
            continue
        if inside:
            out.append(line)
    if not inside:
        raise LookupError(heading)
    return "\n".join(out)


def repo_paths(text: str) -> set[str]:
    return set(re.findall(r"\b(?:scripts/[\w./-]+\.py|references/[\w./-]+\.md)\b", text))


def defined_functions(source: str) -> set[str]:
    tree = ast.parse(source)
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef)
    return {node.name for node in ast.walk(tree) if isinstance(node, kinds)}


def _decorator_name(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def registered_tools(source: str) -> set[str]:
    """Functions decorated with `@<server>.tool(...)`, the ones a client can call."""
    tree = ast.parse(source)
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef)
    return {node.name for node in ast.walk(tree) if isinstance(node, kinds)
            and any(_decorator_name(d) == "tool" for d in node.decorator_list)}


def table_row(text: str, name: str) -> str:
    """The table row whose first cell is `name` in backticks; raises when absent."""
    for line in text.splitlines():
        if line.startswith(f"| `{name}` |"):
            return line
    raise LookupError(name)


def line_with(text: str, needle: str) -> str:
    """The one line holding `needle`; raises when there is none or more than one."""
    found = [line for line in text.splitlines() if needle in line]
    if len(found) != 1:
        raise LookupError(f"{needle!r} on {len(found)} lines")
    return found[0]


def forbidden_hits(text: str) -> list[str]:
    low = text.lower()
    return [word for word in FORBIDDEN if word.lower() in low]


def lookalike_hits(text: str) -> list[str]:
    return [f"line {text.count(chr(10), 0, m.start()) + 1}: U+{ord(m.group()):04X}"
            for m in NOT_ASCII_LOOKALIKES.finditer(text)]


# ---- the checkers on made-up text ----------------------------------------------------------

SAMPLE = """---
name: sample
description: "a sample"
---

# Title

## One

```text
## not a heading
```

Run /meridian-memory:find, then obsidian_beta; see scripts/x.py and references/y.md.

## Two
"""


def test_checkers_on_a_sample():
    meta, body = split_front(SAMPLE)
    assert meta == {"name": "sample", "description": "a sample"}
    assert level_two_headings(body) == ["One", "Two"]
    assert slash_commands(body) == {"find"}
    assert tool_names(body) == {"obsidian_beta"}
    assert tool_names("call ingest_plan, then ingest_apply; not reingest_x") == {
        "ingest_plan", "ingest_apply"}
    assert section(body, "One").strip().endswith("references/y.md.")
    with pytest.raises(LookupError):
        section(body, "Three")
    assert repo_paths(body) == {"scripts/x.py", "references/y.md"}
    assert defined_functions("def a():\n    pass\nasync def b():\n    pass\n") == {"a", "b"}
    server = "\n".join([
        "@mcp.tool()", "def obsidian_a():", "    pass",
        "@mcp.tool", "async def obsidian_b():", "    pass",
        "@other.thing()", "def obsidian_c():", "    pass",
        "def obsidian_d():", "    pass", "",
    ])
    assert registered_tools(server) == {"obsidian_a", "obsidian_b"}
    table = "| Tool | Use |\n|---|---|\n| `obsidian_a` | one |\n| `obsidian_ab` | two |"
    assert table_row(table, "obsidian_a") == "| `obsidian_a` | one |"
    with pytest.raises(LookupError):
        table_row(table, "obsidian_z")
    assert line_with("a x\nb y\n", "y") == "b y"
    with pytest.raises(LookupError):
        line_with("x 1\nx 2\n", "x")


def test_checkers_catch_bad_text():
    with pytest.raises(ValueError):
        split_front("# no frontmatter\n")
    assert forbidden_hits("see the People/ page and Daily/x") == ["Daily/", "People/"]
    assert lookalike_hits("ok\na \u2014 b\u2026") == ["line 2: U+2014", "line 2: U+2026"]
    assert lookalike_hits("plain - 'ascii' \"text\" ...") == []


# ---- the manual ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def manual() -> str:
    assert MANUAL.is_file(), "SKILL.md is missing"
    return MANUAL.read_text(encoding="utf-8")


def test_frontmatter(manual):
    meta, _ = split_front(manual)
    assert meta["name"] == "meridian"
    assert meta["description"] == DESCRIPTION
    assert len(meta["description"]) <= 400


def test_sections_in_order(manual):
    _, body = split_front(manual)
    assert level_two_headings(body) == SECTIONS


def test_commands_match_the_folder(manual):
    named = slash_commands(manual)
    files = {p.stem for p in (REPO / "commands").glob("*.md")}
    assert named - files == set(), "named in SKILL.md with no command file"
    assert files - named == set(), "command file not named in SKILL.md"


def test_tools_are_defined_in_the_server(manual):
    named = tool_names(manual)
    assert named, "no MCP tool named"
    registered = registered_tools(SERVER.read_text(encoding="utf-8"))
    assert named - registered == set(), "named in SKILL.md but not an MCP tool of server.py"


def test_cited_paths_exist(manual):
    cited = repo_paths(manual)
    assert cited, "no script or reference path cited"
    assert sorted(p for p in cited if not (REPO / p).is_file()) == []


def test_no_forbidden_text(manual):
    assert forbidden_hits(manual) == []


def test_required_text(manual):
    assert [s for s in REQUIRED if s not in manual] == []


def test_short_and_ascii(manual):
    assert len(manual.splitlines()) <= MAX_LINES
    assert lookalike_hits(manual) == []


def test_this_test_source_is_ascii():
    """CLAUDE.md: ASCII only in source. Lookalike characters are written as escapes."""
    raw = Path(__file__).read_bytes()
    assert [i for i, byte in enumerate(raw) if byte > 127] == []


# ---- what the tools and steps really do --------------------


def test_skill_tools_describe_commands(manual):
    # list_skills and get_skill serve the plugin's commands, not notes in the vault.
    for name in ("obsidian_list_skills", "obsidian_get_skill"):
        row = table_row(manual, name)
        assert "command" in row
        assert "Knowledge/Skills" not in row
        assert "hand-written" not in row
        assert "vault holds" not in row


def test_capture_names_no_folder(manual):
    # Where obsidian_capture files an item is the server's business, so the manual names no folder.
    row = table_row(manual, "obsidian_capture")
    assert "Sources/" not in row and "Inbox" not in row
    assert "obsidian_capture" not in line_with(manual, "may not edit notes adds")


def test_save_note_asks_for_a_path(manual):
    row = table_row(manual, "obsidian_save_note")
    assert "`path`" in row
    assert "folder-map" in row


def test_log_line_is_not_written_twice(manual):
    assert "one line per write" not in manual
    rule = line_with(manual, "action | text")
    assert "MCP write tools" in rule


def test_only_the_owner_writes_vault_skills(manual):
    assert "only the owner" in line_with(manual, "Knowledge/Skills/").lower()


def test_claude_md_missing_or_cut_off(manual):
    assert "missing or cut off" in line_with(manual, "10,000")
    assert "started inside" in line_with(manual, "@../_CLAUDE.md")
    assert "--force" in line_with(manual, "references/claude-md-template.md")


def test_ingest_asks_whether_to_keep_a_source(manual):
    _, body = split_front(manual)
    text = section(body, "Ingest")
    assert any("for this task only" in line and "knowledge base" in line
               for line in text.splitlines())
    assert "/meridian-memory:ingest" in text
    for tool in ("ingest_plan", "ingest_apply", "ingest_status"):
        assert table_row(manual, tool)


def test_script_calls_are_written_in_full(manual):
    prefix = 'uv run --directory "SKILL_ROOT" python '
    calls = list(re.finditer(r"scripts/[\w./-]+\.py", manual))
    assert calls
    bare = [m.group() for m in calls if not manual[:m.start()].endswith(prefix)]
    assert bare == []
