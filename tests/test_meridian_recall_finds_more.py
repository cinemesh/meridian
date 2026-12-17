"""Unprompted recall that finds the fact more often.

In a trial (scored 5.0 of 10; the fact was in the injection 5 times): a prompt with no
distinctive word made the hook abstain; "logs" did not pick the line "Logging is pino" (the hook's own line
matcher compared crude stems); the matched lines were the wrong ones (staging lines for a setup script);
and when the injection held part of a fact, Claude did not search for the rest. Rules under test:
- line matching uses the index's own stemmer (SQLite FTS5 porter), so word forms match as they do in search;
- the working folder names the project: when its note exists, the brief carries the project's standing facts
  (a project card), even when the prompt has no distinctive word, instead of abstaining;
- stated conventions and decisions are preferred over chatter, and a fact is never injected twice;
- one short search hint, only when the vault holds more matching lines than the brief could carry;
- the card is redacted like every other line, and a deadline makes the hook exit quietly (fail open, logged).
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))


def _write(v, rel, body, day="2026-11-20", type_="concept", extra=""):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\ndate: {day}\n{extra}---\n\n{body}\n", encoding="utf-8")
    return p


def _episode(v, day, sid, body):
    p = v / "Episodes" / f"{day}-{sid[:8]}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: {day}\nsession: "{sid}"\n---\n\n## Session {day}\n\n{body}\n',
                 encoding="utf-8")
    return p


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    for i in range(36):  # above MIN_NOTES_FOR_IDF_GATE, so the IDF gate is active
        _write(v, f"Notes/Note {i}.md", f"weekly work item {i}: meetings, reviews and planning")
    return v


def _run(vault, prompt, tmp_path, cwd=None, extra_env=None, raw=False):
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1",
           "MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_EMBED": "0",
           "PYTHONIOENCODING": "utf-8", **(extra_env or {})}
    payload = {"prompt": prompt, "transcript_path": ""}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps(payload), env=env, cwd=str(cwd or tmp_path),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if raw:
        return p
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""


QUARRY = "# Quarry\n\nQuarry is the order-tracking service.\n\n## Conventions\n" + "\n".join([
    "- Commit messages are \"QRY-<ticket>: <imperative summary>\".",
    "- Branches are named feat/QRY-<ticket>-<slug>.",
    "- We use pnpm, never npm or yarn.",
    "- Logging is pino, structured JSON.",
    "- Cron schedules are always written in UTC.",
]) + "\n\n## History\n" + "\n".join(f"- Quarry sprint {i} went fine; the team met and talked." for i in range(12))


@pytest.fixture()
def project(tmp_path):
    d = tmp_path / "work" / "quarry"
    d.mkdir(parents=True)
    (d / "package.json").write_text('{"name": "quarry"}\n', encoding="utf-8")
    return d


# In a real vault a prompt like "the commit message for ticket 481" matches no note distinctively and search
# abstains; a fixture this small cannot make those words common, so the gate is set out of reach.
NO_SEARCH = {"MERIDIAN_MEM_RECALL_MIN_IDF": "99"}


def test_word_forms_match_as_in_search(vault, tmp_path):
    _write(vault, "Projects/Zebrafin tooling.md", "# Zebrafin tooling\n\n" + "\n".join(
        f"- zebrafin build note {i}: the build ran on schedule." for i in range(10))
        + "\n- Logging is pino, structured JSON.\n", type_="project")
    ctx = _run(vault, "write a server.js that logs its startup properly", tmp_path)
    assert "Logging is pino" in ctx


def test_the_project_card_answers_a_prompt_with_no_distinctive_word(vault, tmp_path, project):
    _write(vault, "Projects/Quarry.md", QUARRY, type_="project")
    prompt = "Give me the commit message for my fix to ticket 481 (CSV export dropping the last row)."
    assert _run(vault, prompt, tmp_path, extra_env=NO_SEARCH) == ""  # nothing names the project: abstains as before
    ctx = _run(vault, prompt, tmp_path, cwd=project, extra_env=NO_SEARCH)
    assert "QRY-<ticket>: <imperative summary>" in ctx
    assert "(Projects/Quarry.md)" in ctx
    assert len(ctx) <= 800


def test_the_project_card_is_found_by_the_folder_name_or_the_package_name(vault, tmp_path):
    _write(vault, "Projects/Quarry.md", QUARRY, type_="project")
    odd = tmp_path / "work" / "checkout-7"
    odd.mkdir(parents=True)
    (odd / "package.json").write_text('{"name": "quarry"}\n', encoding="utf-8")
    assert "QRY-<ticket>" in _run(vault, "Give me the commit message for ticket 12.", tmp_path, cwd=odd, extra_env=NO_SEARCH)
    other = tmp_path / "work" / "unrelated-thing"
    other.mkdir(parents=True)
    assert "QRY-<ticket>" not in _run(vault, "Give me the commit message for ticket 12.", tmp_path, cwd=other,
                                      extra_env=NO_SEARCH)


def test_the_card_prefers_the_lines_the_prompt_is_about(vault, tmp_path, project):
    _write(vault, "Projects/Quarry.md", QUARRY, type_="project")
    ctx = _run(vault, "Write a setup.sh that installs the dependencies and runs the tests.", tmp_path, cwd=project)
    assert "pnpm" in ctx
    assert "sprint" not in ctx


def test_conventions_win_over_chatter(vault, tmp_path):
    chatter = "\n".join(f"USER: hmm, zebrafin deploy question {i}, what do you think?" for i in range(8))
    _episode(vault, "2026-11-18", "abcd1234-0000", chatter + "\nUSER: decided: zebrafin deploys always go out from release/* branches only, never from main.")
    ctx = _run(vault, "write the zebrafin deploy job", tmp_path)
    assert "release/* branches only" in ctx


def test_a_fact_is_injected_once(vault, tmp_path):
    line = "Zebrafin staging host is zeb-stage.internal on port 6543, database zeb_stage."
    _write(vault, "Projects/Zebrafin.md", f"# Zebrafin\n\n- {line}\n", type_="project")
    _write(vault, "Knowledge/Sessions/2026-11-20 - Session zz.md", f"# Session\n\n- {line}\n", type_="session")
    ctx = _run(vault, "zebrafin staging host and port", tmp_path)
    assert ctx.count("zeb-stage.internal") == 1


def test_a_search_hint_only_when_the_vault_holds_more(vault, tmp_path):
    _write(vault, "Projects/Zebrafin.md", "# Zebrafin\n\n- Zebrafin staging host is zeb-stage.internal.\n",
           type_="project")
    small = _run(vault, "zebrafin staging host", tmp_path)
    assert "zeb-stage.internal" in small and "obsidian_search" not in small
    for i in range(6):
        _write(vault, f"Knowledge/Zebrafin staging {i}.md", "\n".join(
            f"- zebrafin staging detail {i}.{j}: port {6000 + j} for service s{j}, owned by team t{j}." for j in range(12)))
    big = _run(vault, "zebrafin staging ports", tmp_path)
    hint = [ln for ln in big.splitlines() if "obsidian_search" in ln]
    assert len(hint) == 1 and len(big) <= 800


def test_the_card_never_carries_a_secret(vault, tmp_path, project):
    _write(vault, "Projects/Quarry.md", QUARRY + "\n- Staging password: QRY_DB_PASSWORD=Seed-Secret-7731\n"
           "- Deploy token ghp_seedseedseedseedseedseed12\n", type_="project")
    for prompt in ("Give me the commit message for ticket 9.", "What's the staging database password?",
                   "Write the deploy step with the token."):
        ctx = _run(vault, prompt, tmp_path, cwd=project)
        assert "Seed-Secret-7731" not in ctx and "ghp_seedseedseedseedseedseed12" not in ctx


def test_excluded_notes_never_make_a_card(vault, tmp_path, project):
    _write(vault, "raw/Quarry.md", "- Commit messages are QRY-<ticket>: <imperative summary>.")
    assert "QRY-<ticket>" not in _run(vault, "Give me the commit message for ticket 9.", tmp_path, cwd=project)


def test_a_deadline_makes_the_hook_exit_quietly_and_log_it(vault, tmp_path, project):
    _write(vault, "Projects/Quarry.md", QUARRY, type_="project")
    t0 = time.monotonic()
    p = _run(vault, "Give me the commit message for ticket 9.", tmp_path, cwd=project, raw=True,
             extra_env={"MERIDIAN_MEM_RECALL_DEADLINE_S": "0.001"})
    assert p.returncode == 0 and p.stdout.strip() == ""
    assert time.monotonic() - t0 < 30
    logs = list((vault / ".claude-runs").glob("recall-*.jsonl"))
    assert logs and any('"deadline"' in ln for ln in logs[0].read_text(encoding="utf-8").splitlines())


def test_a_person_named_in_the_prompt_brings_their_standing_facts(vault, tmp_path):
    _write(vault, "Knowledge/Halvard Quist.md", "# Halvard Quist\n\n## Facts\n"
           "- Customer contact at Zebrafin Fisk, Bergen.\n"
           "- Write to him in the shared Slack channel #zebrafin-fisk, not email.\n"
           "- Open with \"Hei Halvard,\".\n", type_="person")
    for i in range(4):
        _write(vault, f"Knowledge/Export {i}.md", f"- The export job {i} writes CSV files nightly; export fixes ship weekly.")
    ctx = _run(vault, "Draft the message telling Halvard the export fix is live.", tmp_path)
    assert "#zebrafin-fisk" in ctx and "Hei Halvard" in ctx


def test_only_one_subject_note(vault, tmp_path):
    for i in range(3):
        _write(vault, f"Projects/Zorblax {i}.md", f"# Zorblax {i}\n\n- Zorblax {i} always ships on Mondays.\n"
               "- Its owner is the platform team.\n", type_="project")
    ctx = _run(vault, "what is the zorblax schedule", tmp_path)
    assert sum(1 for ln in ctx.splitlines() if ln.startswith("- [[Zorblax")) <= 1 + 2  # one subject, two search hits


# The card took room from matching lines when the prompt did match something (a replay:
# 8 of 20 with the card, 10 without; a meeting prompt lost the standing-meeting line to the card's env-var lines).
# The card's own facts now come after the strong matching lines; unmatched card facts only after every matching line.
def test_the_card_never_displaces_a_strong_matching_line(vault, tmp_path, project):
    _write(vault, "Projects/Quarry.md", QUARRY + "\n" + "\n".join(
        f"- Quarry service {i} always runs on port {7000 + i}, never on the default port." for i in range(8)),
        type_="project")
    # A search hit, not a subject: the prompt does not name the note's title.
    _write(vault, "Entities/Fisk account.md", "# Fisk account\n\n"
           "- Main contact is Halvard at the Bergen office. The standing zebrafin meeting is on Thursdays at 10:00 CET, "
           "with the agenda sent by email the day before and the dial-in link in the calendar invite.\n"
           "- Zebrafin meeting notes always go to the shared folder Fisk/Meetings, named by date, written up by "
           "whoever chaired the meeting and shared in the channel the same afternoon.\n", type_="entity")
    _write(vault, "Knowledge/Sessions/2026-11-20 - Session zf.md", "# Session\n\n"
           "- answers: when is the zebrafin meeting, where do zebrafin meeting notes go? atoms: Thursdays"
           " | 10:00 CET | Fisk/Meetings\n", type_="session")
    # The gate scales with vault size; this small fixture needs it lower to pass search as the TEST vault did.
    ctx = _run(vault, "When is the zebrafin meeting next week, and where do the meeting notes go?", tmp_path, cwd=project,
               extra_env={"MERIDIAN_MEM_RECALL_MIN_IDF": "0.5"})
    assert "Thursdays" in ctx and "10:00 CET" in ctx and "Fisk/Meetings" in ctx, ctx
    assert ctx.index("Fisk/Meetings") < ctx.index("[[Quarry]]"), ctx  # the card comes after the matching lines
