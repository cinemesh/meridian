"""Shared readers for the rules tests: the rules doc, the folder map and the runner's prompts.

The rules doc (references/ai-first-rules.md) holds two tables the tests parse: the rules under
`## Rules` (id | rule | why | checked by) and the note types under `## Note types`
(type | room | extra keys). The prompts are rendered the way the runner builds them:
windows/scheduled/run-agent.ps1 is parsed by PowerShell, and only its `$FoldRules` and `$prompts`
assignments are evaluated, after windows/layout.ps1, so the text carries the runner's folder names.
Nothing in the runner is executed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "references" / "ai-first-rules.md"
FOLDER_MAP = REPO / "references" / "folder-map.md"
TEMPLATE = REPO / "references" / "claude-md-template.md"
RUNNER = REPO / "windows" / "scheduled" / "run-agent.ps1"
LAYOUT_PS1 = REPO / "windows" / "layout.ps1"

# The vault patch that carries the same rules into a user's own _CLAUDE.md. It is private and never
# committed: VAULT_RULES_PATCH names it on the machine that holds it.
NO_PATCH = "set VAULT_RULES_PATCH to a vault _CLAUDE.md patch file to check it against the rules"


def patch_file(setting: str | None = None) -> Path:
    """The vault patch, from `setting` or else VAULT_RULES_PATCH.

    Unset or blank, the calling test skips. Set to anything but a file, it fails: a mistyped path
    must not pass as a skip.
    """
    raw = os.environ.get("VAULT_RULES_PATCH", "") if setting is None else setting
    raw = raw.strip()
    if not raw:
        pytest.skip(NO_PATCH)
    path = Path(raw)
    if not path.is_file():
        pytest.fail(f"VAULT_RULES_PATCH is set, but {path} is not a file")
    return path


RULES_HEADER = ["id", "rule", "why", "checked by"]
TYPES_HEADER = ["type", "room", "extra keys"]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader, path
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cell(text: str) -> str:
    return text.strip().strip("`").strip()


def split_row(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]


def section(text: str, heading: str) -> str:
    """The text under `## <heading>` up to the next `## ` heading outside a code fence."""
    m = re.search(rf"^## {re.escape(heading)}[ \t]*$", text, re.M)
    assert m, f"no '## {heading}' heading"
    rest = text[m.end():]
    fenced, at = False, 0
    for line in rest.splitlines(keepends=True):
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            return rest[:at]
        at += len(line)
    return rest


def first_table(text: str) -> tuple[list[str], list[list[str]]]:
    lines, started = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            lines.append(line)
            started = True
        elif started:
            break
    assert len(lines) >= 2, "no table found"
    head, sep, *body = lines
    assert set(sep.replace("|", "").replace(" ", "")) <= set("-:"), "second table line is not a separator"
    return [cell(c) for c in split_row(head)], [split_row(r) for r in body]


def rules_rows() -> list[dict]:
    head, body = first_table(section(DOC.read_text(encoding="utf-8"), "Rules"))
    assert head == RULES_HEADER, head
    rows = []
    for cells in body:
        assert len(cells) == len(head), f"row has {len(cells)} cells, header has {len(head)}: {cells}"
        rows.append(dict(zip(head, cells)))
    return rows


def type_rows() -> list[dict]:
    head, body = first_table(section(DOC.read_text(encoding="utf-8"), "Note types"))
    assert head == TYPES_HEADER, head
    rows = []
    for cells in body:
        assert len(cells) == len(head), f"row has {len(cells)} cells, header has {len(head)}: {cells}"
        rows.append(dict(zip(head, cells)))
    return rows


def folder_map_rows() -> list[dict]:
    head, body = first_table(FOLDER_MAP.read_text(encoding="utf-8"))
    return [dict(zip(head, cells)) for cells in body]


def blocks(text: str) -> list[str]:
    """Paragraphs, list items and table rows, each joined onto one line."""
    out, cur = [], []
    for line in text.splitlines():
        s = line.strip()
        starts_item = bool(re.match(r"([-*+]|\d+[.)])\s|\|", s))
        if not s or starts_item or s.startswith("#"):
            if cur:
                out.append(" ".join(cur))
            cur = [s] if s else []
            if s.startswith("#") or s.startswith("|"):
                out.append(s)
                cur = []
            continue
        cur.append(s)
    if cur:
        out.append(" ".join(cur))
    return [b for b in out if b]


def have_powershell() -> bool:
    return shutil.which("powershell") is not None


_RENDER = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
. $env:RENDER_LAYOUT
$tree = [Management.Automation.Language.Parser]::ParseFile($env:RENDER_RUNNER, [ref]$null, [ref]$null)
foreach ($name in '$FoldRules', '$prompts') {
  $hit = @($tree.FindAll({ param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and
    $n.Left.Extent.Text -eq $name }, $true)) | Select-Object -First 1
  if (-not $hit) { throw "no $name assignment in the runner" }
  . ([scriptblock]::Create($hit.Extent.Text))
}
$out = @{}
foreach ($k in $prompts.Keys) { $out[$k] = [string]$prompts[$k] }
$out | ConvertTo-Json -Compress
"""


@lru_cache(maxsize=4)
def rendered_prompts(runner: Path = RUNNER, layout: Path = LAYOUT_PS1) -> dict[str, str]:
    """The runner's prompts by mode; another runner and layout.ps1 (say, another branch's) can be given."""
    env = {**os.environ, "RENDER_LAYOUT": str(layout), "RENDER_RUNNER": str(runner)}
    run = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _RENDER],
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=120,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    prompts = json.loads(run.stdout.strip().lstrip(chr(0xFEFF)))
    assert set(prompts) >= {"morning", "nightly", "weekly", "health"}, sorted(prompts)
    return prompts
