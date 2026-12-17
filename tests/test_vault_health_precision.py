"""The link checks: wanted notes, missing attachments and dangling anchors.

Each test is one row of the spec's acceptance table, on its own small vault.
"""

from __future__ import annotations

from _health_vault import health, of_type, put


def _wanted(vault):
    return sorted(i["message"] for i in of_type(health(vault), "wanted_note"))


def test_prose_link_is_wanted_code_link_is_not(tmp_path):
    put(tmp_path, "Knowledge/A.md", "See [[Ghost]] here, and `[[Ghost Two]]` in code.\n```\n[[Ghost Three]]\n```")
    issues = of_type(health(tmp_path), "wanted_note")
    assert len(issues) == 1
    assert "Ghost" in issues[0]["message"] and "Two" not in issues[0]["message"]
    assert issues[0]["path"] == "Knowledge/A.md"


def test_an_unmatched_backtick_does_not_hide_a_later_link(tmp_path):
    put(tmp_path, "Knowledge/A.md", "It's a `stray tick\nthen [[Real]] and [[Missing]]")
    put(tmp_path, "Knowledge/Real.md", "here")
    msgs = _wanted(tmp_path)
    assert len(msgs) == 1 and "Missing" in msgs[0]


def test_tilde_fences_and_longer_backtick_runs_are_code(tmp_path):
    put(tmp_path, "Knowledge/A.md", "~~~\n[[In Tilde]]\n~~~\n``a `[[In Double]]` b``\n````\n```\n[[In Four]]\n````")
    assert _wanted(tmp_path) == []


def test_one_finding_per_missing_target_listing_every_linking_note(tmp_path):
    put(tmp_path, "Knowledge/A.md", "[[Ghost]] and again [[ghost|the ghost]]")
    put(tmp_path, "Knowledge/B.md", "[[Ghost#Heading]]")
    issues = of_type(health(tmp_path), "wanted_note")
    assert len(issues) == 1
    assert issues[0]["files"] == ["Knowledge/A.md", "Knowledge/B.md"]


def test_path_qualified_link_does_not_match_a_namesake_elsewhere(tmp_path):
    put(tmp_path, "c/Note.md", "only here")
    put(tmp_path, "Knowledge/A.md", "[[a/b/Note]]")
    msgs = _wanted(tmp_path)
    assert len(msgs) == 1 and "a/b/Note" in msgs[0]


def test_paths_resolve_by_whole_segments(tmp_path):
    put(tmp_path, "Projects/Alpha/Plan.md", "x")
    put(tmp_path, "Knowledge/A.md", "[[Projects/Alpha/Plan]] [[Alpha/Plan]] [[Alpha/Plan.md]] [[pha/Plan]]")
    msgs = _wanted(tmp_path)
    assert len(msgs) == 1 and "pha/Plan" in msgs[0]


def test_md_suffix_and_aliases_resolve(tmp_path):
    put(tmp_path, "Knowledge/Note.md", "x")
    put(tmp_path, "Knowledge/Nicholas.md", "x", fm="type: person\naliases: [Nick]")
    put(tmp_path, "Knowledge/Robert.md", "x", fm="type: person\naliases:\n  - Bob\n  - \"Rob\"")
    put(tmp_path, "Knowledge/A.md", "[[Note.md]] [[Nick]] [[nick]] [[Bob]] [[Rob]]")
    assert _wanted(tmp_path) == []


def test_a_missing_embed_is_an_attachment_not_a_wanted_note(tmp_path):
    put(tmp_path, "Knowledge/A.md", "![[pic.png]] and [[report.pdf]]")
    report = health(tmp_path)
    assert of_type(report, "wanted_note") == []
    missing = of_type(report, "missing_attachment")
    assert len(missing) == 2
    assert all(i["severity"] == "warning" for i in missing)


def test_attachments_that_exist_resolve_by_name_or_path(tmp_path):
    (tmp_path / "files").mkdir()
    (tmp_path / "files/pic.png").write_bytes(b"x")
    put(tmp_path, "Knowledge/A.md", "![[pic.png]] ![[files/pic.png]] ![](../files/pic.png) ![](files/pic.png)")
    report = health(tmp_path)
    assert of_type(report, "missing_attachment") == []
    assert of_type(report, "wanted_note") == []


def test_a_markdown_link_to_a_missing_file_is_found_and_urls_are_not(tmp_path):
    put(tmp_path, "Knowledge/A.md", "[slides](deck%20v2.pdf) [site](https://x.example/a.png) [mail](mailto:a@b.c)")
    missing = of_type(health(tmp_path), "missing_attachment")
    assert len(missing) == 1 and "deck v2.pdf" in missing[0]["message"]


def test_an_embedded_note_without_a_suffix_is_a_note_link(tmp_path):
    put(tmp_path, "Knowledge/A.md", "![[Gone Note]]")
    assert len(_wanted(tmp_path)) == 1


def test_a_dotted_title_is_a_note_not_an_attachment(tmp_path):
    put(tmp_path, "Knowledge/A.md", "[[Release 2.1]] [[v1.2 plan]]")
    report = health(tmp_path)
    assert len(of_type(report, "wanted_note")) == 2
    assert of_type(report, "missing_attachment") == []


def test_a_citation_to_a_missing_block_is_one_dangling_anchor(tmp_path):
    ep = "Sources/Episodes/2026-12-01-abcd1234"
    put(tmp_path, f"{ep}.md", "\n".join(f"Said {n}. ^t{n}" for n in range(1, 6)), fm="type: episode")
    put(tmp_path, "Knowledge/A.md", f"Fact. [[{ep}#^t9]]\nOther. [[{ep}#^t1]]\nNot ten. [[{ep}#^t10]]")
    issues = of_type(health(tmp_path), "dangling_anchor")
    assert len(issues) == 2
    assert sorted("^t9" in i["message"] for i in issues) == [False, True]
    assert all(i["severity"] == "warning" and i["path"] == "Knowledge/A.md" for i in issues)


def test_library_citations_and_self_anchors(tmp_path):
    lib = "Sources/Library/books/ledger/source"
    put(tmp_path, f"{lib}.md", "Para one. ^p1\n\nPara two. ^p2", fm="type: source")
    put(tmp_path, "Knowledge/A.md", f"[[{lib}#^p2]] [[{lib}#^p7]] [[#^here]] [[#^gone]]\nLocal. ^here")
    msgs = sorted(i["message"] for i in of_type(health(tmp_path), "dangling_anchor"))
    assert len(msgs) == 2
    assert any("^p7" in m for m in msgs) and any("^gone" in m for m in msgs)


def test_an_anchor_on_a_missing_note_is_only_a_wanted_note(tmp_path):
    put(tmp_path, "Knowledge/A.md", "[[Sources/Episodes/2026-01-01-ffffffff#^t1]]")
    report = health(tmp_path)
    assert len(of_type(report, "wanted_note")) == 1
    assert of_type(report, "dangling_anchor") == []


def test_heading_anchors_are_not_checked(tmp_path):
    put(tmp_path, "Knowledge/B.md", "# Top")
    put(tmp_path, "Knowledge/A.md", "[[B#No Such Heading]]")
    report = health(tmp_path)
    assert of_type(report, "dangling_anchor") == [] and of_type(report, "wanted_note") == []


def test_an_overlong_target_is_a_finding_not_a_crash(tmp_path):
    put(tmp_path, "Knowledge/A.md", "[[" + "x/" * 200 + "y" * 5000 + "]] ![[" + "z" * 4000 + ".png]]")
    report = health(tmp_path)
    assert len(of_type(report, "wanted_note")) == 1
    assert len(of_type(report, "missing_attachment")) == 1


def test_a_placeholder_in_angle_brackets_is_an_example_not_a_link(tmp_path):
    put(tmp_path, "Knowledge/A.md", "Cite as [[Sources/Episodes/<day>-<id8>#^tN]] or [[<note>]]; but [[Ghost]].")
    msgs = _wanted(tmp_path)
    assert len(msgs) == 1 and "Ghost" in msgs[0]


def test_frontmatter_links_count(tmp_path):
    put(tmp_path, "Knowledge/A.md", "body", fm='type: knowledge\nproject: "[[Nowhere Project]]"')
    assert len(_wanted(tmp_path)) == 1


def test_escaped_pipe_inside_a_table(tmp_path):
    put(tmp_path, "Knowledge/B.md", "x")
    put(tmp_path, "Knowledge/A.md", "| a | [[B\\|bee]] |\n|---|---|")
    assert _wanted(tmp_path) == []


def test_unresolved_history_lines_are_not_a_check(tmp_path):
    ep = "Sources/Episodes/2026-12-01-abcd1234"
    put(tmp_path, f"{ep}.md", "One. ^t1\nTwo. ^t2", fm="type: episode")
    put(tmp_path, "Knowledge/Terms.md", "Net 30 or 45.\n\n## History\n"
        f"- 2026-12-01: unresolved: net 30 vs net 45 (source: [[{ep}#^t1]], source: [[{ep}#^t2]])")
    put(tmp_path, "index.md", "[[Terms]]", fm=None)
    report = health(tmp_path)
    assert report["issues"] == [], report["issues"]


def test_the_health_report_links_are_not_scanned_by_default(tmp_path):
    put(tmp_path, "Journal/2026-12-01 - Vault Health.md", "- wanted: [[Ghost]]\n- orphan: [[Lonely]]",
        fm="type: health")
    put(tmp_path, "Knowledge/Lonely.md", "alone")
    report = health(tmp_path)
    assert of_type(report, "wanted_note") == []
    assert [i["path"] for i in of_type(report, "orphan")] == ["Knowledge/Lonely.md"]


def test_a_folder_link_resolves_to_the_folder(tmp_path):
    put(tmp_path, "Knowledge/Area/Deep/A.md", "x")
    links = "[[Knowledge/]] [[Knowledge/Area/]] [[Deep/]] [[Area/Deep/|deep]] [[Nowhere/]] [[Deep/Gone/]]"
    put(tmp_path, "index.md", links, fm=None)
    msgs = _wanted(tmp_path)
    assert len(msgs) == 2, msgs
    assert "Deep/Gone/" in msgs[0] and "Nowhere/" in msgs[1]
