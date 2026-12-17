"""Waiting on you is code: `agent_next.py waiting add/apply` create, match and close Tasks/Human items.

The model only writes lines: `waiting: "<t>"` (with `requested:` or `reason: blocked`), `done: "<t>"`, and the
legacy human-task line. Code keys each item by the project note's stem plus a slug of its text, keeps an
applied-lines record so a second pass over the same inbox changes nothing, and lists the open items first
on the generated page. Every vault here is synthetic.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "agent_next.py"
sys.path.insert(0, str(REPO / "scripts"))

TODAY = "2026-12-05"
PATHS = ("--inbox", "Logs/inbox", "--human-dir", "Tasks/Human")


def _w(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8")


def _apply(vault, *extra):
    r = _run("waiting", "apply", "--vault", vault, *PATHS, "--today", TODAY, *extra)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def _add(vault, *extra):
    return _run("waiting", "add", "--vault", vault, "--human-dir", "Tasks/Human", "--today", TODAY, *extra)


def _inbox(vault, name, lines, date="2026-12-04"):
    return _w(vault, f"Logs/inbox/{name}",
              f"---\ntype: inbox\ndate: {date}\ntags: [inbox]\n---\n\n" + "\n".join(lines) + "\n")


def _item(project, waiting=None, done=None, extra=()):
    out = [f"- **[[{project}]]**: something about {project}. (stated)", "  answers: what about it"]
    if waiting:
        out.append(f'  waiting: "{waiting}"')
    if done:
        out.append(f'  done: "{done}"')
    out += [f"  {x}" for x in extra]
    return out


def _human(vault):
    d = vault / "Tasks" / "Human"
    return sorted(d.glob("*.md")) if d.is_dir() else []


def _front(p):
    import agent_next
    return agent_next.read_front(p.read_text(encoding="utf-8"))


def _open(vault):
    return [p for p in _human(vault) if _front(p).get("status") == "open"]


def _log(vault):
    p = vault / "log.md"
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def _snapshot(vault):
    return {p.relative_to(vault).as_posix(): p.read_bytes() for p in sorted(vault.rglob("*")) if p.is_file()}


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "Tasks" / "Human").mkdir(parents=True)
    (v / "Logs" / "inbox").mkdir(parents=True)
    for name in ("Alpha", "Beta"):
        _w(v, f"Projects/{name}.md", f"---\ntype: project\nstatus: active\n---\n\n## For future agent\n\n{name}.\n")
    return v


RENEW = "Renew the alpha domain at the registrar before it lapses"


# ---- the key ----------------------------------------------------------------------------------

def test_key_is_the_project_stem_and_a_slug_of_the_first_eight_words():
    import agent_next
    assert agent_next.waiting_slug("Renew the Alpha-domain, at the registrar (before it lapses) now") == \
        "renew-the-alpha-domain-at-the-registrar-before"
    assert agent_next.waiting_key("[[Entities/Music And Voice Tools|tools]]", "Pick a mic") == \
        "Music And Voice Tools|pick-a-mic"
    assert agent_next.waiting_key("", "Pick a mic") == "none|pick-a-mic"


# ---- creating ---------------------------------------------------------------------------------

def test_one_waiting_line_creates_exactly_one_item_and_an_identical_second_line_none(vault):
    _inbox(vault, "2026-12-04 - a.md", _item("Alpha", RENEW, extra=['requested: "remind me to renew it"']))
    r = _apply(vault)
    items = _human(vault)
    assert len(items) == 1, r.stdout
    f = _front(items[0])
    assert items[0].name.startswith("Alpha - Renew the alpha domain")
    assert f["owner"] == "human" and f["status"] == "open" and f["requested"] == "remind me to renew it"
    assert f["key"] == "Alpha|renew-the-alpha-domain-at-the-registrar-before"
    assert "Alpha" in f["project"] and f["date"] == "2026-12-04"
    assert "2026-12-04 - a.md" in f["source"]
    text = items[0].read_text(encoding="utf-8")
    assert "## For future agent" in text and "ai-first: true" in text and RENEW in text
    _inbox(vault, "2026-12-04 - b.md", _item("Projects/Alpha", RENEW, extra=["reason: blocked"]))
    r = _apply(vault)
    assert len(_human(vault)) == 1, r.stdout
    assert "created 0" in r.stdout


def test_a_blocked_item_records_the_reason(vault):
    _inbox(vault, "a.md", _item("Beta", "Choose the hosting plan for beta", extra=["reason: blocked"]))
    _apply(vault)
    f = _front(_human(vault)[0])
    assert f["reason"] == "blocked" and "requested" not in f


def test_project_is_the_first_link_of_the_carrying_bullet_or_none(vault):
    _inbox(vault, "a.md", [
        "- **[[Beta]]** with [[Alpha]]: a thing. (stated)",
        '  waiting: "Sign the beta contract"',
        "  reason: blocked",
        "- A bullet with no link at all. (stated)",
        '  waiting: "Buy a new keyboard"',
        '  requested: "for me to do"',
    ])
    _apply(vault)
    keys = sorted(_front(p)["key"] for p in _human(vault))
    assert keys == ["Beta|sign-the-beta-contract", "none|buy-a-new-keyboard"]


def test_legacy_human_task_line_creates_an_item_with_requested(vault):
    _inbox(vault, "a.md", _item("Alpha", extra=['task: human "Call the accountant about the Q4 filing"']))
    _apply(vault)
    items = _human(vault)
    assert len(items) == 1
    f = _front(items[0])
    assert f["requested"] == "Call the accountant about the Q4 filing"
    assert f["key"] == "Alpha|call-the-accountant-about-the-q4-filing"


def test_two_items_with_the_same_project_and_first_words_get_two_files(vault):
    _inbox(vault, "a.md",
           _item("Alpha", "Renew the alpha domain at the March registrar", extra=["reason: blocked"])
           + _item("Alpha", "Renew the alpha domain at the June registrar", extra=["reason: blocked"]))
    _apply(vault)
    names = [p.name for p in _human(vault)]
    assert len(names) == 2, names
    assert any(n.endswith(" (2).md") for n in names), names


def test_an_eleventh_open_item_is_created_and_the_guard_line_is_written(vault):
    lines = []
    for i in range(11):
        lines += _item("Alpha", f"Distinct owner step number {i} for the alpha launch", extra=["reason: blocked"])
    _inbox(vault, "a.md", lines)
    r = _apply(vault)
    assert len(_open(vault)) == 11, r.stdout
    assert f"## [{TODAY}] waiting | 11 open: merge duplicates" in _log(vault)


# ---- closing ----------------------------------------------------------------------------------

def test_done_with_an_equal_key_closes_the_item(vault):
    _inbox(vault, "a.md", _item("Alpha", RENEW, extra=["reason: blocked"]))
    _apply(vault)
    _inbox(vault, "b.md", _item("Alpha", done=RENEW))
    r = _apply(vault)
    items = _human(vault)
    assert len(items) == 1 and _front(items[0])["status"] == "done", r.stdout
    assert "closed 1" in r.stdout
    assert _log(vault) == ""


def test_a_fuzzy_done_with_one_candidate_closes_it(vault):
    _inbox(vault, "a.md", _item("Alpha", RENEW, extra=["reason: blocked"]))
    _apply(vault)
    _inbox(vault, "b.md", _item("Alpha", done="Renewed the alpha domain at the registrar today"))
    _apply(vault)
    assert _front(_human(vault)[0])["status"] == "done"


def test_an_unmatched_done_closes_nothing_and_logs(vault):
    _inbox(vault, "a.md", _item("Alpha", RENEW, extra=["reason: blocked"]))
    _apply(vault)
    _inbox(vault, "b.md", _item("Alpha", done="Paint the shed"))
    r = _apply(vault)
    assert _front(_human(vault)[0])["status"] == "open"
    assert f'## [{TODAY}] waiting | unmatched done: "Paint the shed"' in _log(vault)
    assert "unmatched 1" in r.stdout


def test_an_ambiguous_done_closes_nothing_and_logs(vault):
    _inbox(vault, "a.md",
           _item("Alpha", "Renew the alpha domain at the March registrar", extra=["reason: blocked"])
           + _item("Alpha", "Renew the alpha domain at the June registrar", extra=["reason: blocked"]))
    _apply(vault)
    _inbox(vault, "b.md", _item("Alpha", done="Renew the alpha domain at the registrar"))
    _apply(vault)
    assert len(_open(vault)) == 2
    assert 'unmatched done: "Renew the alpha domain at the registrar"' in _log(vault)


def test_a_done_for_an_item_already_closed_is_a_no_op(vault):
    _w(vault, "Tasks/Human/Alpha - Renew.md",
       '---\ntype: task\nowner: human\nstatus: done\nproject: "[[Alpha]]"\n'
       'key: "Alpha|renew-the-alpha-domain-at-the-registrar-before"\n---\n\nBody.\n')
    _inbox(vault, "b.md", _item("Alpha", done=RENEW))
    r = _apply(vault)
    assert _log(vault) == "", r.stdout
    assert "unmatched 0" in r.stdout


def test_keys_use_stems_so_a_moved_project_still_matches(vault):
    key = "Music And Voice Tools|choose-a-microphone-for-the-voice-recordings"
    _w(vault, "Knowledge/Music And Voice Tools.md", "---\ntype: entity\n---\n\nMoved here from Entities.\n")
    _w(vault, "Tasks/Human/Music And Voice Tools - Choose a microphone.md",
       '---\ntype: task\nowner: human\nstatus: open\nproject: "[[Entities/Music And Voice Tools]]"\n'
       f'key: "{key}"\nreason: blocked\n---\n\nBody.\n')
    text = "Choose a microphone for the voice recordings"
    _inbox(vault, "a.md", _item("Knowledge/Music And Voice Tools", text, extra=["reason: blocked"]))
    _apply(vault)
    assert len(_human(vault)) == 1
    _inbox(vault, "b.md", _item("Knowledge/Music And Voice Tools", done=text))
    _apply(vault)
    assert _front(_human(vault)[0])["status"] == "done"


# ---- idempotent across passes ---------------------------------------------------------

def test_dry_run_writes_nothing(vault):
    _inbox(vault, "a.md", _item("Alpha", RENEW, extra=["reason: blocked"]) + _item("Beta", done="Paint the shed"))
    before = _snapshot(vault)
    r = _apply(vault, "--dry-run")
    assert _snapshot(vault) == before
    assert "created 1" in r.stdout and "unmatched 1" in r.stdout and "dry run" in r.stdout


def test_apply_twice_on_the_same_inbox_gives_the_same_state_and_no_new_log_line(vault):
    _inbox(vault, "a.md", _item("Alpha", RENEW, extra=["reason: blocked"]) + _item("Beta", done="Paint the shed"))
    _apply(vault)
    state, log = _snapshot(vault), _log(vault)
    assert log.count("unmatched done") == 1
    record = vault / ".claude-runs" / "waiting-applied.jsonl"
    assert record.is_file()
    rows = [json.loads(x) for x in record.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert any(r["line"].startswith("Alpha|renew-the-alpha-domain") and "a.md" in r["line"] for r in rows)
    r = _apply(vault)
    after = _snapshot(vault)
    after.pop(".claude-runs/waiting-applied.jsonl", None)
    state.pop(".claude-runs/waiting-applied.jsonl", None)
    assert after == state and _log(vault) == log
    assert "created 0" in r.stdout and "skipped 2" in r.stdout


def test_waiting_in_one_file_and_done_in_another_applied_twice_leave_one_closed_item(vault):
    _inbox(vault, "2026-12-03 - a.md", _item("Alpha", RENEW, extra=["reason: blocked"]), date="2026-12-03")
    _inbox(vault, "2026-12-04 - b.md", _item("Alpha", done=RENEW), date="2026-12-04")
    _apply(vault)
    _apply(vault)  # the nightly died before absorbing either file
    items = _human(vault)
    assert len(items) == 1 and _front(items[0])["status"] == "done"
    assert _log(vault) == ""


def test_files_are_applied_in_date_order_then_by_name(vault):
    # by name alone the done (a.md) would come first and be unmatched
    _inbox(vault, "a.md", _item("Alpha", done=RENEW), date="2026-12-04")
    _inbox(vault, "b.md", _item("Alpha", RENEW, extra=["reason: blocked"]), date="2026-12-02")
    _apply(vault)
    assert _front(_human(vault)[0])["status"] == "done"
    assert _log(vault) == ""


def test_readme_and_non_markdown_files_in_the_inbox_are_ignored(vault):
    _w(vault, "Logs/inbox/README.md", 'Example:\n- [[Alpha]] x\n  waiting: "Not a real item"\n')
    _w(vault, "Logs/inbox/notes.txt", '- [[Alpha]] x\n  waiting: "Not a real item either"\n')
    _apply(vault)
    assert _human(vault) == []


# ---- waiting add (live sessions) ---------------------------------------------------------------

def test_add_creates_one_item_and_a_second_identical_add_creates_none(vault):
    r = _add(vault, "--project", "Alpha", "--text", RENEW, "--requested", "park it for me", "--source", "session 1a2b")
    assert r.returncode == 0, r.stderr
    items = _human(vault)
    assert len(items) == 1
    f = _front(items[0])
    assert f["requested"] == "park it for me" and f["source"] == "session 1a2b" and f["status"] == "open"
    assert f["key"] == "Alpha|renew-the-alpha-domain-at-the-registrar-before"
    r = _add(vault, "--project", "[[Projects/Alpha]]", "--text", RENEW, "--reason", "blocked", "--source", "s2")
    assert r.returncode == 0 and len(_human(vault)) == 1
    assert "already open" in r.stdout


def test_add_needs_a_source_and_a_requested_or_reason(vault):
    assert _add(vault, "--project", "Alpha", "--text", "x y z", "--reason", "blocked").returncode != 0
    assert _add(vault, "--project", "Alpha", "--text", "x y z", "--source", "s").returncode != 0
    assert _add(vault, "--project", "Alpha", "--text", "x y z", "--source", "s", "--reason", "bored").returncode != 0
    assert _human(vault) == []


# ---- the page -----------------------------------------------------------------------------------

def test_page_lists_waiting_on_you_first_with_age_count_and_still_needed(vault):
    _w(vault, "Projects/Gamma.md", '---\ntype: project\nnext: "Agent step"\nnext_updated: 2026-12-04\n---\nG\n')
    _w(vault, "Tasks/Human/Alpha - Old one.md",
       '---\ntype: task\nowner: human\nstatus: open\ndate: 2026-10-01\nproject: "[[Alpha]]"\n'
       'key: "Alpha|old-one"\nreason: blocked\n---\n\n## For future agent\n\nOld one.\n')
    _w(vault, "Tasks/Human/Beta - New one.md",
       '---\ntype: task\nowner: human\nstatus: open\ndate: 2026-12-01\nproject: "[[Beta]]"\n'
       'key: "Beta|new-one"\nrequested: "remind me"\n---\n\nNew one.\n')
    _w(vault, "Tasks/Human/Beta - Closed.md",
       '---\ntype: task\nowner: human\nstatus: done\ndate: 2026-12-01\nproject: "[[Beta]]"\n---\n\nC.\n')
    r = _run("page", "--path", vault, "--today", TODAY, "--human-dir", "Tasks/Human")
    assert r.returncode == 0, r.stderr
    page = (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert page.index("## Waiting on you") < page.index("Agent step")
    waiting = page.split("## Waiting on you", 1)[1].split("\n## ", 1)[0]
    assert "2 open" in waiting
    assert "Alpha - Old one" in waiting and "Beta - New one" in waiting and "Closed" not in waiting
    old = [ln for ln in waiting.splitlines() if "Old one" in ln][0]
    new = [ln for ln in waiting.splitlines() if "New one" in ln][0]
    assert "65 days" in old and "still needed?" in old
    assert "4 days" in new and "still needed?" not in new
    assert waiting.index("Alpha") < waiting.index("Beta")


def test_only_lowercase_marker_lines_under_a_bullet_count(vault):
    _inbox(vault, "a.md", _item("Alpha", RENEW, extra=["reason: blocked"]))
    _apply(vault)
    _inbox(vault, "b.md", [
        "# Session notes",
        "",
        f'done: "{RENEW}"',
        f'Done: "{RENEW}"',
        "- **[[Alpha]]**: a fact. (stated)",
        f'  Done: "{RENEW}"',
    ])
    r = _apply(vault)
    assert _front(_human(vault)[0])["status"] == "open", r.stdout
    assert _log(vault) == ""


# ---- repeated and paraphrased done lines ------------------------------------------------------------

TODAY_ITEM = "Renew the alpha domain at the registrar today"
SIBLING = "Renew the alpha mail domain at the registrar"


def _archive(vault, path):
    """What tasks-tidy does to a closed item at the next nightly: stamp it and move it to Tasks/Archive."""
    dest = vault / "Tasks" / "Archive" / path.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8").replace("\nstatus: done\n", "\nstatus: done\narchived: 2026-12-05\n")
    dest.write_bytes(text.encode("utf-8"))
    path.unlink()
    return dest


def _setup_archived_sibling(vault):
    _inbox(vault, "2026-12-01 - a.md", _item("Alpha", TODAY_ITEM, extra=["reason: blocked"])
           + _item("Alpha", SIBLING, extra=["reason: blocked"]), date="2026-12-01")
    _inbox(vault, "2026-12-02 - b.md", _item("Alpha", done=TODAY_ITEM), date="2026-12-02")
    _apply(vault)
    closed = [p for p in _human(vault) if _front(p)["status"] == "done"]
    assert len(closed) == 1 and len(_open(vault)) == 1
    _archive(vault, closed[0])


def test_a_repeated_done_after_tidy_archived_the_item_is_a_no_op_not_a_sibling_close(vault):
    # The archived item is the one the done: line names; its open sibling must stay.
    _setup_archived_sibling(vault)
    _inbox(vault, "2026-12-04 - c.md", _item("Alpha", done=TODAY_ITEM), date="2026-12-04")
    r = _apply(vault)
    still = _open(vault)
    assert len(still) == 1 and _front(still[0])["waiting"] == SIBLING, r.stdout
    assert _log(vault) == ""
    assert "closed 0" in r.stdout and "unmatched 0" in r.stdout


def test_a_paraphrased_done_that_also_fits_an_archived_item_never_closes_the_sibling(vault):
    _setup_archived_sibling(vault)
    _inbox(vault, "2026-12-04 - c.md", _item("Alpha", done="Renewed the alpha domain at the registrar today"),
           date="2026-12-04")
    r = _apply(vault)
    assert len(_open(vault)) == 1, r.stdout
    assert "closed 0" in r.stdout


def test_a_marker_bullets_own_link_names_the_project(vault):
    # A top-level marker bullet carries itself; it does not take the previous bullet's project
    _inbox(vault, "a.md", [
        "- **[[Alpha]]**: a fact about alpha. (stated)",
        '- waiting: "Pick the beta logo colour for the launch" [[Beta]]',
        "  reason: blocked",
        '- waiting: "Buy a new keyboard for the office"',
        '  requested: "for me to do"',
    ])
    _apply(vault)
    keys = sorted(_front(p)["key"] for p in _human(vault))
    assert keys == ["Beta|pick-the-beta-logo-colour-for-the-launch", "none|buy-a-new-keyboard-for-the-office"]


def test_a_missing_inbox_folder_is_reported(vault):
    # A wrong --inbox must not look like a quiet "created 0"
    r = _run("waiting", "apply", "--vault", vault, "--inbox", "Sources/inbox", "--human-dir", "Tasks/Human",
             "--today", TODAY)
    assert r.returncode != 0
    assert "WARN inbox folder not found: Sources/inbox" in r.stdout


def test_a_bare_waiting_value_stops_at_an_inline_requested_and_reason_must_be_blocked(vault):
    # An unquoted value ends where requested: starts, and the only reason: that counts is blocked.
    _inbox(vault, "a.md", [
        "- **[[Alpha]]**: a lease. (stated)",
        '  waiting: Sign the alpha office lease requested: "remind me"',
        "- **[[Beta]]**: a maybe. (stated)",
        '  waiting: "Decide on the beta venue"',
        "  reason: maybe later",
    ])
    _apply(vault)
    by_key = {_front(p)["key"]: _front(p) for p in _human(vault)}
    lease = by_key["Alpha|sign-the-alpha-office-lease"]
    assert lease["waiting"] == "Sign the alpha office lease" and lease["requested"] == "remind me"
    assert "reason" not in by_key["Beta|decide-on-the-beta-venue"]
