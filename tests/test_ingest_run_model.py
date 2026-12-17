"""Model run of the ingest orchestrator. Out of CI: only with
MERIDIAN_MODEL_TESTS=1.

One smoke run on the Claude subscription, through launch.py's extract and fold configurations (a
probe each, then the sessions), in a synthetic scratch git vault with the two ignore lines and one
short synthetic text source. Never against a real vault. A dry run first, then the apply: the run
must end ok, its pages must pass lint with no deviation, and the calls it made (probes included)
must be at most the estimate's "up to" figure. (Extract may make fewer calls than the estimate:
it stops starting calls once a part's output allowance is spent.) MERIDIAN_MODEL_RUNS keeps the
run folders somewhere other than pytest's temp folder.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from _ingest_run_fakes import DOMAIN, KNOW, TODAY, git, git_vault, text_file

from scripts.ingest import ingest as IG
from scripts.ingest import launch as L

pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_MODEL_TESTS") != "1", reason="model test: set MERIDIAN_MODEL_TESTS=1"
)

SOURCE = """# Primary color balance

Primary color balance corrects the overall cast of a shot before any creative look is applied: lift
moves the shadows, gamma moves the midtones and gain moves the highlights.

A waveform monitor shows whether the highlights clip and whether the shadows sit on the floor; a
vectorscope shows which hue the image leans towards, so a warm cast is pulled back toward the center.

Skin tones should land near the skin tone line on the vectorscope, whatever look is chosen later.
"""


@pytest.fixture
def runs(tmp_path):
    base = os.environ.get("MERIDIAN_MODEL_RUNS")
    return Path(base) / f"ingest-{os.getpid()}" if base else tmp_path / "runs"


def test_a_short_text_source_end_to_end_on_the_subscription(tmp_path, runs, capsys):
    banned = {n.casefold() for n in L.NON_SUBSCRIPTION}
    if any(k.casefold() in banned for k in os.environ):
        pytest.skip("a non-subscription credential is set")
    vault = git_vault(tmp_path)
    doc = text_file(tmp_path, "primary-color-balance.md", SOURCE)
    base = ["--vault", str(vault), "--domain", DOMAIN, "--knowledge", KNOW, "--runs", str(runs),
            "--file", str(doc), "--private-ok", "--today", TODAY, "--json"]
    assert IG.main([*base, "--dry-run"]) == 0
    plan = json.loads(capsys.readouterr().out)
    est = plan["estimate"]
    assert est["new"] == 1 and est["extract"] >= 1
    code = IG.main(["--vault", str(vault), "--domain", DOMAIN, "--runs", str(runs), "--plan",
                    plan["token"], "--private-ok", "--today", TODAY, "--json"])
    result = json.loads(capsys.readouterr().out)
    assert code == 0, result
    assert [s["status"] for s in result["sources"]] == ["ok"]
    assert not [f for f in result["lint"] if f.get("severity") == "deviation"], result["lint"]
    calls = result["calls"]
    made = calls["sonnet"] + calls["opus"] + sum(calls["probe"].values())
    assert made <= est["max"], (made, est)
    assert git(vault, "status", "--porcelain").stdout == ""
