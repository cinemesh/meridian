"""What the scan skips: the base folder list, dot names, AppleDouble files, and
the owner's `.vault-config.json` (a junk file is ignored).
"""

from __future__ import annotations

import json

from _health_vault import health, of_type, put, vault_scan


def _bad_vault(vault):
    """One problem of each kind inside `Drafts/`, plus a clean note outside it."""
    put(vault, "Drafts/Loose.md", "[[Ghost]] {{date}}", fm=None)
    (vault / "Drafts/Empty").mkdir(parents=True)
    put(vault, "Knowledge/A.md", "fine [[B]]")
    put(vault, "Knowledge/B.md", "fine")
    return vault


def test_without_a_config_the_folder_is_reported(tmp_path):
    report = health(_bad_vault(tmp_path))
    assert any(i["path"].startswith("Drafts") for i in report["issues"])


def test_exclude_dirs_silences_a_folder_at_any_depth(tmp_path):
    _bad_vault(tmp_path)
    put(tmp_path, "Projects/drafts/Deep.md", "[[Ghost 2]]", fm=None)
    (tmp_path / ".vault-config.json").write_text(json.dumps({"exclude-dirs": ["Drafts"]}), encoding="utf-8")
    report = health(tmp_path)
    assert report["issues"] == [], report["issues"]
    assert report["total_notes"] == 2


def test_exclude_paths_is_a_prefix_by_whole_segments(tmp_path):
    _bad_vault(tmp_path)
    put(tmp_path, "Drafts2/Kept.md", "[[Ghost 3]]")
    (tmp_path / ".vault-config.json").write_text(json.dumps({"exclude-paths": ["Drafts"]}), encoding="utf-8")
    report = health(tmp_path)
    assert {i["path"] for i in report["issues"]} == {"Drafts2/Kept.md"}


def test_exclude_link_scan_keeps_the_note_but_not_its_links(tmp_path):
    put(tmp_path, "Knowledge/Scratch Pad.md", "[[Ghost]] ![[gone.png]]")
    put(tmp_path, "Knowledge/A.md", "[[Scratch Pad]]")
    (tmp_path / ".vault-config.json").write_text(
        json.dumps({"exclude-link-scan": ["Knowledge/Scratch*"]}), encoding="utf-8")
    report = health(tmp_path)
    assert of_type(report, "wanted_note") == [] and of_type(report, "missing_attachment") == []
    assert report["total_notes"] == 2


def test_a_junk_config_is_ignored(tmp_path):
    clean = health(_bad_vault(tmp_path))
    for junk in ("{not json", "[1, 2]", json.dumps({"exclude-dirs": "Drafts"}), json.dumps({"exclude-dirs": [3]})):
        (tmp_path / ".vault-config.json").write_text(junk, encoding="utf-8")
        assert health(tmp_path)["issues"] == clean["issues"], junk


def test_base_folders_dot_names_and_appledouble_are_skipped(tmp_path):
    put(tmp_path, "Knowledge/A.md", "fine [[B]]")
    put(tmp_path, "Knowledge/B.md", "fine")
    for name in vault_scan.BASE_EXCLUDE_DIRS:
        put(tmp_path, f"{name}/x.md", "[[Ghost]]", fm=None)
        put(tmp_path, f"Knowledge/{name.upper()}/y.md", "[[Ghost]]", fm=None)
    put(tmp_path, ".hidden/z.md", "[[Ghost]]", fm=None)
    (tmp_path / "Knowledge/._A.md").write_bytes(b"\x00\x05\x16\x07binary resource fork")
    report = health(tmp_path)
    assert report["issues"] == [], report["issues"]
    assert report["total_notes"] == 2


def test_base_list_shape():
    assert isinstance(vault_scan.BASE_EXCLUDE_DIRS, frozenset)
    # Only names the dot rule does not cover: skips_folder asks both, and every walker asks skips_folder.
    assert not any(name.startswith(".") for name in vault_scan.BASE_EXCLUDE_DIRS)
    for name in (".git", ".obsidian", ".claude", ".claude-runs", ".some-new-agent", "_trash", "_EXPORT", "venv",
                 "node_modules", "__pycache__"):
        assert vault_scan.skips_folder(name), name
    assert not vault_scan.skips_folder("Projects") and not vault_scan.skips_folder("trash")


def test_split_frontmatter():
    assert vault_scan.split_frontmatter("---\ntype: x\n---\nbody\n") == ("type: x\n", "body\n")
    assert vault_scan.split_frontmatter("\ufeff---\na: 1\n...\nb\n") == ("a: 1\n", "b\n")
    assert vault_scan.split_frontmatter("no block\n") == (None, "no block\n")
    assert vault_scan.split_frontmatter("---\nopen\n") == (None, "---\nopen\n")


def test_a_vault_under_folders_named_like_skipped_ones_is_still_scanned(tmp_path):
    # Only vault-relative parts are tested, never the folders above the vault
    v = tmp_path / "Templates" / "node_modules" / ".trash" / "myvault"
    put(v, "Knowledge/Lonely.md", "[[Ghost]] {{date}}")
    (v / "Projects/Empty").mkdir(parents=True)
    report = health(v)
    found = {k: n for k, n in report["counts"].items() if n}
    assert found == {"wanted_note": 1, "template_leftover": 1, "orphan": 1, "empty_folder": 1}
    assert [i["path"] for i in of_type(report, "empty_folder")] == ["Projects/Empty"]
