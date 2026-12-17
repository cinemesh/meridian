"""Typed note schemas and the identity check that runs after a fold.

references/schemas/<type>.yaml says, per note type, where the note lives (its folder-map row) and how
each frontmatter key and body section may change. bootstrap stamps them into the vault's schemas
folder (layout key `schemas`). scripts/fold_check.py compares the typed notes a pass changed with
the pre-pass commit and prints one `<note>\t<field>` line per `immutable` field that moved.

Every vault here is built in tmp_path; nothing is read from a real vault.
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
SCHEMAS = REPO / "references" / "schemas"
FOLD_CHECK = REPO / "scripts" / "fold_check.py"
BOOTSTRAP = REPO / "scripts" / "bootstrap_vault.py"
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))

import bootstrap_vault  # noqa: E402
import vault_layout  # noqa: E402
from test_folder_map import folder_map_rows  # noqa: E402

# The typed notes, less `experience`: the folder map has no row for it, and a type with no row is
# not guessed (folder-map.md rule 2).
TYPES = {"project", "person", "entity", "knowledge", "topic"}
OPS = {"immutable", "replace", "union", "append", "patch", "step"}
KEYS = ["type", "room", "path", "name", "fields", "sections", "overview"]

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _schema(t: str) -> dict:
    return yaml.safe_load((SCHEMAS / f"{t}.yaml").read_text(encoding="utf-8"))


# ---- the schema files -------------------------------------------------------------------------

def test_one_schema_per_type():
    assert sorted(p.stem for p in SCHEMAS.glob("*.yaml")) == sorted(TYPES)


@pytest.mark.parametrize("t", sorted(TYPES))
def test_schema_shape(t):
    s = _schema(t)
    assert list(s) == KEYS, list(s)
    assert s["type"] == t
    assert isinstance(s["fields"], dict) and s["fields"]
    assert isinstance(s["sections"], dict) and s["sections"]
    bad = {k: v for k, v in {**s["fields"], **s["sections"]}.items() if v not in OPS}
    assert not bad, bad
    assert "{summary}" in s["overview"] and "{name}" in s["overview"]


@pytest.mark.parametrize("t", sorted(TYPES))
def test_the_header_defines_every_op_once(t):
    # The header is the fold agent's only definition of the ops, so it names exactly OPS.
    head = (SCHEMAS / f"{t}.yaml").read_text(encoding="utf-8").split("\ntype:", 1)[0]
    defined = re.findall(r"^#   ([a-z]+) ", head, flags=re.M)
    assert sorted(defined) == sorted(OPS)


@pytest.mark.parametrize("t", sorted(TYPES))
def test_schema_matches_its_folder_map_row(t):
    _, rows = folder_map_rows()
    row = next(r for r in rows if r["type"].strip("`") == t)
    s = _schema(t)
    assert s["room"] == row["room"].strip("`")
    assert bootstrap_vault.fill(s["path"]) == row["path"].strip("`")
    assert s["name"] == row["name"].strip("`")
    # Folder names come from the layout: the reference names the room only by placeholder.
    assert s["path"].startswith("{{" + s["room"].upper() + "}}")


@pytest.mark.parametrize("t", sorted(TYPES))
def test_every_note_key_is_ruled_and_identity_is_immutable(t):
    f = _schema(t)["fields"]
    for key in ("type", "date", "tags", "ai-first", "summary"):
        assert key in f, key
    assert f["type"] == f["ai-first"] == "immutable"
    assert f["tags"] == "union"
    assert f["summary"] == "replace"
    assert _schema(t)["sections"].get("History") == "append"


def test_date_is_identity_except_on_topic_pages():
    # vault-schema.md: `date` is the day the note was made. The ingest fold re-dates a topic page on
    # every change (scripts/ingest/fold_prompt.md rule 7), so there it is the current value.
    for t in TYPES - {"topic"}:
        assert _schema(t)["fields"]["date"] == "immutable", t
    assert _schema("topic")["fields"]["date"] == "replace"
    assert _schema("topic")["fields"]["domain"] == "immutable"


def test_project_keys_follow_the_vault_schema():
    f = _schema("project")["fields"]
    assert f["status"] == "replace" and f["repo"] == "replace"
    # The nightly fold sets next: from an inbox item's `task: agent` line, and agent_next.py sets it
    # too (run-agent.ps1, R11): the newer source date wins, with no History line.
    assert f["next"] == f["next_updated"] == f["next_source"] == "step"
    head = (SCHEMAS / "project.yaml").read_text(encoding="utf-8").split("\ntype:", 1)[0]
    step = re.search(r"^#   step .*?(?=^#   [a-z]+ |^# [a-z])", head, flags=re.M | re.S).group(0)
    for words in ("task: agent", "agent_next.py", "newer", "History"):
        assert words in step, words


def test_sections_match_the_shipped_templates():
    project = _schema("project")["sections"]
    assert {"Key Decisions", "Recent Activity"} <= set(project)
    person = _schema("person")["sections"]
    assert {"Context", "Interactions"} <= set(person)
    topic = _schema("topic")["sections"]
    assert {"How to", "Why", "Gotchas", "Gaps and corrections", "Version notes", "Sources"} <= set(topic)


@pytest.mark.parametrize("t", sorted(TYPES))
def test_schema_files_are_ascii(t):
    bad = [n for n, ln in enumerate((SCHEMAS / f"{t}.yaml").read_text(encoding="utf-8").splitlines(), 1) if not ln.isascii()]
    assert not bad, bad


# ---- the layout key and the bootstrap stamp ---------------------------------------------------

def test_layout_has_the_schemas_folder():
    assert vault_layout.LAYOUT["schemas"] == "_system/schemas"
    assert vault_layout.SCHEMAS == "_system/schemas"


def _boot(v: Path, *extra):
    r = subprocess.run([sys.executable, str(BOOTSTRAP), "--path", str(v), "--name", "Test Owner", *extra],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def test_bootstrap_stamps_every_schema_with_the_layout_filled_in(tmp_path):
    v = tmp_path / "Vault"
    _boot(v)
    stamped = v / "_system" / "schemas"
    assert sorted(p.name for p in stamped.iterdir()) == sorted(f"{t}.yaml" for t in TYPES)
    for t in TYPES:
        text = (stamped / f"{t}.yaml").read_text(encoding="utf-8")
        assert text == bootstrap_vault.fill((SCHEMAS / f"{t}.yaml").read_text(encoding="utf-8"))
        assert "{{" not in text
    assert yaml.safe_load((stamped / "topic.yaml").read_text(encoding="utf-8"))["path"] == "Knowledge/<Domain>"


def test_bootstrap_keeps_an_edited_schema_unless_forced(tmp_path):
    v = tmp_path / "Vault"
    _boot(v)
    p = v / "_system" / "schemas" / "person.yaml"
    p.write_text("mine\n", encoding="utf-8")
    _boot(v)
    assert p.read_text(encoding="utf-8") == "mine\n"
    r = _boot(v, "--force")
    assert p.read_text(encoding="utf-8") != "mine\n"
    assert "replaced: _system/schemas/person.yaml" in r.stdout


def test_bootstrap_schemas_folder_follows_the_layout(tmp_path, monkeypatch):
    monkeypatch.setitem(vault_layout.LAYOUT, "schemas", "_system/Types")
    v = tmp_path / "Vault"
    bootstrap_vault.bootstrap(v, "Test Owner")
    assert (v / "_system" / "Types" / "project.yaml").is_file()
    assert not (v / "_system" / "schemas").exists()


# ---- fold_check.py ----------------------------------------------------------------------------

def _git(v: Path, *args) -> str:
    r = subprocess.run(["git", "-C", str(v), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _note(v: Path, rel: str, front: str, body: str = "## For future agent\n\nA note.\n") -> None:
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(f"---\n{front.strip()}\n---\n\n{body}".encode())


def _commit(v: Path, msg: str) -> str:
    _git(v, "add", "-A")
    _git(v, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)
    return _git(v, "rev-parse", "HEAD")


def _check(v: Path, since: str, *extra):
    return subprocess.run([sys.executable, str(FOLD_CHECK), "--vault", str(v), "--since", since, *extra],
                          capture_output=True, text=True, encoding="utf-8")


PERSON = "type: person\ndate: 2026-01-05\ntags: [person]\nai-first: true\nrole: engineer"
PROJECT = "type: project\ndate: 2026-02-01\ntags: [project]\nai-first: true\nstatus: active"
TOPIC = "type: topic\ndomain: audio\ndate: 2026-03-01\ntags: [audio]\nai-first: true\nsources: 1"
DAILY = "type: daily\ndate: 2026-03-02\ntags: [daily]\nai-first: true"


@pytest.fixture
def vault(tmp_path):
    """A bootstrapped vault in git with four notes, and its pre-pass commit."""
    v = tmp_path / "Vault"
    bootstrap_vault.bootstrap(v, "Test Owner")
    _note(v, "Knowledge/Ada Lovelace.md", PERSON)
    _note(v, "Projects/Alpha.md", PROJECT)
    _note(v, "Knowledge/Audio/Mixing.md", TOPIC)
    _note(v, "Journal/2026-03-02.md", DAILY)
    _git(v, "init", "-q")
    _git(v, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    _git(v, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "pre-pass")
    return v, _git(v, "rev-parse", "HEAD")


@needs_git
def test_no_change_no_finding(vault):
    v, head = vault
    r = _check(v, head)
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""


@needs_git
def test_a_changed_identity_field_is_one_finding_and_exit_0(vault):
    v, head = vault
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("2026-01-05", "2026-04-01"))
    r = _check(v, head)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["Knowledge/Ada Lovelace\tdate"]


@needs_git
def test_replace_union_and_unruled_keys_may_change(vault):
    v, head = vault
    front = PERSON.replace("engineer", "manager").replace("[person]", "[person, audio]") + "\nmood: fine"
    _note(v, "Knowledge/Ada Lovelace.md", front, "## For future agent\n\nRewritten.\n")
    _note(v, "Knowledge/Audio/Mixing.md", TOPIC.replace("2026-03-01", "2026-05-01").replace("sources: 1", "sources: 2"))
    r = _check(v, head)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@needs_git
def test_removed_and_retyped_identity_fields_are_findings(vault):
    v, head = vault
    _note(v, "Projects/Alpha.md", PROJECT.replace("date: 2026-02-01\n", ""))
    _note(v, "Knowledge/Audio/Mixing.md", TOPIC.replace("type: topic", "type: knowledge").replace("audio\n", "video\n", 1))
    out = _check(v, head).stdout.splitlines()
    assert out == ["Knowledge/Audio/Mixing\tdomain", "Knowledge/Audio/Mixing\ttype", "Projects/Alpha\tdate"]


@needs_git
def test_a_first_set_identity_field_is_not_a_finding(vault):
    v, head = vault
    _note(v, "Projects/Beta.md", "type: project\ntags: [project]")
    _git(v, "add", "-A")
    _git(v, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "beta")
    base = _git(v, "rev-parse", "HEAD")
    _note(v, "Projects/Beta.md", "type: project\ndate: 2026-06-01\ntags: [project]\nai-first: true")
    r = _check(v, base)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@needs_git
def test_requoting_a_value_is_not_a_change(vault):
    v, head = vault
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("date: 2026-01-05", 'date: "2026-01-05"')
          .replace("ai-first: true", "ai-first: yes"))
    r = _check(v, head)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@needs_git
def test_untyped_and_new_notes_are_skipped(vault):
    v, _ = vault
    _note(v, "Journal/2026-03-03.md", DAILY)
    base = _commit(v, "a second daily")
    _note(v, "Journal/2026-03-02.md", DAILY.replace("2026-03-02", "2026-03-09"))  # no schema for daily
    (v / "Journal" / "2026-03-03.md").unlink()  # so an untyped note may go
    _note(v, "Knowledge/Brand New.md", PERSON)  # not in the pre-pass commit
    _git(v, "add", "-A")  # tracked now, still new since the commit
    r = _check(v, base)
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


# A renamed or deleted typed note is a finding of its own kind: the field column holds a marker in
# parentheses, which no schema key is.

@needs_git
def test_a_deleted_typed_note_is_one_finding(vault):
    v, head = vault
    (v / "Projects" / "Alpha.md").unlink()
    r = _check(v, head)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["Projects/Alpha\t(deleted)"]


@needs_git
def test_a_renamed_typed_note_is_found_and_still_checked_under_its_new_path(vault):
    v, head = vault
    _git(v, "mv", "Knowledge/Ada Lovelace.md", "Knowledge/Ada King.md")
    _note(v, "Knowledge/Ada King.md", PERSON.replace("2026-01-05", "2026-04-01"))
    (v / "Archive").mkdir(exist_ok=True)
    _git(v, "mv", "Projects/Alpha.md", "Archive/Alpha.md")
    r = _check(v, head)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        "Archive/Alpha\t(renamed from Projects/Alpha)",
        "Knowledge/Ada King\t(renamed from Knowledge/Ada Lovelace)",
        "Knowledge/Ada King\tdate",
    ]


@needs_git
def test_an_unstaged_move_reads_as_a_deletion(vault):
    # git sees no new path until it is added, so the old one is reported gone: still a finding.
    v, head = vault
    (v / "Projects" / "Alpha.md").rename(v / "Projects" / "Alpha 2.md")
    assert _check(v, head).stdout.splitlines() == ["Projects/Alpha\t(deleted)"]


@needs_git
def test_an_upper_case_md_suffix_is_a_note_too(vault):
    v, head = vault
    _note(v, "Knowledge/Shout.MD", PERSON)
    base = _commit(v, "shout")
    _note(v, "Knowledge/Shout.MD", PERSON.replace("type: person", "type: entity"))
    assert _check(v, base).stdout.splitlines() == ["Knowledge/Shout\ttype"]


@needs_git
def test_changes_committed_after_the_pre_pass_commit_count_too(vault):
    v, head = vault
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("type: person", "type: entity"))
    _git(v, "add", "-A")
    _git(v, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "pass")
    assert _check(v, head).stdout.splitlines() == ["Knowledge/Ada Lovelace\ttype"]


@needs_git
def test_unreadable_frontmatter_reports_each_identity_field(vault):
    v, head = vault
    (v / "Knowledge" / "Ada Lovelace.md").write_bytes(b"No frontmatter any more.\n")
    out = _check(v, head).stdout.splitlines()
    assert out == [f"Knowledge/Ada Lovelace\t{k}" for k in ("ai-first", "date", "type")]


def _edit_schema(v: Path, t: str, old: str, new: str) -> None:
    p = v / "_system" / "schemas" / f"{t}.yaml"
    text = p.read_bytes().decode("utf-8")
    assert old in text
    p.write_bytes(text.replace(old, new).encode())


@needs_git
def test_the_vault_copy_of_a_schema_at_the_commit_wins(vault):
    v, _ = vault
    _edit_schema(v, "person", "role: replace", "role: immutable")
    base = _commit(v, "owner makes role identity")
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("engineer", "manager"))
    assert _check(v, base).stdout.splitlines() == ["Knowledge/Ada Lovelace\trole"]


@needs_git
def test_a_pass_that_edits_a_vault_schema_does_not_weaken_the_check(vault):
    v, head = vault
    _edit_schema(v, "person", "date: immutable", "date: replace")
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("2026-01-05", "2026-04-01"))
    assert _check(v, head).stdout.splitlines() == ["Knowledge/Ada Lovelace\tdate"]


@needs_git
def test_a_pass_that_deletes_the_vault_schemas_does_not_switch_the_check_off(vault):
    v, head = vault
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("type: person", "type: entity"))
    shutil.rmtree(v / "_system" / "schemas")
    _note(v, "Projects/Alpha.md", PROJECT.replace("type: project", "type: idea"))
    assert _check(v, head).stdout.splitlines() == ["Knowledge/Ada Lovelace\ttype", "Projects/Alpha\ttype"]


@needs_git
def test_the_plugin_schema_stands_in_for_each_type_the_vault_lacks(vault):
    v, _ = vault
    (v / "_system" / "schemas" / "project.yaml").unlink()
    _edit_schema(v, "person", "role: replace", "role: immutable")
    base = _commit(v, "a partial schemas folder")
    _note(v, "Projects/Alpha.md", PROJECT.replace("type: project", "type: idea"))
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("engineer", "manager"))
    assert _check(v, base).stdout.splitlines() == ["Knowledge/Ada Lovelace\trole", "Projects/Alpha\ttype"]


@needs_git
def test_the_plugin_schemas_stand_in_when_the_vault_has_none(vault):
    v, _ = vault
    shutil.rmtree(v / "_system" / "schemas")
    base = _commit(v, "no schemas")
    _note(v, "Projects/Alpha.md", PROJECT.replace("type: project", "type: idea"))
    assert _check(v, base).stdout.splitlines() == ["Projects/Alpha\ttype"]


@needs_git
def test_an_unreadable_vault_schema_falls_back_to_the_plugin(vault):
    v, _ = vault
    (v / "_system" / "schemas" / "person.yaml").write_bytes(b"fields: [unclosed\n")
    base = _commit(v, "broken schema")
    _note(v, "Knowledge/Ada Lovelace.md", PERSON.replace("2026-01-05", "2026-04-01"))
    r = _check(v, base)
    assert r.stdout.splitlines() == ["Knowledge/Ada Lovelace\tdate"]
    assert "person.yaml" in r.stderr


@needs_git
def test_crlf_and_non_ascii_names(vault):
    v, head = vault
    name = "Knowledge/Caf\u00e9 Ops.md"
    _note(v, name, PERSON)
    _git(v, "add", "-A")
    _git(v, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "cafe")
    base = _git(v, "rev-parse", "HEAD")
    text = f"---\n{PERSON.replace('2026-01-05', '2026-09-09')}\n---\n\nBody.\n".replace("\n", "\r\n")
    (v / name).write_bytes(text.encode())
    r = _check(v, base)
    assert r.stdout.splitlines() == ["Knowledge/Caf\u00e9 Ops\tdate"], r.stderr


@needs_git
def test_a_bad_commit_or_a_vault_outside_git_exits_1(vault, tmp_path):
    v, _ = vault
    r = _check(v, "no-such-commit")
    assert r.returncode == 1 and "no-such-commit" in r.stderr and r.stdout == ""
    plain = tmp_path / "plain"
    plain.mkdir()
    r = _check(plain, "HEAD")
    assert r.returncode == 1 and r.stdout == ""


def test_missing_arguments_exit_2():
    r = subprocess.run([sys.executable, str(FOLD_CHECK), "--vault", "."], capture_output=True, text=True)
    assert r.returncode == 2
    assert "usage:" in r.stderr and "--since" in r.stderr


def test_findings_module_interface(tmp_path):
    import fold_check

    assert callable(fold_check.findings) and callable(fold_check.main)
    # With no commit only the plugin's schemas are read.
    assert fold_check.identity_keys(tmp_path, None, "person") == {"type", "date", "ai-first"}
    assert fold_check.identity_keys(tmp_path, None, "daily") is None
    assert fold_check.identity_keys(tmp_path, None, "../person") is None
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", fold_check._plain(dt.date(2026, 1, 5)))


# ---- vault-schema.md --------------------------------------------------------------------------

def test_vault_schema_names_the_schemas_folder_and_every_ruled_key():
    text = (REPO / "references" / "vault-schema.md").read_text(encoding="utf-8")
    system = next(p for p in text.split("\n\n") if "`_system/` holds" in p)
    assert "`schemas/`" in system
    for t in TYPES:
        assert f"`{t}`" in system, t
    keys = sorted({k for t in TYPES for k in _schema(t)["fields"]})
    missing = [k for k in keys if f"`{k}`" not in text]
    assert not missing, missing
