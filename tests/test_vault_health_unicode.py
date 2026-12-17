"""Text and names: NFC and NFD spellings resolve both ways, case folds, and a
note with a BOM or bytes that are not UTF-8 is read rather than skipped.
"""

from __future__ import annotations

import unicodedata

from _health_vault import REPO, health, of_type, put

NAME = "Café Résumé"
NFC = unicodedata.normalize("NFC", NAME)
NFD = unicodedata.normalize("NFD", NAME)


def test_nfd_file_linked_in_nfc(tmp_path):
    put(tmp_path, f"Knowledge/{NFD}.md", "x")
    put(tmp_path, "Knowledge/A.md", f"[[{NFC}]]")
    report = health(tmp_path)
    assert of_type(report, "wanted_note") == []
    assert [i["path"] for i in of_type(report, "orphan")] == []


def test_nfc_file_linked_in_nfd(tmp_path):
    put(tmp_path, f"Knowledge/{NFC}.md", "x")
    put(tmp_path, "Knowledge/A.md", f"[[Knowledge/{NFD}]] and alias [[{NFD} Nick]]")
    put(tmp_path, "Knowledge/B.md", "x", fm=f"type: person\naliases: [{NFC} Nick]")
    assert of_type(health(tmp_path), "wanted_note") == []


def test_case_folds_including_german_sharp_s(tmp_path):
    put(tmp_path, "Knowledge/Straße.md", "x")
    put(tmp_path, "Knowledge/A.md", "[[STRASSE]] [[knowledge/straße]]")
    assert of_type(health(tmp_path), "wanted_note") == []


def test_bom_and_bad_bytes_are_read(tmp_path):
    (tmp_path / "Knowledge").mkdir()
    (tmp_path / "Knowledge/Bom.md").write_bytes("\ufeff---\ntype: knowledge\n---\n[[Ghost A]]\n".encode())
    (tmp_path / "Knowledge/Latin1.md").write_bytes(b"---\ntype: knowledge\n---\nna\xefve [[Ghost B]]\n")
    report = health(tmp_path)
    assert report["total_notes"] == 2
    assert len(of_type(report, "wanted_note")) == 2
    assert of_type(report, "frontmatter") == []


def test_non_latin_names_resolve(tmp_path):
    put(tmp_path, "Knowledge/計画.md", "x")
    put(tmp_path, "Knowledge/План.md", "x")
    put(tmp_path, "Knowledge/A.md", "[[計画]] [[план]] [[会議]]")
    msgs = [i["message"] for i in of_type(health(tmp_path), "wanted_note")]
    assert len(msgs) == 1 and "会議" in msgs[0]


def test_the_scan_source_holds_no_literal_bom():
    # an invisible U+FEFF hides in review; the source writes it as an escape
    rels = ["scripts/vault_health.py", "scripts/vault_scan.py"]
    rels += [f"tests/{p.name}" for p in (REPO / "tests").glob("*.py") if "health" in p.name]
    rels += ["tests/test_user_excludes.py", "tests/test_symlink_resilience.py"]
    for rel in rels:
        assert chr(0xFEFF) not in (REPO / rel).read_text(encoding="utf-8"), rel
    for rel in rels[:2]:
        assert (REPO / rel).read_bytes().isascii(), rel
