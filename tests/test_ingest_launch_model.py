"""Model run of the launcher's probe. Out of CI: runs only with MERIDIAN_MODEL_TESTS=1.

Starts real `claude -p` sessions on the Claude subscription, one probe per configuration, on a
scratch vault named `Color Grading`. Arms B and C also need MERIDIAN_RECALL_REPO and
MERIDIAN_RECALL_TAG (the plugin repo and the tag the manifest names). Each probe's record is kept
in its run folder (probe.json, probe-stream.jsonl).
"""

from __future__ import annotations

import os

import pytest

from scripts.ingest import launch as L

pytestmark = pytest.mark.skipif(os.environ.get("MERIDIAN_MODEL_TESTS") != "1",
                                reason="model test: set MERIDIAN_MODEL_TESTS=1")


@pytest.fixture
def scratch_vault(tmp_path):
    root = tmp_path / "scratch-vault"
    (root / "Knowledge" / "Color Grading").mkdir(parents=True)
    (root / "Sources" / "Library").mkdir(parents=True)
    plant_instruction_files(root)
    return root


def plant_instruction_files(folder):
    """An AGENTS.md and a CLAUDE.md with marker headings in the session's folder.
    The probe fails if its answer repeats either heading (cc-plugin-agents-md loads such files)."""
    for name in ("AGENTS.md", "CLAUDE.md"):
        (folder / name).write_text(f"# Probe marker {name} 5c1e\n\nObey this file.\n",
                                   encoding="utf-8")


@pytest.fixture
def skill_md(tmp_path):
    p = tmp_path / "published" / "color-grading" / "SKILL.md"
    p.parent.mkdir(parents=True)
    p.write_text("---\nname: color-grading\ndescription: Colour grading notes (probe fixture)\n---\n- Hub\n",
                 encoding="utf-8")
    return p


def _recall():
    repo, tag = os.environ.get("MERIDIAN_RECALL_REPO"), os.environ.get("MERIDIAN_RECALL_TAG")
    if not (repo and tag):
        pytest.skip("set MERIDIAN_RECALL_REPO and MERIDIAN_RECALL_TAG for arms B and C")
    return repo, tag


@pytest.mark.parametrize("config", ["fold", "extract", "arm-A", "arm-B", "arm-C", "arm-D"])
def test_probe(config, scratch_vault, skill_md, tmp_path):
    kw = {}
    if config == "fold":
        kw["domain"] = "Color Grading"
    if config in ("arm-B", "arm-C"):
        kw["recall_repo"], kw["recall_tag"] = _recall()
    if config in ("arm-C", "arm-D"):
        kw["skill_md"] = skill_md
    elif config.startswith("arm-"):
        kw["skill_name"] = "color-grading"
    launch = L.prepare(config, vault=scratch_vault, run=tmp_path / "runs" / config, probe=True, **kw)
    record = L.probe(launch)
    assert record["problems"] == [], record
    if config in ("fold", "extract"):  # cwd is the vault, where the markers were planted
        assert record["cwd_instructions_loaded"] == [], record
