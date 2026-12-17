"""What the scan never reads.

- the folders no tool reads are one rule, vault_scan.skips_folder, and the scan, the index and the listings
  all follow it;
- Episodes are never scanned: their roots match in any case, a junction or symlink into them is
  not followed, and a note that says `type: episode` is left out wherever it sits.
"""

from __future__ import annotations

import importlib

import pytest
from _vault import link_dir, note, paths

vault_scan = importlib.import_module("vault_scan")  # scripts/ is on sys.path once _vault is imported


# One of each sort: the tools' own dot folders (an agent nobody has heard of yet too), what programs leave behind,
# what a person set aside.
SKIPPED = [".git", ".obsidian", ".trash", ".claude", ".claude-runs", ".some-new-agent", "venv", "node_modules",
           "__pycache__", "_trash", "_export"]


@pytest.mark.parametrize("folder", SKIPPED)
def test_the_shared_rule_names_every_sort(folder):
    assert vault_scan.skips_folder(folder) and vault_scan.skips_folder(folder.upper())


@pytest.mark.parametrize("index", ["0", "1"])
@pytest.mark.parametrize("folder", [*SKIPPED, "_system/Templates"])
def test_skipped_folders_are_not_searched(engine, folder, index, monkeypatch, tmp_path):
    vo, v = engine
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", index)
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    note(v, f"{folder}/inside.md", "pangolin")
    note(v, "Knowledge/outside.md", "pangolin")
    assert paths(vo.search("pangolin")) == ["Knowledge/outside.md"]


def _episode(v, rel, body="USER: the narwhal codename is tusk"):
    return note(v, rel, body, type="episode", date="2026-11-25")


@pytest.mark.parametrize("rel", ["Sources/Episodes/2026-11-25-aaaa.md", "Episodes/2026-11-25-aaaa.md",
                                 "sources/episodes/2026-11-25-aaaa.md", "EPISODES/2026-11-25-aaaa.md"])
def test_episode_roots_match_in_any_case(engine, rel):
    """No frontmatter, so only the root checks can leave the file out."""
    vo, v = engine
    ep = v / rel
    ep.parent.mkdir(parents=True)
    ep.write_text("USER: the narwhal codename is tusk\n", encoding="utf-8")
    note(v, "Knowledge/Narwhal.md", "narwhal facts")
    assert paths(vo.search("narwhal codename")) == ["Knowledge/Narwhal.md"]
    found = {p.relative_to(v).as_posix() for p in vo._iter_notes(v)}
    assert found == {"Knowledge/Narwhal.md"}


@pytest.mark.parametrize("rel", ["Sources/Episodes/x.md", "sources/episodes/x.md", "SOURCES/EPISODES",
                                 "Episodes/x.md", "EPISODES/x.md", "episodes/2026/x.md"])
def test_the_root_name_check_ignores_case(rel):
    """The name check alone, with no disk: a case-insensitive file system cannot hide a miss."""
    vo = importlib.import_module("vault_ops")
    assert vo._episode_rel(rel)


@pytest.mark.parametrize("rel", ["Knowledge/Episodes/x.md", "Sources/EpisodesOld/x.md", "Episodes.md"])
def test_the_root_name_check_wants_the_whole_root(rel):
    vo = importlib.import_module("vault_ops")
    assert not vo._episode_rel(rel)


def test_a_type_episode_note_outside_the_roots_is_left_out(engine):
    vo, v = engine
    _episode(v, "Knowledge/Stray/2026-11-25-bbbb.md")
    note(v, "Knowledge/Narwhal.md", "narwhal facts", type="episode-review")
    assert paths(vo.search("narwhal")) == ["Knowledge/Narwhal.md"]
    assert "Knowledge/Stray/2026-11-25-bbbb.md" in {
        p.relative_to(v).as_posix() for p in vo._iter_notes(v, True)}


def test_a_type_list_naming_episode_is_left_out(engine):
    vo, v = engine
    note(v, "Knowledge/Stray/2026-11-25-cccc.md", "USER: the narwhal codename is tusk", type="[episode]")
    note(v, "Knowledge/Narwhal.md", "narwhal facts")
    assert paths(vo.search("narwhal codename")) == ["Knowledge/Narwhal.md"]


@pytest.mark.parametrize("folder", ["_trash", "_export", "_TRASH", "Knowledge/_export"])
def test_trash_and_export_are_neither_searched_nor_written(engine, folder):
    vo, v = engine
    note(v, f"{folder}/old.md", "pangolin")
    note(v, "Knowledge/outside.md", "pangolin")
    assert paths(vo.search("pangolin")) == ["Knowledge/outside.md"]
    out = vo.save_note("Fresh", "body", path=f"{folder}/fresh.md")
    assert set(out) == {"error"}, out
    assert not (v / folder / "fresh.md").exists()
    assert "error" in vo.update_note(f"{folder}/old.md", append="more")


def test_a_folder_merely_named_episodes_is_searched(engine):
    vo, v = engine
    note(v, "Projects/Episodes/plan.md", "narwhal podcast plan")
    assert paths(vo.search("narwhal")) == ["Projects/Episodes/plan.md"]


def _symlink(link, target, directory):
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as exc:  # WinError 1314: this account may not create symlinks
        pytest.skip(f"could not make a symlink: {exc}")


def test_a_junction_into_episodes_is_not_followed(engine):
    vo, v = engine
    ep = _episode(v, "Sources/Episodes/2026-11-25-aaaa.md", "USER: the narwhal codename is tusk")
    ep.write_text("USER: the narwhal codename is tusk\n", encoding="utf-8")  # no frontmatter: path only
    link_dir(v / "Knowledge" / "eps", v / "Sources" / "Episodes", "junction")
    note(v, "Knowledge/Narwhal.md", "narwhal facts")
    assert paths(vo.search("narwhal codename")) == ["Knowledge/Narwhal.md"]


def test_a_directory_symlink_into_episodes_is_not_followed(engine):
    vo, v = engine
    ep = _episode(v, "Sources/Episodes/2026-11-25-aaaa.md")
    ep.write_text("USER: the narwhal codename is tusk\n", encoding="utf-8")
    link_dir(v / "Knowledge" / "eps", v / "Sources" / "Episodes", "symlink")
    note(v, "Knowledge/Narwhal.md", "narwhal facts")
    assert paths(vo.search("narwhal codename")) == ["Knowledge/Narwhal.md"]


def test_a_file_symlink_into_episodes_is_left_out(engine):
    vo, v = engine
    ep = _episode(v, "Sources/Episodes/2026-11-25-aaaa.md")
    ep.write_text("USER: the narwhal codename is tusk\n", encoding="utf-8")
    (v / "Knowledge").mkdir()
    _symlink(v / "Knowledge" / "alias.md", ep, False)
    note(v, "Knowledge/Narwhal.md", "narwhal facts")
    assert paths(vo.search("narwhal codename")) == ["Knowledge/Narwhal.md"]


def test_a_file_symlink_out_of_the_vault_is_left_out(engine, tmp_path):
    vo, v = engine
    outside = tmp_path / "outside.md"
    outside.write_text("narwhal secrets outside the vault\n", encoding="utf-8")
    (v / "Knowledge").mkdir()
    _symlink(v / "Knowledge" / "out.md", outside, False)
    assert vo.search("narwhal secrets") == []


def test_a_junction_to_a_folder_outside_the_vault_is_not_searched(engine, tmp_path):
    vo, v = engine
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "secret.md").write_text("narwhal secrets outside the vault\n", encoding="utf-8")
    link_dir(v / "Knowledge" / "ext", outside, "junction")
    note(v, "Knowledge/Narwhal.md", "narwhal facts")
    assert paths(vo.search("narwhal secrets")) == ["Knowledge/Narwhal.md"]
    assert {p.relative_to(v).as_posix() for p in vo._iter_notes(v, True)} == {"Knowledge/Narwhal.md"}
