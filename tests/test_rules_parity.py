"""The current-truth rule reads the same everywhere an agent learns it.

Five texts teach R9: the rules doc, the _CLAUDE.md template, the `_CLAUDE.md` a fresh work-preset
vault gets, the private patch for the owner's live `_CLAUDE.md`, and the nightly prompt the runner
renders. Each must carry the History heading, the dated `was` line, the `unresolved:` form and the
Episode citation. The sentences the rule replaced must be gone from the tree.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys

import pytest
from _rules_doc import (
    DOC,
    FOLDER_MAP,
    REPO,
    TEMPLATE,
    blocks,
    have_powershell,
    load_module,
    patch_file,
    rendered_prompts,
    rules_rows,
)

FORMS = ["## History", "- YYYY-MM-DD: was", "unresolved:", "(source: [[Sources/Episodes/"]

# An older nightly prompt cites the deposit file, not an Episode turn. With that text the nightly case
# cannot pass, and says why.
OLD_CITATION = "(source: <deposit file name>)"


# The nightly writes History lines itself and dates each by the source it cites, so it spells the
# date `<source date>` (the source's date, not the pass's); every other text spells it YYYY-MM-DD.
NIGHTLY_WAS = re.compile(r"- (?:YYYY-MM-DD|<source date>): was ")
NIGHTLY_UNRESOLVED = re.compile(r"- (?:YYYY-MM-DD|<source date>): unresolved: ")


# A line folded from a (stated) or (unverified) item ends with that tag, and a checked source that
# clears it leaves a "verified:" History line. An item with no tag, and a deposit's "(verified)", are
# (stated). Only a capture extract, a file named extract-<day>-<id8>-s<n>-p<k>.md with source: brain-capture,
# can clear a marker; a file that only says type: extract is a deposit. The rules doc, the
# template, the fresh work vault's _CLAUDE.md, the private patch and the nightly prompt say so.
MARKER_FORMS = ["(stated)", "(unverified)", "verified: ", "source: brain-capture"]
VERIFIED_LINE = re.compile(r"- (?:YYYY-MM-DD|<source date>): verified: ")
NO_TAG_IS_STATED = re.compile(r"(?:no tag|untagged)[^.]*\(stated\)", re.I)
DEPOSIT_NOT_VERIFIED = re.compile(r"deposit[^.]*\(verified\)[^.]*\(stated\)|\(verified\)[^.]*deposit[^.]*\(stated\)", re.I)


CAPTURE_EXTRACT_NAME = re.compile(r"extract-(?:YYYY-MM-DD|<day>)-<id8>-s<n>-p<k>\.md")
TYPE_ONLY_EXTRACT = re.compile(r"extract \(type: extract\)|extract \(`type: extract`\)")


def _missing_marker(text: str) -> list[str]:
    missing = [f for f in MARKER_FORMS if f not in text]
    if not VERIFIED_LINE.search(text):
        missing.append("a dated '- <date>: verified:' line")
    if not NO_TAG_IS_STATED.search(text):
        missing.append("an item with no tag counts as (stated)")
    if not DEPOSIT_NOT_VERIFIED.search(text):
        missing.append("a deposit's (verified) counts as (stated)")
    if not CAPTURE_EXTRACT_NAME.search(text):
        missing.append("a capture extract is named extract-...-s<n>-p<k>.md")
    if TYPE_ONLY_EXTRACT.search(text):
        missing.append("an extract is not defined by type: extract")
    return missing


def _missing(text: str) -> list[str]:
    return [f for f in FORMS if f not in text]


def _missing_nightly(text: str) -> list[str]:
    missing = [f for f in FORMS if f != "- YYYY-MM-DD: was" and f not in text]
    if not NIGHTLY_WAS.search(text):
        missing.append("a dated '- <date>: was' line")
    if not NIGHTLY_UNRESOLVED.search(text):
        missing.append("a dated '- <date>: unresolved:' line")
    return missing


def test_doc_states_the_rule():
    assert not _missing(DOC.read_text(encoding="utf-8"))


def test_template_states_the_rule():
    assert not _missing(TEMPLATE.read_text(encoding="utf-8"))


def test_fresh_work_preset_claude_md_states_the_rule(tmp_path):
    vault = tmp_path / "Vault"
    run = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "bootstrap_vault.py"), "--path", str(vault),
         "--name", "Test Owner", "--preset", "work"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert run.returncode == 0, run.stderr[-2000:]
    assert not _missing((vault / "_CLAUDE.md").read_text(encoding="utf-8"))


def test_doc_states_the_marker():
    assert not _missing_marker(DOC.read_text(encoding="utf-8"))


def test_template_states_the_marker():
    assert not _missing_marker(TEMPLATE.read_text(encoding="utf-8"))


def test_fresh_work_preset_claude_md_states_the_marker(tmp_path):
    vault = tmp_path / "Vault"
    run = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "bootstrap_vault.py"), "--path", str(vault),
         "--name", "Test Owner", "--preset", "work"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert run.returncode == 0, run.stderr[-2000:]
    assert not _missing_marker((vault / "_CLAUDE.md").read_text(encoding="utf-8"))


@pytest.mark.skipif(not have_powershell(), reason="the runner's prompts are rendered by Windows PowerShell")
def test_nightly_prompt_states_the_marker():
    nightly = rendered_prompts()["nightly"]
    assert not _missing_marker(nightly), _missing_marker(nightly)


GOOD_MARKER_TEXT = (
    "(stated) (unverified) - YYYY-MM-DD: verified: x. No tag counts as (stated). "
    "A deposit item tagged (verified) counts as (stated). "
    "Only extract-<day>-<id8>-s<n>-p<k>.md with source: brain-capture clears a marker."
)


@pytest.mark.parametrize("text, missing", [
    (GOOD_MARKER_TEXT, []),
    (GOOD_MARKER_TEXT.replace("(unverified)", "(x)"), ["(unverified)"]),
    (GOOD_MARKER_TEXT.replace("- YYYY-MM-DD: verified:", "verified:"), ["a dated '- <date>: verified:' line"]),
    (GOOD_MARKER_TEXT.replace("No tag counts as (stated). ", ""), ["an item with no tag counts as (stated)"]),
    (GOOD_MARKER_TEXT.replace("A deposit item tagged (verified) counts as (stated). ", ""), ["a deposit's (verified) counts as (stated)"]),
    (GOOD_MARKER_TEXT.replace("extract-<day>-<id8>-s<n>-p<k>.md with source: brain-capture", "a file"),
     ["source: brain-capture", "a capture extract is named extract-...-s<n>-p<k>.md"]),
    (GOOD_MARKER_TEXT + " An extract (type: extract) counts.", ["an extract is not defined by type: extract"]),
])
def test_marker_matcher(text, missing):
    assert _missing_marker(text) == missing


def test_patch_unset_skips():
    with pytest.raises(pytest.skip.Exception):
        patch_file("  ")


def test_patch_set_to_a_missing_file_fails_rather_than_skips(tmp_path):
    with pytest.raises(pytest.fail.Exception, match="VAULT_RULES_PATCH"):
        patch_file(str(tmp_path / "typo.patch"))


def test_patch_set_to_a_folder_fails(tmp_path):
    with pytest.raises(pytest.fail.Exception, match="VAULT_RULES_PATCH"):
        patch_file(str(tmp_path))


def test_patch_set_to_a_file_gives_that_file(tmp_path):
    given = tmp_path / "claude-md.patch"
    given.write_text("--- a\n", encoding="utf-8")
    assert patch_file(f" {given} ") == given


def test_vault_patch_adds_the_rule():
    text = patch_file().read_text(encoding="utf-8")
    assert text.startswith("--- ") and "\n+++ " in text and "\n@@ " in text, "not a unified diff"
    added = "\n".join(ln[1:] for ln in text.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    assert not _missing(added)
    assert not _missing_marker(added), _missing_marker(added)
    assert "Sources/Sessions/" in added, "the patch must carry the archive line for absorbed deposits"


@pytest.mark.skipif(not have_powershell(), reason="the runner's prompts are rendered by Windows PowerShell")
def test_nightly_prompt_states_the_rule():
    nightly = rendered_prompts()["nightly"]
    if OLD_CITATION in nightly:
        pytest.skip("the nightly prompt is an older text, without the Episode citation")
    assert not _missing_nightly(nightly), _missing_nightly(nightly)


# The nightly's own lines, as rendered, and the forms the nightly must not drop.
NIGHTLY_HISTORY = (
    'adds exactly one line under the note\'s "## History": "- <source date>: was <old value> '
    '(source: <citation>)". ... gives (source: [[Sources/Episodes/2026-12-01-ab12cd34#^t12]]). '
    '... add "- <source date>: unresolved: <a> vs <b> (source: <one>, source: <other>)"'
)


@pytest.mark.parametrize("text, missing", [
    (NIGHTLY_HISTORY, []),
    (NIGHTLY_HISTORY.replace("<source date>: was", "<date>: was"), ["a dated '- <date>: was' line"]),
    (NIGHTLY_HISTORY.replace("- <source date>: unresolved", "unresolved"),
     ["a dated '- <date>: unresolved:' line"]),
    (NIGHTLY_HISTORY.replace("## History", "History"), ["## History"]),
    (NIGHTLY_HISTORY.replace("[[Sources/Episodes/", "[[Episodes/"), ["(source: [[Sources/Episodes/"]),
])
def test_nightly_matcher_takes_the_source_date_form(text, missing):
    assert _missing_nightly(text) == missing


# R10 as the runner does it: an absorbed extract is deleted only when the vault's git
# snapshot holds it; any other absorbed file, and an extract in a vault without git, is archived to
# Sources/Sessions. Every text that says an extract is deleted must give that condition in the same
# paragraph, and none may give the reason that does not hold (that an extract can be rebuilt).
DELETES_EXTRACT = re.compile(r"\bdelet\w*\b.*\bextracts?\b(?!-)|\bextracts?\b(?!-).*\bdelet", re.I | re.S)
GIT_CONDITION = re.compile(r"\bgit\b", re.I)
REBUILT = re.compile(r"\brebuil\w*\b[^.;|]*\bepisode", re.I)


def _r10_gaps(text: str) -> list[str]:
    said = [b for b in blocks(text) if DELETES_EXTRACT.search(b)]
    gaps = [f"no git condition: {b[:120]}" for b in said if not GIT_CONDITION.search(b)]
    gaps += [f"no archive to Sources/Sessions: {b[:120]}" for b in said if "Sources/Sessions" not in b]
    if not said:
        gaps.append("no paragraph says when an absorbed extract is deleted")
    if REBUILT.search(text):
        gaps.append("gives the 'rebuilt' reason, which does not hold")
    return gaps


def _work_rules() -> str:
    boot = load_module("bootstrap_r10", REPO / "scripts" / "bootstrap_vault.py")
    return boot.fill(boot.WORK_RULES)


def _patch_added() -> str:
    text = patch_file().read_text(encoding="utf-8")
    return "\n".join(ln[1:] for ln in text.splitlines() if ln.startswith("+") and not ln.startswith("+++"))


R10_TEXTS = {
    "doc": lambda: DOC.read_text(encoding="utf-8"),
    "template": lambda: TEMPLATE.read_text(encoding="utf-8"),
    "WORK_RULES": _work_rules,
    "folder-map": lambda: FOLDER_MAP.read_text(encoding="utf-8"),
    "patch": _patch_added,
}


@pytest.mark.parametrize("name", R10_TEXTS)
def test_r10_matches_the_runner(name):
    gaps = _r10_gaps(R10_TEXTS[name]())
    assert not gaps, "\n".join(gaps)


@pytest.mark.skipif(not have_powershell(), reason="the runner's prompts are rendered by Windows PowerShell")
def test_nightly_prompt_states_r10_as_the_runner_does():
    nightly = rendered_prompts()["nightly"]
    if OLD_CITATION in nightly:
        pytest.skip("the nightly prompt is an older text, without the git-held delete")
    gaps = _r10_gaps(nightly)
    assert not gaps, "\n".join(gaps)


def test_doc_r10_row_states_the_condition():
    row = next(r for r in rules_rows() if r["id"] == "R10")
    assert not _r10_gaps(row["rule"]), _r10_gaps(row["rule"])
    assert re.search(r"snapshot", row["why"], re.I), row["why"]


# The nightly's line, verbatim, and the wording R10 had before.
NIGHTLY_R10 = ("List it in the RESULT block; the runner deletes an absorbed extract when git holds a copy of "
          "it, and archives every other absorbed file to Sources/Sessions/.")
OLD_R10 = ("When the nightly absorbs an inbox file, the runner deletes it if it is a session extract and "
           "archives it to `Sources/Sessions/` otherwise. An extract can be rebuilt from its Episode.")


@pytest.mark.parametrize("text, clean", [(NIGHTLY_R10, True), (OLD_R10, False)])
def test_r10_matcher(text, clean):
    assert (not _r10_gaps(text)) is clean


@pytest.mark.skipif(shutil.which("git") is None or not (REPO / ".git").exists(), reason="needs the git tree")
def test_replaced_sentences_are_gone():
    # Spelled in pieces so this file does not match its own search.
    patterns = ["never " + "drop one", "Inbox files are " + "never deleted"]
    args = ["git", "-C", str(REPO), "grep", "-n"]
    for p in patterns:
        args += ["-e", p]
    run = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 1 and not run.stdout, run.stdout
