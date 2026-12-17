"""The note-check hook's rules R1-R7, on synthetic notes in a throwaway vault.

The hook runs as a subprocess on this interpreter, fed the PostToolUse JSON on stdin, the way
Claude Code runs it. A finding is a message line `- R<n>[ line <k>]: <fix>`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "validate_note.py"
SETTING_FAMILIES = ("OBSIDIAN_", "MERIDIAN_MEM_", "AI_FIRST_")
FINDING = re.compile(r"^- (R\d)(?: line (\d+))?:", re.M)

HEAD = "---\ntype: note\ndate: 2026-12-07\ntags: [fixture, hooks/check]\nai-first: true\n---\n"
ORIENT = "\n## For future agent\nA synthetic note made for the hook tests; nothing here is real.\n"
CLEAN = HEAD + ORIENT + "\n## Body\nPlain prose with a [[Linked note]] and a list:\n- one\n- two\n"


def _env(vault: Path) -> dict[str, str]:
    env = dict(os.environ)
    for name in [n for n in env if n.upper().startswith(SETTING_FAMILIES)]:
        del env[name]
    env["MERIDIAN_MEM_ENV_FILE"] = str(vault.parent / "absent" / ".env")
    return env | {"MERIDIAN_MEM_VAULT_PATH": str(vault)}


def check(vault: Path, rel: str, text: str | bytes | None) -> tuple[int, str, list[tuple[str, int]]]:
    """Write `text` at `rel` (None: leave the file alone), run the hook, return (code, stdout, findings)."""
    path = vault / rel
    if isinstance(text, str):
        text = text.encode("utf-8")
    if isinstance(text, bytes):
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text)
    payload = {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "x"}}
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload).encode(),
                          capture_output=True, env=_env(vault), timeout=60)
    out = done.stdout.decode("utf-8")
    found = [(rule, int(line) if line else 0) for rule, line in FINDING.findall(_message(out))]
    return done.returncode, out, found


def _message(out: str) -> str:
    if not out.strip():
        return ""
    data = json.loads(out)
    message = data["reason"]
    assert data["decision"] == "block"
    assert data["systemMessage"] == message
    assert data["hookSpecificOutput"] == {"hookEventName": "PostToolUse", "additionalContext": message}
    return message


def rules(found: list[tuple[str, int]]) -> list[str]:
    return [rule for rule, _ in found]


@pytest.fixture()
def vault(tmp_path: Path) -> Path:
    folder = tmp_path / "vault"
    folder.mkdir()
    return folder


def test_clean_note_is_silent(vault):
    assert check(vault, "Knowledge/clean.md", CLEAN) == (0, "", [])


def test_crlf_and_bom_are_folded_before_checking(vault):
    body = "\ufeff" + CLEAN.replace("\n", "\r\n")
    assert check(vault, "Knowledge/crlf.md", body) == (0, "", [])


def test_message_names_the_file_and_the_rules_doc(vault):
    code, out, found = check(vault, "Knowledge/Some note.md", "no block here\n")
    message = json.loads(out)["reason"]
    assert code == 0
    assert message.splitlines()[0] == "Vault note check: Some note.md"
    assert message.rstrip().endswith("references/ai-first-rules.md")


def test_no_opening_fence_reports_r1_alone(vault):
    text = "type: note\nA line with an em dash \u2014 here and sk-" + "a" * 32 + "\n"
    code, _, found = check(vault, "Knowledge/a.md", text)
    assert code == 0 and rules(found) == ["R1"]


def test_unclosed_block_reports_r1(vault):
    text = HEAD.rsplit("---\n", 1)[0] + ORIENT
    _, _, found = check(vault, "Knowledge/b.md", text)
    assert rules(found) == ["R1"]


def test_tab_in_block_reports_r1_at_its_line(vault):
    text = HEAD.replace("tags: [fixture, hooks/check]\n", "tags:\n\t- fixture\n") + ORIENT
    _, _, found = check(vault, "Knowledge/c.md", text)
    assert found == [("R1", 5)]


def test_missing_ai_first_reports_r2(vault):
    text = HEAD.replace("ai-first: true\n", "") + ORIENT
    _, _, found = check(vault, "Knowledge/d.md", text)
    assert rules(found) == ["R2"]


def test_bad_date_reports_r2_at_its_line(vault):
    text = HEAD.replace("2026-12-07", "7 Dec 2026") + ORIENT
    _, _, found = check(vault, "Knowledge/d2.md", text)
    assert found == [("R2", 3)]


def test_missing_orientation_reports_r3(vault):
    _, _, found = check(vault, "Knowledge/e.md", HEAD + "\n## Body\nJust a body.\n")
    assert rules(found) == ["R3"]


def test_callout_form_counts_as_orientation(vault):
    text = HEAD + "\n> [!info]- For future agent\n> A synthetic note for the hook tests.\n\nBody.\n"
    assert check(vault, "Knowledge/f.md", text) == (0, "", [])


def test_title_line_before_orientation_is_allowed(vault):
    text = HEAD + "\n# A title\n" + ORIENT
    assert check(vault, "Knowledge/f2.md", text) == (0, "", [])


def test_typographic_dash_in_prose_reports_r4_at_that_line(vault):
    text = CLEAN + "Costs went up \u2014 again.\n"
    _, out, found = check(vault, "Knowledge/g.md", text)
    line = len(CLEAN.splitlines()) + 1
    assert found == [("R4", line)]
    assert "U+2014" in out


def test_dash_inside_wikilink_target_is_silent(vault):
    assert check(vault, "Knowledge/h.md", CLEAN + "See [[A \u2013 B]].\n") == (0, "", [])


def test_dash_on_han_line_is_silent(vault):
    assert check(vault, "Knowledge/i.md", CLEAN + "\u4e2d\u6587\u2014\u300c\u6d4b\u8bd5\u300d\u2026\n") == (0, "", [])


def test_no_break_space_on_han_line_reports_r4(vault):
    _, _, found = check(vault, "Knowledge/j.md", CLEAN + "\u4e2d\u6587\u00a0\u6d4b\u8bd5\n")
    assert rules(found) == ["R4"]


def test_one_r4_per_character_per_line(vault):
    text = CLEAN + "a \u2014 b \u2014 c \u201cq\u201d\n"
    _, _, found = check(vault, "Knowledge/k.md", text)
    assert rules(found) == ["R4", "R4", "R4"]


def test_secrets_report_r5_without_the_values(vault):
    key = "sk-" + "Ab3" * 10
    password = "abcdefgh12"
    text = CLEAN + f"token {key}\npassword: \"{password}\"\n"
    _, out, found = check(vault, "Knowledge/l.md", text)
    assert rules(found) == ["R5", "R5"]
    assert key not in out and key[3:] not in out and password not in out


def test_private_key_block_reports_r5(vault):
    text = CLEAN + "-----BEGIN OPENSSH PRIVATE KEY-----\n"
    _, _, found = check(vault, "Knowledge/m.md", text)
    assert rules(found) == ["R5"]


def test_flow_list_tags_report_three_r6(vault):
    text = HEAD.replace("[fixture, hooks/check]", "[2026, q3 plan, v2.0]") + ORIENT
    _, _, found = check(vault, "Knowledge/n.md", text)
    assert found == [("R6", 4)] * 3


def test_block_list_tags_are_read(vault):
    text = HEAD.replace("tags: [fixture, hooks/check]\n", "tags:\n  - fine\n  - \"not fine\"\n") + ORIENT
    _, _, found = check(vault, "Knowledge/o.md", text)
    assert found == [("R6", 6)]


def test_inline_tags_are_read(vault):
    text = HEAD.replace("[fixture, hooks/check]", "solo.tag") + ORIENT
    _, _, found = check(vault, "Knowledge/p.md", text)
    assert found == [("R6", 4)]


@pytest.mark.parametrize("room", ["Sources/Episodes", "Sources/Library/web/site", "Sources/Sessions"])
def test_raw_layer_write_reports_r7_only(vault, room):
    code, _, found = check(vault, f"{room}/x.md", "no front matter \u2014 sk-" + "z" * 31 + "\n")
    assert code == 0 and rules(found) == ["R7"]


def test_raw_layer_needs_no_readable_file(vault):
    code, _, found = check(vault, "Sources/Episodes/never-made.md", None)
    assert code == 0 and rules(found) == ["R7"]


def test_note_over_the_size_cap_is_silent(vault):
    big = "no front matter, sk-" + "q" * 31 + "\n"
    text = big * (2_100_000 // len(big))
    assert check(vault, "Knowledge/huge.md", text) == (0, "", [])


def test_note_just_under_the_size_cap_is_checked(vault):
    text = "no front matter\n" + "x" * 1_900_000 + "\n"
    _, _, found = check(vault, "Knowledge/large.md", text)
    assert rules(found) == ["R1"]


def test_unreadable_text_is_silent(vault):
    assert check(vault, "Knowledge/bin.md", b"\xff\xfe\x00bad") == (0, "", [])


def test_the_hook_writes_nothing(vault):
    check(vault, "Knowledge/q.md", "no block\n")
    before = sorted((p, p.stat().st_mtime_ns) for p in vault.rglob("*"))
    check(vault, "Knowledge/q.md", None)
    after = sorted((p, p.stat().st_mtime_ns) for p in vault.rglob("*"))
    assert before == after
