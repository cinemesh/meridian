"""Write FACTS.md: every checkable claim on the site, with the source file:line that backs it.

Sources:
  facts.txt                    hand-listed claims: page | claim | file | text to find
                               and setting values:  value | NAME | file | text holding the default
  src/pages/settings.md        each setting row: its two names (scripts/meridian_env.py), and its default
                               compared with the value the code falls back to
  src/pages/mcp-tools.md       each tool row: its parameters and defaults, compared with the function in
                               integrations/obsidian-mcp-server/server.py
  src/pages/slash-commands.md  each command row: its command file, and whether Claude may start it
  src/pages/setup-switches.md  each switch row: its parameter in windows/setup.ps1

What is checked:
  - a hand-listed claim: its text occurs in the file, and every number in the claim occurs in that text;
  - a setting default: the code's fallback for that setting equals the page's value (a number compared as
    a number, on/off by the way the code tests the switch). Where the fallback cannot be read off the line
    that names the setting, a `value` line in facts.txt must cite a text that holds the page's value. A
    default the page gives as a value with neither check fails the run;
  - an MCP tool: the page's parameter names, order and defaults equal the function's.

The Meridian repo is the parent folder, or MERIDIAN_REPO. Any failed claim fails the run: FACTS.md is not
written and the exit code is 1.

Usage: python make_facts.py
"""

from __future__ import annotations

import ast
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("MERIDIAN_REPO") or HERE.parent)
PAGES = HERE / "src" / "pages"
CODE_DIRS = ("scripts", "hooks", "integrations", "windows")
SKIP_CODE = {"meridian_env.py", "launch.py", "recall_replay.py"}  # name maps and key lists, no fallbacks
SERVER = "integrations/obsidian-mcp-server/server.py"

Fact = tuple  # (page, claim, file, line)


# ------------------------------------------------------------------------------------------------ helpers

@lru_cache(maxsize=None)
def lines_of(file: str) -> tuple[str, ...]:
    path = REPO / file
    if not path.is_file():
        return ()
    return tuple(path.read_text(encoding="utf-8", errors="replace").splitlines())


@lru_cache(maxsize=None)
def code_files() -> tuple[str, ...]:
    out = []
    for d in CODE_DIRS:
        for p in (REPO / d).rglob("*"):
            if p.suffix in (".py", ".ps1") and "tests" not in p.parts and "__pycache__" not in p.parts \
                    and p.name not in SKIP_CODE:
                out.append(p.relative_to(REPO).as_posix())
    return tuple(sorted(out))


def table_rows(page: str) -> list[list[str]]:
    rows = []
    for line in (PAGES / f"{page}.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            rows.append([c.strip() for c in line.strip().strip("|").split(" | ")])
    return rows


def norm(s: str) -> str:
    """Text as compared: double backslashes (source escapes) read as one, number separators dropped."""
    return s.replace("\\\\", "\\").replace("_", "").replace(",", "")


NUM = re.compile(r"(?<![\w.<-])\d[\d,_]*(?:\.\d+)?(?![\w.]*\w)")


def numbers(s: str) -> set[str]:
    out = set()
    for n in NUM.findall(s):
        n = n.replace(",", "").replace("_", "")
        out.add(n)
    return out


def same_number(a: str, b: str) -> bool:
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def locate(file: str, needle: str) -> int | None:
    lines = lines_of(file)
    if not lines:
        return None
    if needle.startswith("!"):  # the text must NOT occur; cite line 1
        return None if any(needle[1:] in ln for ln in lines) else 1
    if " >>> " in needle:  # an anchor line, then a line within the next 5 that holds the rest
        anchor, rest = needle.split(" >>> ", 1)
        for i, ln in enumerate(lines):
            if anchor in ln:
                for j in range(i + 1, min(i + 6, len(lines))):
                    if rest.strip() == lines[j].strip() or rest in lines[j]:
                        return j + 1
        return None
    for i, ln in enumerate(lines, 1):
        if needle in ln:
            return i
    return None


def needle_text(file: str, needle: str, line: int) -> str:
    return lines_of(file)[line - 1] if not needle.startswith("!") else ""


# ------------------------------------------------------------------------------------------------ settings

LITERAL = r'("[^"]*"|\'[^\']*\'|True|False|[\d_.]+|[A-Z_][A-Z0-9_]*)'


def resolve(file: str, token: str) -> tuple[str, int] | None:
    """A literal as text; a CONSTANT looked up as `CONSTANT = <literal>` in the same file."""
    if re.fullmatch(r"[A-Z_][A-Z0-9_]*", token) and token not in ("True", "False"):
        for i, ln in enumerate(lines_of(file), 1):
            m = re.match(rf"\s*{token}\s*(?::[^=]+)?=\s*(.+)$", ln)
            if m:
                lit = re.search(r'"[^"]*"|\'[^\']*\'|\d[\d_.]*', m.group(1))
                return (lit.group(0).strip("\"'"), i) if lit else None
        return None
    return token.strip("\"'"), 0


def code_default(name: str) -> list[tuple[str, str, int]]:
    """Every fallback the code gives `name`: (value, file, line). Value is a literal, 'on' or 'off'."""
    found = []
    for file in code_files():
        for i, ln in enumerate(lines_of(file), 1):
            for q in ('"', "'"):
                key = f"{q}{name}{q}"
                if key not in ln:
                    continue
                after = ln.split(key, 1)[1]
                val = None
                m = re.match(r"\s*\)\s*(?:!=|==|-eq)\s*['\"]1['\"]", after)  # tested against 1, no fallback
                if m:
                    found.append(("off", file, i))
                    continue
                m = (re.match(rf"\s*\)\s*or\s*{LITERAL}", after)
                     or re.match(r"\s*,\s*str\(([A-Z_][A-Z0-9_]*)\)", after)
                     or re.match(rf"\s*,\s*{LITERAL}", after))
                if not m:
                    continue
                r = resolve(file, m.group(1))
                if r is None:
                    continue
                val, at = r
                rest = after[m.end():]
                if val in ("True", "1") and (m.group(1) == "True" or re.match(r'\s*\)\s*(?:!=|==)\s*"0"', rest)):
                    val = "on"
                elif val == "" and re.match(r'\s*\)\.strip\(\)\s*==\s*"1"', rest):
                    val = "off"
                found.append((val, file, at or i))
    return found


def page_value(cell: str) -> str | None:
    cell = cell.strip()
    if re.match(r"on\b", cell):
        return "on"
    if re.match(r"off\b", cell):
        return "off"
    m = re.match(r"`([^`]+)`", cell)
    return m.group(1) if m else None


def matches(page_val: str, code_val: str) -> bool:
    if page_val in ("on", "off") or code_val in ("on", "off"):
        return page_val == code_val
    if same_number(norm(page_val), norm(code_val)):
        return True
    return norm(page_val) == norm(code_val)


def settings_facts(values: dict, bad: list) -> list[Fact]:
    out = []
    for row in table_rows("settings"):
        name, old = row[0].strip("`"), row[1].strip("`")
        if old.startswith("none"):
            line = locate("scripts/ingest/launch.py", name)
            out.append(("settings", f"{name} has no old name", "scripts/ingest/launch.py", line))
        else:
            line = locate("scripts/meridian_env.py", f'"{old}": "{name}"')
            out.append(("settings", f"{name} is read, with old name {old}", "scripts/meridian_env.py", line))
        if len(row) != 4:
            continue
        want = page_value(row[2])
        if want is None:  # none, unset, a description: no value to compare
            line = locate("docs/configuration.md", f"| `{name}` |")
            out.append(("settings", f"{name} default: {row[2]} (no fixed value)", "docs/configuration.md", line))
            continue
        cands = code_default(name)
        hit = next((c for c in cands if matches(want, c[0])), None)
        if hit:
            out.append(("settings", f"{name} default {want} = code fallback {hit[0]}", hit[1], hit[2]))
            continue
        if name in values:
            file, needle, frag = values[name]
            line = locate(file, needle)
            text = norm(needle_text(file, needle, line)) if line else ""
            if want == "off":
                ok = bool(re.search(r"(==|-eq)\s*['\"]1['\"]", text))
            elif want == "on":
                ok = bool(re.search(r"!=\s*['\"]0['\"]", text))
            elif frag:
                ok = norm(frag) in text and norm(frag) in norm(want)
            else:
                ok = norm(want) in text
            if line and ok:
                out.append(("settings", f"{name} default {want}", file, line))
                continue
            bad.append(f"settings | {name}: value line does not hold {want!r}: {file}: {needle}")
            out.append(("settings", name, file, None))
            continue
        seen = ", ".join(f"{v} ({f}:{n})" for v, f, n in cands) or "no fallback found"
        bad.append(f"settings | {name} default {want!r}: code has {seen}; add a value line to facts.txt")
        out.append(("settings", name, "", None))
    return out


# ------------------------------------------------------------------------------------------------ MCP tools

def tool_signatures() -> dict[str, list[tuple[str, str | None]]]:
    tree = ast.parse("\n".join(lines_of(SERVER)))
    sigs = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            args = node.args.args
            defaults = [None] * (len(args) - len(node.args.defaults)) + [ast.unparse(d) for d in node.args.defaults]
            sigs[node.name] = [(a.arg, d) for a, d in zip(args, defaults)]
    return sigs


def mcp_facts(bad: list) -> list[Fact]:
    sigs = tool_signatures()
    out = []
    for row in table_rows("mcp-tools"):
        m = re.match(r"`(\w+)\((.*)\)`$", row[0])
        if not m:
            continue
        name, params = m.group(1), m.group(2)
        page = []
        for p in [p.strip() for p in params.split(",") if p.strip()]:
            k, _, v = p.partition("=")
            page.append((k, v.replace("'", '"') if v else None))
        code = [(k, v.replace("'", '"') if v else None) for k, v in sigs.get(name, [])]
        line = locate(SERVER, f"def {name}(")
        if page != code:
            bad.append(f"mcp-tools | {name}: page {page} != code {code}")
        out.append(("mcp-tools", f"Tool {name}({params}): names, order and defaults", SERVER, line if page == code else None))
    return out


# ------------------------------------------------------------------------------------------------ the rest

def command_and_switch_facts() -> list[Fact]:
    out = []
    manual_only = {"world", "find", "decide", "project", "task", "health", "reindex", "vault-init"}
    for row in table_rows("slash-commands"):
        m = re.match(r"`/meridian-memory:([\w-]+)`", row[0])
        if not m:
            continue
        cmd = m.group(1)
        f = f"commands/{cmd}.md"
        out.append(("slash-commands", f"/meridian-memory:{cmd} exists", f, locate(f, "description:")))
        if cmd in manual_only:
            out.append(("slash-commands", f"/meridian-memory:{cmd} is started by you only", f,
                        locate(f, "disable-model-invocation: true")))
        else:
            out.append(("slash-commands", f"/meridian-memory:{cmd} may be started by Claude", f,
                        locate(f, "!disable-model-invocation: true")))
    for row in table_rows("setup-switches"):
        m = re.match(r"`-(\w+)", row[0])
        if m:
            out.append(("setup-switches", f"setup.ps1 takes -{m.group(1)}", "windows/setup.ps1",
                        locate("windows/setup.ps1", f"${m.group(1)}")))
    return out


def listed(bad: list) -> tuple[list[Fact], dict]:
    out, values = [], {}
    for n, line in enumerate((HERE / "facts.txt").read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(" | ", 3)]
        if len(parts) != 4:
            raise SystemExit(f"facts.txt:{n}: want page | claim | file | text")
        page, claim, file, needle = parts
        if page == "value":
            name, _, frag = (x.strip() for x in claim.partition("~"))
            values[name] = (file, needle, frag)
            continue
        at = locate(file, needle)
        if at and not needle.startswith("!"):
            text = norm(needle_text(file, needle, at))
            missing = [x for x in numbers(claim) if x not in text and not any(same_number(x, y) for y in numbers(text))]
            if missing:
                bad.append(f"facts.txt:{n}: {claim}: number(s) {missing} not in the cited text")
                at = None
        out.append((page, claim, file, at))
    return out, values


def main() -> int:
    bad: list[str] = []
    facts, values = listed(bad)
    facts += settings_facts(values, bad) + mcp_facts(bad) + command_and_switch_facts()
    pages = {p.stem for p in PAGES.glob("*.md")}
    out = []
    for page, claim, file, line in facts:
        if page not in pages:
            bad.append(f"unknown page {page}: {claim}")
        elif line is None:
            if not any(claim in b or file in b for b in bad):
                bad.append(f"{page} | {claim} | {file}: text not found")
        else:
            out.append(f"- {page} | {claim} | {file}:{line}")
    for b in bad:
        print(b)
    if bad:
        print(f"{len(bad)} problems in {len(facts)} claims; FACTS.md not written")
        return 1
    head = [
        "# Facts",
        "",
        "Every checkable claim on the site, one per line: page | claim | source file:line in the Meridian",
        "repository. Generated by `python make_facts.py` from `facts.txt` and the settings, MCP tools, slash",
        "commands and setup switches tables. Each line is checked, not just listed: a hand-listed claim's text",
        "and its numbers must occur at the cited line; a setting's default must equal the code's fallback; an",
        "MCP tool's parameters and defaults must equal the function's. Any failure fails the run.",
        "",
    ]
    (HERE / "FACTS.md").write_text("\n".join(head + out) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(out)} claims written to FACTS.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
