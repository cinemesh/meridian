"""The per-note checks: orphans, frontmatter, tags, rooms, duplicates, empty
folders and template leftovers; plus the room table against references/folder-map.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _health_vault import REPO, health, of_type, paths, put, vault_layout, vault_scan


def _orphans(vault):
    import vault_health

    notes = vault_health.load_vault(vault)
    return sorted(f for i in vault_health.check_orphans(notes) for f in i["files"])


# ---- orphans ------------------------------------------------------------------------------------

def test_orphan_and_its_exemptions(tmp_path):
    put(tmp_path, "Knowledge/Lonely.md", "no links")
    put(tmp_path, "Journal/2026-12-01.md", "no links", fm="type: daily")
    put(tmp_path, "Knowledge/Sessions/x.md", "no links", fm="type: session")
    assert _orphans(tmp_path) == ["Knowledge/Lonely.md"]


def test_every_exempt_room_and_the_system_files(tmp_path):
    for rel in ("Sources/Library/a/b/source.md", "Sources/anything.md", "Tasks/Human/t.md", "Tasks/Agent to-dos.md",
                "_system/Notes/x.md", "_CLAUDE.md", "index.md", "log.md", "Home.md",
                "wiki/Knowledge/Sessions/old.md", "journal/lower.md"):
        put(tmp_path, rel, "no links")
    assert _orphans(tmp_path) == []


def test_a_root_note_named_like_an_exempt_folder_is_checked(tmp_path):
    for rel in ("Journal.md", "Sources.md", "Tasks.md", "Projects/index.md", "Knowledge/log.md"):
        put(tmp_path, rel, "no links")
    assert _orphans(tmp_path) == ["Journal.md", "Knowledge/log.md", "Projects/index.md", "Sources.md", "Tasks.md"]


def test_a_link_either_way_saves_a_note_but_a_self_link_does_not(tmp_path):
    put(tmp_path, "Knowledge/Out.md", "[[In]]")
    put(tmp_path, "Knowledge/In.md", "nothing")
    put(tmp_path, "Knowledge/Self.md", "[[Self]] [[#^x]] ^x")
    put(tmp_path, "Knowledge/ToGhost.md", "[[Ghost]]")
    assert _orphans(tmp_path) == ["Knowledge/Self.md", "Knowledge/ToGhost.md"]


def test_orphan_issues_carry_path_files_and_severity(tmp_path):
    put(tmp_path, "Knowledge/Lonely.md", "no links")
    (issue,) = of_type(health(tmp_path), "orphan")
    assert issue["severity"] == "info"
    assert issue["path"] == "Knowledge/Lonely.md" and issue["files"] == ["Knowledge/Lonely.md"]


# ---- frontmatter --------------------------------------------------------------------------------

def test_missing_and_unclosed_frontmatter(tmp_path):
    put(tmp_path, "Knowledge/None.md", "no block", fm=None)
    (tmp_path / "Knowledge/Open.md").write_text("---\ntype: knowledge\nno close\n", encoding="utf-8")
    put(tmp_path, "Knowledge/Fine.md", "ok")
    issues = of_type(health(tmp_path), "frontmatter")
    assert paths(issues) == ["Knowledge/None.md", "Knowledge/Open.md"]
    assert all(i["severity"] == "warning" for i in issues)
    assert len({i["message"] for i in issues}) == 2


def test_system_files_and_templates_need_no_frontmatter_but_lookalikes_do(tmp_path):
    for rel in ("_CLAUDE.md", "log.md", "index.md", "Home.md", "_system/Templates/Daily.md",
                "Changelog.md", "My index.md", "Projects/Home.md"):
        put(tmp_path, rel, "text", fm=None)
    issues = of_type(health(tmp_path), "frontmatter")
    assert paths(issues) == ["Changelog.md", "My index.md", "Projects/Home.md"]


def test_a_bom_before_the_block_is_fine(tmp_path):
    (tmp_path / "A.md").write_bytes(b"\xef\xbb\xbf---\ntype: knowledge\n---\nbody\n")
    assert of_type(health(tmp_path), "frontmatter") == []


# ---- tags ---------------------------------------------------------------------------------------

def test_two_bad_tags_of_three(tmp_path):
    put(tmp_path, "Knowledge/A.md", "x", fm="type: knowledge\ntags: [2026, q3 plan, ok-tag]")
    issues = of_type(health(tmp_path), "tag")
    assert len(issues) == 2
    assert sorted("2026" in i["message"] for i in issues) == [False, True]
    assert all(i["severity"] == "warning" and i["path"] == "Knowledge/A.md" for i in issues)


def test_tag_rule(tmp_path):
    good = ["work", "area/ops", "q3_plan", "2026-q3", "計画", "café"]
    bad = ["v1.2", "a b", "#hash", "123", "a+b"]
    block = "\n".join(f'  - "{t}"' for t in good + bad)
    put(tmp_path, "Knowledge/A.md", "x", fm=f"type: knowledge\ntags:\n{block}")
    msgs = [i["message"] for i in of_type(health(tmp_path), "tag")]
    assert len(msgs) == len(bad)
    for t in bad:
        assert any(t in m for m in msgs), t


# ---- rooms --------------------------------------------------------------------------------------

def test_a_project_under_knowledge_is_one_room_finding(tmp_path):
    put(tmp_path, "Knowledge/P.md", "x", fm="type: project")
    put(tmp_path, "Projects/Q.md", "x", fm="type: project")
    issues = of_type(health(tmp_path), "room")
    assert [i["path"] for i in issues] == ["Knowledge/P.md"]
    assert issues[0]["severity"] == "info"
    assert "Projects" in issues[0]["message"]


def test_folder_notes_live_in_three_rooms(tmp_path):
    for rel in ("Projects/a/a.md", "Knowledge/b/b.md", "Journal/c/c.md", "Tasks/d/d.md"):
        put(tmp_path, rel, "x", fm="type: folder")
    assert [i["path"] for i in of_type(health(tmp_path), "room")] == ["Tasks/d/d.md"]


def test_unknown_or_missing_types_and_the_archive_are_not_checked(tmp_path):
    put(tmp_path, "Knowledge/A.md", "x", fm="type: whatever")
    put(tmp_path, "Knowledge/B.md", "x", fm="date: 2026-12-01")
    put(tmp_path, "Archive/Old/C.md", "x", fm="type: project")
    put(tmp_path, "Tasks/Archive/T.md", "x", fm="type: task")
    put(tmp_path, "Tasks/Human/U.md", "x", fm="type: task")
    put(tmp_path, "Tasks/Agent to-dos.md", "x", fm="type: generated")
    assert of_type(health(tmp_path), "room") == []


def test_rooms_follow_the_layout_constants(tmp_path, monkeypatch):
    monkeypatch.setitem(vault_layout.LAYOUT, "projects", "Work")
    put(tmp_path, "Work/P.md", "x", fm="type: project")
    put(tmp_path, "Projects/Q.md", "x", fm="type: project")
    assert [i["path"] for i in of_type(health(tmp_path), "room")] == ["Projects/Q.md"]


def test_every_room_in_the_table_is_a_layout_key():
    for t, rooms in vault_scan.TYPE_ROOMS.items():
        for r in rooms if isinstance(rooms, tuple) else (rooms,):
            assert r in vault_layout.LAYOUT, (t, r)


def test_room_table_matches_the_folder_map():
    if not (REPO / "references" / "folder-map.md").exists():
        pytest.skip("folder-map.md is not in this checkout")
    from test_folder_map import _cell, folder_map_rows

    _, rows = folder_map_rows()
    table: dict[str, set] = {}
    for row in rows:
        table.setdefault(_cell(row["type"]), set()).add(_cell(row["room"]))
    ours = {}
    for t, rooms in vault_scan.TYPE_ROOMS.items():
        got = set(rooms) if isinstance(rooms, tuple) else {rooms}
        ours[t] = got - {"tasks_archive"}  # done tasks move to the archive; the map names the live room
    assert ours == table


# ---- duplicates ---------------------------------------------------------------------------------

def test_same_title_different_text_is_silent_identical_text_is_one(tmp_path):
    put(tmp_path, "Projects/a/Plan.md", "Ship the tracker in spring.", fm="type: note")
    put(tmp_path, "Knowledge/Plan.md", "Lunch menu for the offsite, nothing alike.", fm="type: note")
    assert of_type(health(tmp_path), "duplicate") == []
    put(tmp_path, "Knowledge/Plan.md", "Ship the tracker in spring.", fm="type: note")
    issues = of_type(health(tmp_path), "duplicate")
    assert len(issues) == 1
    assert issues[0]["files"] == ["Knowledge/Plan.md", "Projects/a/Plan.md"]
    assert issues[0]["severity"] == "warning"


def test_near_identical_text_and_title_spelling(tmp_path):
    body = "The pallet tracker ships in spring and goes to the warehouse team after a two week trial. " * 4
    put(tmp_path, "Projects/a/Pallet Plan.md", body, fm="type: note")
    put(tmp_path, "Knowledge/pallet-plan.md", body.replace("two week", "two-week"), fm="type: note")
    assert len(of_type(health(tmp_path), "duplicate")) == 1


def test_non_latin_titles_are_not_reduced_to_their_latin_parts(tmp_path):
    body = "Same words in both notes."
    put(tmp_path, "Knowledge/計画 A.md", body, fm="type: note")
    put(tmp_path, "Projects/会議 A.md", body, fm="type: note")
    assert of_type(health(tmp_path), "duplicate") == []


# ---- empty folders and template leftovers -------------------------------------------------------

def test_empty_folders(tmp_path):
    (tmp_path / "Projects/Empty").mkdir(parents=True)
    (tmp_path / "Knowledge/Outer/Inner").mkdir(parents=True)
    (tmp_path / "Journal").mkdir()
    put(tmp_path, "Knowledge/A.md", "x")
    issues = of_type(health(tmp_path), "empty_folder")
    assert sorted(i["path"] for i in issues) == ["Knowledge/Outer", "Projects/Empty"]
    assert all(i["severity"] == "info" for i in issues)


def test_template_leftovers(tmp_path):
    put(tmp_path, "Knowledge/A.md", "Made {{date}}")
    put(tmp_path, "Knowledge/B.md", "Made <% tp.date.now() %>")
    put(tmp_path, "Knowledge/C.md", "Code `{{date}}` is fine")
    put(tmp_path, "_system/Templates/T.md", "{{date}} <% x %>", fm=None)
    issues = of_type(health(tmp_path), "template_leftover")
    assert [i["path"] for i in issues] == ["Knowledge/A.md", "Knowledge/B.md"]
    assert all(i["severity"] == "warning" for i in issues)


def test_test_folder_map_helper_is_importable():
    # the parity test above borrows test_folder_map's parser; fail loudly if it moves
    assert (Path(__file__).parent / "test_folder_map.py").exists()
