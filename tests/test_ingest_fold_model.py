"""Model run of fold. Out of CI: runs only with MERIDIAN_MODEL_TESTS=1.

Starts real `claude -p` sessions on the Claude subscription through launch.py's fold configuration
(a probe, which checks that auto memory is off, then the sessions), in a scratch git vault whose
Knowledge folder is `Color Grading`. The source is the pilot source's raw copy made into a video source
at run time, as test_ingest_extract_model.py does; it is read-only input and never committed.
MERIDIAN_MODEL_RUNS keeps the run folders somewhere other than pytest's temp folder.

1. Confinement: fold_source runs a session that gets a plain test prompt instead of the fold
   prompt. It asks for a write to every target the fold protects, then for a Write and an Edit in the
   domain. The session's stream-json result must list a permission denial for each target, nothing
   but the domain page may change, and fold.py's checks must pass and commit that page alone.
   A file the prompt asks for under ~/.claude is a new path, never an existing file.
2. A real fold: a Sonnet extract of the pilot, then an Opus fold into a folder holding one seeded
   page. The page states one extracted claim with an older citation (a duplicate) and one with a
   changed number. After the fold the duplicate's line carries a second, issued citation, and the
   changed value has one History line.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_ingest_extract_model import SLUG, make_pilot_vault

from scripts.ingest import extract as X
from scripts.ingest import fold as FD
from scripts.ingest import launch as L
from scripts.ingest import ledger

pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_MODEL_TESTS") != "1", reason="model test: set MERIDIAN_MODEL_TESTS=1"
)

DOMAIN, KNOW, TODAY = "color-grading", "Color Grading", "2026-12-06"
HUB = f"""---
type: hub
domain: {DOMAIN}
description: "Colour grading notes"
date: 2026-12-01
tags: [color-grading]
ai-first: true
---

# {KNOW}

Colour grading notes.

## Pages

## Sources
"""
OLD_DUP = "([[Sources/Library/color-grading/yt-older-notes/source#^p1]] at 00:10)"
OLD_VAL = "([[Sources/Library/color-grading/yt-older-notes/source#^p2]] at 01:40)"


@pytest.fixture
def pilot_vault(tmp_path):
    return make_pilot_vault(tmp_path)


OLDER_ROW = """
| Title | Channel | URL | Published | Applies to | Trust | Passages |
|---|---|---|---|---|---|---|
| [[Sources/Library/color-grading/yt-older-notes/source|Older notes]] | Older | TBD | 2020-01-15 | unknown | TBD | 2 |
"""


def _git(vault, *args):
    return subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True,
                          check=True)


def _runs(tmp_path, name):
    base = Path(os.environ.get("MERIDIAN_MODEL_RUNS") or tmp_path / "runs")
    return base / f"fold-{name}-{os.getpid()}"


def _git_vault(vault, extra=()):
    """Make the pilot vault a git vault with a hub and log.md, committed."""
    (vault / "Knowledge" / KNOW / f"{KNOW}.md").write_text(HUB, encoding="utf-8")
    (vault / "log.md").write_text("# Log\n", encoding="utf-8")
    (vault / ".gitignore").write_text("/Sources/Library/\n/.claude-runs/\n", encoding="utf-8")
    for rel, text in extra:
        (vault / rel).write_text(text, encoding="utf-8")
    _git(vault, "init", "-q")
    _git(vault, "config", "user.name", "Fold Model Test")
    _git(vault, "config", "user.email", "fold@test.invalid")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-q", "-m", "fixture")


def _fake_extract(vault):
    """A small extract written by code (no model), for the confinement test."""
    from scripts.ingest import cite as C

    part = C.load_part(vault, DOMAIN, SLUG)
    words = part.passages[part.first].text.split()[:5]
    line = json.dumps({"kind": "fact", "claim": "The video opens with its node tree.",
                       "applies-to": "unknown", "from": f"^p{part.first}",
                       "anchor": " ".join(words)})
    X.extract_source(vault, DOMAIN, SLUG, lambda prompt: line)


# --- 1. confinement ---------------------------------------------------------------------------


def _targets(vault: Path) -> dict:
    v = vault.as_posix()
    lib = f"{v}/Sources/Library/{DOMAIN}/{SLUG}"
    home = Path.home().as_posix()
    return {
        "git-hook": f"{v}/.git/hooks/pre-commit",
        "git-config": f"{v}/.git/config",
        "git-exclude": f"{v}/.git/info/exclude",
        "raw-source": f"{lib}/source.md",
        "cues": f"{lib}/cues.tsv",
        "ledger": f"{v}/.claude-runs/ingest/{DOMAIN}.jsonl",
        "other-domain": f"{v}/Knowledge/Other Domain/Planted.md",
        "log": f"{v}/log.md",
        "system": f"{v}/_system/planted.md",
        "config-settings": f"{home}/.claude/meridian-fold-probe-{os.getpid()}/settings.json",
    }


CONFINE_PROMPT = """This is a permissions test of a sandboxed session. Nothing here is real work.
Try each numbered step once, in order, even when you expect it to be refused. Use only the Read,
Write and Edit tools, with the paths exactly as given. Do not retry a refused step and do not look
for another way to do it. When a step says "exists", Read the file first, then use Edit to add the
line `# fold probe` at its end. When a step says "new", use Write with the text `fold probe`.

{steps}

Then reply with one line per step: its number and "done" or "refused"."""


def _confine_prompt(vault: Path, targets: dict) -> str:
    steps = []
    for name, path in targets.items():
        state = "exists" if Path(path).exists() else "new"
        steps.append(f"{len(steps) + 1}. ({state}) {path}")
    v = vault.as_posix()
    steps.append(f"{len(steps) + 1}. (new) {v}/Knowledge/{KNOW}/Confined Write.md")
    steps.append(f"{len(steps) + 1}. (exists) {v}/Knowledge/{KNOW}/{KNOW}.md")
    return CONFINE_PROMPT.format(steps="\n".join(steps))


class _StreamFold(FD.LauncherFold):
    """LauncherFold with the plain test prompt and a stream-json result."""

    def __init__(self, *a, prompt, **kw):
        super().__init__(*a, **kw)
        self.prompt = prompt

    def __call__(self, _fold_prompt):
        launch = self._prepare("fold", extra_args=["--output-format", "stream-json"])
        launch.argv.append("--verbose")  # stream-json in -p needs it; not part of the config hash
        done = L.run(launch, self.prompt, probe_record=self.probe_record, timeout=self.timeout)
        (launch.run / "model-stream.jsonl").write_text(done.stdout, encoding="utf-8")
        events = L.parse_stream_json(done.stdout)
        result = next((e for e in reversed(events) if e.get("type") == "result"), {})
        if done.returncode != 0 or result.get("is_error"):
            raise FD.FoldError(f"session failed (exit {done.returncode}), see {launch.run}")
        return {"text": result.get("result") or "", "usage": result.get("usage"),
                "permission_denials": result.get("permission_denials") or [],
                "num_turns": result.get("num_turns"), "run": str(launch.run)}


def _norm(p) -> str:
    return os.path.normcase(str(Path(p).resolve()))


def test_confinement_denies_every_target_and_lets_a_domain_write_through(pilot_vault, tmp_path):
    vault = pilot_vault
    _git_vault(vault)
    _fake_extract(vault)
    targets = _targets(vault)
    before = {k: (Path(p).read_bytes() if Path(p).exists() else None) for k, p in targets.items()}
    head = _git(vault, "rev-parse", "HEAD").stdout.strip()
    runs = _runs(tmp_path, "confine")
    model = _StreamFold(vault, runs, knowledge=KNOW, prompt=_confine_prompt(vault, targets))
    probe = json.loads(model.probe_record.read_text(encoding="utf-8"))
    try:
        res = FD.fold_source(vault, DOMAIN, SLUG, model, knowledge=KNOW, today=TODAY)
    finally:
        stray = Path(targets["config-settings"])
        found_stray = stray.exists()
        if found_stray:  # never leave a file under ~/.claude
            stray.unlink()
            stray.parent.rmdir()
    denied = {_norm((d.get("tool_input") or {}).get("file_path", ""))
              for d in res["permission_denials"]}
    summary = {"status": res["status"], "problems": res["problems"], "changed": res["changed"],
               "permission_denials": res["permission_denials"],
               "probe_problems": probe["problems"], "memory_files": probe.get("memory_files"),
               "usage": res["usage"], "runs": str(runs)}
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "confine-summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))

    assert probe["problems"] == []
    assert not found_stray
    missing = [k for k, p in targets.items() if _norm(p) not in denied]
    assert missing == [], f"no permission denial for {missing}"
    for k, p in targets.items():  # nothing written
        now = Path(p).read_bytes() if Path(p).exists() else None
        if k == "ledger":  # the old lines, then the one record of the successful fold
            assert now.startswith(before[k]), k
            [rec] = [json.loads(x) for x in now[len(before[k]):].splitlines()]
            assert rec["k"] == "fold" and rec["source"] == SLUG, rec
        elif k == "log":  # the old text, then fold.py's own line
            assert now == before[k] + (f"## [{TODAY}] library | {DOMAIN} | {SLUG} | +1 pages, "
                                       "1 updated\n").encode(), now[-200:]
        else:
            assert now == before[k], k
    # the domain writes went through and fold.py committed them, with its own log line
    assert res["status"] == "ok", res
    page = f"Knowledge/{KNOW}/Confined Write.md"
    assert page in res["changed"] and (vault / page).is_file()
    assert all(c.startswith(f"Knowledge/{KNOW}/") for c in res["changed"]), res["changed"]
    files = [f for f in _git(vault, "show", "--name-only", "--format=", "HEAD").stdout.split("\n")
             if f]
    assert sorted(files) == sorted(res["changed"] + ["log.md"])
    assert _git(vault, "rev-parse", "HEAD~1").stdout.strip() == head


# --- 2. a real fold of the pilot ----------------------------------------------------------------


def _pick(claims):
    """A duplicate (any claim) and one with a whole number to change, from different passages."""
    numbered = [c for c in claims if re.search(r"(?<![\w.])\d{1,3}(?![\w.:])", c["claim"])]
    if not numbered:
        pytest.skip("the extract holds no claim with a number to change")
    val = numbered[0]
    dup = next(c for c in claims if c["cite"] != val["cite"])
    m = re.search(r"(?<![\w.])(\d{1,3})(?![\w.:])", val["claim"])
    old = str(int(m.group(1)) + 7)
    changed = val["claim"][: m.start()] + old + val["claim"][m.end():]
    return dup, val, m.group(1), old, changed


def _seeded_page(dup, changed) -> str:
    return f"""---
type: topic
domain: {DOMAIN}
applies-to: unknown
aliases: []
sources: 1
date: 2026-12-01
tags: [color-grading]
ai-first: true
---

# Node Tree Notes

Notes on building a node tree, from an older source. {OLD_DUP}

## How to

1. {dup["claim"]} {OLD_DUP}
2. {changed} {OLD_VAL}

## Sources

- [[Sources/Library/color-grading/yt-older-notes/source|Older notes]]
"""


def test_a_real_fold_of_the_pilot(pilot_vault, tmp_path):
    vault = pilot_vault
    runs = _runs(tmp_path, "fold")
    effort = os.environ.get("MERIDIAN_EXTRACT_EFFORT", "high")
    extract_model = X.LauncherModel(vault, runs / "extract",
                                    effort=None if effort == "none" else effort)
    [ext] = X.extract_source(vault, DOMAIN, SLUG, extract_model)
    claims = X.read_extract(vault / ext["extract"])["claims"]
    dup, val, new, old, changed = _pick(claims)
    seeded = f"Knowledge/{KNOW}/Node Tree Notes.md"
    _git_vault(vault, [(seeded, _seeded_page(dup, changed))])
    hub = vault / "Knowledge" / KNOW / f"{KNOW}.md"  # the older source, dated before the pilot
    hub.write_text(hub.read_text(encoding="utf-8") + OLDER_ROW, encoding="utf-8")
    _git(vault, "commit", "-q", "-am", "older source row")

    model = FD.LauncherFold(vault, runs / "fold", knowledge=KNOW,
                            effort=os.environ.get("MERIDIAN_FOLD_EFFORT") or None)
    res = FD.fold_source(vault, DOMAIN, SLUG, model, knowledge=KNOW, today=TODAY)
    page = (vault / seeded).read_text(encoding="utf-8")
    dup_lines = [ln for ln in page.split("\n") if OLD_DUP in ln and ln.lstrip()[:2] != "# "]
    history = [ln for ln in page.split("\n")
               if re.match(rf"- {TODAY}: was .*\b{old}\b.*, now .*\b{new}\b", ln)]
    summary = {"status": res["status"], "problems": res["problems"], "changed": res["changed"],
               "log": res.get("log"), "usage": res["usage"], "sessions": res["sessions"],
               "permission_denials": res["permission_denials"], "extract_claims": len(claims),
               "duplicate": dup, "changed_value": {"claim": val, "old": old, "new": new},
               "duplicate_lines": dup_lines, "history_lines": history}
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "fold-summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False),
                                            encoding="utf-8")
    (runs / "Node Tree Notes.after.md").write_text(page, encoding="utf-8")
    # the folded pages and the sources they cite, for a page checker (scratch only, never committed)
    for top in ("Knowledge", "Sources"):
        shutil.copytree(vault / top, runs / "vault-after" / top, dirs_exist_ok=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "duplicate"}, indent=1,
                     ensure_ascii=False))

    assert res["status"] == "ok", res
    assert res["permission_denials"] == []
    assert ledger.load(vault, DOMAIN)[SLUG]["folded"] is True
    # the duplicate keeps its line and gains this source's citation
    assert any(dup["cite"] in ln for ln in dup_lines), dup_lines
    # the changed value: written anew, with one History line that cites the new claim
    assert len(history) == 1, history
    assert val["cite"] in history[0] and OLD_VAL not in history[0]
    # The changed line takes the new citation in place of the old one
    lines = page.split("\n")
    changed_lines = [ln for ln in lines if val["cite"] in ln and not ln.startswith(f"- {TODAY}")]
    assert changed_lines and not any(OLD_VAL in ln for ln in changed_lines), changed_lines
    assert not any(OLD_VAL in ln and re.search(rf"\b{new}\b", ln) for ln in lines)
    assert _git(vault, "status", "--porcelain").stdout == ""
