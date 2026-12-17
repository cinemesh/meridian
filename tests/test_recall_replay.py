"""The recall replay tool (scripts/eval/recall_replay.py).

collect reads the user turns of the kept sessions from transcripts, run replays them through the recall hook
against a vault copy, compare maps paths through the migration's manifest and checks the tolerances. The acceptance cases
run the real hook on the synthetic fixture vault in tests/fixtures/replay/: a prompt whose only answer is in an
Episode gets that Episode's line, and the same prompt replayed as-of, from the Episode's own session, does not.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "eval" / "recall_replay.py"
FIXTURE = REPO / "tests" / "fixtures" / "replay" / "vault"
EPISODE = "Sources/Episodes/2026-11-20-11111111.md"
S1 = "11111111-aaaa-4aaa-8aaa-000000000001"  # the Episode's own session
S2 = "22222222-bbbb-4bbb-8bbb-000000000002"  # a later session
S3 = "33333333-cccc-4ccc-8ccc-000000000003"  # excluded by a first: rule
QUESTION = "which zebrafish codename quartzlight did we choose"
FACT = "codename quartzlight was chosen"


def tool(*args, env=None, check=True):
    r = subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True,
                       env=env or dict(os.environ), timeout=300)
    if check:
        assert r.returncode == 0, r.stdout + r.stderr
    return r


def user(sid, ts, text, cwd, **extra):
    return {"type": "user", "sessionId": sid, "timestamp": ts, "cwd": cwd,
            "message": {"role": "user", "content": text}, **extra}


def reply(sid, ts, text):
    return {"type": "assistant", "sessionId": sid, "timestamp": ts,
            "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Compact, as Claude Code writes transcripts: the session rules look for '"type":"user"' with no spaces.
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")
    return path


@pytest.fixture()
def world(tmp_path):
    """Transcripts for 3 sessions, the user's session rules, and a settings.json env like the live one."""
    cwd = str(tmp_path / "work")
    projects = tmp_path / "projects"
    write_jsonl(projects / "proj-a" / f"{S1}.jsonl", [
        user(S1, "2026-11-20T10:00:00.000Z", "<command-name>/clear</command-name>", cwd),
        user(S1, "2026-11-20T10:01:00.000Z", QUESTION, cwd),
        user(S1, "2026-11-20T10:01:05.000Z", [{"type": "tool_result", "content": "x"}], cwd),
        user(S1, "2026-11-20T10:01:06.000Z", "meta line", cwd, isMeta=True),
        reply(S1, "2026-11-20T10:30:00.000Z", "done"),
    ])
    write_jsonl(projects / "proj-a" / f"{S2}.jsonl", [
        user(S2, "2026-11-21T09:00:00.000Z", QUESTION + " for walrus", cwd),
        user(S2, "2026-11-21T09:05:00.000Z", "remember TOKEN-123 the staging gateway port", cwd),
        user(S2, "2026-11-21T09:06:00.000Z", "side", cwd, isSidechain=True),
        reply(S2, "2026-11-21T09:10:00.000Z", "ok"),
    ])
    write_jsonl(projects / "proj-b" / f"{S3}.jsonl", [
        user(S3, "2026-11-22T08:00:00.000Z", "SECRET-AGENT run the nightly pass", cwd),
        user(S3, "2026-11-22T08:01:00.000Z", "and the gateway port as well please", cwd),
    ])
    # A subagent transcript is not a session of its own.
    write_jsonl(projects / "proj-a" / S2 / "subagents" / "agent-1.jsonl", [
        user(S2, "2026-11-21T09:07:00.000Z", "subagent prompt about the gateway port", cwd),
    ])
    capture = tmp_path / "capture"
    capture.mkdir()
    (capture / "session-exclude-patterns.txt").write_text("first:^SECRET-AGENT\nstrip:TOKEN-[0-9]+\n",
                                                          encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {
        "CEREBRO_INDEX": "1", "OBSIDIAN_RECALL_ENABLED": "1", "OBSIDIAN_SEARCH_WHOLEWORD": "1",
        "OBSIDIAN_VAULT_PATH": str(tmp_path / "live-vault"), "CEREBRO_EMBED": "0",
        "CLAUDE_CODE_ATTRIBUTION_HEADER": "not-mine",
    }}), encoding="utf-8")
    vault = tmp_path / "copy"
    shutil.copytree(FIXTURE, vault)
    prompts = tmp_path / "prompts.jsonl"
    return {"tmp": tmp_path, "projects": projects, "capture": capture, "settings": settings, "vault": vault,
            "prompts": prompts, "cwd": cwd}


def collect(w):
    return tool("collect", "--projects", w["projects"], "--capture-home", w["capture"], "--out", w["prompts"])


def read_run(path):
    rows = [json.loads(ln) for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]
    return rows[0], {r["id"]: r for r in rows[1:]}


def run(w, out, *extra, settings=None):
    return tool("run", "--vault", w["vault"], "--index", w["tmp"] / "index", "--prompts", w["prompts"],
                "--out", out, "--settings", settings or w["settings"], "--capture-home", w["capture"], *extra)


# ---- collect -------------------------------------------------------------------------------------------------

def test_collect_keeps_the_kept_sessions_real_turns_with_strip_rules_applied(world):
    r = collect(world)
    rows = [json.loads(ln) for ln in world["prompts"].read_text(encoding="utf-8").splitlines()]
    # The strip: rule removes the match and nothing else, as capture's Remove-StrippedText does.
    assert [x["prompt"] for x in rows] == [QUESTION, QUESTION + " for walrus", "remember  the staging gateway port"]
    assert {x["session_id"] for x in rows} == {S1, S2}
    for x in rows:
        assert set(x) >= {"id", "session_id", "ts", "cwd", "transcript_path", "prompt"}
        assert Path(x["transcript_path"]).is_file() and x["cwd"] == world["cwd"]
    assert [x["ts"] for x in rows] == sorted(x["ts"] for x in rows)
    assert len({x["id"] for x in rows}) == 3
    assert "sessions: 2" in r.stdout and "prompts: 3" in r.stdout


# ---- run: what the hook is given -----------------------------------------------------------------------------

FAKE_HOOK = """
import json, os, sys
from pathlib import Path
payload = json.loads(sys.stdin.read())
out = Path(os.environ["OBSIDIAN_VAULT_PATH"]) / ".claude-runs"
out.mkdir(exist_ok=True)
with (out / "seen.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps({"payload": payload, "env": {k: v for k, v in os.environ.items()
                        if k.startswith(("OBSIDIAN_", "CEREBRO_", "MERIDIAN_MEM_", "BRAIN_", "CLAUDE_CODE_"))}}) + "\\n")
"""


def test_run_gives_the_hook_the_session_id_and_only_the_live_hook_env(world, tmp_path):
    collect(world)
    root = tmp_path / "fake-root"
    (root / "hooks").mkdir(parents=True)
    (root / "hooks" / "obsidian-recall.py").write_text(FAKE_HOOK, encoding="utf-8")
    settings = tmp_path / "s2.json"
    settings.write_text(json.dumps({"env": {"OBSIDIAN_RECALL_ENABLED": "1", "CEREBRO_EPISODE_SLOTS": "3",
                                            "OBSIDIAN_VAULT_PATH": "C:/elsewhere", "OTHER_THING": "x"}}),
                        encoding="utf-8")
    env = {**os.environ, "OBSIDIAN_RECALL_MAX_CHARS": "9", "CEREBRO_TIE_BAND": "9", "MERIDIAN_MEM_HINT": "1"}
    out = tmp_path / "run.jsonl"
    tool("run", "--vault", world["vault"], "--index", tmp_path / "idx", "--prompts", world["prompts"],
         "--out", out, "--settings", settings, "--capture-home", world["capture"], "--plugin-root", root, env=env)
    seen = [json.loads(ln) for ln in (world["vault"] / ".claude-runs" / "seen.jsonl").read_text().splitlines()]
    prompts = [json.loads(ln) for ln in world["prompts"].read_text(encoding="utf-8").splitlines()]
    assert len(seen) == len(prompts) == 3
    for s, p in zip(seen, prompts):
        # Each replayed prompt carries its own transcript's session id on stdin.
        assert s["payload"]["session_id"] == p["session_id"]
        assert s["payload"]["prompt"] == p["prompt"]
        assert s["payload"]["cwd"] == p["cwd"] and s["payload"]["transcript_path"] == p["transcript_path"]
        assert s["payload"]["hook_event_name"] == "UserPromptSubmit"
        e = s["env"]
        assert e["OBSIDIAN_VAULT_PATH"] == str(world["vault"]) and e["CEREBRO_INDEX_DIR"] == str(tmp_path / "idx")
        assert e["OBSIDIAN_RECALL_ENABLED"] == "1" and e["CEREBRO_EPISODE_SLOTS"] == "3"
        assert e["BRAIN_CAPTURE_HOME"] == str(world["capture"])
        assert not {"OBSIDIAN_RECALL_MAX_CHARS", "CEREBRO_TIE_BAND", "MERIDIAN_MEM_HINT", "OTHER_THING"} & set(e)
    head, _ = read_run(out)
    # The key names are listed, never their values.
    assert "OBSIDIAN_RECALL_ENABLED" in head["env_keys"] and "CEREBRO_EPISODE_SLOTS" in head["env_keys"]
    assert "C:/elsewhere" not in json.dumps(head)


def test_run_records_the_commit_given_for_a_plugin_root_copy(world):
    collect(world)
    out = world["tmp"] / "c.jsonl"
    run(world, out, "--limit", "1", "--commit", "5d401bb")
    assert read_run(out)[0]["commit"] == "5d401bb"


def test_a_plugin_root_inside_another_repo_has_no_commit_of_its_own(tmp_path):
    spec = importlib.util.spec_from_file_location("recall_replay_t", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    repo = tmp_path / "repo"
    (repo / "copy").mkdir(parents=True)
    (repo / "f.txt").write_text("x", encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "f.txt"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    assert mod._commit_of(repo) and mod._commit_of(repo / "copy") is None
    assert mod._commit_of(tmp_path / "nowhere") is None


def test_run_refuses_the_live_vault(world):
    collect(world)
    live = world["tmp"] / "live-vault"
    shutil.copytree(FIXTURE, live)
    r = tool("run", "--vault", live, "--index", world["tmp"] / "i", "--prompts", world["prompts"],
             "--out", world["tmp"] / "o.jsonl", "--settings", world["settings"], check=False)
    assert r.returncode == 2 and "live vault" in r.stderr
    assert not (live / ".claude-runs").exists()


# ---- run: the acceptance cases on the real hook --------------------------------------------------------------

def test_a_prompt_whose_answer_is_only_in_an_episode_gets_the_episode_line(world):
    collect(world)
    out = world["tmp"] / "plain.jsonl"
    run(world, out)
    head, rows = read_run(out)
    assert head["mode"] == "plain" and head["index"]["built"] is True
    later = next(r for r in rows.values() if r["session_id"] == S2 and r["prompt"].startswith(QUESTION))
    assert {"path": EPISODE, "kind": "episode"} in later["sources"]
    assert FACT in later["brief"] and later["abstained"] is False
    assert later["chars"] == len(later["brief"]) and later["wall_s"] > 0


def test_asof_never_shows_a_prompt_its_own_session_episode(world):
    collect(world)
    out = world["tmp"] / "asof.jsonl"
    run(world, out, "--asof")
    head, rows = read_run(out)
    assert head["mode"] == "asof"
    own = next(r for r in rows.values() if r["session_id"] == S1)
    assert not any(s["path"] == EPISODE for s in own["sources"]) and FACT not in own["brief"]
    assert own["episodes_present"] == 0
    # The session ended at 10:30 on the 20th, so a later session's prompt sees it: added, and the index refreshed
    # apart from the hook's own time.
    later = next(r for r in rows.values() if r["session_id"] == S2 and r["prompt"].startswith(QUESTION))
    assert later["episodes_present"] == 1 and later["refresh_s"] >= 0
    assert {"path": EPISODE, "kind": "episode"} in later["sources"] and FACT in later["brief"]
    # Every held Episode is back in the copy afterwards.
    assert (world["vault"] / EPISODE).is_file()


def test_asof_adds_staged_episodes_by_the_same_rule(world):
    collect(world)
    staged = world["tmp"] / "staging" / "2026-11-20-11111111.md"
    staged.parent.mkdir()
    shutil.move(str(world["vault"] / EPISODE), staged)
    manifest = write_jsonl(world["tmp"] / "staging.jsonl", [{"path": str(staged), "rel": EPISODE}])
    out = world["tmp"] / "staged.jsonl"
    run(world, out, "--asof", "--add-episodes", manifest)
    _, rows = read_run(out)
    own = next(r for r in rows.values() if r["session_id"] == S1)
    later = next(r for r in rows.values() if r["session_id"] == S2 and r["prompt"].startswith(QUESTION))
    assert FACT not in own["brief"] and FACT in later["brief"]
    assert staged.is_file() and not (world["vault"] / EPISODE).exists()  # the staged file is put back


# ---- compare -------------------------------------------------------------------------------------------------

def fake_run(path, rows, date="2026-12-07", mode="plain", vault=None):
    head = {"kind": "header", "mode": mode, "date": date, "env_keys": [], "vault": str(vault) if vault else None}
    out = []
    for i, (srcs, extra) in enumerate(rows):
        out.append({"kind": "prompt", "id": f"p{i:05d}", "session_id": extra.get("sid", "s1"),
                    "ts": f"2026-11-20T10:{i:02d}:00Z", "sources": [{"path": p, "kind": k} for p, k in srcs],
                    "abstained": not srcs, "reason": "confident" if srcs else "low confidence",
                    "chars": extra.get("chars", 300 if srcs else 0), "wall_s": extra.get("wall", 0.5),
                    "brief": extra.get("brief", "")})
    write_jsonl(path, [head, *out])
    return path


def notes(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def head(rel):
    return f"- [[{Path(rel).stem}]] ({rel}): "


def compare_json(r):
    return json.loads(r.stdout.split("JSON:", 1)[1])


def zero_tol(tmp_path):
    tol = tmp_path / "tolerances.json"
    tol.write_text(json.dumps({"unexplained": {"max": 0}}), encoding="utf-8")
    return tol


def test_compare_explains_a_logs_day_turned_into_log_md_and_counts_the_rest(tmp_path):
    before = fake_run(tmp_path / "b.jsonl", [
        ([("Daily/2026-11-01.md", "note")], {}),
        ([("Knowledge/A.md", "note")], {}),
        ([("Logs/2026-11-02.md", "note")], {}),
        ([], {}),
        ([("Knowledge/B.md", "note")], {}),
    ])
    after = fake_run(tmp_path / "a.jsonl", [
        ([("Journal/2026-11-01.md", "note")], {}),
        ([("Knowledge/A.md", "note")], {}),
        ([("log.md", "note")], {}),
        ([], {}),
        ([("Knowledge/C.md", "note")], {}),
    ])
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"moves": [{"from": "Daily/2026-11-01.md", "to": "Journal/2026-11-01.md",
                                               "kind": "git"}]}), encoding="utf-8")
    tol = tmp_path / "tolerances.json"
    tol.write_text(json.dumps({"unexplained": {"max": 0}, "abstain_rate_pct": {"max_delta": 3}}), encoding="utf-8")
    report = tmp_path / "report.md"
    r = tool("compare", before, after, "--manifest", manifest, "--tolerances", tol, "--report", report,
             check=False)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "unexplained" in r.stdout and "FAIL" in r.stdout
    text = report.read_text(encoding="utf-8")
    assert "p00004" in text and "unexplained" in text
    assert "p00002: log" in text  # a Logs day to log.md
    # A manifest move whose notes cannot be read (no vault in the headers) is not taken on the name alone.
    assert "p00000: unexplained" in text
    assert "p00001" not in text and "p00003" not in text  # unchanged
    data = compare_json(r)
    assert data["diff"] == {"changed": 3, "explained": 1, "unexplained": 2, "excepted": 0, "prompts": 5}
    assert data["categories"] == {"log": 1, "unexplained": 2}


# ---- compare: (a) the same note at a new path --------------------------------------------------------------------

LINE = "the gateway port is 8443, see [[{}]] for the runbook"


@pytest.fixture()
def moved(tmp_path):
    """Two vault copies: Daily/2026-11-01.md moved to Journal/, and the person note it links to moved too, so the
    link's text changed. One run on each, injecting the same line from the moved note."""
    old = notes(tmp_path / "old", {"Daily/2026-11-01.md": "---\ndate: 2026-11-01\n---\n" + LINE.format("People/Ann"),
                                   "People/Ann.md": "---\ntype: person\n---\nAnn runs the gateway."})
    new = notes(tmp_path / "new", {"Journal/2026-11-01.md": "---\ndate: 2026-11-01\n---\n" + LINE.format("Knowledge/Ann"),
                                   "Knowledge/Ann.md": "---\ntype: person\n---\nAnn runs the gateway."})
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"moves": [
        {"from": "Daily/2026-11-01.md", "to": "Journal/2026-11-01.md", "kind": "git"},
        {"from": "People/Ann.md", "to": "Knowledge/Ann.md", "kind": "git"}]}), encoding="utf-8")
    b_brief = head("Daily/2026-11-01.md") + LINE.format("People/Ann")
    a_brief = head("Journal/2026-11-01.md") + LINE.format("Knowledge/Ann")
    return {"old": old, "new": new, "manifest": manifest, "b_brief": b_brief, "a_brief": a_brief,
            "b_src": [("Daily/2026-11-01.md", "note")], "a_src": [("Journal/2026-11-01.md", "note")]}


def test_compare_explains_the_same_note_at_a_new_path_by_manifest_and_content_hash(tmp_path, moved):
    before = fake_run(tmp_path / "b.jsonl", [(moved["b_src"], {"brief": moved["b_brief"]})], vault=moved["old"])
    after = fake_run(tmp_path / "a.jsonl", [(moved["a_src"], {"brief": moved["a_brief"]})], vault=moved["new"])
    r = tool("compare", before, after, "--manifest", moved["manifest"], "--tolerances", zero_tol(tmp_path),
             "--report", tmp_path / "r.md")
    assert compare_json(r)["categories"] == {"path": 1}
    assert "p00000: path" in (tmp_path / "r.md").read_text(encoding="utf-8")


def test_compare_does_not_take_a_moved_note_whose_text_changed_as_the_same_note(tmp_path, moved):
    (moved["new"] / "Journal/2026-11-01.md").write_text(
        "---\ndate: 2026-11-01\n---\n" + LINE.format("Knowledge/Ann") + "\nand a line the migration never wrote", encoding="utf-8")
    before = fake_run(tmp_path / "b.jsonl", [(moved["b_src"], {"brief": moved["b_brief"]})], vault=moved["old"])
    after = fake_run(tmp_path / "a.jsonl", [(moved["a_src"], {"brief": moved["a_brief"]})], vault=moved["new"])
    r = tool("compare", before, after, "--manifest", moved["manifest"], "--tolerances", zero_tol(tmp_path),
             check=False)
    assert r.returncode == 1 and compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_does_not_take_a_link_to_another_note_as_link_text(tmp_path, moved):
    # Same words, but the link now names a note the manifest did not move there.
    (moved["new"] / "Journal/2026-11-01.md").write_text(
        "---\ndate: 2026-11-01\n---\n" + LINE.format("Knowledge/Bob"), encoding="utf-8")
    before = fake_run(tmp_path / "b.jsonl", [(moved["b_src"], {"brief": moved["b_brief"]})], vault=moved["old"])
    after = fake_run(tmp_path / "a.jsonl", [(moved["a_src"], {"brief": moved["a_brief"]})], vault=moved["new"])
    r = tool("compare", before, after, "--manifest", moved["manifest"], "--tolerances", zero_tol(tmp_path),
             check=False)
    assert compare_json(r)["categories"] == {"unexplained": 1}


# ---- compare: (b) a rank or line change the migration's scoring inputs explain ---------------------------------

def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def trace_file(path, rows, vault=None):
    """A trace as `recall_replay.py trace` writes it: the index's doc features in the header, and per prompt the
    search results, the card, the IDF and the sha256 of the brief the hook gave."""
    docs: dict = {}
    for t in rows.values():
        for p in t["results"] + t["notes"] + t.get("card", []) + list(t.get("docs", {})):
            docs.setdefault(p, {"weight": 1.0, "title": Path(p).stem, "day": "2026-11-01"})
            docs[p].update(t.get("docs", {}).get(p, {}))
    out: list = [{"kind": "trace", "run": "x", "vault": str(vault) if vault else None, "docs": docs}]
    for pid, t in rows.items():
        out.append({"id": pid, "reproduced": True, "notes": t["notes"], "brief_sha": sha(t.get("brief", "")),
                    "card": t.get("card", []), "idf": t.get("idf", {"gateway": 2.0}),
                    "results": [{"path": p, "never": p in ("index.md", "log.md")} for p in t["results"]]})
    write_jsonl(path, out)
    return path


@pytest.fixture()
def ranked(tmp_path):
    """Old and new copies of a small vault, migrated: a dev log moved to Journal/ with a link rewritten, an Episode
    moved under Sources/, an untouched Knowledge note and the index page the migration rebuilt."""
    ep = "USER: the gateway port is 8443"
    old = notes(tmp_path / "old", {
        "Dev Logs/2026-11-02.md": "---\ndate: 2026-11-02\n---\ngateway moved, see [[People/Ann]]",
        "Episodes/2026-11-03-aaaa.md": ep, "Knowledge/Gateway.md": "the gateway notes",
        "People/Ann.md": "Ann", "index.md": "old index"})
    new = notes(tmp_path / "new", {
        "Journal/2026-11-02.md": "---\ndate: 2026-11-02\n---\ngateway moved, see [[Knowledge/Ann]]",
        "Sources/Episodes/2026-11-03-aaaa.md": ep, "Knowledge/Gateway.md": "the gateway notes",
        "Knowledge/Ann.md": "Ann", "index.md": "the index as rebuilt, gateway and all"})
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"moves": [
        {"from": "Dev Logs/2026-11-02.md", "to": "Journal/2026-11-02.md", "kind": "git"},
        {"from": "Episodes/2026-11-03-aaaa.md", "to": "Sources/Episodes/2026-11-03-aaaa.md", "kind": "plain"},
        {"from": "People/Ann.md", "to": "Knowledge/Ann.md", "kind": "git"}]}), encoding="utf-8")
    return {"old": old, "new": new, "manifest": manifest}


def run_pair(tmp_path, w, b_src, a_src, b_trace, a_trace, *extra, check=True, briefs=("b", "a")):
    before = fake_run(tmp_path / "b.jsonl", [(b_src, {"brief": briefs[0]})], vault=w["old"])
    after = fake_run(tmp_path / "a.jsonl", [(a_src, {"brief": briefs[1]})], vault=w["new"])
    tb = trace_file(tmp_path / "tb.jsonl", {"p00000": {"brief": briefs[0], **b_trace}})
    ta = trace_file(tmp_path / "ta.jsonl", {"p00000": {"brief": briefs[1], **a_trace}})
    return tool("compare", before, after, "--manifest", w["manifest"], "--tolerances", zero_tol(tmp_path),
                "--trace-before", tb, "--trace-after", ta, "--report", tmp_path / "r.md", *extra, check=check)


def test_compare_explains_an_index_page_taking_a_search_slot(tmp_path, ranked):
    # The rebuilt index page (never injected) now ranks first and takes a slot: the dev log drops out and the
    # Episode the slot rule keeps comes in. Every note involved is the same note on both sides.
    r = run_pair(tmp_path, ranked,
                 [("Knowledge/Gateway.md", "note"), ("Dev Logs/2026-11-02.md", "note")],
                 [("Knowledge/Gateway.md", "note"), ("Sources/Episodes/2026-11-03-aaaa.md", "episode")],
                 {"notes": ["Knowledge/Gateway.md", "Dev Logs/2026-11-02.md"],
                  "results": ["Knowledge/Gateway.md", "Dev Logs/2026-11-02.md", "Episodes/2026-11-03-aaaa.md"]},
                 {"notes": ["Knowledge/Gateway.md", "Sources/Episodes/2026-11-03-aaaa.md"],
                  "results": ["index.md", "Knowledge/Gateway.md", "Sources/Episodes/2026-11-03-aaaa.md"]})
    assert compare_json(r)["categories"] == {"rescore": 1}
    assert "p00000: rescore; signals index_page, link_text;" in (tmp_path / "r.md").read_text(encoding="utf-8")


def test_compare_explains_a_line_change_by_link_text_and_path_length(tmp_path, ranked):
    # Same search results, mapped; the brief picked other lines: the dev log's link text changed and its path is
    # one character shorter in the brief's head.
    same = ["Knowledge/Gateway.md", "Dev Logs/2026-11-02.md"]
    r = run_pair(tmp_path, ranked,
                 [("Knowledge/Gateway.md", "note"), ("Dev Logs/2026-11-02.md", "note")],
                 [("Journal/2026-11-02.md", "note")],
                 {"notes": same, "results": same},
                 {"notes": ["Journal/2026-11-02.md"], "results": ["Knowledge/Gateway.md", "Journal/2026-11-02.md"]})
    assert compare_json(r)["categories"] == {"rescore": 1}
    assert "p00000: rescore; signals link_text, path_length;" in (tmp_path / "r.md").read_text(encoding="utf-8")


def test_compare_names_a_changed_folder_weight(tmp_path, ranked):
    res_b = ["Dev Logs/2026-11-02.md", "Knowledge/Gateway.md"]
    res_a = ["Knowledge/Gateway.md", "Journal/2026-11-02.md"]
    r = run_pair(tmp_path, ranked, [("Dev Logs/2026-11-02.md", "note")], [("Knowledge/Gateway.md", "note")],
                 {"notes": ["Dev Logs/2026-11-02.md"], "results": res_b,
                  "docs": {"Dev Logs/2026-11-02.md": {"weight": 1.0}}},
                 {"notes": ["Knowledge/Gateway.md"], "results": res_a,
                  "docs": {"Journal/2026-11-02.md": {"weight": 0.5}}})
    assert compare_json(r)["categories"] == {"rescore": 1}
    assert "signals folder_weight, link_text;" in (tmp_path / "r.md").read_text(encoding="utf-8")


def test_compare_leaves_a_rank_change_with_a_note_the_migration_did_not_make_unexplained(tmp_path, ranked):
    notes(ranked["new"], {"Knowledge/New.md": "a gateway note nobody moved here"})
    r = run_pair(tmp_path, ranked, [("Knowledge/Gateway.md", "note")], [("Knowledge/New.md", "note")],
                 {"notes": ["Knowledge/Gateway.md"], "results": ["Knowledge/Gateway.md"]},
                 {"notes": ["Knowledge/New.md"], "results": ["Knowledge/New.md", "Knowledge/Gateway.md"]},
                 check=False)
    assert r.returncode == 1 and compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_leaves_a_change_unexplained_when_a_trace_does_not_reproduce_its_run(tmp_path, ranked):
    # The trace's notes match the run, but the brief it saw is not the run's: compare checks, it does not trust a flag.
    r = run_pair(tmp_path, ranked, [("Knowledge/Gateway.md", "note")], [],
                 {"notes": ["Knowledge/Gateway.md"], "results": ["Knowledge/Gateway.md"]},
                 {"notes": [], "results": ["index.md", "Knowledge/Gateway.md"], "brief": "another brief"},
                 check=False)
    assert compare_json(r)["categories"] == {"unexplained": 1}


# ---- compare: planted changes no migration input explains ----------------------------------------------------

@pytest.fixture()
def planted(tmp_path, ranked):
    """An unmoved note, byte-identical in both copies, that no search of the prompt returned before."""
    notes(ranked["old"], {"Knowledge/Other.md": "an unrelated note"})
    notes(ranked["new"], {"Knowledge/Other.md": "an unrelated note"})
    return ranked


@pytest.mark.parametrize("shape", ["corpus and link text differ", "an index page took a slot", "trace edited to match"])
def test_compare_leaves_a_planted_unrelated_note_swap_unexplained(tmp_path, planted, shape):
    # The after run injects the unrelated note in place of the gateway note. The traces reproduce their runs, IDF
    # differs and a relinked note is among the results: inputs differ, but nothing ranks the planted note.
    b_res = ["Knowledge/Gateway.md", "Dev Logs/2026-11-02.md"]
    a_res = ["Knowledge/Other.md", "Journal/2026-11-02.md"]
    if shape == "an index page took a slot":
        a_res = ["index.md", *a_res]
    a_trace = {"notes": ["Knowledge/Other.md"], "results": a_res, "idf": {"gateway": 1.5}}
    if shape == "trace edited to match":
        a_trace["docs"] = {"Knowledge/Other.md": {"weight": 1.0}}
    r = run_pair(tmp_path, planted, [("Knowledge/Gateway.md", "note")], [("Knowledge/Other.md", "note")],
                 {"notes": ["Knowledge/Gateway.md"], "results": b_res}, a_trace, check=False)
    assert r.returncode == 1 and compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_takes_an_added_note_the_before_search_returned_as_a_rescore(tmp_path, planted):
    # The same swap, but the before search already returned the note: a rank change among its own results.
    r = run_pair(tmp_path, planted, [("Knowledge/Gateway.md", "note")], [("Knowledge/Other.md", "note")],
                 {"notes": ["Knowledge/Gateway.md"], "results": ["Knowledge/Gateway.md", "Knowledge/Other.md"]},
                 {"notes": ["Knowledge/Other.md"], "results": ["index.md", "Knowledge/Other.md"]})
    assert compare_json(r)["categories"] == {"rescore": 1}
    text = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert "p00000: rescore; signals index_page;" in text
    assert "inputs differ, not that they caused" in text  # what rescore claims, said in the report


def test_compare_takes_an_added_note_whose_own_features_changed_as_a_rescore(tmp_path, planted):
    # Not in the before results, but its index weight changed: the note has a reason of its own.
    r = run_pair(tmp_path, planted, [("Knowledge/Gateway.md", "note")], [("Knowledge/Other.md", "note")],
                 {"notes": ["Knowledge/Gateway.md"], "results": ["Knowledge/Gateway.md"],
                  "docs": {"Knowledge/Other.md": {"weight": 0.5}}},
                 {"notes": ["Knowledge/Other.md"], "results": ["Knowledge/Other.md", "Knowledge/Gateway.md"],
                  "docs": {"Knowledge/Other.md": {"weight": 1.0}}})
    assert compare_json(r)["categories"] == {"rescore": 1}
    assert "signals folder_weight" in (tmp_path / "r.md").read_text(encoding="utf-8")


# ---- compare: the same sources, other lines ------------------------------------------------------------------

def lines_pair(tmp_path, w, b_brief, a_brief, b_extra=None, a_extra=None, a_traced=None, extra=(), tol=None):
    src = [("Knowledge/Gateway.md", "note")]
    before = fake_run(tmp_path / "b.jsonl", [(src, {"brief": b_brief})], vault=w["old"])
    after = fake_run(tmp_path / "a.jsonl", [(src, {"brief": a_brief})], vault=w["new"])
    t = {"notes": ["Knowledge/Gateway.md"], "results": ["Knowledge/Gateway.md"]}
    tb = trace_file(tmp_path / "tb.jsonl", {"p00000": {**t, "brief": b_brief, **(b_extra or {})}})
    ta = trace_file(tmp_path / "ta.jsonl", {"p00000": {**t, "brief": a_traced or a_brief, **(a_extra or {})}})
    return tool("compare", before, after, "--manifest", w["manifest"], "--tolerances", tol or zero_tol(tmp_path),
                "--trace-before", tb, "--trace-after", ta, "--report", tmp_path / "r.md", *extra, check=False)


G = head("Knowledge/Gateway.md")


def test_compare_counts_a_prompt_whose_lines_changed_with_the_same_sources(tmp_path, ranked):
    # The prompt term's IDF moved, and another line of the same note was picked.
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "the gateway port", a_extra={"idf": {"gateway": 1.1}})
    assert compare_json(r)["diff"]["changed"] == 1
    assert compare_json(r)["categories"] == {"rescore": 1}
    assert "p00000: rescore; signals corpus;" in (tmp_path / "r.md").read_text(encoding="utf-8")


def test_compare_leaves_a_line_change_no_input_explains_unexplained(tmp_path, ranked):
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "the gateway port")
    assert r.returncode == 1 and compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_counts_a_hint_flip_as_a_line_change(tmp_path, ranked):
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "the gateway notes\nMore in 2 other notes.")
    assert compare_json(r)["diff"]["changed"] == 1 and compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_leaves_a_planted_brief_edit_unexplained(tmp_path, ranked):
    # The after run's brief was edited; its trace saw the brief the hook gave. IDF differs, but the trace does not
    # reproduce the run, so nothing explains it.
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "an edited line",
                   a_extra={"idf": {"gateway": 1.1}}, a_traced=G + "the gateway notes")
    assert compare_json(r)["diff"]["changed"] == 1 and compare_json(r)["categories"] == {"unexplained": 1}


# ---- compare: an exception recorded for one exact change ---------------------------------------------------------

def exceptions_file(tmp_path, **override):
    entry = {"id": "p00000", "before": ["Knowledge/Gateway.md"], "after": ["Knowledge/Gateway.md"],
             "brief_sha": sha(G + "the gateway port"), "cause": "corpus",
             "proof": {"statement": "the before brief comes back on a copy with the link rewrites reverted",
                       "traces": {"before": "0" * 64, "after": "1" * 64}}}
    entry.update(override)
    path = tmp_path / "exceptions.json"
    path.write_text(json.dumps({"exceptions": [entry]}), encoding="utf-8")
    return path


def excepted_tol(tmp_path):
    tol = tmp_path / "tol-x.json"
    tol.write_text(json.dumps({"unexplained": {"max": 0}, "excepted": {"max": 1}}), encoding="utf-8")
    return tol


def test_compare_files_the_recorded_change_as_excepted_with_its_own_tolerance(tmp_path, ranked):
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "the gateway port",
                   extra=("--exceptions", exceptions_file(tmp_path)), tol=excepted_tol(tmp_path))
    assert r.returncode == 0, r.stdout
    data = compare_json(r)
    assert data["categories"] == {"excepted": 1}
    assert data["diff"]["unexplained"] == 0 and data["diff"]["excepted"] == 1 and data["diff"]["explained"] == 0
    assert "p00000: excepted (corpus);" in (tmp_path / "r.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("override", [{"id": "p00001"}, {"before": ["Knowledge/Other.md"]},
                                      {"after": ["Knowledge/Gateway.md", "Knowledge/Other.md"]},
                                      {"brief_sha": sha(G + "an edited line")}],
                         ids=["another id", "other before sources", "other after sources", "another brief"])
def test_compare_leaves_a_change_the_exception_does_not_pin_unexplained(tmp_path, ranked, override):
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "the gateway port",
                   extra=("--exceptions", exceptions_file(tmp_path, **override)), tol=excepted_tol(tmp_path))
    assert r.returncode == 1 and compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_does_not_except_a_planted_edit_of_the_excepted_prompt(tmp_path, ranked):
    # The run's brief is edited after the exception was recorded: its sha no longer matches.
    r = lines_pair(tmp_path, ranked, G + "the gateway notes", G + "the gateway port, edited",
                   extra=("--exceptions", exceptions_file(tmp_path)), tol=excepted_tol(tmp_path))
    assert compare_json(r)["categories"] == {"unexplained": 1}


def test_compare_refuses_an_exception_without_its_proof(tmp_path, ranked):
    path = exceptions_file(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["exceptions"][0]["proof"]
    path.write_text(json.dumps(data), encoding="utf-8")
    r = lines_pair(tmp_path, ranked, G + "a", G + "b", extra=("--exceptions", path))
    assert r.returncode == 2 and "proof" in r.stderr


def test_compare_does_not_count_a_brief_whose_link_targets_alone_changed(tmp_path, ranked):
    r = lines_pair(tmp_path, ranked, G + "see [[People/Ann]]", G + "see [[Knowledge/Ann]]")
    assert compare_json(r)["diff"]["changed"] == 0


def test_compare_counts_prompts_with_episode_text_injected(tmp_path):
    ep = "Sources/Episodes/2026-11-03-aaaa.md"
    rows = [([(ep, "episode")], {"brief": head(ep) + "USER: the port"}), ([("Knowledge/A.md", "note")], {})]
    before = fake_run(tmp_path / "b.jsonl", rows)
    r = tool("compare", before, before, "--tolerances", zero_tol(tmp_path))
    assert compare_json(r)["after"]["episode_text_prompts"] == 1


# ---- trace: the ranking behind a run, on the real hook ------------------------------------------------------------

def test_trace_reproduces_a_plain_run_and_records_the_ranking(world):
    collect(world)
    out = world["tmp"] / "plain.jsonl"
    run(world, out)
    tr = world["tmp"] / "trace.jsonl"
    tool("trace", out, "--out", tr, "--settings", world["settings"], "--capture-home", world["capture"])
    _, rows = read_run(out)
    lines = [json.loads(ln) for ln in tr.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["kind"] == "trace"
    traced = {t["id"]: t for t in lines[1:]}
    assert set(traced) == set(rows)
    for pid, t in traced.items():
        assert t["reproduced"] is True and t["notes"] == [s["path"] for s in rows[pid]["sources"]]
        assert t["brief_sha"] == sha(rows[pid]["brief"])
    later = next(r for r in rows.values() if r["session_id"] == S2 and r["prompt"].startswith(QUESTION))
    t = traced[later["id"]]
    assert EPISODE in [x["path"] for x in t["results"]] and t["idf"]
    assert lines[0]["docs"][EPISODE]["day"] == "2026-11-20"  # every doc's features, for either side's notes


SEEN = Path(".claude-runs") / "recall-seen"  # the hook's per-session no-repeat ledger


def test_a_second_run_on_the_same_vault_injects_what_the_first_did(world):
    collect(world)
    run(world, world["tmp"] / "first.jsonl")
    assert any((world["vault"] / SEEN).glob("*.json"))  # the first run left its ledger behind
    run(world, world["tmp"] / "second.jsonl")
    _, first = read_run(world["tmp"] / "first.jsonl")
    _, second = read_run(world["tmp"] / "second.jsonl")
    assert any(r["sources"] for r in first.values())
    for pid, r in first.items():
        assert second[pid]["sources"] == r["sources"] and second[pid]["brief"] == r["brief"]


def test_trace_starts_from_an_empty_ledger_not_the_one_the_run_left(world):
    collect(world)
    out = world["tmp"] / "plain.jsonl"
    run(world, out)
    assert any((world["vault"] / SEEN).glob("*.json"))
    tr = world["tmp"] / "trace.jsonl"
    tool("trace", out, "--out", tr, "--settings", world["settings"], "--capture-home", world["capture"])
    _, rows = read_run(out)
    traced = [json.loads(ln) for ln in tr.read_text(encoding="utf-8").splitlines()][1:]
    assert any(t["notes"] for t in traced)
    assert all(t["reproduced"] is True and t["notes"] == [s["path"] for s in rows[t["id"]]["sources"]]
               for t in traced)


def test_trace_refuses_an_asof_run(world):
    collect(world)
    out = world["tmp"] / "asof.jsonl"
    run(world, out, "--asof")
    r = tool("trace", out, "--out", world["tmp"] / "t.jsonl", "--settings", world["settings"], check=False)
    assert r.returncode == 2 and "asof" in r.stderr


def test_compare_passes_when_every_tolerance_holds(tmp_path):
    rows = [([("Knowledge/A.md", "note")], {}), ([("Sources/Episodes/e.md", "episode")], {"chars": 700})]
    before = fake_run(tmp_path / "b.jsonl", rows)
    after = fake_run(tmp_path / "a.jsonl", rows)
    tol = tmp_path / "t.json"
    tol.write_text(json.dumps({"unexplained": {"max": 0}, "max_chars": {"max": 800}, "p95_wall_s": {"max": 2.5},
                               "episode_prompts": {"min": 1}, "same_day": {"min": 1}}), encoding="utf-8")
    r = tool("compare", before, after, "--tolerances", tol)
    assert "FAIL" not in r.stdout and r.stdout.count("PASS") == 5


def test_compare_refuses_an_unknown_tolerance(tmp_path):
    rows = [([("Knowledge/A.md", "note")], {})]
    before = fake_run(tmp_path / "b.jsonl", rows)
    tol = tmp_path / "t.json"
    tol.write_text(json.dumps({"unexplaned": {"max": 0}}), encoding="utf-8")
    r = tool("compare", before, before, "--tolerances", tol, check=False)
    assert r.returncode == 2 and "unexplaned" in r.stderr


def test_compare_fails_runs_made_on_different_days(tmp_path):
    rows = [([("Knowledge/A.md", "note")], {})]
    before = fake_run(tmp_path / "b.jsonl", rows, date="2026-12-06")
    after = fake_run(tmp_path / "a.jsonl", rows, date="2026-12-07")
    tol = tmp_path / "t.json"
    tol.write_text(json.dumps({"same_day": {"min": 1}}), encoding="utf-8")
    r = tool("compare", before, after, "--tolerances", tol, check=False)
    assert r.returncode == 1 and "same_day" in r.stdout
