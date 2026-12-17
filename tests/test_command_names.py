"""Command file names and every reference to a command agree.

A command's file is `commands/<name>.md` and its slash name is `/meridian-memory:<name>`. The names
carry no `obsidian-` prefix. A name that Claude Code already uses for a built-in command takes the
`vault-` prefix instead (`init` is `vault-init`), and `vault-` is used for nothing else. There are
no alias files: an old name is simply gone, so no tracked file may still point at one.

Each scanner is also run on made-up text first, so a broken pattern cannot pass the real files.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
COMMANDS = REPO / "commands"
NAMESPACE = "meridian-memory"
CLASH_PREFIX = "vault-"

# Claude Code's built-in commands and their aliases, from https://code.claude.com/docs/en/commands
# (as of 2026-12). A command file may not take one of these names.
BUILT_INS = frozenset("""
access add-dir advisor agents allowed-tools android app artifact-capabilities artifact-diagramming
artifacts auto-mode-setup autocompact autofix-pr background bashes batch bg branch btw bug cd
checkpoint checkup chrome claude-api claude-approvals claude-in-chrome clear code-review color
compact config context continue copy cost dataviz debug deep-research design design-login
design-sync desktop diff doctor effort exit export fast feedback fewer-permission-prompts focus
fork goal heapdump help hooks ide import init insights install-github-app install-slack-app ios
keybindings list-agents login logout loop mcp memory mobile model motion new output-style passes
peers permissions plan plugin plugin-authoring powerup pr-comments privacy-settings proactive quit
radio rate-limit-options rc recap release-notes reload-plugins reload-skills remote-control
remote-env rename reset restart resume review rewind routines run run-skill-generator sandbox
schedule scroll-speed security-review settings setup-bedrock setup-vertex share ship simplify
skill-doctor skills slides stats status statusline steward stickers stop subtask tasks
team-onboarding teleport terminal-setup theme tp tui ultraplan ultrareview undo update
update-config upgrade usage usage-credits verify vim voice web-setup whiteboard
workflow-authoring workflows
""".split())

# Commands that are gone with no successor of the same name; their old names must not come back.
DROPPED = ("catchup",)

# Tracked files the reference checks skip, each with the task that owns the file. When that task
# rewrites or drops the file, it removes the line here, so the new text is checked.
SKIPPED = {
    "tests/test_command_names.py": "this file, which holds the patterns",
}

# Single lines that may keep an old name, matched whole. The vault manual fixture in
# test_vault_pages.py is text from before the rename, which the migration replaces; the rest of
# that file is checked.
ALLOWED_LINES = {
    "tests/test_vault_pages.py": (
        "- **Catalog:** `[[index]]` - regenerate with `/second-brain:obsidian-init`",
        "Re-run `/second-brain:obsidian-init` after significant structural change to regenerate",
    ),
}

SLASH_REF = re.compile(r"/" + NAMESPACE + r":([a-z0-9][a-z0-9-]*)")
OLD_SLASH = re.compile(r"(?<![\w./-])/obsidian-[a-z][a-z0-9-]*")  # a slash name, not a path
OLD_NAMESPACE = re.compile(r"/second-brain:")


def command_names() -> list[str]:
    return sorted(p.stem for p in COMMANDS.glob("*.md"))


def old_name_pattern(names: list[str]) -> re.Pattern[str]:
    """`obsidian-<bare>` for every command and dropped command, as a whole word."""
    bare = {n.removeprefix(CLASH_PREFIX) for n in names} | set(DROPPED)
    words = "|".join(sorted(map(re.escape, bare)))
    return re.compile(r"(?<![\w-])obsidian-(?:" + words + r")(?![\w-])")


def stale_hits(text: str, names: list[str], allowed: tuple[str, ...] = ()) -> list[str]:
    """Every old-style command reference in `text`, as 'line N: match', bar the `allowed` lines."""
    found = []
    patterns = (OLD_SLASH, OLD_NAMESPACE, old_name_pattern(names))
    for n, line in enumerate(text.splitlines(), 1):
        if line in allowed:
            continue
        for pattern in patterns:
            found += [f"line {n}: {m.group()}" for m in pattern.finditer(line)]
    return found


def unknown_refs(text: str, names: list[str]) -> list[str]:
    """Every `/meridian-memory:<name>` in `text` whose name has no command file."""
    return sorted({m.group(1) for m in SLASH_REF.finditer(text)} - set(names))


def tracked_texts() -> list[tuple[str, str]]:
    """(path, text) for every tracked text file the reference checks read."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=str(REPO), capture_output=True, check=True)
    found = []
    for rel in sorted(p for p in out.stdout.decode("utf-8").split("\0") if p):
        path = REPO / rel
        if rel in SKIPPED or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        found.append((rel, data.decode("utf-8", errors="replace")))
    return found


# ---- the scanners on made-up text ---------------------------------------------------------


SAMPLE_NAMES = ["daily", "vault-init"]


def test_scanners_on_a_sample():
    text = "\n".join([
        "Run /meridian-memory:daily, then /meridian-memory:vault-init --force.",
        "Old: /obsidian-daily and /second-brain:save and obsidian-init.md.",
        "Kept: ./integrations/obsidian-mcp-server, hooks/obsidian-recall.py, obsidian-dailyish.",
        "Gone: obsidian-catchup. Unknown: /meridian-memory:weekly.",
    ])
    assert unknown_refs(text, SAMPLE_NAMES) == ["weekly"]
    assert stale_hits(text, SAMPLE_NAMES) == [
        "line 2: /obsidian-daily",
        "line 2: /second-brain:",
        "line 2: obsidian-daily",
        "line 2: obsidian-init",
        "line 4: obsidian-catchup",
    ]
    allowed = ("Gone: obsidian-catchup. Unknown: /meridian-memory:weekly.",)
    assert stale_hits(text, SAMPLE_NAMES, allowed)[-1] == "line 2: obsidian-init"


def test_built_in_list_is_bare_names():
    assert "init" in BUILT_INS and "review" in BUILT_INS and "export" in BUILT_INS
    assert all(re.fullmatch(r"[a-z][a-z0-9-]*", name) for name in BUILT_INS)


# ---- the command files --------------------------------------------------------------------


def test_there_are_commands():
    assert command_names(), "no command files"


@pytest.mark.parametrize("name", command_names())
def test_file_name_is_plain(name):
    assert re.fullmatch(r"[a-z][a-z0-9-]*", name), name
    assert not name.startswith("obsidian-"), name


@pytest.mark.parametrize("name", command_names())
def test_no_command_takes_a_built_in_name(name):
    assert name not in BUILT_INS, f"/{name} is a Claude Code built-in; name the file {CLASH_PREFIX}{name}.md"


@pytest.mark.parametrize("name", [n for n in command_names() if n.startswith(CLASH_PREFIX)])
def test_vault_prefix_only_for_a_clash(name):
    assert name.removeprefix(CLASH_PREFIX) in BUILT_INS, f"{name}: {CLASH_PREFIX} is only for built-in clashes"


def test_init_is_vault_init():
    assert (COMMANDS / "vault-init.md").is_file()
    assert not (COMMANDS / "init.md").exists()


@pytest.mark.parametrize("name", list(DROPPED))
def test_dropped_command_stays_gone(name):
    assert not (COMMANDS / f"{name}.md").exists()


# ---- every reference ----------------------------------------------------------------------


def test_every_slash_reference_names_a_command():
    names = command_names()
    bad = {rel: unknown_refs(text, names) for rel, text in tracked_texts()}
    assert {rel: refs for rel, refs in bad.items() if refs} == {}


def test_no_file_points_at_an_old_command_name():
    names = command_names()
    bad = {rel: stale_hits(text, names, ALLOWED_LINES.get(rel, ())) for rel, text in tracked_texts()}
    assert {rel: hits for rel, hits in bad.items() if hits} == {}


@pytest.mark.parametrize("rel", sorted(ALLOWED_LINES))
def test_allowed_lines_are_still_there(rel):
    """An allowed line that is gone would hide nothing; drop it when its line goes."""
    lines = (REPO / rel).read_text(encoding="utf-8").splitlines()
    assert [line for line in ALLOWED_LINES[rel] if line not in lines] == []


def test_skipped_files_are_still_tracked():
    """A skip for a file that is gone would hide nothing; drop it when its file goes."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=str(REPO), capture_output=True, check=True)
    tracked = set(out.stdout.decode("utf-8").split("\0"))
    assert sorted(set(SKIPPED) - tracked) == []
