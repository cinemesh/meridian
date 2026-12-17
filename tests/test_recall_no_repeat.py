"""Recall does not repeat itself within a session, and stays silent when it should.

A note injected in a session sits out that session's next 5 prompts that reach search, then may come
back. The ledger is one JSON file per session_id (from stdin) under .claude-runs/recall-seen/. No
session_id, or a ledger that cannot be read, means no filter. Prompts that never reach search ("ok",
"/help") do not move the window.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "hooks" / "obsidian-recall.py"

FACT = "Tarnwick backups run at 02:15 from the north rack."


def _note(vault: Path, rel: str, body: str, kind: str = "concept", extra: str = "") -> None:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ntype: {kind}\ndate: 2026-11-20\n{extra}---\n\n{body}\n", encoding="utf-8")


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = tmp_path / "vault"
    for i in range(8):
        _note(v, f"Knowledge/Filler {i}.md", f"weekly item {i}: meetings, reviews and planning")
    _note(v, "Knowledge/Tarnwick.md", FACT)
    return v


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    d = tmp_path / "work" / "plainproject"
    d.mkdir(parents=True)
    return d


def _env(vault: Path, tmp_path: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_", "BRAIN_"))}
    env.update({
        "MERIDIAN_MEM_ENV_FILE": str(tmp_path / "missing" / ".env"),
        "MERIDIAN_MEM_VAULT_PATH": str(vault),
        "MERIDIAN_MEM_RECALL_ENABLED": "1",
        "MERIDIAN_MEM_INDEX": "1",
        "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"),
        "MERIDIAN_MEM_EMBED": "0",
        "MERIDIAN_MEM_CAPTURE_HOME": str(tmp_path / "capture-home"),
        "PYTHONIOENCODING": "utf-8",
    })
    env.update(extra)
    return env


def _run(env: dict, prompt: str, cwd: Path, session_id=None, stdin: str | None = None):
    payload = {"prompt": prompt, "transcript_path": "", "cwd": str(cwd)}
    if session_id is not None:
        payload["session_id"] = session_id
    proc = subprocess.run([sys.executable, str(HOOK)], input=stdin if stdin is not None else json.dumps(payload),
                          env=env, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"] if proc.stdout.strip() else ""


def _last_log(vault: Path) -> dict:
    logs = sorted((vault / ".claude-runs").glob("recall-*.jsonl"))
    return json.loads(logs[-1].read_text(encoding="utf-8").splitlines()[-1])


PROMPT = "when do the tarnwick backups run"


def test_a_note_sits_out_the_next_five_search_prompts(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    seen = ["02:15" in _run(env, PROMPT, workdir, "sess-one") for _ in range(7)]
    assert seen == [True, False, False, False, False, False, True]


def test_the_only_candidate_given_two_prompts_ago_abstains_with_reason_repeat(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    assert "02:15" in _run(env, PROMPT, workdir, "sess-r")
    assert _run(env, PROMPT, workdir, "sess-r") == ""
    assert _run(env, PROMPT, workdir, "sess-r") == ""
    assert _last_log(vault)["reason"] == "repeat"
    assert _last_log(vault)["abstained"] is True


def test_two_sessions_alternating_each_get_the_note_first(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    got = [(sid, "02:15" in _run(env, PROMPT, workdir, sid)) for _ in range(3) for sid in ("sess-a", "sess-b")]
    assert got == [("sess-a", True), ("sess-b", True), ("sess-a", False), ("sess-b", False),
                   ("sess-a", False), ("sess-b", False)]


def test_no_session_id_means_no_filter(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    assert all("02:15" in _run(env, PROMPT, workdir) for _ in range(4))
    assert all("02:15" in _run(env, PROMPT, workdir, session_id="") for _ in range(2))


@pytest.mark.parametrize("junk", [b"not json", b"[1,2]", b'{"turn": "x", "seen": {}}', b"\xff\xfe\x00",
                                  b'{"turn": 3, "seen": {"Knowledge/Tarnwick.md": "x"}}'])
def test_a_junk_ledger_means_no_filter(vault, tmp_path, workdir, junk):
    folder = vault / ".claude-runs" / "recall-seen"
    folder.mkdir(parents=True)
    (folder / "sess-junk.json").write_bytes(junk)
    env = _env(vault, tmp_path)
    assert all("02:15" in _run(env, PROMPT, workdir, "sess-junk") for _ in range(3))


def test_a_ledger_nested_too_deep_to_parse_means_no_filter(vault, tmp_path, workdir):
    folder = vault / ".claude-runs" / "recall-seen"
    folder.mkdir(parents=True)
    (folder / "sess-deep.json").write_bytes(b"[" * 200000)
    env = _env(vault, tmp_path)
    assert all("02:15" in _run(env, PROMPT, workdir, "sess-deep") for _ in range(3))


def _hook():
    spec = importlib.util.spec_from_file_location("recall_no_repeat_hook", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_save_that_cannot_replace_leaves_no_temp_file(tmp_path, monkeypatch):
    hook = _hook()
    ledger_file = tmp_path / "recall-seen" / "sess.json"

    def refuse(self, target):
        raise PermissionError("held open by another hook")

    monkeypatch.setattr(hook.Path, "replace", refuse)
    hook.SeenLedger(ledger_file, 1, {"Knowledge/Tarnwick.md": 1}).save()
    assert list(ledger_file.parent.iterdir()) == []


def test_the_next_note_wins_when_the_best_one_sits_out(vault, tmp_path, workdir):
    _note(vault, "Knowledge/Tarnwick restore.md", "Tarnwick backups restore from the south rack in 40 minutes.")
    env = _env(vault, tmp_path, MERIDIAN_MEM_RECALL_MAX_NOTES="1")
    first = _run(env, PROMPT, workdir, "sess-next")
    second = _run(env, PROMPT, workdir, "sess-next")
    assert first and second and first != second
    picked = {"Tarnwick.md" in first, "Tarnwick restore.md" in first}
    assert picked == {True, False}


def test_prompts_that_never_reach_search_do_not_move_the_window(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    assert "02:15" in _run(env, PROMPT, workdir, "sess-w")
    for _ in range(6):
        assert _run(env, "ok", workdir, "sess-w") == ""
        assert _run(env, "/help", workdir, "sess-w") == ""
    assert _run(env, PROMPT, workdir, "sess-w") == ""


def test_old_ledgers_are_pruned_after_seven_days(vault, tmp_path, workdir):
    folder = vault / ".claude-runs" / "recall-seen"
    folder.mkdir(parents=True)
    old, fresh = folder / "sess-old.json", folder / "sess-fresh.json"
    for path in (old, fresh):
        path.write_text('{"v": 1, "turn": 1, "seen": {}}', encoding="utf-8")
    eight_days = time.time() - 8 * 86400
    os.utime(old, (eight_days, eight_days))
    _run(_env(vault, tmp_path), PROMPT, workdir, "sess-now")
    assert not old.exists() and fresh.exists() and (folder / "sess-now.json").exists()


def test_an_unsafe_session_id_stays_inside_the_ledger_folder(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    assert "02:15" in _run(env, PROMPT, workdir, "../../escape")
    assert _run(env, PROMPT, workdir, "../../escape") == ""
    files = list((vault / ".claude-runs" / "recall-seen").iterdir())
    assert len(files) == 1 and ".." not in files[0].name
    assert not (tmp_path / "escape.json").exists()


# ---- silence -----------------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["junk", "off", "short", "slash"])
def test_silent_cases_print_nothing_and_exit_0(vault, tmp_path, workdir, case):
    env = _env(vault, tmp_path)
    if case == "off":
        env["MERIDIAN_MEM_RECALL_ENABLED"] = "0"
    stdin = "{not json" if case == "junk" else None
    prompt = {"short": "ok", "slash": "/help"}.get(case, PROMPT)
    assert _run(env, prompt, workdir, "sess-silent", stdin=stdin) == ""


def test_a_prompt_that_is_not_text_is_silent(vault, tmp_path, workdir):
    stdin = json.dumps({"prompt": [PROMPT], "transcript_path": "", "cwd": str(workdir)})
    assert _run(_env(vault, tmp_path), PROMPT, workdir, stdin=stdin) == ""


def test_the_switch_is_read_under_its_meridian_name_too(vault, tmp_path, workdir):
    env = _env(vault, tmp_path)
    env.pop("MERIDIAN_MEM_RECALL_ENABLED")
    env["MERIDIAN_MEM_RECALL_ENABLED"] = "1"
    assert "02:15" in _run(env, PROMPT, workdir)


def test_a_search_that_raises_prints_nothing_and_exits_0(vault, tmp_path, workdir):
    driver = (
        "import importlib.util, io, json, sys\n"
        "spec = importlib.util.spec_from_file_location('recall_raises', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "class Boom:\n"
        "    def search(self, *a, **k):\n"
        "        raise RuntimeError('index locked')\n"
        "mod._engine = lambda: Boom()\n"
        "sys.stdin = io.StringIO(json.dumps({'prompt': sys.argv[2], 'session_id': 's', 'cwd': '.'}))\n"
        "mod._run_as_hook()\n"
    )
    proc = subprocess.run([sys.executable, "-c", driver, str(HOOK), PROMPT], env=_env(vault, tmp_path),
                          cwd=str(workdir), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0 and proc.stdout == ""


def test_a_tiny_deadline_prints_nothing_and_logs_deadline(vault, tmp_path, workdir):
    env = _env(vault, tmp_path, MERIDIAN_MEM_RECALL_DEADLINE_S="0.01")
    assert _run(env, PROMPT, workdir, "sess-deadline") == ""
    assert _last_log(vault)["reason"] == "deadline"


# ---- the 50-prompt fixture -----------------------------------------------------------------------------------


def test_fifty_prompts_stay_within_800_chars_and_three_episode_sources(tmp_path, workdir):
    vault = tmp_path / "vault50"
    topics = [f"topic{i:02d}" for i in range(25)]
    for i, topic in enumerate(topics):
        _note(vault, f"Knowledge/{topic}.md", "\n".join(
            f"- The {topic} service uses port {7000 + i * 10 + k} and owner team {k} decided this rule."
            for k in range(12)))
        day = dt.date(2026, 11, 1) + dt.timedelta(days=i % 20)
        ep = vault / "Sources" / "Episodes" / f"{day}-{i:04d}abcd.md"
        ep.parent.mkdir(parents=True, exist_ok=True)
        ep.write_text(
            f'---\ntype: episode\ndate: {day}\nsession: "{i:04d}abcd-0000"\ncwd: "C:/work/x"\n---\n\n'
            + "\n".join(f"User: the {topic} service port is {7000 + i * 10} since build {k}." for k in range(6)),
            encoding="utf-8")
    env = _env(vault, tmp_path)
    for n in range(50):
        topic = topics[n % 25]
        text = _run(env, f"which port does the {topic} service use and who decided", workdir, "sess-50")
        assert len(text) <= 800
        heads = [line for line in text.splitlines() if line.startswith("- [[")]
        assert len([h for h in heads if "Episodes/" in h]) <= 3
