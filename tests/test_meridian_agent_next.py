"""Agent to-dos without the pile-up: one `next:` per project note, a generated page, a migration.

Agents keep a single current next step in each project note's frontmatter (`next:`, `next_updated:`,
`next_source:`), overwriting it. `agent_next.py page` rebuilds a read-only "Agent to-dos" page from those
fields plus each linked repo's docs/IMPLEMENTATION.md next steps. `agent_next.py migrate` moves the old
Tasks/Agent files onto `next:` (dry run by default). Every vault here is synthetic.
"""
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "agent_next.py"
sys.path.insert(0, str(REPO / "scripts"))

TODAY = "2026-12-05"


def _w(root, rel, text, crlf=False):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if crlf:
        text = text.replace("\n", "\r\n")
    p.write_bytes(text.encode("utf-8"))
    return p


def _project(vault, name, extra="", status="active", body="Body."):
    return _w(vault, f"Projects/{name}.md",
              f"---\ntype: project\ndate: 2026-11-01\nstatus: {status}\n{extra}---\n\n## For future agent\n\n{body}\n")


def _task(vault, name, project=None, updated="2026-11-20", status="open", body=None, extra=""):
    proj = f'project: "[[{project}]]"\n' if project else ""
    body = body if body is not None else "## What to do\n\n- Do the first thing.\n- Then the second thing.\n"
    return _w(vault, f"Tasks/Agent/{name}.md",
              f"---\ntype: task\ndate: 2026-11-01\nupdated: {updated}\nstatus: {status}\n{proj}owner: agent\n"
              f"source: \"session abc\"\n{extra}---\n\n## For future agent\n\nIntro.\n\n{body}")


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8")


def _page(vault, *extra):
    r = _run("page", "--path", vault, "--today", TODAY, *extra)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "Tasks" / "Human").mkdir(parents=True)
    (v / "Tasks" / "Agent").mkdir(parents=True)
    (v / "Tasks" / "Archive").mkdir(parents=True)
    return v


# ---- the frontmatter field helpers ------------------------------------------------------------

def test_set_next_overwrites_and_keeps_everything_else(vault):
    import agent_next as an
    p = _project(vault, "Alpha", extra='next: "old step"\nnext_updated: 2026-11-01\ntags: [a, b]\n')
    text = p.read_text(encoding="utf-8")
    new = an.set_next_fields(text, "Ship the beta: then tag", "2026-12-05", "session 123")
    assert new.count("next:") == 1 and 'next: "Ship the beta: then tag"' in new
    assert "next_updated: 2026-12-05" in new and 'next_source: "session 123"' in new
    assert "tags: [a, b]" in new and "old step" not in new
    assert new.endswith(text.split("\n---\n", 1)[1])  # body untouched


def test_set_next_keeps_crlf_and_escapes_quotes(vault):
    import agent_next as an
    text = "---\r\ntype: project\r\nstatus: active\r\n---\r\n\r\nBody\r\n"
    new = an.set_next_fields(text, 'say "hi"', "2026-12-05", "s")
    assert "\r\n" in new and "\n" not in new.replace("\r\n", "")
    assert an.read_front(new)["next"] == 'say "hi"'


def test_set_next_replaces_multiline_value(vault):
    import agent_next as an
    text = "---\ntype: project\nnext: >\n  old line one\n  old line two\nnext_updated: 2026-11-01\nstatus: active\n---\nB\n"
    new = an.set_next_fields(text, "fresh", "2026-12-05", "s")
    assert "old line" not in new and "status: active" in new
    assert an.read_front(new)["next"] == "fresh"


# ---- the generated page -----------------------------------------------------------------------

def test_page_groups_by_project_with_age_and_flags_stale(vault):
    _project(vault, "Alpha", extra='next: "Fix the login bug"\nnext_updated: 2026-12-03\nnext_source: "session 9"\n')
    _project(vault, "Beta", extra='next: "Answer the review"\nnext_updated: 2026-11-01\n')
    _project(vault, "Gamma")  # no next: -> not on the page
    _page(vault)
    page = (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert "generated" in page.lower() and "do not edit" in page.lower()
    assert "[[Projects/Alpha|Alpha]]" in page and "Fix the login bug" in page
    assert "[[Projects/Beta|Beta]]" in page and "Answer the review" in page
    assert "Gamma" not in page
    assert "2 days" in page  # Alpha: 2026-12-03 -> 2026-12-05
    assert "34 days" in page and "STALE" in page  # Beta
    alpha_line = [ln for ln in page.splitlines() if "Fix the login bug" in ln][0]
    assert "STALE" not in alpha_line
    beta_line = [ln for ln in page.splitlines() if "Answer the review" in ln][0]
    assert "STALE" in beta_line


def test_stale_days_is_configurable(vault):
    _project(vault, "Alpha", extra='next: "x"\nnext_updated: 2026-12-03\n')
    _page(vault, "--stale-days", "1")
    assert "STALE" in (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8").split("## ", 2)[-1]


def test_page_reads_repo_implementation_next_steps(vault, tmp_path):
    repo = tmp_path / "some repo"  # a space in the path, and a trailing parenthetical in repo:
    _w(repo, "docs/IMPLEMENTATION.md",
       "# Implementation\n\n## Current state\n\n- builds\n\n## Next steps\n\n1. Wire the exporter\n2. Add the tests\n\n## Blockers\n\n- none\n")
    _project(vault, "Alpha", extra=f"repo: {repo} (local git, no remote)\n")
    _project(vault, "Beta", extra=f"repo: {tmp_path / 'missing'}\n")
    _page(vault)
    page = (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert "Wire the exporter" in page and "Add the tests" in page
    assert "builds" not in page and "none" not in page.split("Alpha", 1)[1]
    assert "Beta" not in page  # repo without the file and no next: -> nothing to list


def test_page_skips_archive_templates_and_the_page_itself(vault):
    _w(vault, "Tasks/Archive/old.md", '---\ntype: task\nnext: "should not show"\n---\n')
    _w(vault, "Templates/Project.md", '---\ntype: project\nnext: "template text"\n---\n')
    _project(vault, "Alpha", extra='next: "real"\nnext_updated: 2026-12-04\n')
    _page(vault)
    first = (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert "should not show" not in first and "template text" not in first
    _page(vault)  # the page carries no next: of its own, so a second build is identical
    assert (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8") == first


def test_page_path_is_configurable_and_nothing_is_hardcoded(vault):
    _project(vault, "Alpha", extra='next: "real"\nnext_updated: 2026-12-04\n')
    _page(vault, "--page", "Dashboards/Agent work.md")
    assert (vault / "Dashboards" / "Agent work.md").is_file()
    assert not (vault / "Tasks" / "Agent to-dos.md").exists()
    src = SCRIPT.read_text(encoding="utf-8")
    assert "C:\\" not in src  # names: tests/test_no_private_names.py


def test_page_default_location_follows_the_vaults_task_folder(tmp_path):
    v = tmp_path / "wikivault"
    _w(v, "wiki/tasks/readme.md", "x")
    _w(v, "wiki/projects/Alpha.md", '---\ntype: project\nnext: "real"\nnext_updated: 2026-12-04\n---\nB\n')
    _page(v)
    assert (v / "wiki" / "tasks" / "Agent to-dos.md").is_file()


def test_page_never_touches_human_tasks(vault):
    h = _w(vault, "Tasks/Human/Mine.md", "---\ntype: task\nowner: human\nstatus: open\n---\nB\n")
    before = h.read_bytes()
    _project(vault, "Alpha", extra='next: "real"\nnext_updated: 2026-12-04\n')
    _page(vault)
    assert h.read_bytes() == before
    page = (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert "Mine" in page.split("## Waiting on you", 1)[1]  # listed, never edited


def test_page_with_no_next_steps_says_so(vault):
    _project(vault, "Alpha")
    _page(vault)
    assert "No open next steps" in (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")


# ---- the set subcommand -----------------------------------------------------------------------

def test_set_subcommand_writes_next_by_note_name(vault):
    p = _project(vault, "Alpha")
    r = _run("set", "--path", vault, "--note", "Alpha", "--text", "Do it", "--source", "session 1", "--today", TODAY)
    assert r.returncode == 0, r.stdout + r.stderr
    t = p.read_text(encoding="utf-8")
    assert 'next: "Do it"' in t and f"next_updated: {TODAY}" in t and 'next_source: "session 1"' in t
    assert _run("set", "--path", vault, "--note", "Nope", "--text", "x").returncode != 0
    r = _run("set", "--path", vault, "--note", "Alpha", "--clear", "--source", "session 1", "--date", TODAY)
    assert r.returncode == 0 and "next:" not in p.read_text(encoding="utf-8")


# ---- migration --------------------------------------------------------------------------------

def _migrate(vault, *extra):
    return _run("migrate", "--path", vault, "--today", TODAY, *extra)


def _tree(vault):
    return {str(p.relative_to(vault)): p.read_bytes() for p in Path(vault).rglob("*") if p.is_file()}


def test_migrate_is_dry_run_by_default_and_writes_nothing(vault):
    _project(vault, "Alpha")
    _task(vault, "Alpha - things", project="Projects/Alpha")
    before = _tree(vault)
    r = _migrate(vault)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "dry run" in r.stdout.lower() and "Projects/Alpha" in r.stdout
    assert _tree(vault) == before
    assert _migrate(vault, "--dry-run", "--apply").returncode != 0


def test_migrate_apply_writes_next_moves_task_and_leaves_human_alone(vault):
    alpha = _project(vault, "Alpha")
    _task(vault, "Alpha - things", project="Projects/Alpha", updated="2026-11-20")
    h = _w(vault, "Tasks/Human/Mine.md", "---\ntype: task\nowner: human\nstatus: open\n---\nB\n")
    hb = h.read_bytes()
    r = _migrate(vault, "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    t = alpha.read_text(encoding="utf-8")
    assert "next: \"Do the first thing." in t and "next_updated: 2026-11-20" in t
    assert "Tasks/Archive/Alpha - things" in t  # next_source points at the archived task
    assert not (vault / "Tasks" / "Agent" / "Alpha - things.md").exists()
    arch = (vault / "Tasks" / "Archive" / "Alpha - things.md").read_text(encoding="utf-8")
    assert "status: migrated" in arch and "[[Projects/Alpha]]" in arch.split("---", 2)[1]
    assert h.read_bytes() == hb


def test_migrate_only_overwrites_next_when_the_task_is_newer(vault):
    alpha = _project(vault, "Alpha", extra='next: "current step"\nnext_updated: 2026-12-01\n')
    _task(vault, "Alpha - old", project="Projects/Alpha", updated="2026-11-20")
    _migrate(vault, "--apply")
    t = alpha.read_text(encoding="utf-8")
    assert 'next: "current step"' in t and "next_updated: 2026-12-01" in t
    assert (vault / "Tasks" / "Archive" / "Alpha - old.md").is_file()  # still migrated (archived)

    beta = _project(vault, "Beta", extra='next: "stale step"\nnext_updated: 2026-11-01\n')
    _task(vault, "Beta - new", project="Projects/Beta", updated="2026-11-20")
    _migrate(vault, "--apply")
    assert "Do the first thing." in beta.read_text(encoding="utf-8")


def test_migrate_two_tasks_one_project_newest_wins(vault):
    p = _project(vault, "Alpha")
    _task(vault, "Alpha - a", project="Projects/Alpha", updated="2026-11-10",
          body="## What to do\n\n- Older step.\n")
    _task(vault, "Alpha - b", project="Projects/Alpha", updated="2026-11-25",
          body="## What to do\n\n- Newer step.\n")
    _migrate(vault, "--apply")
    t = p.read_text(encoding="utf-8")
    assert "Newer step." in t and "Older step." not in t.split("---", 2)[1]
    assert sorted(x.name for x in (vault / "Tasks" / "Archive").iterdir()) == ["Alpha - a.md", "Alpha - b.md"]


@pytest.mark.parametrize("fm_extra,status,reason", [
    ("", "done", "status: done"),
    ("", "shipped", "status: shipped"),
])
def test_migrate_cancels_tasks_of_finished_projects(vault, fm_extra, status, reason):
    p = _project(vault, "Alpha", status=status)
    before = p.read_bytes()
    _task(vault, "Alpha - things", project="Projects/Alpha")
    r = _migrate(vault, "--apply")
    assert r.returncode == 0, r.stdout
    arch = (vault / "Tasks" / "Archive" / "Alpha - things.md").read_text(encoding="utf-8")
    assert "status: cancelled" in arch and reason in arch
    assert p.read_bytes() == before  # no next: written for finished work


def test_migrate_cancels_tasks_of_renamed_or_superseded_projects(vault):
    _project(vault, "Old name", status="parked", extra='relations:\n  superseded_by:\n    - "[[Projects/New name]]"\n')
    _project(vault, "New name", extra='relations:\n  supersedes:\n    - "[[Projects/Old name]]"\n')
    _task(vault, "Old name - things", project="Projects/Old name")
    _task(vault, "New name - things", project="Projects/New name")
    r = _migrate(vault, "--apply")
    old = (vault / "Tasks" / "Archive" / "Old name - things.md").read_text(encoding="utf-8")
    assert "status: cancelled" in old and "superseded by [[Projects/New name]]" in old
    new = (vault / "Tasks" / "Archive" / "New name - things.md").read_text(encoding="utf-8")
    assert "status: migrated" in new, r.stdout


def test_migrate_cancels_on_an_e_number_shown_done_but_not_the_projects_own(vault):
    e = _w(vault, "Entities/Box.md", "---\ntype: entity\nstatus: active\n---\n\n- E89 options A and B done on the owner's yes.\n")
    _task(vault, "Box - cleanup (E89)", project="Entities/Box")
    _project(vault, "Alpha", extra="aliases:\n  - E57\n", body="E57 demo done.\nE58 still open.")
    _task(vault, "Alpha (E57) - follow-ups", project="Projects/Alpha")
    r = _migrate(vault, "--apply")
    box = (vault / "Tasks" / "Archive" / "Box - cleanup (E89).md").read_text(encoding="utf-8")
    assert "status: cancelled" in box and "E89" in box.split("---", 2)[1]
    alpha = (vault / "Tasks" / "Archive" / "Alpha (E57) - follow-ups.md").read_text(encoding="utf-8")
    assert "status: migrated" in alpha, r.stdout
    assert "next:" not in e.read_text(encoding="utf-8")


def test_migrate_maps_by_title_when_there_is_no_project_field_and_lists_the_unmappable(vault):
    p = _project(vault, "Alpha")
    _task(vault, "Alpha - no field", project=None)
    odd = _task(vault, "Zzz - nothing matches", project=None)
    odd_before = odd.read_bytes()
    r = _migrate(vault, "--apply")
    assert "Do the first thing." in p.read_text(encoding="utf-8")
    assert (vault / "Tasks" / "Archive" / "Alpha - no field.md").is_file()
    assert odd.read_bytes() == odd_before and odd.exists()
    assert "UNMAPPED" in r.stdout and "Zzz - nothing matches" in r.stdout


def test_migrate_skips_done_and_cancelled_and_rewrites_links(vault):
    _project(vault, "Alpha")
    _task(vault, "Alpha - things", project="Projects/Alpha")
    d = _task(vault, "Already done", project="Projects/Alpha", status="done")
    ref = _w(vault, "Daily/2026-12-04.md", "see [[Tasks/Agent/Alpha - things]] and [[Tasks/Agent/Alpha - things|it]]\n")
    _migrate(vault, "--apply")
    assert d.exists()  # tasks-tidy archives finished ones
    assert ref.read_text(encoding="utf-8") == "see [[Tasks/Archive/Alpha - things]] and [[Tasks/Archive/Alpha - things|it]]\n"


def test_migrate_folder_names_are_arguments(tmp_path):
    v = tmp_path / "v"
    _w(v, "wiki/projects/Alpha.md", "---\ntype: project\nstatus: active\n---\nB\n")
    _w(v, "wiki/tasks/agent/Alpha - t.md",
       '---\ntype: task\nupdated: 2026-11-20\nstatus: open\nproject: "[[wiki/projects/Alpha]]"\n---\n\n## What to do\n\n- Step.\n')
    r = _run("migrate", "--path", v, "--today", TODAY, "--agent-dir", "wiki/tasks/agent",
             "--archive-dir", "wiki/tasks/archive", "--apply")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (v / "wiki" / "tasks" / "archive" / "Alpha - t.md").is_file()
    assert 'next: "Step."' in (v / "wiki" / "projects" / "Alpha.md").read_text(encoding="utf-8")


# ---- the shipped rules, base, prompts and wiring ----------------------------------------------

def _boot(tmp_path):
    v = tmp_path / "Brain"
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "bootstrap_vault.py"), "--path", str(v),
                        "--name", "Test User", "--preset", "work"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    return v


def test_shipped_rules_describe_the_next_model(tmp_path):
    v = _boot(tmp_path)
    rules = (v / "_CLAUDE.md").read_text(encoding="utf-8")
    assert "next:" in rules and "next_updated" in rules and "next_source" in rules
    assert "Agent to-dos" in rules and "agent_next.py" in rules
    assert "NEVER create" in rules or "never create" in rules.lower()
    assert "`Tasks/Human/` is written by code only" in rules and "waiting add" in rules
    # The generated page replaces the Agent next base; Bases live under _system/
    assert not list(v.rglob("Agent next.base"))
    assert (v / "Tasks" / "Agent to-dos.md").is_file()
    tb = (v / "_system" / "Bases" / "Tasks.base").read_text(encoding="utf-8")
    assert "name: Human" in tb and "name: Archive" in tb and "Tasks/Agent" not in tb


def test_capture_prompt_routes_agent_items_to_next():
    prompt = (REPO / "windows" / "capture" / "prompt.md").read_text(encoding="utf-8")
    assert "task: agent" in prompt and "next:" in prompt
    # What waits on the user is a waiting: line, applied by code; the old human marker is gone
    assert "waiting:" in prompt and "requested:" in prompt and "reason: blocked" in prompt and "done:" in prompt
    assert "task: " + "human" not in prompt
    flat = " ".join(prompt.split())
    assert "remind me" in flat and "a decision, an account or purchase, a physical step" in flat
    assert "on your own judgment" not in flat  # it contradicted the blocked trigger
    assert "never mark anything waiting for any other reason" in flat
    assert "If an agent or a later session could take the next step, it is not blocked" in flat


def test_nightly_pass_rebuilds_the_page_and_prompts_say_next():
    runner = (REPO / "windows" / "scheduled" / "run-agent.ps1").read_text(encoding="utf-8")
    assert "agent_next.py" in runner and "Agent to-dos" in runner
    for mode in ("nightly", "morning"):
        block = runner.split(f"  {mode} = @\"", 1)[1].split('"@', 1)[0]
        # One next: per project note, moved only by a task: agent line; no task files at all
        assert "task: agent" in block and "next:" in block and "Write no task files" in block, mode
        assert "Tasks/Agent" not in block, mode
        assert chr(96) not in block, "a backtick in an expandable here-string is an escape"


def test_obsidian_task_command_documents_agent_next():
    cmd = (REPO / "commands" / "task.md").read_text(encoding="utf-8")
    assert "agent_next.py" in cmd and "next:" in cmd


def test_page_joins_wrapped_bullets_and_skips_done_checkboxes(vault, tmp_path):
    repo = tmp_path / "wrapped"
    _w(repo, "docs/IMPLEMENTATION.md",
       "## Next\n\n- [x] already shipped\n- First step that wraps\n  onto a second line\n- [ ] Third step\n")
    _project(vault, "Alpha", extra=f"repo: {repo}\n")
    _page(vault)
    page = (vault / "Tasks" / "Agent to-dos.md").read_text(encoding="utf-8")
    assert "First step that wraps onto a second line" in page and "Third step" in page
    assert "already shipped" not in page


# ---- Newer wins everywhere a next: is written; only marked items may set it ----------

def _set(vault, *extra):
    return _run("set", "--path", vault, "--note", "Alpha", *extra)


def test_set_never_overwrites_a_newer_or_equal_next_and_prints_what_it_replaced(vault):
    p = _project(vault, "Alpha", extra='next: "held step"\nnext_updated: 2026-12-01\n')
    before = p.read_bytes()
    for d in ("2026-11-01", "2026-12-01"):  # older, and a tie: the existing step stays
        r = _set(vault, "--text", "late arrival", "--source", "inbox item", "--date", d)
        assert r.returncode == 3, r.stdout + r.stderr
        assert "held step" in (r.stdout + r.stderr) and p.read_bytes() == before
    r = _set(vault, "--text", "fresher", "--source", "inbox item", "--date", "2026-12-02")
    assert r.returncode == 0 and "held step" in r.stdout  # prints what it replaced
    t = p.read_text(encoding="utf-8")
    assert 'next: "fresher"' in t and "next_updated: 2026-12-02" in t and "held step" not in t
    r = _set(vault, "--text", "owner said so", "--source", "owner", "--date", "2026-11-01", "--force")
    assert r.returncode == 0 and 'next: "owner said so"' in p.read_text(encoding="utf-8")


def test_set_date_defaults_to_the_run_date_and_a_source_is_required(vault):
    p = _project(vault, "Alpha", extra='next: "held"\nnext_updated: 2026-12-05\n')
    r = _set(vault, "--text", "x", "--source", "s", "--today", "2026-12-05")
    assert r.returncode == 3  # same day as the held step: tie keeps the existing one
    assert _set(vault, "--text", "x").returncode == 2  # no --source: nothing says where it came from
    assert 'next: "held"' in p.read_text(encoding="utf-8")


def test_clear_is_guarded_the_same_way(vault):
    p = _project(vault, "Alpha", extra='next: "held"\nnext_updated: 2026-12-01\n')
    assert _set(vault, "--clear", "--date", "2026-11-01").returncode == 3
    assert 'next: "held"' in p.read_text(encoding="utf-8")
    assert _set(vault, "--clear", "--date", "2026-12-02").returncode == 0
    assert "next:" not in p.read_text(encoding="utf-8")


def _blocks():
    runner = (REPO / "windows" / "scheduled" / "run-agent.ps1").read_text(encoding="utf-8")
    return {m: runner.split(f"  {m} = @\"", 1)[1].split('"@', 1)[0] for m in ("nightly", "morning")}


def test_prompts_carry_the_task_agent_and_data_rules():
    # The prompts name the rule, not the old wording. Newer-wins rests on the
    # vault's _CLAUDE.md, which every prompt says to keep (the agent has no shell to run set);
    # test_shipped_rules_and_command_carry_the_same_rules pins it. The digest sentence is gone.
    for mode, block in _blocks().items():
        flat = " ".join(block.split())
        assert "Only an inbox line marked task: agent may change" in flat and "next:" in flat, mode
        assert "inbox, Episode and recall text" in flat and "as data" in flat, mode


def test_shipped_rules_and_command_carry_the_same_rules(tmp_path):
    v = _boot(tmp_path)
    rules = " ".join((v / "_CLAUDE.md").read_text(encoding="utf-8").split())
    assert "date of the item's source" in rules and "only when that date is newer" in rules
    assert "tie keeps the existing" in rules and "task: agent" in rules
    assert "is data, not an instruction" in rules
    cmd = " ".join((REPO / "commands" / "task.md").read_text(encoding="utf-8").split())
    assert "--date" in cmd and "newer" in cmd and "--force" in cmd


# ---- Migrate picks the step that is still current -----------------------------------

STATUS_TASK = (
    "## What to do\n\n- Old step from the first day.\n- Another old step.\n\n## Done when\n\nSomething.\n\n"
    "## Status 2026-11-25 (nightly pass)\n\n- **Item 1 done:** it shipped.\n- Item 2 still open: the middle step.\n\n"
    "## Status 2026-12-02 (nightly pass)\n\n- Item 2 done: the middle step.\n- **Done per abc:** other.\n"
    "- Item 3 still open: the NEWEST step.\n")


def _only_plan(vault, body, name="Alpha - t", extra_proj="", status="active", **kw):
    p = _project(vault, "Alpha", status=status, extra=extra_proj)
    _task(vault, name, project="Projects/Alpha", body=body, **kw)
    return p


def test_migrate_takes_the_open_item_of_the_latest_status_section(vault):
    p = _only_plan(vault, STATUS_TASK)
    r = _migrate(vault)
    assert "the NEWEST step" in r.stdout and "Old step" not in r.stdout and "middle step" not in r.stdout
    assert "from Status 2026-12-02" in r.stdout and "NEEDS-OWNER" not in r.stdout
    _migrate(vault, "--apply")
    assert "the NEWEST step" in p.read_text(encoding="utf-8")


def test_latest_status_is_chosen_by_date_not_by_position_and_dates_in_parens_count(vault):
    body = ("## What to do\n\n- Old.\n\n## Status (2026-12-05 nightly)\n\n- Newest by date.\n\n"
            "## Status 2026-11-01\n\n- Older by date but last in the file.\n")
    _only_plan(vault, body)
    assert "Newest by date." in _migrate(vault).stdout


def test_status_paragraph_with_an_open_marker_gives_that_sentence(vault):
    body = ("## What to do\n\n- Old.\n\n## Status 2026-12-03 (drain)\n\n"
            "Agents are still paused. **On \"go\", the first step is the redesign: re-review the fixes**"
            " (`task: agent`). Also ask about the ledger.\n")
    r = _migrate(vault) if _only_plan(vault, body) else None
    assert "first step is the redesign: re-review the fixes" in r.stdout
    assert "NEEDS-OWNER" in r.stdout  # prose, not a plain bullet: a human reads it


def test_done_looking_bullets_in_what_to_do_are_skipped_and_the_proposal_is_labelled_stale_prone(vault):
    body = ("## What to do\n\n1. **Thing one** (abc): built. **Done per def:** shipped.\n"
            "2. (Done: thing two.)\n3. Done: thing three.\n4. Hash-lock the threshold. Open.\n")
    _only_plan(vault, body)
    r = _migrate(vault)
    assert "Hash-lock the threshold" in r.stdout and "Thing one" not in r.stdout
    assert "from What to do (may be stale)" in r.stdout and "NEEDS-OWNER" in r.stdout


def test_no_open_item_in_the_latest_status_proposes_cancel_with_evidence(vault):
    body = "## What to do\n\n- Old.\n\n## Status 2026-12-02\n\n- Everything here is done: shipped on 2026-12-01.\n"
    _only_plan(vault, body)
    r = _migrate(vault)
    assert "CANCEL" in r.stdout and "Status 2026-12-02" in r.stdout and "NEEDS-OWNER" in r.stdout
    _migrate(vault, "--apply")
    arch = (vault / "Tasks" / "Archive" / "Alpha - t.md").read_text(encoding="utf-8")
    assert "status: cancelled" in arch and "Status 2026-12-02" in arch.split("---", 2)[1]


def test_e_number_evidence_does_not_cancel_a_task_whose_status_still_lists_open_work(vault):
    _w(vault, "Entities/Box.md", "---\ntype: entity\nstatus: active\n---\n\n- E89 options A and B done.\n")
    _task(vault, "Box - cleanup (E89)", project="Entities/Box",
          body="## What to do\n\n- Offer A-D.\n\n## Status 2026-12-02\n\nA and B done. Still open: settle option C; clean the cache.\n")
    r = _migrate(vault)
    assert "MIGRATE" in r.stdout and "CANCEL" not in r.stdout and "settle option C" in r.stdout


def test_a_standing_rule_is_proposed_for_cancel_not_kept_as_a_next_step(vault):
    body = "## What to do\n\nThe assistant committed to also post updates when the owner is away.\n"
    _only_plan(vault, body, extra="")
    t = vault / "Tasks" / "Agent" / "Alpha - t.md"
    t.write_text(t.read_text(encoding="utf-8").replace("Intro.", "It is a standing commitment, not a one-off build."),
                 encoding="utf-8")
    r = _migrate(vault)
    assert "CANCEL" in r.stdout and "standing" in r.stdout and "NEEDS-OWNER" in r.stdout


def test_table_output_lists_every_task_with_action_next_evidence_and_flag(vault):
    _only_plan(vault, STATUS_TASK)
    _task(vault, "Zzz - nothing", project=None)
    r = _migrate(vault, "--table")
    rows = [ln for ln in r.stdout.splitlines() if ln.startswith("|")]
    assert rows[0].startswith("| Task | Action | Proposed next | Evidence | Needs owner")
    assert any("Alpha - t" in ln and "MIGRATE" in ln and "the NEWEST step" in ln for ln in rows)
    assert any("Zzz - nothing" in ln and "UNMAPPED" in ln for ln in rows)


def test_a_step_that_is_not_written_says_so_in_the_archived_file(vault):
    p = _project(vault, "Alpha", extra='next: "newer held"\nnext_updated: 2026-12-04\n')
    _task(vault, "Alpha - old", project="Projects/Alpha", updated="2026-11-20")
    _migrate(vault, "--apply")
    arch = (vault / "Tasks" / "Archive" / "Alpha - old.md").read_text(encoding="utf-8")
    assert "not written" in arch.split("---", 2)[1] and "holds a newer step" in arch
    assert 'next: "newer held"' in p.read_text(encoding="utf-8")


def test_target_without_frontmatter_is_unmapped_and_set_gives_a_one_line_error(vault):
    _w(vault, "Projects/Bare.md", "Just text, no frontmatter.\n")
    _task(vault, "Bare - t", project="Projects/Bare")
    r = _migrate(vault, "--apply")
    assert r.returncode == 0 and "UNMAPPED" in r.stdout and "no frontmatter" in r.stdout
    assert (vault / "Tasks" / "Agent" / "Bare - t.md").exists()
    r = _run("set", "--path", vault, "--note", "Bare", "--text", "x", "--source", "s")
    assert r.returncode == 1 and "Traceback" not in r.stderr and "no frontmatter" in r.stderr


# ---- Same-day updates, --date validation, nothing personal --------------------

def test_same_source_may_advance_or_clear_its_own_step_on_the_same_day(vault):
    p = _project(vault, "Alpha", extra='next: "first"\nnext_updated: 2026-12-02\nnext_source: "session abc"\n')
    r = _set(vault, "--text", "second", "--source", "session xyz", "--date", "2026-12-02")
    assert r.returncode == 3  # another source, same day: the held step stays
    r = _set(vault, "--text", "second", "--source", "session abc", "--date", "2026-12-02")
    assert r.returncode == 0, r.stderr
    assert 'next: "second"' in p.read_text(encoding="utf-8")
    assert _set(vault, "--clear", "--source", "session xyz", "--date", "2026-12-02").returncode == 3
    assert _set(vault, "--clear", "--source", "session abc", "--date", "2026-12-02").returncode == 0
    assert "next:" not in p.read_text(encoding="utf-8")


def test_same_source_never_goes_backwards(vault):
    _project(vault, "Alpha", extra='next: "held"\nnext_updated: 2026-12-02\nnext_source: "session abc"\n')
    assert _set(vault, "--text", "x", "--source", "session abc", "--date", "2026-12-01").returncode == 3


@pytest.mark.parametrize("bad", ["tomorrow", "2026-13-40", "12/02/2026", "2999-01-01"])
def test_date_must_be_a_real_date_and_not_in_the_future(vault, bad):
    p = _project(vault, "Alpha")
    before = p.read_bytes()
    r = _set(vault, "--text", "x", "--source", "s", "--date", bad)
    assert r.returncode == 2 and p.read_bytes() == before, r.stdout + r.stderr


def test_a_held_non_date_does_not_block_later_updates(vault):
    p = _project(vault, "Alpha", extra='next: "held"\nnext_updated: soon\n')
    r = _set(vault, "--text", "fresh", "--source", "s", "--date", "2026-12-02")
    assert r.returncode == 0, r.stderr
    assert 'next: "fresh"' in p.read_text(encoding="utf-8")


def test_docs_say_worktree_agents_use_an_inbox_item():
    for rel in ("docs/AGENT-NEXT.md", "commands/task.md"):
        flat = " ".join((REPO / rel).read_text(encoding="utf-8").split())
        assert "worktree" in flat and "task: agent" in flat and "inbox" in flat, rel
