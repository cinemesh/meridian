"""The names other code imports from the engine, the note it saves, validation, backlinks,
health and skills."""

from __future__ import annotations

import unicodedata
from datetime import date

import pytest
from _vault import REPO, note

# What meridian_index.py and the kept tests read from vault_ops.
NAMES = """resolve_vault search read_note save_note capture_idea update_note replace_text move_note
validate_note backlinks vault_health list_skills get_skill search_terms _excerpt _fm_edges _FM_BLOCK_RE
_ENDED _STATUS_FADE _wants_now _standing _static_weight _task_intent
_tasks_last _PRE_PARTITION_KEEP _SEARCH_IDF _SEARCH_TASKS_LAST _SEARCH_DEWEIGHT_FACTOR
_SEARCH_DEWEIGHT_PREFIXES _SEARCH_DEWEIGHT_FILES _VAULT_ENV _term_count _age_weight
_SEARCH_LOG_WEIGHT _iter_notes _wikilinks""".split()


@pytest.mark.parametrize("name", NAMES)
def test_every_name_others_import_is_there(engine, name):
    vo, _ = engine
    assert hasattr(vo, name)


def test_the_names_the_index_reads_have_the_shapes_it_uses(engine):
    vo, _ = engine
    assert vo._FM_BLOCK_RE.match("---\n---\nbody").group(1) == ""
    assert vo._FM_BLOCK_RE.match("---\ntype: x\n---\n").group(1).strip() == "type: x"
    assert vo._has_ended("Knowledge/a.md", "status: Archived\n")
    assert vo._fm_edges("superseded_by: [[New thing]]\n", "superseded_by") == ["New thing"]
    assert vo._fm_edges("supersedes:\n  - \"[[A|alias]]\"\n  - B\n", "supersedes") == ["A", "B"]
    assert vo._wants_now("ports now") and isinstance(vo._PRE_PARTITION_KEEP, int)
    assert "Gina" in vo._excerpt("x " * 300 + "Gina stays confident", ["gina"])
    assert vo._static_weight("Logs/2026-01-01.md", "---\ndate: 2026-01-01\n---\n") == vo._SEARCH_LOG_WEIGHT
    assert vo._static_weight("Logs/2026-01-01.md", "---\ntype: knowledge\n---\n") == 1.0  # its own type wins
    assert vo._tasks_last([{"path": "Tasks/a.md"}, {"path": "K/b.md"}]) == [{"path": "Tasks/a.md"}, {"path": "K/b.md"}]
    assert vo._tasks_last([{"path": "K/a.md"}, {"path": "K/b.md"}, {"path": "Tasks/t.md"}, {"path": "K/c.md"}]) == [
        {"path": "K/a.md"}, {"path": "K/b.md"}, {"path": "K/c.md"}, {"path": "Tasks/t.md"}]


def test_save_note_writes_ai_first_frontmatter_and_the_summary(engine):
    vo, v = engine
    out = vo.save_note("Ada Lovelace", "Wrote the first program.", note_type="person", tags=["People", "#Math"],
                       path="Knowledge/Ada Lovelace.md",
                       summary="Who Ada Lovelace was.\nSaved for the history thread.")
    assert out["saved"] == "Knowledge/Ada Lovelace.md" and out["validation"]["ok"], out
    text = (v / "Knowledge/Ada Lovelace.md").read_text(encoding="utf-8")
    today = date.today().isoformat()
    assert text.startswith(f"---\ntype: person\ndate: {today}\ntags: [people, math]\nai-first: true\n"
                           "summary: Who Ada Lovelace was. Saved for the history thread.\n---\n\n")
    assert ("## For future agent\n\nWho Ada Lovelace was.\nSaved for the history thread.\n\n"
            "Wrote the first program.\n") in text


def test_save_without_summary_and_with_its_own_preamble(engine):
    vo, v = engine
    out = vo.save_note("Plain", "Just text.")
    text = (v / out["saved"]).read_text(encoding="utf-8")
    assert out["saved"].startswith(f"Sources/inbox/{date.today().isoformat()} - ")
    assert "summary:" not in text and "For future agent" not in text
    out = vo.save_note("Own", "## For future agent\n\nAlready here.\n\nBody.", summary="Short.")
    text = (v / out["saved"]).read_text(encoding="utf-8")
    assert text.count("For future agent") == 1 and "summary: Short.\n" in text


def test_validate_reports_frontmatter_and_unresolved_links(engine):
    vo, v = engine
    note(v, "Knowledge/Target.md", "x", aliases="[Other name]")
    note(v, "Knowledge/A.md", "[[Target]] [[Other name]] [[Knowledge/Target|t]] [[Missing]] `[[InCode]]`\n"
                              "```\n[[InFence]]\n```\n")
    out = vo.validate_note("Knowledge/A.md")
    assert out == {"path": "Knowledge/A.md", "ok": False, "issues": ["unresolved link [[Missing]]"]}
    (v / "Knowledge/NoType.md").write_text("---\ntitle: x\n---\nbody\n", encoding="utf-8")
    assert vo.validate_note("Knowledge/NoType.md")["issues"] == ["frontmatter has no type"]
    (v / "Knowledge/Open.md").write_text("---\ntype: x\nbody\n", encoding="utf-8")
    assert vo.validate_note("Knowledge/Open.md")["issues"] == ["frontmatter is not closed"]
    (v / "Knowledge/None.md").write_text("body\n", encoding="utf-8")
    assert vo.validate_note("Knowledge/None.md")["issues"] == ["no frontmatter"]


def test_nfd_file_name_resolves_an_nfc_link(engine):
    vo, v = engine
    nfd = unicodedata.normalize("NFD", "Caf\u00e9 Noir")
    note(v, f"Knowledge/{nfd}.md", "coffee")
    note(v, "Knowledge/A.md", "see " + "[[" + unicodedata.normalize("NFC", "Caf\u00e9 Noir") + "]]")
    assert vo.validate_note("Knowledge/A.md")["ok"]


def test_backlinks(engine):
    vo, v = engine
    note(v, "Knowledge/Target.md", "x")
    note(v, "Knowledge/A.md", "[[Target]]")
    note(v, "Projects/B.md", "[[Knowledge/Target|t]]")
    note(v, "Projects/C.md", "no link")
    out = vo.backlinks("Target")
    assert out["count"] == 2 and sorted(b["path"] for b in out["backlinks"]) == ["Knowledge/A.md", "Projects/B.md"]


def test_vault_health(engine):
    vo, v = engine
    note(v, "Knowledge/Target.md", "x")
    note(v, "Knowledge/Table.md", "| [[Target\\|alias]] |\n\n[[Daily/|Daily]]")
    note(v, "Knowledge/Lonely.md", "nobody links here")
    note(v, "Sources/inbox/raw.md", "raw layer, never an orphan")
    (v / "Knowledge/Bare.md").write_text("no frontmatter, links [[Target]]\n", encoding="utf-8")
    h = vo.vault_health()
    assert h["notes_scanned"] == 5 and h["capped"] is False
    assert h["orphans"] == {"count": 1, "sample": ["Knowledge/Lonely.md"]}
    assert [w["link"] for w in h["wanted_notes"]["sample"]] == ["Daily/"]
    assert h["missing_frontmatter"] == {"count": 1, "sample": ["Knowledge/Bare.md"]}


def test_skills_come_from_the_commands_folder(engine):
    vo, _ = engine
    names = [s["name"] for s in vo.list_skills()]
    on_disk = sorted(p.stem for p in (REPO / "commands").glob("*.md"))
    assert names == on_disk and names
    first = vo.get_skill(names[0])
    assert first["name"] == names[0] and first["instructions"]
    assert "error" in vo.get_skill("../SKILL") and "error" in vo.get_skill("no-such-skill")
