"""Sessions in an excluded project are never captured, and recall never injects their
episodes.

The setting is the user's, never the plugin's: `<capture home>/capture-exclude.txt` (ships absent, so nothing is
excluded), one rule a line:
- a folder, or a glob with `*` and `?`: a session whose working folder is that folder or inside it, or in a worktree
  of a repo whose main checkout is, is excluded;
- `remote:<glob>`: a session in a git repo (a worktree included) with a remote URL that matches is excluded.
A `.nocapture` file in the working folder or any folder above it (or above the main checkout of its worktree) does
the same for that tree. Recall from notes still works in an excluded project; only episodes recorded there are
never injected. The PowerShell capture (Test-CaptureExcluded) and the recall hook (_capture_excluded) give the same
answer on the same layouts. Every path here is a scratch path.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(not GIT, reason="needs git")


def _git(cwd, *args):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
    subprocess.run([GIT, *args], cwd=str(cwd), env=env, check=True, capture_output=True)


def _repo(path, remote=None):
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    if remote:
        _git(path, "remote", "add", "origin", remote)
    (path / "README.md").write_text("x\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture()
def layout(tmp_path):
    """Scratch projects: a private repo with a worktree elsewhere, a repo matched by its remote (and its worktree),
    a folder with a marker, a repo whose untracked marker covers its worktree, and ordinary projects."""
    t = tmp_path
    priv = _repo(t / "work" / "privproj")
    _git(priv, "worktree", "add", "-q", str(t / "wt" / "privproj-feature"), "-b", "feature")
    rem = _repo(t / "src" / "vendor-clone", "https://git.example.test/acme/private-ledger.git")
    _git(rem, "worktree", "add", "-q", str(t / "wt" / "ledger-fix"), "-b", "fix")
    (t / "marked" / "proj" / "deep").mkdir(parents=True)
    (t / "marked" / ".nocapture").write_text("", encoding="utf-8")
    mrk = _repo(t / "src" / "markrepo")
    (mrk / ".nocapture").write_text("", encoding="utf-8")  # untracked: the worktree has no copy
    _git(mrk, "worktree", "add", "-q", str(t / "wt" / "markrepo-x"), "-b", "x")
    ok = _repo(t / "src" / "openproj", "https://git.example.test/acme/open-thing.git")
    _git(ok, "worktree", "add", "-q", str(t / "wt" / "openproj-y"), "-b", "y")
    (t / "clients" / "acme-private" / "api").mkdir(parents=True)
    (t / "clients" / "acme-public").mkdir(parents=True)
    home = t / "caphome"
    home.mkdir()
    (home / "capture-exclude.txt").write_text(
        "# folders, globs and remotes whose sessions are never captured\n"
        f"{t / 'work' / 'privproj'}\n"
        "\n"
        f"{(t / 'clients').as_posix()}/*-private\n"
        "remote:*/acme/private-*\n", encoding="utf-8")
    return t, home


EXCLUDED = ["work/privproj", "work/privproj/src", "wt/privproj-feature", "src/vendor-clone", "wt/ledger-fix",
            "marked/proj/deep", "src/markrepo", "wt/markrepo-x", "clients/acme-private/api"]
KEPT = ["src/openproj", "wt/openproj-y", "clients/acme-public", "work", "wt"]


def _hook():
    spec = importlib.util.spec_from_file_location("recall_hook", REPO / "hooks" / "obsidian-recall.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def test_the_recall_hook_names_the_excluded_projects(layout, monkeypatch):
    t, home = layout
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    for rel in EXCLUDED:
        assert hook._capture_excluded(str(t / rel)), rel
    for rel in KEPT:
        assert not hook._capture_excluded(str(t / rel)), rel


def test_nothing_is_excluded_without_a_setting_or_a_marker(layout, monkeypatch, tmp_path):
    t, _ = layout
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(tmp_path / "empty-home"))
    hook = _hook()
    for rel in ["work/privproj", "wt/privproj-feature", "src/vendor-clone", "clients/acme-private/api"]:
        assert not hook._capture_excluded(str(t / rel)), rel
    assert hook._capture_excluded(str(t / "marked" / "proj"))  # a marker needs no setting


@pytest.mark.skipif(not shutil.which("powershell"), reason="Windows PowerShell only")
def test_capture_and_recall_agree(layout, tmp_path, monkeypatch):
    t, home = layout
    cwds = [str(t / rel) for rel in EXCLUDED + KEPT] + [str(t / "work" / "privproj").replace("\\", "/").upper()]
    src = tmp_path / "cwds.json"
    src.write_text(json.dumps(cwds), encoding="utf-8")
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"$env:USERPROFILE='{tmp_path}'; $env:MERIDIAN_MEM_CAPTURE_HOME='{home}'; "
        f". '{REPO / 'windows' / 'capture' / 'brain-capture.ps1'}' -Lib; "
        f"$c = [IO.File]::ReadAllText('{src}', [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json; "
        "$o = @($c | ForEach-Object { [bool](Test-CaptureExcluded ([string]$_)) }); "
        "ConvertTo-Json -InputObject $o -Compress"
    )
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))  # restored after, never deleted (conftest sandbox)
    hook = _hook()
    want = [hook._capture_excluded(c) for c in cwds]
    assert got == want
    assert want == [True] * len(EXCLUDED) + [False] * len(KEPT) + [True]


# ---- recall: notes still recalled in an excluded project, its episodes never injected ------------------------------

def _note(v, rel, body, type_="concept"):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\ndate: 2026-11-20\n---\n\n{body}\n", encoding="utf-8")


def _episode(v, sid, cwd, body, root="Episodes"):
    p = v / root / f"2026-11-18-{sid[:8]}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: 2026-11-18\nsession: "{sid}"\ncwd: "{Path(cwd).as_posix()}"\n---\n\n'
                 f"## Session 2026-11-18\n\n{body}\n", encoding="utf-8")


def _run(vault, prompt, tmp_path, cwd, home):
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1",
           "MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_EMBED": "0",
           "PYTHONIOENCODING": "utf-8", "MERIDIAN_MEM_CAPTURE_HOME": str(home),
           "MERIDIAN_MEM_RECALL_DEADLINE_S": "30"}  # the brief is under test, not the deadline (test_meridian_index.py)
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt, "transcript_path": "", "cwd": str(cwd)}), env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    for i in range(36):
        _note(v, f"Notes/Note {i}.md", f"weekly work item {i}: meetings, reviews and planning")
    return v


# The layout's Sources/Episodes/, and the old root Episodes/ until the vault moves.
@pytest.mark.parametrize("root", ["Sources/Episodes", "Episodes"])
def test_episodes_from_an_excluded_project_are_never_injected(layout, vault, tmp_path, root):
    t, home = layout
    _episode(vault, "aaaa1111-0000", t / "wt" / "privproj-feature",
             "USER: the zqxheron rollout uses canary ring hidden-ring-77 first", root)
    _episode(vault, "bbbb2222-0000", t / "clients" / "acme-public",
             "USER: the zqxheron rollout uses canary ring open-ring-42 first", root)
    ctx = _run(vault, "which canary ring does the zqxheron rollout use first", tmp_path, t / "src" / "openproj", home)
    assert "open-ring-42" in ctx, ctx
    assert "hidden-ring-77" not in ctx, ctx


def test_notes_are_still_recalled_in_an_excluded_project(layout, vault, tmp_path):
    t, home = layout
    _note(vault, "Projects/Zqxheron.md", "# Zqxheron\n\n- Zqxheron deploys go through the blue pool, port 7443.\n",
          type_="project")
    ctx = _run(vault, "which pool and port do zqxheron deploys go through", tmp_path, t / "wt" / "privproj-feature",
               home)
    assert "7443" in ctx, ctx


# ---- A malformed setting must still exclude, and must say when a rule is unusable ---------
# Spellings people really produce: Explorer's "Copy as path" (quotes), `>` and Out-File in Windows PowerShell 5.1
# (UTF-16 with a BOM), an editor's UTF-8 BOM, %VAR% and ~. Capture (PowerShell) and recall (Python) must agree.
def _spellings(t):
    p = str(t / "work" / "privproj")
    enc = {
        "double-quoted": ('"%s"\r\n' % p).encode("utf-8"),
        "single-quoted": ("'%s'\n" % p).encode("utf-8"),
        "utf8-bom": b"\xef\xbb\xbf" + (p + "\n").encode("utf-8"),
        "utf16-le-bom": b"\xff\xfe" + ("%s\r\n" % p).encode("utf-16-le"),
        "utf16-be-bom": b"\xfe\xff" + ("%s\r\n" % p).encode("utf-16-be"),
        "utf16-le-no-bom": ("%s\r\n" % p).encode("utf-16-le"),
        "env-var": b"%MERIDIAN_MEM_TEST_ROOT%\\work\\privproj\n",
        "tilde": b"~/work/privproj\n",
        "junk-first": b"\x80\x81junk\n" + (p + "\n").encode("utf-8"),
    }
    return enc


SPELLINGS = ["double-quoted", "single-quoted", "utf8-bom", "utf16-le-bom", "utf16-be-bom", "utf16-le-no-bom",
             "env-var", "tilde", "junk-first"]


def _spelling_env(monkeypatch, t):
    monkeypatch.setenv("MERIDIAN_MEM_TEST_ROOT", str(t))
    monkeypatch.setenv("HOME", str(t))
    monkeypatch.setenv("USERPROFILE", str(t))


@pytest.mark.parametrize("name", SPELLINGS)
def test_the_recall_hook_reads_every_spelling(layout, monkeypatch, name):
    t, home = layout
    _spelling_env(monkeypatch, t)
    (home / "capture-exclude.txt").write_bytes(_spellings(t)[name])
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    assert hook._capture_excluded(str(t / "work" / "privproj" / "src")), name
    assert not hook._capture_excluded(str(t / "work")), name


@pytest.mark.skipif(not shutil.which("powershell"), reason="Windows PowerShell only")
@pytest.mark.parametrize("name", SPELLINGS)
def test_capture_reads_every_spelling(layout, tmp_path, name):
    t, home = layout
    (home / "capture-exclude.txt").write_bytes(_spellings(t)[name])
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"$env:USERPROFILE='{t}'; $env:MERIDIAN_MEM_TEST_ROOT='{t}'; $env:MERIDIAN_MEM_CAPTURE_HOME='{home}'; "
        f". '{REPO / 'windows' / 'capture' / 'brain-capture.ps1'}' -Lib; "
        f"[string](Test-CaptureExcluded '{t / 'work' / 'privproj' / 'src'}'); [string](Test-CaptureExcluded '{t / 'work'}')"
    )
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    assert p.stdout.split() == ["True", "False"], (name, p.stdout)


def test_recall_logs_an_unusable_rule_and_keeps_the_good_ones(layout, monkeypatch, tmp_path):
    t, home = layout
    (home / "capture-exclude.txt").write_text(f"secret proj\n{t / 'work' / 'privproj'}\nremote:*/x/*\n*/acme-*\n",
                                              encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    v = tmp_path / "vault"
    _episode(v, "cccc3333-0000", t / "work" / "privproj", "USER: x")
    assert hook._episode_excluded(v, "Episodes/2026-11-18-cccc3333.md")  # the good rule still works
    rows = [json.loads(ln) for p in (v / ".claude-runs").glob("recall-*.jsonl")
            for ln in p.read_text(encoding="utf-8").splitlines()]
    assert [r["rule"] for r in rows if "exclude rule" in r.get("warning", "")] == ["secret proj"], rows  # once, only it


def test_recall_fails_closed_when_the_file_exists_but_cannot_be_read(layout, monkeypatch, tmp_path):
    t, home = layout
    (home / "capture-exclude.txt").unlink()
    (home / "capture-exclude.txt").mkdir()  # exists, cannot be read as a file
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    assert hook._capture_excluded(str(t / "src" / "openproj"))
