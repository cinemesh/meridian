"""The recall hook skips Acme worker sessions and keeps the coordinator and ordinary sessions.

By the user's session rules (the invented example fixture here), no longer by built-in text."""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROMPT = "what should cleanupPeriodDays be set to"


def _note(vault, rel, body):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: concept\n---\n\n{body}\n", encoding="utf-8")


def _vault(tmp_path):
    v = tmp_path / "v"
    v.mkdir()
    _note(v, "Knowledge/Retention.md", "Set cleanupperioddays to 365 to keep old claude sessions.")
    return v


def _transcript(tmp_path, lines):
    t = tmp_path / "t.jsonl"
    t.write_text("\n".join(json.dumps(x, separators=(",", ":")) for x in lines) + "\n", encoding="utf-8")
    return str(t)


def _user(text, **kw):
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


RULES = REPO / "windows" / "capture" / "tests" / "fixtures" / "session-exclude-patterns.txt"


def _run(vault, transcript=None, prompt=PROMPT):
    home = vault.parent / "caphome"
    home.mkdir(exist_ok=True)
    (home / "session-exclude-patterns.txt").write_bytes(RULES.read_bytes())
    env = dict(os.environ, MERIDIAN_MEM_VAULT_PATH=str(vault), MERIDIAN_MEM_RECALL_ENABLED="1", MERIDIAN_MEM_CAPTURE_HOME=str(home))
    payload = {"prompt": prompt}
    if transcript:
        payload["transcript_path"] = transcript
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps(payload), env=env, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def test_ordinary_session_still_gets_recall(tmp_path):
    v = _vault(tmp_path)
    t = _transcript(tmp_path, [_user("hello there, working on retention")])
    assert "Knowledge/Retention.md" in _run(v, t)


def test_no_transcript_path_still_gets_recall(tmp_path):
    assert "Knowledge/Retention.md" in _run(_vault(tmp_path))


def test_brief_led_worker_session_is_skipped(tmp_path):
    v = _vault(tmp_path)
    t = _transcript(tmp_path, [_user("<system-reminder>x</system-reminder>"),
                               _user("Acme task card: build the parser and report back.")])
    assert _run(v, t) == ""


def test_worker_agent_setting_is_skipped(tmp_path):
    v = _vault(tmp_path)
    t = _transcript(tmp_path, [{"type": "agent-setting", "agentSetting": "acme-orchestrator:worker-1"},
                               _user("review the thing")])
    assert _run(v, t) == ""


def test_coordinator_keeps_recall(tmp_path):
    v = _vault(tmp_path)
    t = _transcript(tmp_path, [{"type": "agent-setting", "agentSetting": "acme-orchestrator:coordinator"},
                               _user("what is the state of the ledger")])
    assert "Knowledge/Retention.md" in _run(v, t)


def test_acme_phrase_after_first_real_turn_keeps_recall(tmp_path):
    v = _vault(tmp_path)
    t = _transcript(tmp_path, [_user("start on the lock tests"),
                               _user("Acme task card: quoted")])
    assert "Knowledge/Retention.md" in _run(v, t)


def test_acme_brief_as_the_prompt_is_skipped(tmp_path):
    v = _vault(tmp_path)
    assert _run(v, None, "[acme job 12] " + PROMPT) == ""


def test_unreadable_transcript_fails_open_to_recall(tmp_path):
    assert "Knowledge/Retention.md" in _run(_vault(tmp_path), str(tmp_path / "missing.jsonl"))
