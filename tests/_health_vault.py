"""Builders for the throwaway vaults the health tests scan.

Every vault is made in tmp_path from the strings here; no test reads a real vault.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
HEALTH = SCRIPTS / "vault_health.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import vault_layout  # noqa: E402
import vault_scan  # noqa: E402

__all__ = ["vault_layout", "vault_scan"]


def put(vault: Path, rel: str, body: str = "", fm: str | None = "type: knowledge") -> Path:
    """Write a note. `fm` is the frontmatter text without fences; None writes none."""
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    head = "" if fm is None else f"---\n{fm}\ndate: 2026-12-01\n---\n\n"
    p.write_text(head + body + "\n", encoding="utf-8")
    return p


def health(vault: Path) -> dict:
    import vault_health

    return vault_health.run_health_check(vault)


def of_type(report: dict, kind: str) -> list[dict]:
    return [i for i in report["issues"] if i["type"] == kind]


def paths(issues: list[dict]) -> list[str]:
    out = []
    for i in issues:
        out.extend(i.get("files") or [i["path"]])
    return sorted(out)


def run_cli(*args, env=None) -> subprocess.CompletedProcess:
    e = dict(os.environ if env is None else env)
    e.pop("PYTHONIOENCODING", None)
    return subprocess.run(
        [sys.executable, str(HEALTH), *map(str, args)],
        capture_output=True,
        env=e,
        timeout=300,
    )


# The planted fixture: one note per problem, every other note reachable and clean.
EPISODE = "Sources/Episodes/2026-12-01-abcd1234"

PLANTED = {
    "wanted_note": 1,
    "missing_attachment": 1,
    "dangling_anchor": 1,
    "orphan": 1,
    "frontmatter": 1,
    "tag": 2,
    "room": 1,
    "duplicate": 1,
    "empty_folder": 1,
    "template_leftover": 1,
}


def build_fixture(vault: Path) -> Path:
    vault.mkdir(parents=True, exist_ok=True)
    put(vault, "_CLAUDE.md", "Read [[index]] first.", fm=None)
    put(vault, "index.md", "- [[Hub]]", fm=None)
    put(
        vault,
        "Knowledge/Hub.md",
        "\n".join(
            f"- [[{t}]]"
            for t in (
                "Linker", "Cited", "NoFront", "Tagged", "Misplaced", "Projects/A/Plan",
                "Knowledge/Plan", "Leftover", "Note.md", "Nick", "Changed", "Code Example",
            )
        ),
        fm="type: hub",
    )
    put(vault, "Knowledge/Linker.md", "Ask [[Ghost]] and ![[missing-pic.png]] and ![[here.png]].")
    (vault / "Knowledge/assets").mkdir(parents=True)
    (vault / "Knowledge/assets/here.png").write_bytes(b"\x89PNG\r\n")
    put(
        vault,
        f"{EPISODE}.md",
        "\n".join(f"Line {n} of the talk. ^t{n}" for n in range(1, 6)),
        fm="type: episode",
    )
    put(vault, "Knowledge/Cited.md", f"Net 30 applies. [[{EPISODE}#^t9]]\nOld rate. [[{EPISODE}#^t2]]")
    put(vault, "Knowledge/Lonely.md", "Nobody links here and it links nowhere.")
    put(vault, "Journal/2026-12-01.md", "A quiet day.", fm="type: daily")
    put(vault, "Knowledge/NoFront.md", "Linked, but no frontmatter.", fm=None)
    put(vault, "Knowledge/Tagged.md", "Tagged note.", fm="type: knowledge\ntags: [2026, q3 plan, ok-tag]")
    put(vault, "Knowledge/Misplaced.md", "A project in the wrong room.", fm="type: project")
    plan = "Ship the pallet tracker by spring, then hand it to the warehouse team."
    put(vault, "Projects/A/Plan.md", plan, fm="type: note")
    put(vault, "Knowledge/Plan.md", plan, fm="type: note")
    (vault / "Projects/Empty").mkdir(parents=True)
    put(vault, "Knowledge/Leftover.md", "Written on {{date}} by the template.")
    put(vault, "_system/Templates/Daily.md", "# {{date}}\n<% tp.date.now() %>\n[[{{yesterday}}]]", fm=None)
    put(vault, "Knowledge/Note.md", "Plain note.")
    put(vault, "Knowledge/Nicknamed.md", "Known as Nick.", fm="type: person\naliases: [Nick]")
    put(
        vault,
        "Knowledge/Changed.md",
        "Terms are unclear.\n\n## History\n"
        f"- 2026-12-01: unresolved: net 30 vs net 45 (source: [[{EPISODE}#^t2]], source: [[{EPISODE}#^t3]])",
    )
    put(vault, "Knowledge/Code Example.md", "Write `[[Ghost]]` for a link.\n```\n[[Fenced Ghost]]\n```")
    put(vault, ".obsidian/workspace.md", "[[Nowhere]]", fm=None)
    put(vault, "node_modules/pkg/readme.md", "[[Nowhere]]", fm=None)
    return vault
