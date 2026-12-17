"""The user's recall-exclude.txt keeps chosen notes and sessions out of recall; the plugin names none.

`<capture home>/recall-exclude.txt` (MERIDIAN_MEM_CAPTURE_HOME, beside session-exclude-patterns.txt; the plugin ships none, so
a missing file means no exclusions), one rule a line, `#` comments, the session-rules regex subset:
- `path:<regex>` or a bare line: a note whose vault-relative path (forward slashes) matches is never injected;
- `field:<key>=<regex>`: a note whose frontmatter key has a value that matches is never injected;
- `cwd:<regex>`: a session whose working folder matches gets no recall.
Matching is case-insensitive. A line that cannot be used is reported in the recall log and skipped; a file that exists
but cannot be read fails closed. Every pattern here is synthetic.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "hooks" / "obsidian-recall.py"
ENGINE = REPO / "integrations" / "obsidian-mcp-server"
PROMPT = "what did the hornbill ledger migration conclude"
BODY = "hornbill ledger migration hornbill ledger concluded"
DIGEST = "Knowledge/Sessions/2026-11-20 - quokka-2026-11-20.md"
DIGEST_RULE = r"path:^Knowledge/Sessions/[^/]* - quokka-"


def _note(vault: Path, rel: str, body: str = BODY, fm: str = "type: session\ndate: 2026-11-20") -> Path:
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\n{fm}\n---\n\n{body}\n", encoding="utf-8")
    return p


def _vault(tmp_path: Path) -> Path:
    v = tmp_path / "v"
    v.mkdir()
    return v


def _home(tmp_path: Path, rules: str | bytes | None) -> Path:
    home = tmp_path / "caphome"
    home.mkdir(exist_ok=True)
    f = home / "recall-exclude.txt"
    if rules is None:
        f.unlink(missing_ok=True)
    elif isinstance(rules, bytes):
        f.write_bytes(rules)
    else:
        f.write_text(rules, encoding="utf-8")
    return home


def _run(vault: Path, home: Path, prompt: str = PROMPT, cwd: str | None = None, index: bool = False) -> str:
    families = ("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_", "BRAIN_")
    env = {k: v for k, v in os.environ.items() if not k.startswith(families)}
    env.update({"MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1",
                "MERIDIAN_MEM_CAPTURE_HOME": str(home), "MERIDIAN_MEM_ENV_FILE": str(vault.parent / "none" / ".env")})
    if index:  # Episodes are searched through the index
        env.update({"MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(vault.parent / "idx"), "MERIDIAN_MEM_EMBED": "0"})
    payload = {"prompt": prompt}
    if cwd is not None:
        payload["cwd"] = cwd
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), env=env, capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _log_rows(vault: Path) -> list:
    rows = []
    for f in sorted((vault / ".claude-runs").glob("recall-*.jsonl")):
        rows += [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return rows


# ---- a digest the user's pattern names is never injected --------------------

def test_a_digest_named_by_a_path_rule_is_never_injected_but_still_searchable(tmp_path):
    v = _vault(tmp_path)
    _note(v, DIGEST)
    home = _home(tmp_path, f"# digests\n{DIGEST_RULE}\n")
    assert _run(v, home) == ""
    sys.path.insert(0, str(ENGINE))
    import vault_ops
    old = os.environ.get("MERIDIAN_MEM_VAULT_PATH")
    os.environ["MERIDIAN_MEM_VAULT_PATH"] = str(v)
    try:
        assert any("quokka-2026-11-20" in h["path"] for h in vault_ops.search(PROMPT, semantic=False))
    finally:
        if old is None:
            os.environ.pop("MERIDIAN_MEM_VAULT_PATH", None)
        else:
            os.environ["MERIDIAN_MEM_VAULT_PATH"] = old


def test_the_same_digest_is_injected_when_there_is_no_file(tmp_path):
    v = _vault(tmp_path)
    _note(v, DIGEST)
    assert "quokka-2026-11-20" in _run(v, _home(tmp_path, None))


def test_the_same_digest_is_injected_when_the_file_has_only_comments(tmp_path):
    v = _vault(tmp_path)
    _note(v, DIGEST)
    assert "quokka-2026-11-20" in _run(v, _home(tmp_path, "# nothing yet\n\n   \n"))


def test_an_ordinary_session_note_is_still_injected(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Knowledge/Sessions/2026-11-20 - auto-2026-11-20-abc12345.md")
    assert "auto-2026-11-20-abc12345" in _run(v, _home(tmp_path, DIGEST_RULE + "\n"))


def test_the_same_name_outside_the_matched_folder_is_not_excluded(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/2026-11-20 - quokka-notes.md")
    assert "Projects/2026-11-20 - quokka-notes.md" in _run(v, _home(tmp_path, DIGEST_RULE + "\n"))


def test_an_excluded_digest_does_not_gate_or_crowd_out_a_real_note(tmp_path):
    v = _vault(tmp_path)
    _note(v, DIGEST, BODY + " " + BODY + " " + BODY)
    _note(v, "Projects/Hornbill.md", "hornbill ledger migration concluded in March", fm="type: concept")
    out = _run(v, _home(tmp_path, DIGEST_RULE + "\n"))
    assert "Projects/Hornbill.md" in out and "quokka-" not in out


def test_a_bare_line_is_a_path_rule(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    _note(v, "Projects/Other.md", fm="type: concept")
    out = _run(v, _home(tmp_path, "^Projects/Hornbill\\.md$\n"))
    assert "Projects/Hornbill.md" not in out and "Projects/Other.md" in out


def test_path_rules_match_regardless_of_letter_case(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    assert _run(v, _home(tmp_path, "path:^projects/HORNBILL\\.md$\n")) == ""


def test_a_path_rule_holds_for_an_episode_too(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Sources/Episodes/2026-11-20-quokka01.md", fm="type: episode\ndate: 2026-11-20")
    assert "quokka01" in _run(v, _home(tmp_path, None), index=True)
    assert _run(v, _home(tmp_path, "path:quokka01\n"), index=True) == ""


# ---- field rules -------------------------------------------------------------------------------------------------

def test_a_field_rule_excludes_a_note_whose_frontmatter_value_matches(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Knowledge/Sessions/2026-11-20 - digest.md", fm="type: session\nsource: quokka\ndate: 2026-11-20")
    assert "digest.md" in _run(v, _home(tmp_path, None))
    assert _run(v, _home(tmp_path, "field:source=^quokka$\n")) == ""


def test_a_field_rule_reads_list_values_and_keeps_other_values(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/A.md", fm="type: concept\ntags: [alpha, quokka]")
    assert "Projects/A.md" in _run(v, _home(tmp_path, None))  # the control: without the rule it is injected
    assert _run(v, _home(tmp_path, "field:tags=^quokka$\n")) == ""
    _note(v, "Projects/B.md", fm="type: concept\ntags: [alpha, beta]")  # another value is not excluded
    out = _run(v, _home(tmp_path, "field:tags=^quokka$\n"))
    assert "Projects/A.md" not in out and "Projects/B.md" in out


# ---- cwd rules ---------------------------------------------------------------------------------------------------

def test_a_session_whose_cwd_matches_gets_no_recall(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    home = _home(tmp_path, "cwd:/quokka-work(/|$)\n")
    assert "Projects/Hornbill.md" in _run(v, home, cwd="C:/work/elsewhere")
    assert "Projects/Hornbill.md" in _run(v, home)  # no cwd at all: nothing to match
    assert _run(v, home, cwd="C:/work/quokka-work/app") == ""


def test_cwd_rules_see_backslashes_as_slashes_and_ignore_case(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    assert _run(v, _home(tmp_path, "cwd:/quokka-work\n"), cwd="C:\\Work\\QUOKKA-Work\\app") == ""


def test_a_cwd_rule_does_not_hide_notes_from_another_session(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Quokka-work.md", fm="type: concept")
    assert "Projects/Quokka-work.md" in _run(v, _home(tmp_path, "cwd:/quokka-work\n"), cwd="C:/work/other")


# ---- bad lines are reported, not fatal -----------------------------------------------------------------------------

def test_bad_lines_are_reported_and_skipped_and_good_lines_still_hold(tmp_path):
    v = _vault(tmp_path)
    _note(v, DIGEST)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    rules = "\n".join(["path:(?<=a)b", "cwd:[", "field:nokey", "field:=x", "env:HOME", "strip:x",
                       "path:(a+)+$", DIGEST_RULE, ""])
    out = _run(v, _home(tmp_path, rules))
    assert "Projects/Hornbill.md" in out and "quokka-" not in out
    warned = [r for r in _log_rows(v) if "warning" in r]
    assert {r["rule"] for r in warned} == {"path:(?<=a)b", "cwd:[", "field:nokey", "field:=x", "env:HOME",
                                           "strip:x", "path:(a+)+$"}
    assert all("recall-exclude" in r["warning"] and r.get("problem") for r in warned)


def test_a_file_of_only_bad_lines_excludes_nothing(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    assert "Projects/Hornbill.md" in _run(v, _home(tmp_path, "path:(?<=a)b\ncwd:[\n"))


def test_a_file_that_cannot_be_read_fails_closed(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    home = tmp_path / "caphome"
    (home / "recall-exclude.txt").mkdir(parents=True)  # exists, but reading it raises OSError
    assert _run(v, home) == ""


def test_a_file_that_cannot_be_read_logs_one_row_saying_recall_is_off(tmp_path):
    v = _vault(tmp_path)
    _note(v, "Projects/Hornbill.md", fm="type: concept")
    home = tmp_path / "caphome"
    (home / "recall-exclude.txt").mkdir(parents=True)
    assert _run(v, home) == ""
    rows = [r for r in _log_rows(v) if "warning" in r]
    assert len(rows) == 1 and "unreadable" in rows[0]["warning"] and "recall" in rows[0]["warning"]


def test_the_documented_example_uses_the_current_session_folder():
    # The example lives on the privacy page; windows/README.md links to it.
    text = (REPO / "docs" / "capture-and-privacy.md").read_text(encoding="utf-8")
    start = text.index("### `recall-exclude.txt`")
    block = text[start:text.index("Matching ignores case", start)]
    assert "path:^Sources/Sessions/" in block and "Knowledge/Sessions" not in block
    windows = (REPO / "windows" / "README.md").read_text(encoding="utf-8")
    assert "capture-and-privacy.md#your-exclusion-files" in windows


def test_the_file_may_be_utf16_or_have_a_bom_and_crlf_lines(tmp_path):
    v = _vault(tmp_path)
    _note(v, DIGEST)
    for data in ((DIGEST_RULE + "\r\n").encode("utf-16"), b"\xef\xbb\xbf" + (DIGEST_RULE + "\r\n").encode()):
        assert _run(v, _home(tmp_path, data)) == ""


# ---- the plugin names nothing --------------------------------------------------------------------------------------

# The names themselves: tests/test_no_private_names.py checks every tracked file.

def test_the_hook_ships_no_note_exclusion_of_its_own():
    spec = importlib.util.spec_from_file_location("recall_hook_exclude", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    assert not [n for n in dir(hook) if n.startswith("_is_") and n.endswith("_digest")]


# ---- recall_replay.py collect honours the file too -------------------------------------------------------------------

def _turn(sid: str, ts: str, text: str, cwd: str) -> str:
    return json.dumps({"type": "user", "sessionId": sid, "timestamp": ts, "cwd": cwd,
                       "message": {"role": "user", "content": text}}, separators=(",", ":")) + "\n"


def _collect(tmp_path: Path, rules: str | None, *, make_unreadable: bool = False):
    proj = tmp_path / "projects" / "p"
    proj.mkdir(parents=True)
    (proj / "s1.jsonl").write_text(
        _turn("s1", "2026-11-20T10:00:00.000Z", "a question about the hornbill ledger", "C:/work/quokka-work/app")
        + _turn("s1", "2026-11-20T10:05:00.000Z", "a second hornbill question", "C:/work/elsewhere"), encoding="utf-8")
    (proj / "s2.jsonl").write_text(
        _turn("s2", "2026-11-21T10:00:00.000Z", "an ordinary hornbill question", "C:/work/elsewhere"), encoding="utf-8")
    home = _home(tmp_path, rules)
    if make_unreadable:
        (home / "recall-exclude.txt").unlink()
        (home / "recall-exclude.txt").mkdir()
    out = tmp_path / "prompts.jsonl"
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "eval" / "recall_replay.py"), "collect", "--projects",
                        str(tmp_path / "projects"), "--capture-home", str(home), "--out", str(out)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
    return r, rows


def test_collect_drops_the_turns_a_cwd_rule_excludes(tmp_path):
    r, rows = _collect(tmp_path, "cwd:/quokka-work(/|$)\npath:whatever\n")
    assert r.returncode == 0, r.stderr
    assert [x["prompt"] for x in rows] == ["a second hornbill question", "an ordinary hornbill question"]


def test_collect_without_the_file_keeps_everything(tmp_path):
    r, rows = _collect(tmp_path, None)
    assert r.returncode == 0, r.stderr
    assert len(rows) == 3


def test_collect_reports_a_bad_line_and_carries_on(tmp_path):
    r, rows = _collect(tmp_path, "cwd:[\ncwd:/quokka-work\n")
    assert r.returncode == 0, r.stderr
    assert "recall-exclude" in r.stderr and "cwd:[" in r.stderr
    assert len(rows) == 2


def test_collect_refuses_an_unreadable_file(tmp_path):
    r, rows = _collect(tmp_path, "cwd:/x\n", make_unreadable=True)
    assert r.returncode != 0 and "recall-exclude" in r.stderr
