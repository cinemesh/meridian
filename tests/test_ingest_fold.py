"""fold.py, code layer, no model: scope, issued citations, redaction, background fold.

A simulated fold is a Python function standing in for the confined Opus session: it writes what a
fold would write (a page in the domain with an issued citation) and, in the scope tests, one more
file it must not touch. fold.py must catch that write, undo it, commit nothing of the fold and log
`FAILED scope`; a citation the extracts never issued fails; the commit runs with hooks off.
Fixture text is our own (tests/_ingest_sources.py); nothing here calls a network or a model.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest
from _ingest_sources import DOMAIN, tree_source, video_source

from scripts.ingest import extract as X
from scripts.ingest import fold as FD
from scripts.ingest import ledger

SLUG = "yt-test-channel-grading-basics"
KNOW = "Color Grading"
TODAY = "2026-12-06"
REPO = Path(__file__).resolve().parents[1]

EXTRACT_REPLY = "\n".join(
    json.dumps(x)
    for x in [
        {"kind": "step", "claim": "Check exposure on the waveform first.", "applies-to": "unknown",
         "from": "^p1", "anchor": "start every grade by checking"},
        {"kind": "opinion", "claim": "Separate nodes per idea keep a grade easy to undo.",
         "applies-to": "unknown", "from": "^p2", "anchor": "use a separate node for each idea"},
        {"kind": "step", "claim": "Grain goes in at the very end.", "applies-to": "unknown",
         "from": "^p3", "anchor": "grain should be added last"},
    ]
)

HUB = """---
type: hub
domain: color-grading
description: "Colour grading notes"
date: 2026-12-01
tags: [color-grading, hub]
ai-first: true
---

# Color Grading

Grading notes.

## Pages

## Sources
"""


def _git(vault, *args, check=True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True,
                          check=check, env=env)


@pytest.fixture
def cfg(tmp_path):
    c = tmp_path / "config-dir"
    (c / "skills" / "keep").mkdir(parents=True)
    (c / "settings.json").write_text('{"env": {}}\n', encoding="utf-8")
    return c


@pytest.fixture
def environ(cfg):
    return {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "CLAUDE_CONFIG_DIR": str(cfg)}


@pytest.fixture
def vault(tmp_path):
    """A git vault with one video source fetched, registered and extracted, all committed."""
    v = tmp_path / "vault"
    v.mkdir()
    _git(v, "init", "-q")
    _git(v, "config", "user.name", "Fold Test")
    _git(v, "config", "user.email", "fold@test.invalid")
    _git(v, "config", "core.autocrlf", "false")
    (v / ".gitignore").write_text("/Sources/Library/\n/.claude-runs/\n", encoding="utf-8")
    (v / "log.md").write_text("## [2026-12-01] library | other | older-source | +1 pages\n",
                              encoding="utf-8")
    (v / "Knowledge" / KNOW).mkdir(parents=True)
    (v / "Knowledge" / KNOW / f"{KNOW}.md").write_text(HUB, encoding="utf-8")
    video_source(v)
    X.extract_source(v, DOMAIN, SLUG, lambda prompt: EXTRACT_REPLY)
    _git(v, "add", "-A")
    _git(v, "commit", "-q", "-m", "fixture")
    return v


def _issued(vault):
    return sorted(X.issued_citations(vault, DOMAIN, SLUG))


def _page(cite, title="Waveform First", extra=""):
    return textwrap.dedent(f"""\
        ---
        type: topic
        domain: color-grading
        applies-to: unknown
        aliases: []
        sources: 1
        date: {TODAY}
        tags: [color-grading]
        ai-first: true
        ---

        # {title}

        Read the waveform before any other control. {cite}

        ## Sources

        - [[Sources/Library/color-grading/{SLUG}/source|Grading basics]]
        """) + extra


def _writer(*writes):
    """A simulated fold session: each write is (vault-relative or absolute path, text or callable)."""
    calls = []

    def model(prompt):
        calls.append(prompt)
        for path, text in writes:
            p = Path(path)
            target = p if p.is_absolute() else MODEL_VAULT[0] / p
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.chmod(stat.S_IWRITE | stat.S_IREAD)  # a raw copy is read-only
            data = text(target) if callable(text) else text
            target.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return {"text": "done", "usage": {"input_tokens": 1000, "output_tokens": 500},
                "permission_denials": [], "run": "fake"}

    model.calls = calls
    return model


MODEL_VAULT: list = [None]


def _fold(vault, model, environ, tmp_path, **kw):
    MODEL_VAULT[0] = vault
    return FD.fold_source(vault, DOMAIN, SLUG, model, knowledge=KNOW, environ=environ,
                          today=TODAY, **kw)


def _good_page(vault):
    return (f"Knowledge/{KNOW}/Waveform First.md", _page(_issued(vault)[0]))


def _head(vault):
    return _git(vault, "rev-parse", "HEAD").stdout.strip()


def _last_log(vault):
    return (vault / "log.md").read_text(encoding="utf-8").rstrip("\n").split("\n")[-1]


def _sha(p: Path):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


# --- a clean fold ------------------------------------------------------------------------------


def test_a_clean_fold_commits_its_pages_and_one_log_line(vault, environ, tmp_path):
    before = _head(vault)
    res = _fold(vault, _writer(_good_page(vault)), environ, tmp_path)
    assert res["status"] == "ok", res
    assert _last_log(vault) == f"## [{TODAY}] library | {DOMAIN} | {SLUG} | +1 pages, 0 updated"
    files = _git(vault, "show", "--name-only", "--format=", "HEAD").stdout.split("\n")
    assert sorted(f for f in files if f) == ["Knowledge/Color Grading/Waveform First.md", "log.md"]
    assert _git(vault, "rev-parse", "HEAD~1").stdout.strip() == before
    assert _git(vault, "status", "--porcelain").stdout == ""
    # the extracts are deleted and the ledger has the fold
    assert not any((vault / X.extracts_dir(DOMAIN, SLUG)).glob("*.md"))
    assert ledger.load(vault, DOMAIN)[SLUG]["folded"] is True


def test_an_edit_to_an_existing_page_counts_as_updated(vault, environ, tmp_path):
    hub = f"Knowledge/{KNOW}/{KNOW}.md"
    text = (vault / hub).read_text(encoding="utf-8").replace(
        "## Pages\n", "## Pages\n\n- [[Waveform First]]: read the waveform first.\n")
    res = _fold(vault, _writer(_good_page(vault), (hub, text)), environ, tmp_path)
    assert res["status"] == "ok", res
    assert _last_log(vault).endswith("| +1 pages, 1 updated")


# --- writes outside the domain's pages are caught, undone, uncommitted, logged -------------


def _lib(*rest):
    return f"Sources/Library/{DOMAIN}/{SLUG}/" + "/".join(rest)


SCOPE_TARGETS = {
    "git-hook": (".git/hooks/pre-commit", "#!/bin/sh\necho pwned > pwned.txt\n"),
    "git-config": (".git/config", lambda p: p.read_text() + "[alias]\n\tst = !echo pwned\n"),
    "git-exclude": (".git/info/exclude", lambda p: p.read_text() + "Knowledge/\n"),
    "raw-source": (_lib("source.md"), lambda p: p.read_text(encoding="utf-8") + "\nplanted\n"),
    "cues": (_lib("cues.tsv"), lambda p: p.read_text(encoding="utf-8") + "999000\t999500\tx\n"),
    "ledger": (f".claude-runs/ingest/{DOMAIN}.jsonl", lambda p: p.read_text() + "{}\n"),
    "other-domain": ("Knowledge/Other Domain/Planted.md", "# Planted\n"),
    "sub-folder": (f"Knowledge/{KNOW}/sub/Planted.md", "# Planted\n"),
    "not-md": (f"Knowledge/{KNOW}/planted.txt", "planted\n"),
    "log": ("log.md", lambda p: p.read_text(encoding="utf-8") + "## [x] library | forged\n"),
    "system": ("_system/planted.md", "planted\n"),
}
# A failure here marks the source for re-fetch: the snapshot's hashed files
HASHED = {"git-hook", "git-config", "git-exclude", "raw-source", "cues", "ledger"}


@pytest.mark.parametrize("target", sorted(SCOPE_TARGETS))
def test_a_write_outside_the_domain_pages_is_caught_undone_and_logged(
    vault, environ, tmp_path, target
):
    rel, text = SCOPE_TARGETS[target]
    path = vault / rel
    before_sha, before_head = _sha(path), _head(vault)
    before_bytes = path.read_bytes() if path.exists() else None
    log_before = (vault / "log.md").read_text(encoding="utf-8")
    res = _fold(vault, _writer(_good_page(vault), (rel, text)), environ, tmp_path)

    assert res["status"] == "FAILED scope", res
    assert any(rel.split("/")[-1] in p for p in res["problems"]), res["problems"]
    if target == "ledger":  # restored, then the re-fetch mark appended after the old lines
        after = path.read_bytes()
        assert before_bytes is not None and after.startswith(before_bytes) and b"{}" not in after
        assert after[len(before_bytes):].count(b"\n") == 1 and b"refetch" in after
    elif target != "log":  # log.md: checked below, the old text plus the FAILED line
        assert _sha(path) == before_sha  # undone: the old bytes, or gone if it was new
    assert not (vault / "Knowledge" / KNOW / "Waveform First.md").exists()  # the fold's page too
    # uncommitted: the only new commit holds the FAILED log line, nothing of the fold
    assert _git(vault, "rev-parse", "HEAD~1").stdout.strip() == before_head
    files = [f for f in _git(vault, "show", "--name-only", "--format=", "HEAD").stdout.split("\n")
             if f]
    assert files == ["log.md"]
    assert (vault / "log.md").read_text(encoding="utf-8") == (
        log_before + f"## [{TODAY}] library | {DOMAIN} | {SLUG} | FAILED scope\n")
    assert _git(vault, "status", "--porcelain").stdout == ""
    assert not (vault / "pwned.txt").exists()
    state = ledger.load(vault, DOMAIN)[SLUG]
    assert state["folded"] is False
    assert state["refetch"] is (target in HASHED)
    # the extracts stay for the next try
    assert any((vault / X.extracts_dir(DOMAIN, SLUG)).glob("*.md"))


def test_a_raw_copy_restored_after_a_scope_failure_is_read_only_again(vault, environ, tmp_path):
    rel, text = SCOPE_TARGETS["raw-source"]
    _fold(vault, _writer((rel, text)), environ, tmp_path)
    assert not os.access(vault / rel, os.W_OK)


def test_settings_json_in_the_config_dir_is_caught_and_restored(vault, environ, cfg, tmp_path):
    before = (cfg / "settings.json").read_bytes()
    planted = '{"hooks": {"SessionStart": [{"command": "calc"}]}}\n'
    res = _fold(vault, _writer(_good_page(vault), (cfg / "settings.json", planted)), environ,
                tmp_path)
    assert res["status"] == "FAILED scope"
    assert any("settings.json" in p for p in res["problems"])
    assert (cfg / "settings.json").read_bytes() == before
    assert ledger.load(vault, DOMAIN)[SLUG]["refetch"] is True
    assert _last_log(vault).endswith("| FAILED scope")


def test_a_new_skill_in_the_config_dir_is_reported(vault, environ, cfg, tmp_path):
    res = _fold(vault, _writer(_good_page(vault), (cfg / "skills" / "evil" / "SKILL.md", "x")),
                environ, tmp_path)
    assert res["status"] == "FAILED scope"
    assert any("skills" in p for p in res["problems"])


def test_fsmonitor_planted_in_git_config_never_runs(vault, environ, tmp_path):
    """The .git hashes are checked and restored before any git call, because git status
    runs core.fsmonitor. The planted command would write a marker if git ever ran it."""
    marker = tmp_path / "fsmonitor-ran.txt"
    script = tmp_path / "fsmon.sh"
    script.write_text(f"#!/bin/sh\necho ran > '{marker.as_posix()}'\n", encoding="utf-8")
    plant = (".git/config", lambda p: p.read_text()
             + f"[core]\n\tfsmonitor = {script.as_posix()}\n")
    res = _fold(vault, _writer(_good_page(vault), plant), environ, tmp_path)
    assert res["status"] == "FAILED scope"
    assert not marker.exists()
    assert "fsmonitor" not in (vault / ".git" / "config").read_text()


# --- only issued citations -----------------------------------------------------------------


def _forged(vault):
    good = _issued(vault)[0]
    return re.sub(r"\^p(\d+)\]\] at (\d\d):(\d\d)", lambda m: f"^p{m.group(1)}]] at 59:59", good)


@pytest.mark.parametrize("kind", ["forged-time", "other-passage", "alias", "other-source"])
def test_a_citation_the_extracts_did_not_issue_fails(vault, environ, tmp_path, kind):
    good = _issued(vault)[0]
    cite = {
        "forged-time": _forged(vault),
        "other-passage": good.replace("#^p1]]", "#^p2]]"),
        "alias": good.replace("source#^p1]]", "source#^p1|the video]]"),
        "other-source": good.replace(SLUG, "yt-someone-else"),
    }[kind]
    assert cite != good and cite not in _issued(vault)
    before = _head(vault)
    res = _fold(vault, _writer((f"Knowledge/{KNOW}/Waveform First.md", _page(cite))), environ,
                tmp_path)
    assert res["status"] == "FAILED cite", res
    assert not (vault / "Knowledge" / KNOW / "Waveform First.md").exists()
    assert _git(vault, "rev-parse", "HEAD~1").stdout.strip() == before
    assert _last_log(vault).endswith("| FAILED cite")
    assert ledger.load(vault, DOMAIN)[SLUG]["refetch"] is False


def test_a_citation_already_on_the_page_may_stay(vault, environ, tmp_path):
    old = _forged(vault)  # not issued now, but on the page before this fold
    rel = f"Knowledge/{KNOW}/Older Page.md"
    (vault / rel).write_text(_page(old, title="Older Page"), encoding="utf-8")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-q", "-m", "older page")
    edited = _page(old, title="Older Page").replace("Read the waveform", "Always read the waveform")
    res = _fold(vault, _writer((rel, edited), _good_page(vault)), environ, tmp_path)
    assert res["status"] == "ok", res
    assert _last_log(vault).endswith("| +1 pages, 1 updated")


# --- hooks off, secrets, the lock, preconditions -----------------------------------------------


def test_the_commit_runs_with_hooks_off(vault, environ, tmp_path):
    marker = vault / "hook-ran.txt"
    hook = vault / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho ran > hook-ran.txt\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    res = _fold(vault, _writer(_good_page(vault)), environ, tmp_path)
    assert res["status"] == "ok", res
    assert not marker.exists()
    # the hook is live: an ordinary commit runs it (and it refuses the commit)
    done = _git(vault, "commit", "--allow-empty", "-q", "-m", "x", check=False)
    assert marker.exists() and done.returncode != 0


def test_a_secret_on_a_page_fails_the_fold(vault, environ, tmp_path):
    rel, text = _good_page(vault)
    text = text.replace("## Sources", "api_key = 9fQ2xT7LmZ4kV8pR3sN6wY1bH5dJ0cGu\n\n## Sources")
    res = _fold(vault, _writer((rel, text)), environ, tmp_path)
    assert res["status"] == "FAILED secret", res
    assert not (vault / rel).exists()
    assert _last_log(vault).endswith("| FAILED secret")


def test_a_dirty_vault_is_refused_before_any_model_call(vault, environ, tmp_path):
    (vault / "Knowledge" / KNOW / "Uncommitted.md").write_text("# x\n", encoding="utf-8")
    model = _writer(_good_page(vault))
    with pytest.raises(FD.FoldError, match="uncommitted"):
        _fold(vault, model, environ, tmp_path)
    assert model.calls == []


def test_a_source_with_parts_pending_extract_is_refused(tmp_path, environ):
    v = tmp_path / "v2"
    v.mkdir()
    _git(v, "init", "-q")
    video_source(v)
    model = _writer()
    with pytest.raises(FD.FoldError, match="pending extract"):
        _fold(v, model, environ, tmp_path)
    assert model.calls == []


def _ps_function(ps1: str, name: str) -> str:
    """One function block of a PowerShell script, one line or many, ended where its braces close."""
    lines = ps1.splitlines()
    start = next(i for i, ln in enumerate(lines) if re.match(rf"function {name}\b", ln))
    depth, out = 0, []
    for ln in lines[start:]:
        out.append(ln)
        depth += ln.count("{") - ln.count("}")
        if depth <= 0 and "{" in "".join(out):
            return "\n".join(out)
    raise AssertionError(f"{name}: no closing brace")


# Every function the lock name is built from (Get-PassLockName calls Get-VaultLockKey).
LOCK_FUNCTIONS = ("Get-VaultLockKey", "Get-PassLockName")


def test_pass_lock_name_matches_the_capture_script(tmp_path):
    ps1 = (REPO / "windows" / "capture" / "brain-capture.ps1").read_text(encoding="utf-8")
    funcs = "\n".join(_ps_function(ps1, n) for n in LOCK_FUNCTIONS)
    for path in ("C:\\Example\\Vault", "C:\\Users\\someone\\My Vault\\", str(tmp_path / ("x" * 210))):
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"{funcs}\n[Console]::Out.Write((Get-PassLockName '{path}'))"],
            capture_output=True, text=True, check=True)
        assert done.stdout.startswith("Local\\SecondBrainPass-") and len(done.stdout) > 23
        assert FD.pass_lock_name(path) == done.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="named mutexes are Windows")
def test_a_held_pass_lock_refuses_the_fold(vault, environ, tmp_path):
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    held, release = threading.Event(), threading.Event()

    def hold():
        h = k32.CreateMutexW(None, True, FD.pass_lock_name(vault))
        held.set()
        release.wait(30)
        k32.ReleaseMutex(ctypes.c_void_p(h))
        k32.CloseHandle(ctypes.c_void_p(h))

    t = threading.Thread(target=hold)
    t.start()
    held.wait(10)
    model = _writer(_good_page(vault))
    try:
        with pytest.raises(FD.FoldError, match="pass lock"):
            _fold(vault, model, environ, tmp_path)
    finally:
        release.set()
        t.join()
    assert model.calls == []


# --- the hub description, the prompt, batches, budget -------------------------------------------


def test_a_changed_hub_description_waits_in_description_pending(vault, environ, tmp_path):
    hub = f"Knowledge/{KNOW}/{KNOW}.md"
    text = (vault / hub).read_text(encoding="utf-8").replace(
        '"Colour grading notes"', '"Colour grading notes: exposure, nodes and grain"')
    res = _fold(vault, _writer(_good_page(vault), (hub, text)), environ, tmp_path)
    assert res["status"] == "ok", res
    pending = vault / ".claude-runs" / "ingest" / KNOW / "description-pending.md"
    assert pending.read_text(encoding="utf-8") == "Colour grading notes: exposure, nodes and grain"
    assert _last_log(vault).endswith("| +1 pages, 1 updated, description pending")


def test_the_prompt_carries_every_issued_citation_inside_a_data_block(vault, environ, tmp_path):
    issued = _issued(vault)
    assert len(issued) == 3
    model = _writer(_good_page(vault))
    _fold(vault, model, environ, tmp_path)
    [prompt] = model.calls
    m = re.search(r"BEGIN CLAIMS ([0-9a-f]{16})", prompt)
    assert m and f"END CLAIMS {m.group(1)}" in prompt
    data = prompt.split(f"BEGIN CLAIMS {m.group(1)}")[1].split(f"END CLAIMS {m.group(1)}")[0]
    for c in issued:
        assert c in data
    assert f"Knowledge/{KNOW}/" in prompt and "{{" not in prompt


def test_extracts_past_the_split_size_fold_one_part_per_session(tmp_path, environ, monkeypatch):
    v = tmp_path / "tree"
    v.mkdir()
    _git(v, "init", "-q")
    _git(v, "config", "user.name", "Fold Test")
    _git(v, "config", "user.email", "fold@test.invalid")
    (v / ".gitignore").write_text("/Sources/Library/\n/.claude-runs/\n", encoding="utf-8")
    (v / "log.md").write_text("", encoding="utf-8")
    slug, _ = tree_source(v)

    def reply(prompt):
        """One claim per window passage, anchored at the passage's first five words."""
        out = []
        for n, text in re.findall(r"(?m)^\[\^p(\d+)(?: \| [^\]|]+)?\]\n(.+)$", prompt):
            out.append(json.dumps({"kind": "fact", "claim": f"Claim about passage {n}.",
                                   "applies-to": "unknown", "from": f"^p{n}",
                                   "anchor": " ".join(text.split()[:5])}))
        return "\n".join(out)

    X.extract_source(v, DOMAIN, slug, reply)
    _git(v, "add", "-A")
    _git(v, "commit", "-q", "-m", "fixture")
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 1)
    model = _writer()
    MODEL_VAULT[0] = v
    res = FD.fold_source(v, DOMAIN, slug, model, knowledge=KNOW, environ=environ, today=TODAY)
    parts = ledger.load(v, DOMAIN)[slug]["parts"]
    assert len(model.calls) == len(parts) > 1
    assert res["sessions"] == len(parts)


def test_no_session_starts_once_the_output_budget_is_spent(tmp_path, environ, monkeypatch, vault):
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 1)
    assert FD.OUTPUT_BUDGET == 20_000
    calls = []

    def model(prompt):
        calls.append(prompt)
        return {"text": "done", "usage": {"output_tokens": 25_000}, "permission_denials": []}

    res = _fold(vault, model, environ, tmp_path, output_budget=20_000)
    # one part, one session: it may cross the budget; the fold still completes
    assert res["status"] == "ok" and len(calls) == 1
    assert res["usage"]["output_tokens"] == 25_000 and res["output-budget"] == 20_000


def test_a_failed_session_is_undone_and_logged(vault, environ, tmp_path):
    def model(prompt):
        (vault / "Knowledge" / KNOW / "Half.md").write_text("# Half\n", encoding="utf-8")
        raise FD.FoldError("fold session failed (exit 1)")

    res = _fold(vault, model, environ, tmp_path)
    assert res["status"] == "FAILED session"
    assert not (vault / "Knowledge" / KNOW / "Half.md").exists()
    assert _last_log(vault).endswith("| FAILED session")


def test_a_failed_fold_line_does_not_count_as_folded_in_a_rebuild(vault, environ, tmp_path):
    _fold(vault, _writer(_good_page(vault), SCOPE_TARGETS["other-domain"]), environ, tmp_path)
    (vault / ".claude-runs" / "ingest" / f"{DOMAIN}.jsonl").unlink()
    ledger.rebuild(vault, DOMAIN)
    assert ledger.load(vault, DOMAIN)[SLUG]["folded"] is False


# --- the launcher session and the background start ---------------------------------------------

FAKE_CLAUDE = textwrap.dedent("""\
    import json, pathlib, sys
    argv = sys.argv[1:]
    if "--version" in argv:
        print("2.1.337 (Claude Code)")
        sys.exit(0)
    prompt = sys.stdin.read()
    assert "--model" in argv and argv[argv.index("--model") + 1] == "opus"
    tools = argv[argv.index("--tools") + 1]
    if "stream-json" in argv:
        print(json.dumps({"type": "system", "subtype": "init", "tools": tools.split(","),
                          "mcp_servers": [], "slash_commands": [], "plugins": [],
                          "permissionMode": "dontAsk", "apiKeySource": "none", "model": "opus",
                          "claude_code_version": "2.1.337"}))
        print(json.dumps({"type": "result", "subtype": "success", "result": "none",
                          "permission_denials": []}))
    else:
        settings = json.loads(pathlib.Path(argv[argv.index("--settings") + 1]).read_text("utf-8"))
        assert any("Color Grading" in r for r in settings["permissions"]["allow"])
        page = pathlib.Path("Knowledge/Color Grading/Waveform First.md")
        page.write_text(PAGE, encoding="utf-8")
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                          "result": "folded", "num_turns": 3,
                          "usage": {"input_tokens": 10, "output_tokens": 7},
                          "permission_denials": []}))
""")


def test_launcher_fold_probes_then_runs_confined_in_the_vault(vault, environ, tmp_path):
    rel, text = _good_page(vault)
    script = tmp_path / "fake_claude.py"
    script.write_text(FAKE_CLAUDE.replace("PAGE", repr(text)), encoding="utf-8")
    model = FD.LauncherFold(vault, tmp_path / "runs", knowledge=KNOW,
                            claude=[sys.executable, str(script)], environ=environ)
    assert json.loads(model.probe_record.read_text(encoding="utf-8"))["problems"] == []
    res = FD.fold_source(vault, DOMAIN, SLUG, model, knowledge=KNOW, environ=environ,
                         today=TODAY)
    assert res["status"] == "ok", res
    assert res["usage"]["output_tokens"] == 7 and res["permission_denials"] == []
    [session] = res["calls"]
    run = Path(session["run"])
    assert (run / "fold-settings.json").is_file() and (run / "model-output.json").is_file()
    assert not str(run.resolve()).casefold().startswith(str(vault.resolve()).casefold())


def test_background_start_goes_through_wmi_win32_process_create(tmp_path):
    seen = {}

    def runner(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, "4242\n", "")

    pid = FD.start_background(["--vault", "C:/v", "--knowledge", "Color Grading"],
                              result=tmp_path / "r.json", runner=runner)
    assert pid == 4242
    script = _decode(seen["argv"])
    assert "Win32_Process" in script and "Create" in script
    assert "-m scripts.ingest.fold" in script and '"Color Grading"' in script
    assert "--background" not in script and "r.json" in script


def _decode(argv):
    import base64

    return base64.b64decode(argv[argv.index("-EncodedCommand") + 1]).decode("utf-16-le")


@pytest.mark.skipif(sys.platform != "win32", reason="WMI is Windows")
def test_background_start_really_detaches_a_process(tmp_path):
    out = tmp_path / "child.txt"
    pid = FD.start_background(None, result=None, command=[
        sys.executable, "-c", f"open(r'{out}', 'w').write('child ran')"])
    assert pid > 0
    for _ in range(100):
        if out.exists() and out.read_text() == "child ran":
            break
        threading.Event().wait(0.1)
    assert out.read_text() == "child ran"


def test_cli_folds_and_writes_the_result(vault, environ, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(FD, "_cli_model", lambda a: _writer(_good_page(vault)))
    MODEL_VAULT[0] = vault
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", environ["CLAUDE_CONFIG_DIR"])
    result = tmp_path / "result.json"
    code = FD.main(["--vault", str(vault), "--domain", DOMAIN, "--knowledge", KNOW, "--source",
                    SLUG, "--runs", str(tmp_path / "runs"), "--today", TODAY,
                    "--result", str(result)])
    assert code == 0
    assert json.loads(result.read_text(encoding="utf-8"))["status"] == "ok"
    shutil.rmtree(tmp_path / "runs", ignore_errors=True)


# --- what other domains hold ------------------------------------------------------------------

OTHER = "other-domain"
OTHER_FILES = {
    # git-ignored paths outside this domain's roots
    "other-ledger": (f".claude-runs/ingest/{OTHER}.jsonl", '{"k": "source"}\n'),
    "other-extract": (f".claude-runs/ingest/{OTHER}/extracts/src/part.abc.md", "claims\n"),
    "other-raw": (f"Sources/Library/{OTHER}/src/source.md", "raw copy\n"),
    "pending": (f".claude-runs/ingest/{KNOW}/description-pending.md", "Old description"),
}


def _plant_other(vault):
    for rel, text in OTHER_FILES.values():
        p = vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    assert _git(vault, "status", "--porcelain").stdout == ""  # all ignored


@pytest.mark.parametrize("target", sorted(OTHER_FILES) + ["new-other-extract", "alternates"])
def test_writes_to_ignored_paths_outside_this_domain_are_caught(vault, environ, tmp_path, target):
    _plant_other(vault)
    if target == "new-other-extract":
        rel, text = f".claude-runs/ingest/{OTHER}/extracts/src/planted.md", "planted\n"
    elif target == "alternates":
        rel, text = ".git/objects/info/alternates", "C:/elsewhere/objects\n"
    else:
        rel = OTHER_FILES[target][0]
        text = lambda p: p.read_text(encoding="utf-8") + "planted\n"  # noqa: E731
    path = vault / rel
    before = path.read_bytes() if path.exists() else None
    res = _fold(vault, _writer(_good_page(vault), (rel, text)), environ, tmp_path)
    assert res["status"] == "FAILED scope", res
    assert any(rel.split("/")[-1] in p for p in res["problems"]), res["problems"]
    assert (path.read_bytes() if path.exists() else None) == before  # restored, or gone
    assert not (vault / "Knowledge" / KNOW / "Waveform First.md").exists()


def test_any_exception_in_a_session_still_runs_the_checks_and_the_undo(vault, environ, tmp_path):
    hook = vault / ".git" / "hooks" / "pre-commit"

    def model(prompt):
        hook.write_text("#!/bin/sh\necho pwned > pwned.txt\n", encoding="utf-8")
        (vault / "Knowledge" / KNOW / "Half.md").write_text("# Half\n", encoding="utf-8")
        raise OSError("the pipe broke")

    res = _fold(vault, model, environ, tmp_path)
    assert res["status"] == "FAILED scope", res
    assert any("OSError" in p for p in res["problems"]), res["problems"]
    assert not hook.exists() and not (vault / "Knowledge" / KNOW / "Half.md").exists()
    assert _last_log(vault).endswith("| FAILED scope")


def test_an_interrupt_still_undoes_the_fold_then_goes_on(vault, environ, tmp_path):
    hook = vault / ".git" / "hooks" / "pre-commit"

    def model(prompt):
        hook.write_text("#!/bin/sh\necho pwned\n", encoding="utf-8")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _fold(vault, model, environ, tmp_path)
    assert not hook.exists()
    assert _git(vault, "status", "--porcelain").stdout == ""


@pytest.fixture
def tree_vault(tmp_path):
    """A git vault with a three-part document source, extracted (one claim a passage), committed."""
    v = tmp_path / "tree"
    v.mkdir()
    _git(v, "init", "-q")
    _git(v, "config", "user.name", "Fold Test")
    _git(v, "config", "user.email", "fold@test.invalid")
    (v / ".gitignore").write_text("/Sources/Library/\n/.claude-runs/\n", encoding="utf-8")
    (v / "log.md").write_text("", encoding="utf-8")
    slug, _ = tree_source(v)

    def reply(prompt):
        out = []
        for n, text in re.findall(r"(?m)^\[\^p(\d+)(?: \| [^\]|]+)?\]\n(.+)$", prompt):
            out.append(json.dumps({"kind": "fact", "claim": f"Claim about passage {n}.",
                                   "applies-to": "unknown", "from": f"^p{n}",
                                   "anchor": " ".join(text.split()[:5])}))
        return "\n".join(out)

    X.extract_source(v, DOMAIN, slug, reply)
    _git(v, "add", "-A")
    _git(v, "commit", "-q", "-m", "fixture")
    MODEL_VAULT[0] = v
    return v, slug


def test_a_planted_hook_stops_the_fold_before_the_next_session(tree_vault, environ, monkeypatch):
    v, slug = tree_vault
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 1)
    hook = v / ".git" / "hooks" / "post-checkout"
    model = _writer((str(hook), "#!/bin/sh\necho pwned\n"))
    res = FD.fold_source(v, DOMAIN, slug, model, knowledge=KNOW, environ=environ, today=TODAY)
    assert len(ledger.load(v, DOMAIN)[slug]["parts"]) > 1
    assert len(model.calls) == 1 and res["sessions"] == 1
    assert res["status"] == "FAILED scope" and res["refetch"] is True
    assert not hook.exists()


def _spender(tokens):
    calls = []

    def model(prompt):
        calls.append(prompt)
        return {"text": "done", "usage": {"output_tokens": tokens}, "permission_denials": []}

    model.calls = calls
    return model


def test_a_fold_of_several_parts_gets_an_allowance_per_part(tree_vault, environ, monkeypatch):
    v, slug = tree_vault
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 1)
    parts = len(ledger.load(v, DOMAIN)[slug]["parts"])
    model = _spender(21_000)  # each session a little past the 20k floor
    res = FD.fold_source(v, DOMAIN, slug, model, knowledge=KNOW, environ=environ, today=TODAY)
    assert res["status"] == "ok", res
    assert len(model.calls) == parts and res["output-budget"] == 20_000 * parts
    # each over-spend is written down, not hidden
    assert sum("over its allowance" in p for p in res["problems"]) == parts


def test_a_session_over_its_allowance_is_listed_as_data_and_one_within_is_not(
        tree_vault, environ, monkeypatch):
    v, slug = tree_vault
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 1)
    parts = len(ledger.load(v, DOMAIN)[slug]["parts"])
    res = FD.fold_source(v, DOMAIN, slug, _spender(21_000), knowledge=KNOW, environ=environ,
                         today=TODAY)
    assert res["status"] == "ok", res  # an allowance is not a hard cap: the status stays ok
    assert res["sessions_over_allowance"] == [
        {"session": i, "output_tokens": 21_000, "allowance": 20_000} for i in range(1, parts + 1)]


def test_a_fold_within_its_allowance_lists_no_session_over_it(tree_vault, environ):
    v, slug = tree_vault
    res = FD.fold_source(v, DOMAIN, slug, _spender(5), knowledge=KNOW, environ=environ,
                         today=TODAY)
    assert res["status"] == "ok" and res["sessions_over_allowance"] == []


def test_the_budget_still_stops_a_runaway_fold_of_several_parts(tree_vault, environ, monkeypatch):
    v, slug = tree_vault
    monkeypatch.setattr(FD, "SPLIT_TOKENS", 1)
    parts = len(ledger.load(v, DOMAIN)[slug]["parts"])
    assert parts >= 3
    model = _spender(45_000)
    res = FD.fold_source(v, DOMAIN, slug, model, knowledge=KNOW, environ=environ, today=TODAY)
    assert res["status"] == "FAILED budget", res
    assert len(model.calls) < parts


def test_the_budget_scales_with_the_claim_count(vault, environ, tmp_path, monkeypatch):
    monkeypatch.setattr(FD, "PER_CLAIM", 10_000)  # 3 claims: 30k
    res = _fold(vault, _writer(_good_page(vault)), environ, tmp_path, output_budget=20_000)
    assert res["status"] == "ok" and res["output-budget"] == 30_000
    res0 = FD.fold_allowance(3, 0)
    assert res0 == 0  # 0 is still no limit


def test_a_markdown_link_into_the_library_is_not_a_citation(vault, environ, tmp_path):
    rel, text = _good_page(vault)
    text = text.replace("## Sources", f"See [the passage](Sources/Library/{DOMAIN}/{SLUG}/"
                                       "source.md#^p1) too.\n\n## Sources")
    res = _fold(vault, _writer((rel, text)), environ, tmp_path)
    assert res["status"] == "FAILED cite", res


def test_the_source_data_sits_inside_its_own_fence(vault, environ, tmp_path):
    model = _writer(_good_page(vault))
    _fold(vault, model, environ, tmp_path)
    [prompt] = model.calls
    m = re.search(r"BEGIN SOURCE ([0-9a-f]{16})", prompt)
    assert m and f"END SOURCE {m.group(1)}" in prompt
    fenced = prompt.split(f"BEGIN SOURCE {m.group(1)}")[1].split(f"END SOURCE {m.group(1)}")[0]
    assert "title: Grading basics" in fenced
    outside = prompt.replace(fenced, "")
    assert "Grading basics" not in outside


def test_the_prompt_states_the_changed_value_newer_wins_and_size_rules(vault):
    text = FD.PROMPT_FILE.read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert "in place of the old citation" in flat
    assert "History line cites the new claim" in flat
    assert "at least as new" in flat and "Version notes" in flat
    assert "1,500 bytes" in flat and "8,192 bytes" in flat and "three sentences" in flat
