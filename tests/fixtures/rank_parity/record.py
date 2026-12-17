"""Record tests/fixtures/rank_parity/frozen.json: what an engine answers on the invented vaults.

Run it after a change that is meant to alter ranking, from the repo root:

    python tests/fixtures/rank_parity/record.py --label "<what the engine is>"

--engine records another tree (a plugin root), to compare two on the same vaults; give --out too then. The
vaults, the queries and the measuring child are in tests/_rank_parity.py; the test runs the same child on the
checkout. The scan never reads Episodes, so the crowded vault is recorded with the index on only.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # tests/

import _rank_parity as rp  # noqa: E402

RUNS = [("main", True), ("main", False), ("small", True), ("small", False), ("crowded", True)]


def run_name(vault: str, index_on: bool) -> str:
    return f"{vault}/{'index' if index_on else 'scan'}"


def record(engine: Path, work: Path) -> dict:
    runs = {}
    for name, index_on in RUNS:
        place = work / run_name(name, index_on).replace("/", "-")
        vault = rp.build(place, name)
        runs[run_name(name, index_on)] = rp.measure(engine, vault, index_on, place / "work")
    return runs


def write_frozen(words: list) -> int:
    ap = argparse.ArgumentParser(description="Record the rank-parity answers.")
    ap.add_argument("--engine", type=Path, default=HERE.parents[2], help="plugin root (default: this checkout)")
    ap.add_argument("--label", required=True, help="what the engine is, kept in the file")
    ap.add_argument("--out", type=Path, default=HERE / "frozen.json")
    a = ap.parse_args(words)
    with tempfile.TemporaryDirectory(prefix="rank-parity-") as tmp:
        runs = record(a.engine.resolve(), Path(tmp))
    frozen = {"reference": a.label, "frozen_now": rp.FROZEN_NOW.isoformat(), "runs": runs}
    with a.out.open("w", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(frozen, ensure_ascii=True, indent=1, sort_keys=True) + "\n")
    print(f"wrote {a.out}: {sum(len(r['search']) for r in runs.values())} searches, "
          f"{sum(len(r['hook']) for r in runs.values())} hook prompts")
    return 0


if __name__ == "__main__":
    sys.exit(write_frozen(sys.argv[1:]))
