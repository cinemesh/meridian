"""The compaction pointer: on SessionStart source "compact", capture's Episode write, then one line.

The hook runs the capture entry point once for the session's transcript and, only when that call
wrote or confirmed the Episode and exactly one Episode file carries the session's id8, adds one
short line naming the file. Most tests replace the module's run_capture with a stub; the last group
runs the real capture script in a sandbox.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
LOADER = REPO / "hooks" / "load_vault_context.py"
CAPTURE_DIR = REPO / "windows" / "capture"

SID = "abcd1234-5678-4abc-8def-0123456789ab"
ID8 = "abcd1234"
EPISODES = "Sources/Episodes"
POINTER_MARK = "[["
CAP = 9500
SETTING_FAMILIES = ("OBSIDIAN_", "MERIDIAN_MEM_", "BRAIN_")


def _load():
    spec = importlib.util.spec_from_file_location("loader_pointer", LOADER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _real_powershell() -> str | None:
    return shutil.which("powershell") if os.name == "nt" else None


needs_powershell = pytest.mark.skipif(_real_powershell() is None, reason="needs Windows PowerShell")


class Capture:
    """A stand-in for run_capture: one scripted step per call; it records what it was given."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls: list[tuple[str, str, float]] = []

    def __call__(self, transcript, vault, timeout):
        self.calls.append((transcript, vault, timeout))
        step = self.steps[min(len(self.calls), len(self.steps)) - 1] if self.steps else ""
        return step() if callable(step) else step


def writes(vault: Path, name: str, outcome: str = "episode-written", text: str = "x\n"):
    """A step that writes (or appends to) Sources/Episodes/<name> and reports `outcome`."""

    def step():
        path = vault / "Sources" / "Episodes" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text)
        return outcome

    return step


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The loader module, a scratch vault, an installed capture copy, and a transcript."""
    for key in [k for k in os.environ if k.upper().startswith(SETTING_FAMILIES)]:
        monkeypatch.delenv(key)
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    monkeypatch.setenv("MERIDIAN_MEM_ENV_FILE", str(tmp_path / "missing" / ".env"))
    vault = tmp_path / "vault"
    (vault / "Sources" / "Episodes").mkdir(parents=True)
    cap_home = tmp_path / "capture home"
    cap_home.mkdir()
    (cap_home / "brain-capture.ps1").write_text("# stand-in\n", encoding="utf-8")
    transcript = tmp_path / "projects" / f"{SID}.jsonl"
    transcript.parent.mkdir()
    transcript.write_text('{"type":"user"}\n', encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(vault))
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(cap_home))
    mod = _load()
    monkeypatch.setattr(mod, "find_powershell", lambda: "powershell")
    monkeypatch.setattr(mod, "RETRY_PAUSE_S", 0.0)

    return SimpleNamespace(mod=mod, vault=vault, cap_home=cap_home, transcript=transcript,
                           tmp=tmp_path, monkeypatch=monkeypatch)


def payload(world, source="compact", **extra):
    out = {
        "session_id": SID,
        "transcript_path": str(world.transcript),
        "cwd": str(world.tmp),
        "source": source,
    }
    out.update(extra)
    return out


def run_hook(world, data, capsys):
    """main() with `data` on stdin: (exit code, additionalContext, stderr text)."""
    world.monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
    rc = world.mod.main()
    got = capsys.readouterr()
    out = json.loads(got.out)["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    return rc, out["additionalContext"], got.err


def pointer_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if POINTER_MARK in line and "Episodes" in line]


def install(world, stub):
    world.monkeypatch.setattr(world.mod, "run_capture", stub)
    return stub


# ---- other sources: the loader's output, untouched ----------------------------------------------------

@pytest.mark.parametrize("source", ["startup", "resume", "clear", None])
def test_other_sources_never_call_capture_and_match_the_plain_loader(world, capsys, source):
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    data = payload(world, source or "startup")
    if source is None:
        del data["source"]
    data["cwd"] = str(world.vault)
    rc, text, err = run_hook(world, data, capsys)
    assert rc == 0 and stub.calls == []
    assert text == world.mod.render(world.mod.apply_cap(world.mod.gather(data)))
    assert pointer_lines(text) == []


# ---- the pointer ---------------------------------------------------------------------------------

def test_compact_runs_capture_once_and_names_the_new_episode(world, capsys):
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, err = run_hook(world, payload(world), capsys)
    assert rc == 0 and err == ""
    assert len(stub.calls) == 1
    transcript, vault, timeout = stub.calls[0]
    assert transcript == str(world.transcript)
    assert Path(vault) == world.vault
    assert 0 < timeout <= 20
    lines = pointer_lines(text)
    assert len(lines) == 1
    assert f"[[{EPISODES}/2026-12-06-{ID8}.md]]" in lines[0]
    assert (world.vault / EPISODES / f"2026-12-06-{ID8}.md").is_file()


def test_a_continued_session_points_at_its_earlier_day_file(world, capsys):
    old = world.vault / "Sources" / "Episodes" / f"2026-12-05-{ID8}.md"
    old.write_text("first day\n", encoding="utf-8")
    install(world, Capture(writes(world.vault, old.name, text="second day\n")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0
    lines = pointer_lines(text)
    assert len(lines) == 1 and f"{EPISODES}/2026-12-05-{ID8}.md" in lines[0]
    assert old.read_text(encoding="utf-8") == "first day\nsecond day\n"


def test_the_line_is_short_and_carries_no_episode_text(world, capsys):
    install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md", text="EPISODE-SECRET-BODY\n")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    (line,) = pointer_lines(text)
    assert len(line.encode("utf-8")) < 200
    assert "EPISODE-SECRET-BODY" not in text


def test_the_pointer_is_added_once_per_run_and_only_the_hook_names_it(world, capsys):
    install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    _, first, _ = run_hook(world, payload(world), capsys)
    install(world, Capture(""))
    _, later, _ = run_hook(world, payload(world, "startup"), capsys)
    assert len(pointer_lines(first)) == 1
    assert pointer_lines(later) == []


def test_pointer_works_when_the_session_runs_outside_the_vault(world, capsys):
    install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world, cwd=str(world.tmp / "elsewhere")), capsys)
    assert len(pointer_lines(text)) == 1
    assert "**Vault**" not in text


def test_the_hook_writes_nothing_to_the_vault_itself(world, capsys):
    before = sorted(p for p in world.vault.rglob("*"))
    install(world, Capture(""))
    run_hook(world, payload(world), capsys)
    assert sorted(p for p in world.vault.rglob("*")) == before


# ---- no write, no pointer ----------------------------------------------------------------------------

@pytest.mark.parametrize("outcome", ["skipped:excluded", "skipped:not-ignored", "failed:exit-1", "", "skipped:migration-lock"])
def test_a_capture_that_did_not_write_gives_no_pointer_even_beside_an_old_file(world, capsys, outcome):
    # The session has an Episode from earlier, but this call did not write or confirm it.
    (world.vault / EPISODES / f"2026-12-05-{ID8}.md").write_text("old\n", encoding="utf-8")
    install(world, Capture(outcome))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and pointer_lines(text) == []


def test_capture_that_writes_nothing_gives_no_pointer(world, capsys):
    stub = install(world, Capture("skipped:excluded"))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and len(stub.calls) == 1 and pointer_lines(text) == []


def test_a_locked_first_try_is_retried_once_and_then_pointed(world, capsys):
    stub = install(world, Capture("skipped:locked", writes(world.vault, f"2026-12-06-{ID8}.md")))
    started = time.monotonic()
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and len(stub.calls) == 2
    assert time.monotonic() - started < 20
    assert len(pointer_lines(text)) == 1
    # The retry fits inside the same limit: its allowance is the rest, never a fresh 20 s.
    assert stub.calls[1][2] <= stub.calls[0][2]


def test_locked_twice_gives_no_pointer(world, capsys):
    stub = install(world, Capture("skipped:locked"))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and len(stub.calls) == 2 and pointer_lines(text) == []


def test_two_episode_files_for_the_id8_give_no_pointer(world, capsys):
    (world.vault / EPISODES / f"2026-12-04-{ID8}.md").write_text("a\n", encoding="utf-8")
    install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and pointer_lines(text) == []


def test_a_file_of_another_session_does_not_count(world, capsys):
    (world.vault / EPISODES / "2026-12-04-ffff0000.md").write_text("other\n", encoding="utf-8")
    install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    _, text, _ = run_hook(world, payload(world), capsys)
    (line,) = pointer_lines(text)
    assert f"2026-12-06-{ID8}.md" in line and "ffff0000" not in line


# ---- when capture is not called at all -----------------------------------------------------------------

def test_no_installed_capture_copy_means_no_call_and_no_pointer(world, capsys):
    (world.cap_home / "brain-capture.ps1").unlink()
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and stub.calls == [] and pointer_lines(text) == []


def test_no_powershell_means_no_call_and_no_pointer(world, capsys):
    world.monkeypatch.setattr(world.mod, "find_powershell", lambda: None)
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and stub.calls == [] and pointer_lines(text) == []


@pytest.mark.parametrize("flag", ["BRAIN_CAPTURE_CHILD", "MERIDIAN_MEM_CAPTURE_CHILD"])
def test_the_capture_child_flag_stops_the_call(world, capsys, flag):
    world.monkeypatch.setenv(flag, "1")
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and stub.calls == [] and pointer_lines(text) == []


def test_no_vault_configured_means_no_call_and_no_pointer(world, capsys):
    world.monkeypatch.delenv("MERIDIAN_MEM_VAULT_PATH")
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world), capsys)
    assert rc == 0 and stub.calls == [] and pointer_lines(text) == []


@pytest.mark.parametrize("path", [None, "", 7, "NO-SUCH-FILE"])
def test_a_missing_or_absent_transcript_means_no_call(world, capsys, path):
    stub = install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    data = payload(world)
    if path is None:
        del data["transcript_path"]
    else:
        data["transcript_path"] = str(world.tmp / path) if path == "NO-SUCH-FILE" else path
    rc, text, _ = run_hook(world, data, capsys)
    assert rc == 0 and stub.calls == [] and pointer_lines(text) == []


# ---- failures are swallowed ---------------------------------------------------------------------------------

def test_a_raising_capture_is_logged_in_one_line_and_swallowed(world, capsys):
    def boom():
        raise RuntimeError("capture blew up\nwith a second line")

    install(world, Capture(boom))
    rc, text, err = run_hook(world, payload(world), capsys)
    assert rc == 0 and pointer_lines(text) == []
    assert len(err.strip().splitlines()) == 1 and "capture blew up" in err
    assert text.startswith("**Skill root**: ")


def test_a_slow_capture_returns_within_the_limit(world, capsys):
    # The limit is 20 s; the stub sleeps 30 s and ignores the allowance it is given.
    assert world.mod.CAPTURE_LIMIT_S == 20
    install(world, Capture(lambda: time.sleep(30) or "episode-written"))
    started = time.monotonic()
    rc, text, err = run_hook(world, payload(world), capsys)
    took = time.monotonic() - started
    assert rc == 0 and pointer_lines(text) == []
    assert 19 <= took <= 21
    assert len(err.strip().splitlines()) == 1


def test_a_failing_capture_never_changes_the_rest_of_the_block(world, capsys):
    data = payload(world, cwd=str(world.vault))
    (world.vault / "_CLAUDE.md").write_text("# Rules\n\nBe agent-first.\n", encoding="utf-8")
    install(world, Capture(lambda: (_ for _ in ()).throw(OSError("nope"))))
    _, text, _ = run_hook(world, data, capsys)
    assert text == world.mod.render(world.mod.apply_cap(world.mod.gather(data)))


# ---- the cap -------------------------------------------------------------------------------------------------

def test_the_pointer_survives_the_9500_byte_cap(world, capsys):
    manual = "".join(f"rule line number {i} of the vault manual\n" for i in range(600))
    (world.vault / "_CLAUDE.md").write_text(manual, encoding="utf-8")
    for i in range(40):
        room = world.vault / f"Room{i:02d}"
        room.mkdir()
        (room / f"Room{i:02d}.md").write_text(
            f"---\nabstract: Room {i:02d} keeps notes about topic number {i:02d}\n---\n", encoding="utf-8")
    install(world, Capture(writes(world.vault, f"2026-12-06-{ID8}.md")))
    rc, text, _ = run_hook(world, payload(world, cwd=str(world.vault)), capsys)
    assert rc == 0
    assert len(text.encode("utf-8")) <= CAP
    assert len(pointer_lines(text)) == 1
    assert "rule line number 599" not in text  # the manual was cut, not the pointer


# ---- only the Episode step's run record counts --------------------------------------------------------------

def _record(step=None, outcome="written", episode=None, trigger="compact", session=SID):
    rec = {"ts": "2026-12-08T10:00:00.0000000+00:00", "session": session, "trigger": trigger, "outcome": outcome}
    if episode is not None:
        rec["episode"] = episode
    if step is not None:
        rec["step"] = step
    return json.dumps(rec)


def _log(tmp_path, *rows) -> Path:
    log = tmp_path / "runs.jsonl"
    log.write_text("".join(row + "\n" for row in rows), encoding="utf-8")
    return log


@pytest.mark.parametrize("extract", ["failed:exit-1", "skipped:locked", "failed:timeout", "nothing", "written"])
def test_an_extract_record_never_hides_a_written_episode(world, tmp_path, extract):
    log = _log(tmp_path, _record(outcome="written", episode="written"), _record(step="extract", outcome=extract))
    assert world.mod._outcome_since(log, 0, SID) == "written"


def test_an_extract_record_alone_is_not_an_episode_outcome(world, tmp_path):
    log = _log(tmp_path, _record(step="extract", outcome="written"))
    assert world.mod._outcome_since(log, 0, SID) == ""


def test_the_newest_capture_record_wins_over_an_older_one(world, tmp_path):
    log = _log(tmp_path, _record(outcome="skipped:locked"), _record(outcome="written", episode="written"),
               _record(step="extract", outcome="failed:exit-1"))
    assert world.mod._outcome_since(log, 0, SID) == "written"


def test_a_skipped_episode_stays_skipped_beside_a_good_extract(world, tmp_path):
    log = _log(tmp_path, _record(outcome="nothing", episode="skipped:excluded"), _record(step="extract", outcome="written"))
    assert world.mod._outcome_since(log, 0, SID) == "skipped:excluded"


def _fake_capture(world, body: str):
    """Replace the installed capture copy with a PowerShell script that takes capture's parameters."""
    head = "param([string]$Worker, [string]$Trigger, [string]$Vault)\n$sid = [IO.Path]::GetFileNameWithoutExtension($Worker)\n"
    (world.cap_home / "brain-capture.ps1").write_text(head + body, encoding="utf-8")


@needs_powershell
def test_the_pointer_is_given_when_a_failed_extract_follows_the_written_episode(world, capsys):
    world.monkeypatch.setattr(world.mod, "find_powershell", _real_powershell)
    _fake_capture(world, r"""
$ep = Join-Path $Vault 'Sources\Episodes'
Set-Content -LiteralPath (Join-Path $ep ('2026-12-06-' + $sid.Substring(0, 8) + '.md')) -Value 'episode'
$log = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
Add-Content -LiteralPath $log -Value ('{"session":"' + $sid + '","trigger":"compact","outcome":"written","episode":"written"}')
Add-Content -LiteralPath $log -Value ('{"session":"' + $sid + '","trigger":"compact","outcome":"failed:exit-1","step":"extract"}')
""")
    rc, text, err = run_hook(world, payload(world), capsys)
    assert rc == 0 and err == ""
    assert len(pointer_lines(text)) == 1


# ---- the time limit kills the whole capture, and leaves no lock ---------------------------------------------------

def _alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out.split()


def _wait_dead(*pids: int, within: float = 10.0) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        if not any(_alive(p) for p in pids):
            return True
        time.sleep(0.25)
    return False


SLOW_CAPTURE = r"""
$home_ = $env:MERIDIAN_MEM_CAPTURE_HOME
$locks = Join-Path $home_ 'locks'
New-Item -ItemType Directory -Force -Path $locks | Out-Null
if (-not $env:KEEP_OLD_LOCK) { New-Item -ItemType File -Force -Path (Join-Path $locks ($sid + '.lock')) | Out-Null }
$kid = Start-Process powershell -ArgumentList '-NoProfile', '-Command', 'Start-Sleep -Seconds 120' -PassThru -WindowStyle Hidden
Set-Content -LiteralPath (Join-Path $home_ 'self.pid') -Value $PID
Set-Content -LiteralPath (Join-Path $home_ 'child.pid') -Value $kid.Id
Start-Sleep -Seconds 120
"""


def _slow_hook(world, capsys, limit: float):
    world.monkeypatch.setattr(world.mod, "find_powershell", _real_powershell)
    world.monkeypatch.setattr(world.mod, "CAPTURE_LIMIT_S", limit)
    _fake_capture(world, SLOW_CAPTURE)
    started = time.monotonic()
    rc, text, err = run_hook(world, payload(world), capsys)
    return rc, text, err, time.monotonic() - started


@needs_powershell
def test_a_capture_past_the_limit_is_killed_with_its_children_and_its_lock_is_released(world, capsys):
    rc, text, err, took = _slow_hook(world, capsys, limit=8.0)
    assert rc == 0 and pointer_lines(text) == []
    assert took <= 8.5
    assert len(err.strip().splitlines()) == 1
    pids = [int((world.cap_home / name).read_text().strip()) for name in ("self.pid", "child.pid")]
    assert _wait_dead(*pids), "a PowerShell process outlived the hook"
    assert not (world.cap_home / "locks" / f"{SID}.lock").exists()


@needs_powershell
def test_a_lock_that_was_already_there_is_left_alone_when_the_capture_is_killed(world, capsys):
    locks = world.cap_home / "locks"
    locks.mkdir()
    old = locks / f"{SID}.lock"
    old.write_text("", encoding="utf-8")
    hour_ago = time.time() - 3600
    os.utime(old, (hour_ago, hour_ago))
    world.monkeypatch.setenv("KEEP_OLD_LOCK", "1")
    rc, text, err, took = _slow_hook(world, capsys, limit=8.0)
    assert rc == 0 and pointer_lines(text) == []
    pids = [int((world.cap_home / name).read_text().strip()) for name in ("self.pid", "child.pid")]
    assert _wait_dead(*pids)
    assert old.exists()


@needs_powershell
def test_a_lock_made_after_the_capture_logged_its_run_is_left_alone_when_it_is_killed(world, capsys):
    # The capture finished its locked region (it logs after releasing its lock), then hangs in the
    # due check. Any lock now belongs to another worker.
    world.monkeypatch.setattr(world.mod, "find_powershell", _real_powershell)
    world.monkeypatch.setattr(world.mod, "CAPTURE_LIMIT_S", 8.0)
    _fake_capture(world, r"""
$home_ = $env:MERIDIAN_MEM_CAPTURE_HOME
Add-Content -LiteralPath (Join-Path $home_ 'runs.jsonl') -Value ('{"session":"' + $sid + '","trigger":"compact","outcome":"skipped:empty"}')
$locks = Join-Path $home_ 'locks'
New-Item -ItemType Directory -Force -Path $locks | Out-Null
New-Item -ItemType File -Force -Path (Join-Path $locks ($sid + '.lock')) | Out-Null
Set-Content -LiteralPath (Join-Path $home_ 'self.pid') -Value $PID
Start-Sleep -Seconds 120
""")
    rc, text, err = run_hook(world, payload(world), capsys)
    assert rc == 0 and pointer_lines(text) == []
    assert _wait_dead(int((world.cap_home / "self.pid").read_text().strip()))
    assert (world.cap_home / "locks" / f"{SID}.lock").exists()


# ---- the real capture script, in a sandbox -------------------------------------------------------------------

def _session_lines(session_id: str, first: str = "we decided the nightly runs at 03:30", turns: int = 3) -> str:
    """A CLI session of `turns` user turns, in Claude Code's compact JSON spelling."""
    rows = []
    for n in range(turns):
        text = first if n == 0 else f"and then step {n} of the nightly plan"
        rows.append({"type": "user", "entrypoint": "cli", "sessionId": session_id,
                     "cwd": "C:\\Work\\Proj", "timestamp": f"2026-12-06T09:{n:02d}:00.000Z", "message": {"role": "user", "content": text}})
        rows.append({"type": "assistant", "entrypoint": "cli", "sessionId": session_id,
                     "timestamp": f"2026-12-06T09:{n:02d}:05.000Z",
                     "message": {"role": "assistant", "content": [{"type": "text", "text": f"Noted {n}."}]}})
    return "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)


class Sandbox:
    """A real capture home (the installed copy), vault, projects folder and a counting claude shim."""

    def __init__(self, tmp: Path):
        self.root = tmp
        self.home = tmp / "cap home"
        self.vault = tmp / "vault"
        self.profile = tmp / "profile"
        self.projects = tmp / "projects" / "C--proj"
        self.calls = tmp / "claude-calls.txt"
        for folder in (self.home, self.vault / "Sources" / "inbox", self.projects,
                       self.profile / "AppData" / "Local" / "Microsoft" / "Windows" / "PowerShell"):
            folder.mkdir(parents=True)
        shutil.copy(CAPTURE_DIR / "brain-capture.ps1", self.home / "brain-capture.ps1")
        shutil.copy(CAPTURE_DIR / "prompt.md", self.home / "prompt.md")
        shutil.copy(REPO / "windows" / "layout.ps1", self.home / "layout.ps1")
        shim = tmp / "claude-shim.cmd"
        shim.write_text(f'@echo off\r\necho call>>"{self.calls}"\r\necho NOTHING\r\n', encoding="utf-8")
        self.shim = shim
        self.transcript = self.projects / f"{SID}.jsonl"
        self.transcript.write_text(_session_lines(SID), encoding="utf-8")

    def env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(SETTING_FAMILIES)}
        env.update({
            "USERPROFILE": str(self.profile), "HOME": str(self.profile),
            "MERIDIAN_MEM_ENV_FILE": str(self.root / "missing" / ".env"),
            "MERIDIAN_MEM_VAULT_PATH": str(self.vault),
            "MERIDIAN_MEM_CAPTURE_HOME": str(self.home),
            "MERIDIAN_MEM_CAPTURE_PROJECTS": str(self.root / "projects"),
            "MERIDIAN_MEM_CAPTURE_CLAUDE": str(self.shim),
            "MERIDIAN_MEM_PASS_SPAWN_LOG": str(self.root / "pass-spawn.log"),
            "MERIDIAN_MEM_CAPTURE_SPAWN_LOG": str(self.root / "spawn.log"),
        })
        return env

    def has_extract(self) -> bool:
        """True for a capture copy that has the extract step (and its model call)."""
        text = (self.home / "brain-capture.ps1").read_text(encoding="utf-8", errors="replace")
        return "function Invoke-Extract" in text

    def model_calls(self) -> int:
        return len(self.calls.read_text().splitlines()) if self.calls.exists() else 0

    def run_hook(self, monkeypatch, capsys, source="compact") -> tuple[int, str, str]:
        for key in [k for k in os.environ if k.upper().startswith(SETTING_FAMILIES)]:
            monkeypatch.delenv(key)
        for key, value in self.env().items():
            monkeypatch.setenv(key, value)
        mod = _load()
        data = {"session_id": SID, "transcript_path": str(self.transcript),
                "cwd": str(self.root), "source": source}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
        rc = mod.main()
        got = capsys.readouterr()
        out = json.loads(got.out)["hookSpecificOutput"]["additionalContext"]
        return rc, out, got.err

    def episodes(self) -> list[Path]:
        folder = self.vault / "Sources" / "Episodes"
        return sorted(folder.glob("*.md")) if folder.is_dir() else []


@pytest.fixture
def sandbox(tmp_path):
    return Sandbox(tmp_path)


@needs_powershell
@pytest.mark.parametrize("turns", [1, 3])
def test_real_capture_writes_the_episode_with_no_model_call_and_the_pointer_resolves(sandbox, monkeypatch, capsys, turns):
    sandbox.transcript.write_text(_session_lines(SID, turns=turns), encoding="utf-8")
    rc, text, err = sandbox.run_hook(monkeypatch, capsys)
    if sandbox.model_calls() and not sandbox.has_extract():
        # Only a capture copy from before the split (no Invoke-Extract) may skip. With it in, a model
        # call on -Trigger compact is a failure of the R1 guard, so this test then fails, never skips.
        pytest.skip("this capture copy predates Invoke-Extract: its -Worker path makes the summary call "
                    "itself. With Invoke-Extract in, this test must pass")
    assert rc == 0, err
    found = sandbox.episodes()
    assert len(found) == 1 and found[0].name.endswith(f"-{ID8}.md")
    (line,) = pointer_lines(text)
    target = line.split("[[", 1)[1].split("]]", 1)[0]
    assert (sandbox.vault / target).resolve() == found[0].resolve()
    assert "03:30" not in line
    assert sandbox.model_calls() == 0, "-Trigger compact made a model call: the extract must be skipped on compact"


def _excluded_by_session_rule(sandbox: Sandbox):
    (sandbox.home / "session-exclude-patterns.txt").write_text("first:^Acme task card:\n", encoding="utf-8")
    sandbox.transcript.write_text(
        _session_lines(SID, "Acme task card: do the task."), encoding="utf-8")


def _excluded_by_capture_exclude(sandbox: Sandbox):
    (sandbox.home / "capture-exclude.txt").write_text("C:\\Work\\Proj\n", encoding="utf-8")


def _excluded_by_episode_exclude(sandbox: Sandbox):
    (sandbox.home / "episode-exclude.txt").write_text(ID8 + "\n", encoding="utf-8")


EXCLUSIONS = {
    "worker session": _excluded_by_session_rule,
    "capture-exclude": _excluded_by_capture_exclude,
    "episode-exclude": _excluded_by_episode_exclude,
}


@needs_powershell
@pytest.mark.parametrize("how", sorted(EXCLUSIONS))
def test_real_capture_gives_an_excluded_session_no_write_and_no_pointer(sandbox, monkeypatch, capsys, how):
    EXCLUSIONS[how](sandbox)
    rc, text, _ = sandbox.run_hook(monkeypatch, capsys)
    assert rc == 0
    assert sandbox.episodes() == [] and pointer_lines(text) == []
    if how != "episode-exclude" or sandbox.has_extract():
        # Whole-session exclusions stop capture before any model call. episode-exclude bars only the
        # Episode: before the split the summary pass of that session still runs.
        assert sandbox.model_calls() == 0


@needs_powershell
def test_real_capture_gives_a_session_no_write_and_no_pointer_while_the_migration_lock_is_held(sandbox, monkeypatch, capsys):
    ps = shutil.which("powershell")
    holder = subprocess.Popen(
        [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
         ". '" + str(sandbox.home / "brain-capture.ps1") + "' -Lib; "
         "$m = New-Object Threading.Mutex($false, (Get-MigrationLockName $env:MERIDIAN_MEM_VAULT_PATH)); "
         "$null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 60"],
        env=sandbox.env(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        rc, text, _ = sandbox.run_hook(monkeypatch, capsys)
    finally:
        holder.kill()
        holder.wait()
    assert rc == 0
    assert sandbox.episodes() == [] and pointer_lines(text) == []
    assert sandbox.model_calls() == 0
    records = [json.loads(x) for x in (sandbox.home / "runs.jsonl").read_text().splitlines()]
    assert records and records[-1]["outcome"] == "skipped:migration-lock"
    assert records[-1]["trigger"] == "compact"
