"""The ingest orchestrator end to end, with fake models.

Arguments, the dry run (no model call, the vault byte for byte the same), the preflight refusals,
private documents, apply with resume and the batch rules, the budget stop, plan tokens, the
background start and --status, and the command file's flags. Every model is a fake from
_ingest_run_fakes.py; URL and YouTube inputs use fetch's injectable runner, so there is no network.
"""

from __future__ import annotations

import base64
import json
import os
import re
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from _ingest_run_fakes import (
    DOMAIN,
    KNOW,
    TEXT_SLUG,
    TODAY,
    VIDEO_SLUG,
    VIDEO_URL,
    CitingExtract,
    FailingSession,
    PageFold,
    fs_spy,
    git,
    git_vault,
    text_file,
    transcript_api,
    tree_hashes,
    yt_run,
)

from scripts.ingest import estimate as E
from scripts.ingest import extract as X
from scripts.ingest import fold as FD
from scripts.ingest import ingest as IG
from scripts.ingest import launch as L
from scripts.ingest import ledger

REPO = Path(__file__).resolve().parents[1]
COMMAND = REPO / "commands" / "ingest.md"


class Killed(BaseException):
    """Stands in for the process being stopped mid-batch."""


@pytest.fixture
def vault(tmp_path):
    return git_vault(tmp_path)


@pytest.fixture
def runs(tmp_path):
    return tmp_path / "runs"


@pytest.fixture
def doc(tmp_path):
    return text_file(tmp_path)


def hooks(vault, ex=None, fold=None, **kw):
    ex = ex if ex is not None else CitingExtract()
    fold = fold if fold is not None else PageFold(vault)
    base = dict(run=yt_run(), transcript_api=transcript_api(),
                extract_model=lambda v, r: ex, fold_model=lambda v, r, k: fold)
    base.update(kw)
    return IG.Hooks(**base)


def args(vault, runs, *more, domain=DOMAIN):
    return ["--vault", str(vault), "--domain", domain, "--runs", str(runs), "--today", TODAY,
            "--json", *more]


def run(capsys, argv, h):
    code = IG.main(argv, hooks=h)
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


def both(doc):
    return ["--url", VIDEO_URL, "--file", str(doc), "--private-ok"]


# --- 2. arguments ---------------------------------------------------------------------------------


@pytest.mark.parametrize("domain", ["Color Grading", "../x", "color_grading", "x-", "x--y"])
def test_a_bad_domain_is_refused_with_nothing_written(vault, runs, doc, capsys, domain):
    before = tree_hashes(vault)
    code, out = run(capsys, args(vault, runs, "--file", str(doc), domain=domain), hooks(vault))
    assert code == 2 and "error" in out
    assert not runs.exists()
    assert tree_hashes(vault) == before


@pytest.mark.parametrize("know", ["Skills", "a/b", "..", "Bad*Name"])
def test_a_bad_knowledge_folder_is_refused_with_nothing_written(vault, runs, doc, capsys, know):
    before = tree_hashes(vault)
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--knowledge", know),
                    hooks(vault))
    assert code == 2 and "Knowledge folder" in out["error"]
    assert not runs.exists()
    assert tree_hashes(vault) == before


def test_the_knowledge_folder_defaults_to_the_domain_capitalised():
    assert IG.knowledge_for("color-grading") == "Color Grading"
    assert IG.knowledge_for("bread") == "Bread"


def test_runs_inside_the_vault_is_refused(vault, doc, capsys):
    code, out = run(capsys, args(vault, vault / "runs", "--file", str(doc)), hooks(vault))
    assert code == 2 and "outside the vault" in out["error"]
    assert not (vault / "runs").exists()


def test_a_file_or_folder_inside_the_vault_is_refused(vault, runs, capsys):
    inside = vault / "Knowledge" / KNOW / f"{KNOW}.md"
    code, out = run(capsys, args(vault, runs, "--file", str(inside)), hooks(vault))
    assert code == 2 and "inside the vault" in out["error"]
    code, out = run(capsys, args(vault, runs, "--folder", str(vault / "Knowledge")), hooks(vault))
    assert code == 2 and "outside the vault" in out["error"]
    assert not runs.exists()


def test_folder_and_list_inputs_expand_in_that_order(tmp_path, vault):
    folder = tmp_path / "docs"
    (folder / "sub").mkdir(parents=True)
    for name in ("b.md", "a.txt", "c.pdf", "d.docx", "e.HTML"):
        (folder / name).write_text("x", encoding="utf-8")
    (folder / "sub" / "f.md").write_text("x", encoding="utf-8")
    urls = tmp_path / "urls.txt"
    urls.write_text("# reading list\nhttps://example.org/one\n\n  https://example.org/two  \n",
                    encoding="utf-8")
    a = IG.build_parser().parse_args(["--url", "https://example.org/zero", "--folder",
                                      str(folder), "--list", str(urls)])
    got = IG.expand_inputs(a, vault, None)
    assert [(i.kind, Path(i.value).name if i.kind == "file" else i.value) for i in got] == [
        ("url", "https://example.org/zero"), ("file", "a.txt"), ("file", "b.md"),
        ("file", "c.pdf"), ("file", "e.HTML"), ("url", "https://example.org/one"),
        ("url", "https://example.org/two")]
    assert [i.private for i in got] == [False, True, True, True, True, False, False]


# --- 4. the dry run -------------------------------------------------------------------------------


def _no_models(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a model, a probe or a subprocess.run was started")

    monkeypatch.setattr(L, "_start", boom)
    monkeypatch.setattr(L, "probe", boom)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(X, "LauncherModel", boom)
    monkeypatch.setattr(FD, "LauncherFold", boom)


def _real_hooks(**kw):
    return IG.Hooks(run=yt_run(), transcript_api=transcript_api(), **kw)


def test_a_dry_run_writes_nothing_in_the_vault_and_calls_no_model(vault, runs, doc, capsys,
                                                                  monkeypatch):
    _no_models(monkeypatch)
    before = tree_hashes(vault)
    code, out = run(capsys, args(vault, runs, *both(doc), "--dry-run"), _real_hooks())
    assert code == 0, out
    assert tree_hashes(vault) == before
    token = out["token"]
    assert re.fullmatch(r"[0-9a-f]{32}", token)
    plan = json.loads((runs / "plans" / f"{token}.json").read_text(encoding="utf-8"))
    assert plan["domain"] == DOMAIN and plan["knowledge"] == KNOW
    assert {s["slug"] for s in plan["sources"]} == {VIDEO_SLUG, TEXT_SLUG}
    for s in plan["sources"]:
        assert s["content-hash"].startswith("sha256:") and "private" in s
        assert (runs / "plans" / token / "Sources" / "Library" / DOMAIN / s["slug"]
                / "source.md").is_file()
    assert plan["estimate"]["extract"] == out["estimate"]["extract"] > 0
    assert out["block"][0] == "ingest plan: 2 sources (2 new, 0 to resume, 0 already folded)"


def test_a_dry_run_prints_the_block_and_the_token(vault, runs, doc, capsys, monkeypatch):
    _no_models(monkeypatch)
    argv = [a for a in args(vault, runs, *both(doc), "--dry-run") if a != "--json"]
    assert IG.main(argv, hooks=_real_hooks()) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("ingest plan: 2 sources")
    assert lines[1].startswith("claude -p calls: ")
    assert lines[2].startswith("tokens (characters / 4, plus 1,100 per call and 3,800 per fold")
    assert "sonnet in ~" in lines[2]
    assert lines[3].endswith(": within")
    assert re.fullmatch(r"plan: [0-9a-f]{32}", lines[-1])


def test_dry_run_exit_codes(vault, runs, doc, capsys, monkeypatch):
    _no_models(monkeypatch)
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--dry-run"), _real_hooks())
    assert code == 1 and any("--private-ok" in r for r in out["refusals"])

    def no_transcript(vid):
        raise RuntimeError("no captions")

    h = IG.Hooks(run=yt_run(), transcript_api=no_transcript)
    code, out = run(capsys, args(vault, runs, "--url", VIDEO_URL, "--dry-run"), h)
    assert code == 2 and out["errors"] and "no transcript" in out["errors"][0]["error"]
    code, out = run(capsys, args(vault, runs, "--url", VIDEO_URL, "--dry-run", "--max-sonnet",
                                 "10"), _real_hooks())
    assert code == 1 and any("over the cap" in r for r in out["refusals"])
    assert out["block"][3].endswith(": OVER")


# --- 5. the preflight -----------------------------------------------------------------------------


def _refused(capsys, vault, argv, h, needle):
    ex, fold = h.extract_model(None, None), h.fold_model(None, None, None)
    before = tree_hashes(vault)
    code, out = run(capsys, argv, h)
    assert code == 1, out
    assert any(needle in r for r in out["refusals"]), out["refusals"]
    assert tree_hashes(vault) == before
    assert ex.prompts == [] and fold.prompts == []
    return out


def test_preflight_refuses_a_vault_that_is_not_the_work_tree_root(vault, runs, capsys):
    inner = vault / "Inner"
    (inner / "Knowledge").mkdir(parents=True)
    _refused(capsys, inner, args(inner, runs, "--url", VIDEO_URL), hooks(inner),
             "root of its git work tree")


def test_preflight_refuses_a_dirty_tree(vault, runs, capsys):
    (vault / "Loose note.md").write_text("draft\n", encoding="utf-8")
    _refused(capsys, vault, args(vault, runs, "--url", VIDEO_URL), hooks(vault),
             "uncommitted changes")


def test_preflight_names_the_ignore_lines_and_never_edits_gitignore(tmp_path, runs, capsys):
    v = git_vault(tmp_path, ignore=())
    out = _refused(capsys, v, args(v, runs, "--url", VIDEO_URL), hooks(v), ".gitignore")
    line = next(r for r in out["refusals"] if ".gitignore" in r)
    assert '"/Sources/Library/"' in line and '"/.claude-runs/"' in line


def test_preflight_refuses_a_non_subscription_credential(vault, runs, capsys):
    env = {"PATH": os.environ.get("PATH", ""), "ANTHROPIC_API_KEY": "placeholder"}
    _refused(capsys, vault, args(vault, runs, "--url", VIDEO_URL), hooks(vault, environ=env),
             "ANTHROPIC_API_KEY")


def test_preflight_refuses_an_old_yt_dlp_for_a_youtube_input(vault, runs, capsys):
    _refused(capsys, vault, args(vault, runs, "--url", VIDEO_URL),
             hooks(vault, run=yt_run("2025.01.01")), "yt-dlp")


def test_yt_dlp_is_not_checked_without_a_youtube_input(vault, runs, doc, capsys):
    r = yt_run("2025.01.01")
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok", "--dry-run"),
                    hooks(vault, run=r))
    assert code == 0, out
    assert r.calls == []


HOLDER = textwrap.dedent("""\
    import ctypes, sys
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    h = k32.CreateMutexW(None, True, sys.argv[1])
    print("held", flush=True)
    sys.stdin.read()
    """)


@pytest.mark.skipif(sys.platform != "win32", reason="the pass lock is a Windows named mutex")
def test_a_lock_held_by_another_process_refuses_with_nothing_written(vault, runs, capsys):
    child = subprocess.Popen([sys.executable, "-c", HOLDER, FD.pass_lock_name(vault)],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "held"
        _refused(capsys, vault, args(vault, runs, "--url", VIDEO_URL), hooks(vault),
                 "pass lock")
    finally:
        child.stdin.close()
        child.wait(timeout=30)


# --- 6. private documents --------------------------------------------------------------------


def test_a_file_input_without_private_ok_is_refused_before_any_write(vault, runs, doc, capsys):
    out = _refused(capsys, vault, args(vault, runs, "--file", str(doc)), hooks(vault),
                   "--private-ok")
    assert any(IG.PRIVATE_SENTENCE in line for line in out["block"])


def test_a_file_input_with_private_ok_goes_ahead(vault, runs, doc, capsys):
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"), hooks(vault))
    assert code == 0, out
    assert [s["status"] for s in out["sources"]] == ["ok"]


def test_a_url_needs_no_flag(vault, runs, capsys):
    code, out = run(capsys, args(vault, runs, "--url", VIDEO_URL), hooks(vault))
    assert code == 0, out
    assert [s["slug"] for s in out["sources"]] == [VIDEO_SLUG]


def test_pasted_text_is_private(vault, runs, capsys):
    h = hooks(vault, stdin="# Notes\n\nKeep the lens cap on the camera between takes.\n")
    code, out = run(capsys, args(vault, runs, "--stdin", "--title", "Notes", "--dry-run"), h)
    assert code == 1 and out["private"] == ["notes"]


# --- 7. apply -------------------------------------------------------------------------------------


def _log_lines(vault):
    return [x for x in (vault / "log.md").read_text(encoding="utf-8").splitlines()
            if f"library | {DOMAIN} |" in x]


def test_text_and_video_end_to_end(vault, runs, doc, capsys):
    ex, fold = CitingExtract(), PageFold(vault)
    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault, ex, fold))
    assert code == 0, out
    assert out["status"] == "ok"
    assert [s["slug"] for s in out["sources"]] == [VIDEO_SLUG, TEXT_SLUG]
    for s in out["sources"]:
        assert s["status"] == "ok" and s["pages_new"] == 1
        assert s["content-hash"].startswith("sha256:")
        assert s["log"].endswith("| +1 pages, 0 updated")
        assert s["calls"]["sonnet"] >= 1 and s["calls"]["opus"] == 1
        assert (vault / "Knowledge" / KNOW / f"{s['slug']}.md").is_file()
    assert len(_log_lines(vault)) == 2
    led = ledger.load(vault, DOMAIN)
    assert led[VIDEO_SLUG]["folded"] and led[TEXT_SLUG]["folded"]
    for slug in (VIDEO_SLUG, TEXT_SLUG):
        assert not list((vault / X.extracts_dir(DOMAIN, slug)).glob("*.md"))
    assert git(vault, "status", "--porcelain").stdout == ""
    assert isinstance(out["lint"], list)
    saved = json.loads((runs / "results" / f"{out['token']}.json").read_text(encoding="utf-8"))
    assert saved["sources"][0]["content-hash"] == out["sources"][0]["content-hash"]
    assert saved["estimate"] == out["estimate"]
    # the plan is used once, and its scratch copies are gone
    assert (runs / "plans" / f"{out['token']}.used").exists()
    assert not (runs / "plans" / out["token"]).exists()


def test_a_killed_run_resumes_with_only_the_calls_still_owed(vault, runs, doc, capsys):
    ex1, fold1 = CitingExtract(), PageFold(vault, fail_at=1, exc=Killed)
    with pytest.raises(Killed):
        IG.main(args(vault, runs, *both(doc)), hooks=hooks(vault, ex1, fold1))
    capsys.readouterr()
    assert len(ex1.prompts) >= 1  # the first source was extracted
    first = ledger.load(vault, DOMAIN)[VIDEO_SLUG]
    assert all(p["extracted"] for p in first["parts"]) and not first["folded"]
    ex2, fold2 = CitingExtract(), PageFold(vault)
    code, plan = run(capsys, args(vault, runs, *both(doc), "--dry-run"), hooks(vault, ex2, fold2))
    est = plan["estimate"]
    assert (est["new"], est["resume"]) == (1, 1)
    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault, ex2, fold2))
    assert code == 0, out
    assert len(ex2.prompts) == est["extract"]
    assert out["sources"][0]["calls"]["sonnet"] == 0
    assert len(fold2.prompts) == 2
    assert git(vault, "status", "--porcelain").stdout == ""


def test_an_already_folded_source_makes_no_call(vault, runs, doc, capsys):
    assert run(capsys, args(vault, runs, *both(doc)), hooks(vault))[0] == 0
    ex, fold = CitingExtract(), PageFold(vault)
    head = git(vault, "rev-parse", "HEAD").stdout
    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault, ex, fold))
    assert code == 0, out
    assert [s["status"] for s in out["sources"]] == ["skipped: already folded"] * 2
    assert ex.prompts == [] and fold.prompts == []
    assert git(vault, "rev-parse", "HEAD").stdout == head


def test_the_budget_stop_leaves_the_ledger_consistent(vault, runs, doc, capsys):
    ex = CitingExtract(usage={"input_tokens": 999_000, "output_tokens": 1_000})
    code, out = run(capsys, args(vault, runs, *both(doc), "--max-sonnet", "1000000"),
                    hooks(vault, ex))
    assert code == 1, out
    assert out["status"] == "stopped: budget"
    assert [s["status"] for s in out["sources"]] == ["ok", "stopped: budget"]
    led = ledger.load(vault, DOMAIN)
    assert led[VIDEO_SLUG]["folded"]
    assert not led[TEXT_SLUG]["folded"]
    assert not any(p["extracted"] for p in led[TEXT_SLUG]["parts"])
    assert out["usage"]["sonnet"]["input_tokens"] == 999_000
    assert git(vault, "status", "--porcelain").stdout == ""


def test_probe_usage_counts_against_the_cap(tmp_path):
    rec = tmp_path / "probe-001" / "probe.json"
    rec.parent.mkdir()
    rec.write_text("{}", encoding="utf-8")
    (rec.parent / "probe-stream.jsonl").write_text(
        json.dumps({"type": "result", "usage": {"input_tokens": 7, "output_tokens": 3}}) + "\n",
        encoding="utf-8")

    class Probed:
        probe_record = rec

        def __call__(self, prompt):
            return {"items": []}

    meter = IG.Meter({"sonnet": 100, "opus": 100})
    models = IG._Models(tmp_path, tmp_path / "s", KNOW,
                        IG.Hooks(extract_model=lambda v, r: Probed()), meter)
    models.extract()
    assert meter.probes["sonnet"] == 1 and meter.spent("sonnet") == 10


def test_a_probe_that_left_no_usage_counts_at_its_worst_case(tmp_path):
    rec = tmp_path / "probe-001" / "probe.json"
    rec.parent.mkdir()
    rec.write_text("{}", encoding="utf-8")
    (rec.parent / "probe-stream.jsonl").write_text(json.dumps({"type": "result"}) + "\n",
                                                   encoding="utf-8")

    class Probed:
        probe_record = rec

        def __call__(self, prompt):
            return {"items": [], "usage": {"input_tokens": 1}}

    meter = IG.Meter({"sonnet": 10**9, "opus": 10**9})
    IG._Models(tmp_path, tmp_path / "s", KNOW,
               IG.Hooks(extract_model=lambda v, r: Probed()), meter).extract()
    assert meter.probes["sonnet"] == 1
    assert meter.spent("sonnet") == (-(-len(L.PROBE_PROMPT) // 4) + E.CALL_OVERHEAD
                                     + X.OUTPUT_BUDGET)
    assert [u["what"] for u in meter.unreported] == ["probe"]


def test_failed_scope_stops_the_batch(vault, runs, doc, capsys):
    fold = PageFold(vault, extra=("Knowledge/Elsewhere/stray.md", "stray\n"))
    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault, fold=fold))
    assert code == 1
    assert out["status"] == "stopped: FAILED scope"
    assert [s["status"] for s in out["sources"]] == ["FAILED scope"]
    assert len(fold.prompts) == 1
    assert TEXT_SLUG not in ledger.load(vault, DOMAIN)


def test_a_changed_source_is_refused_and_the_batch_goes_on(vault, runs, doc, capsys, tmp_path):
    assert run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"), hooks(vault))[0] == 0
    changed = text_file(tmp_path, "bread-basics.md",
                        "# Bread basics\n\nA different first paragraph about flour.\n")
    code, out = run(capsys, args(vault, runs, "--file", str(changed), "--private-ok", "--url",
                                 VIDEO_URL), hooks(vault))
    statuses = {s["slug"]: s["status"] for s in out["sources"]}
    assert statuses[TEXT_SLUG].startswith("refused: source changed")
    assert statuses[VIDEO_SLUG] == "ok"
    assert code == 1 and out["status"] == "done with errors"


# --- plan tokens ----------------------------------------------------------------------------------


def _dry(capsys, vault, runs, doc, h=None):
    code, out = run(capsys, args(vault, runs, *both(doc), "--dry-run"), h or hooks(vault))
    assert code == 0, out
    return out["token"]


def test_apply_by_plan_token(vault, runs, doc, capsys):
    token = _dry(capsys, vault, runs, doc)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 0, out
    assert out["token"] == token and out["status"] == "ok"
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1 and "used" in out["error"]


def test_a_changed_scratch_copy_refuses_the_plan(vault, runs, doc, capsys):
    token = _dry(capsys, vault, runs, doc)
    src = runs / "plans" / token / "Sources" / "Library" / DOMAIN / TEXT_SLUG / "source.md"
    src.chmod(stat.S_IWRITE | stat.S_IREAD)
    src.write_text(src.read_text(encoding="utf-8") + "\nPlanted line. ^p99\n", encoding="utf-8")
    before = tree_hashes(vault)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1 and "changed since the plan" in out["error"]
    assert tree_hashes(vault) == before


def test_an_unknown_expired_or_foreign_plan_is_refused(vault, runs, doc, capsys, tmp_path):
    code, out = run(capsys, args(vault, runs, "--plan", "0" * 32), hooks(vault))
    assert code == 1 and "unknown" in out["error"]
    token = _dry(capsys, vault, runs, doc)
    other = git_vault(tmp_path, name="other")
    code, out = run(capsys, args(other, runs, "--plan", token, "--private-ok"), hooks(other))
    assert code == 1 and "another vault" in out["error"]
    later = hooks(vault, now=lambda: time.time() + IG.PLAN_TTL_S + 60)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), later)
    assert code == 1 and "expired" in out["error"]
    assert not (runs / "plans" / token).exists()  # the scratch copies went with it


@pytest.mark.parametrize("bad", ["../..", "..\\..\\x", "C:/Windows", "/etc/passwd",
                                 "ABCDEF" + "0" * 26, "0" * 31, "0" * 33])
def test_a_token_of_any_other_form_is_refused_before_a_path_is_built(vault, runs, capsys, bad):
    code, out = run(capsys, args(vault, runs, "--plan", bad), hooks(vault))
    assert code == 2 and "32 lowercase hex" in out["error"]
    code = IG.main(["--status", bad, "--runs", str(runs)], hooks=hooks(vault))
    assert code == 2
    capsys.readouterr()
    assert not runs.exists()


# --- 8. background and status ---------------------------------------------------------------------


def test_background_starts_the_plan_detached_with_every_value(vault, runs, doc, capsys):
    seen = []

    def runner(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "4242", "")

    code, out = run(capsys, args(vault, runs, *both(doc), "--background", "--max-opus",
                                 "1500000"), hooks(vault, background_runner=runner))
    assert code == 0, out
    assert out["pid"] == 4242
    token = out["token"]
    assert out["result"] == str(runs.resolve() / "results" / f"{token}.json")
    script = base64.b64decode(seen[0][seen[0].index("-EncodedCommand") + 1]).decode("utf-16-le")
    for want in ("--plan " + token, "-m scripts.ingest.ingest", f"--vault {vault}",
                 f"--domain {DOMAIN}", "--knowledge \"Color Grading\"", "--max-opus 1500000",
                 "--max-sonnet 2000000", "--private-ok", f"--today {TODAY}", "--runs "):
        assert want in script, want
    assert "--background" not in script and "--dry-run" not in script
    assert (runs / "plans" / f"{token}.json").is_file()  # the child uses it
    assert not (vault / "Sources").exists()  # the parent wrote nothing in the vault


def test_status_for_a_missing_running_and_finished_run(vault, runs, doc, capsys):
    assert IG.main(["--status", "f" * 32, "--runs", str(runs)]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "unknown"
    token = _dry(capsys, vault, runs, doc)
    assert IG.main(["--status", token, "--runs", str(runs)]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "running"}
    assert run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))[0] == 0
    assert IG.main(["--status", token, "--runs", str(runs)]) == 0
    done = json.loads(capsys.readouterr().out)
    assert done["status"] == "ok" and done["token"] == token


def test_a_refused_plan_leaves_a_result_so_status_is_not_running(vault, runs, doc, capsys):
    token = _dry(capsys, vault, runs, doc)
    (vault / "Loose note.md").write_text("draft\n", encoding="utf-8")
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1 and out["status"] == "refused"
    assert IG.main(["--status", token, "--runs", str(runs)]) == 0
    done = json.loads(capsys.readouterr().out)
    assert done["status"] == "refused" and "uncommitted changes" in done["refusals"][0]


# --- 10. the command file -------------------------------------------------------------------------


def _fenced(text: str) -> list[str]:
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S)


def test_the_command_names_only_flags_the_cli_accepts():
    text = COMMAND.read_text(encoding="utf-8")
    accepted = {o for act in IG.build_parser()._actions for o in act.option_strings}
    calls = [line.split("scripts.ingest.ingest", 1)[1] for b in _fenced(text)
             for line in b.splitlines() if "scripts.ingest.ingest" in line]
    assert calls
    used = {f for c in calls for f in re.findall(r"(?<![\w-])--[a-z][a-z-]*", c)}
    assert used - accepted == set()
    assert {"--dry-run", "--plan", "--background", "--status", "--private-ok"} <= used


def test_the_command_asks_the_private_question_and_plans_before_it_applies():
    text = COMMAND.read_text(encoding="utf-8")
    assert IG.PRIVATE_SENTENCE in text
    assert text.index("--dry-run") < text.index("--plan")
    assert 'uv run --directory "SKILL_ROOT" python -m scripts.ingest.ingest' in text


# --- failed sessions are metered -------------------------------------


SPENT = {"input_tokens": 600_000, "output_tokens": 1_000, "cache_creation_input_tokens": 0}


def test_a_failed_extract_session_counts_and_the_batch_stops_at_the_cap(vault, runs, doc, capsys,
                                                                       tmp_path):
    doc2 = text_file(tmp_path, "second-notes.md")
    made = []

    def extract_model(v, r):
        made.append(FailingSession(r, "extract", X.ExtractError, usage=SPENT))
        return made[-1]

    code, out = run(capsys, args(vault, runs, "--url", VIDEO_URL, "--file", str(doc), "--file",
                                 str(doc2), "--private-ok", "--max-sonnet", "1000000"),
                    hooks(vault, extract_model=extract_model))
    assert code == 1, out
    assert out["status"].startswith("stopped: budget")
    statuses = [s["status"] for s in out["sources"]]
    assert statuses[0].startswith("error:") and statuses[1].startswith("error:")
    assert statuses[2] == "stopped: budget"
    assert len(made[0].prompts) == 2  # the third session never started
    assert out["usage"]["sonnet"]["input_tokens"] == 1_200_000
    assert out["calls"]["sonnet"] == 2
    assert [f["counted"] for f in out["failed_sessions"]] == ["reported", "reported"]
    assert out["sources"][0]["usage"]["sonnet"]["input_tokens"] == 600_000


def test_a_failed_session_without_usage_counts_at_its_worst_case(vault, runs, doc, capsys):
    made = []

    def extract_model(v, r):
        made.append(FailingSession(r, "extract", X.ExtractError, usage=None))
        return made[-1]

    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault, extract_model=extract_model))
    assert code == 1, out
    [prompt] = made[0].prompts
    assert out["usage"]["sonnet"]["input_tokens"] == -(-len(prompt) // 4) + E.CALL_OVERHEAD
    assert out["usage"]["sonnet"]["output_tokens"] == X.OUTPUT_BUDGET
    assert out["status"].startswith("done with errors") and "worst case" in out["status"]
    [failed] = out["failed_sessions"]
    assert failed["model"] == "sonnet" and failed["counted"] == "worst case"
    assert failed["run"].endswith("extract-001")


def test_a_failed_fold_session_counts_and_the_batch_is_not_ok(vault, runs, doc, capsys):
    used = {"input_tokens": 70_000, "output_tokens": 3_000, "cache_creation_input_tokens": 500}

    def fold_model(v, r, k):
        return FailingSession(r, "fold", FD.FoldError, usage=used)

    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault, fold_model=fold_model))
    assert code == 1, out
    assert out["sources"][0]["status"] == "FAILED session"
    assert out["usage"]["opus"] == used
    assert out["status"].startswith("done with errors")
    assert IG.main(["--status", out["token"], "--runs", str(runs)]) == 0
    assert json.loads(capsys.readouterr().out)["status"].startswith("done with errors")


def test_a_failed_fold_session_over_the_cap_stops_the_batch(vault, runs, doc, capsys):
    ex = CitingExtract()
    big = {"input_tokens": 1_500_000, "output_tokens": 1_000}

    def fold_model(v, r, k):
        return FailingSession(r, "fold", FD.FoldError, usage=big)

    code, out = run(capsys, args(vault, runs, *both(doc), "--max-opus", "1000000"),
                    hooks(vault, ex, fold_model=fold_model))
    assert code == 1
    assert out["status"].startswith("stopped: budget")
    assert len(out["sources"]) == 1
    assert TEXT_SLUG not in ledger.load(vault, DOMAIN)  # the second source was never started


def test_metered_counts_a_failure_then_refuses_the_next_call(tmp_path):
    meter = IG.Meter({"sonnet": 100, "opus": 100})
    model = IG.metered(FailingSession(tmp_path, "extract", X.ExtractError,
                                      usage={"input_tokens": 150}),
                       meter, "sonnet", tmp_path)
    with pytest.raises(X.ExtractError):
        model("prompt")
    assert meter.spent("sonnet") == 150 and meter.calls["sonnet"] == 1
    with pytest.raises(IG.BudgetStop):
        model("prompt")
    assert len(list(tmp_path.glob("extract-*"))) == 1


# --- No usage is charged at the worst case; a failed probe is metered ---------


@pytest.mark.parametrize("usage", [None, {}, "x", {"input_tokens": "7"},
                                   {"input_tokens": True}, {"cache_read_input_tokens": 9}])
def test_a_successful_session_without_usage_counts_at_its_worst_case(tmp_path, usage):
    def model(prompt):
        return {"items": []} if usage is None else {"items": [], "usage": usage}

    meter = IG.Meter({"sonnet": 10**9, "opus": 10**9})
    IG.metered(model, meter, "sonnet", tmp_path)("p" * 400)
    assert meter.calls["sonnet"] == 1
    assert meter.spent("sonnet") == 100 + E.CALL_OVERHEAD + X.OUTPUT_BUDGET
    assert meter.unreported == [{"model": "sonnet", "what": "session", "counted": "worst case",
                                 "usage": {"input_tokens": 100 + E.CALL_OVERHEAD,
                                           "output_tokens": X.OUTPUT_BUDGET}}]
    assert meter.failed == []


def test_a_batch_whose_sessions_carry_no_usage_is_charged_and_says_so(vault, runs, doc, capsys):
    ex = CitingExtract()  # its replies carry no usage
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault, ex))
    assert code == 0, out
    n = len(ex.prompts)
    assert n >= 1 and out["calls"]["sonnet"] == n
    assert out["usage"]["sonnet"]["output_tokens"] == n * X.OUTPUT_BUDGET
    assert out["usage"]["sonnet"]["input_tokens"] == sum(
        -(-len(p) // 4) + E.CALL_OVERHEAD for p in ex.prompts)
    assert len(out["sessions_without_usage"]) == n
    assert out["status"] == "ok"


def test_a_fold_over_its_output_allowance_is_reported_and_is_not_a_hard_cap(
        vault, runs, doc, capsys):
    over = FD.fold_allowance(1) + 7_111  # the live run: 27,111 against an allowance of 25,000
    fold = PageFold(vault, usage={"input_tokens": 10, "output_tokens": over})
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault, fold=fold))
    assert code == 0 and out["status"] == "ok", out  # the session ran to its end
    [row] = out["sessions_over_allowance"]
    assert row["slug"] == TEXT_SLUG and row["session"] == 1
    assert row["output_tokens"] == over and row["allowance"] < over
    assert out["sources"][0]["sessions_over_allowance"] == [
        {k: row[k] for k in ("session", "output_tokens", "allowance")}]


def test_a_batch_within_its_allowances_reports_none(vault, runs, doc, capsys):
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault))
    assert code == 0 and out["sessions_over_allowance"] == []


def test_a_session_without_usage_then_refuses_the_next_call_at_the_cap(tmp_path):
    calls = []

    def model(prompt):
        calls.append(prompt)
        return {"items": []}

    meter = IG.Meter({"sonnet": X.OUTPUT_BUDGET + 1, "opus": 100})
    call = IG.metered(model, meter, "sonnet", tmp_path)
    call("p" * 8)
    with pytest.raises(IG.BudgetStop):
        call("p" * 8)
    assert len(calls) == 1


def _failing_probe(stem, exc, usage):
    def make(v, r, *k):
        run = Path(r) / f"probe-{stem}-001"
        run.mkdir(parents=True)
        if usage is not None:
            (run / "probe-stream.jsonl").write_text(
                json.dumps({"type": "result", "is_error": True, "usage": usage}) + "\n",
                encoding="utf-8")
        raise exc(f"{stem} probe refused, see {run}")
    return make


@pytest.mark.parametrize("usage", [{"input_tokens": 1234, "output_tokens": 5}, None])
def test_a_failed_extract_probe_is_metered(vault, runs, doc, capsys, usage):
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault, extract_model=_failing_probe("extract", X.ExtractError, usage)))
    assert code == 1, out
    assert out["status"].startswith("stopped: probe failed")
    assert out["calls"]["probe"]["sonnet"] == 1
    [failed] = out["failed_sessions"]
    assert failed["model"] == "sonnet" and failed["run"].endswith("probe-extract-001")
    if usage:
        assert failed["counted"] == "reported" and out["usage"]["sonnet"] == usage
    else:
        assert failed["counted"] == "worst case"
        assert out["usage"]["sonnet"] == {"input_tokens": -(-len(L.PROBE_PROMPT) // 4)
                                          + E.CALL_OVERHEAD,
                                          "output_tokens": X.OUTPUT_BUDGET}


def test_a_failed_fold_probe_is_metered(vault, runs, doc, capsys):
    used = {"input_tokens": 4321, "output_tokens": 9}
    code, out = run(capsys, args(vault, runs, "--file", str(doc), "--private-ok"),
                    hooks(vault, fold_model=_failing_probe("fold", FD.FoldError, used)))
    assert code == 1, out
    assert out["calls"]["probe"]["opus"] == 1
    assert out["usage"]["opus"] == used
    assert [f["counted"] for f in out["failed_sessions"]] == ["reported"]


# --- the plan's caps ----------------------------------------------------------------


def test_apply_keeps_the_plan_caps_unless_the_command_line_gives_others(vault, runs, doc, capsys):
    code, out = run(capsys, args(vault, runs, *both(doc), "--dry-run", "--max-sonnet", "1500000",
                                 "--max-opus", "1600000"), hooks(vault))
    assert code == 0, out
    code, done = run(capsys, args(vault, runs, "--plan", out["token"], "--private-ok"),
                     hooks(vault))
    assert code == 0, done
    assert done["estimate"]["caps"] == {"sonnet": 1_500_000, "opus": 1_600_000}


def test_a_cap_on_the_apply_line_wins_over_the_plan(vault, runs, doc, capsys):
    code, out = run(capsys, args(vault, runs, *both(doc), "--dry-run", "--max-sonnet", "1500000"),
                    hooks(vault))
    code, done = run(capsys, args(vault, runs, "--plan", out["token"], "--private-ok",
                                  "--max-opus", "1700000"), hooks(vault))
    assert code == 0, done
    assert done["estimate"]["caps"] == {"sonnet": 1_500_000, "opus": 1_700_000}


# --- a refused probe stops the batch ---------------------------------------------


def test_a_refused_extract_probe_stops_the_batch_after_one_try(vault, runs, doc, capsys):
    built = []

    def extract_model(v, r):
        built.append(r)
        raise X.ExtractError("extract probe refused: no reviewed builtins for this version")

    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault, extract_model=extract_model))
    assert code == 1, out
    assert len(built) == 1
    assert out["status"].startswith("stopped: probe")
    assert [s["status"][:14] for s in out["sources"]] == ["stopped: probe"]


def test_a_refused_fold_probe_stops_before_the_next_extract(vault, runs, doc, capsys):
    ex, built = CitingExtract(), []

    def fold_model(v, r, k):
        built.append(r)
        raise FD.FoldError("fold probe refused: no reviewed builtins for this version")

    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault, ex, fold_model=fold_model))
    assert code == 1, out
    assert len(built) == 1 and out["status"].startswith("stopped: probe")
    assert len(out["sources"]) == 1
    assert TEXT_SLUG not in ledger.load(vault, DOMAIN)


# --- errors are not ok -----------------------------------------------------------


def test_a_fetch_error_makes_the_batch_not_ok(vault, runs, doc, capsys):
    def no_transcript(vid):
        raise RuntimeError("no captions")

    code, out = run(capsys, args(vault, runs, *both(doc)),
                    hooks(vault, transcript_api=no_transcript))
    assert code == 1, out
    assert out["status"] == "done with errors"
    assert [s["status"] for s in out["sources"]] == ["ok", "fetch failed"]


# --- the plan JSON is not trusted for paths ---------------------------


def _tamper(runs, which, /, **changes):
    p = runs / "plans" / f"{which}.json"
    plan = json.loads(p.read_text(encoding="utf-8"))
    for k, v in changes.items():
        if k == "slug":
            plan["sources"][0]["slug"] = v
        elif k == "part":
            plan["sources"][0]["parts"][0]["path"] = v
        else:
            plan[k] = v
    p.write_text(json.dumps(plan), encoding="utf-8")


@pytest.mark.parametrize("change", [
    {"token": "f" * 32}, {"token": "../x"}, {"vault": r"\\evil\share\vault"},
    {"vault": "relative\\vault"}, {"slug": "../../evil"}, {"slug": "a\\b"},
    {"part": "../../evil.md"}, {"part": "C:/evil.md"}, {"caps": "x"}])
def test_a_tampered_plan_is_refused_before_its_paths_are_used(vault, runs, doc, capsys, change,
                                                              monkeypatch):
    token = _dry(capsys, vault, runs, doc)
    _tamper(runs, token, **change)
    before = tree_hashes(vault)
    seen = fs_spy(monkeypatch)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    monkeypatch.undo()
    assert code == 1 and out["refused"], out
    assert seen == []
    assert tree_hashes(vault) == before


def test_a_plan_whose_scratch_points_elsewhere_deletes_nothing_there(vault, runs, doc, capsys,
                                                                     tmp_path):
    token = _dry(capsys, vault, runs, doc)
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    (decoy / "keep.txt").write_text("keep\n", encoding="utf-8")
    _tamper(runs, token, scratch=str(decoy))
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1 and "scratch" in out["error"]
    assert (decoy / "keep.txt").is_file()


# --- status while a plan runs ----------------------------------------------------


def test_a_second_apply_while_the_first_runs_leaves_status_running(vault, runs, doc, capsys):
    token = _dry(capsys, vault, runs, doc)
    plan = runs / "plans" / f"{token}.json"
    plan.replace(plan.with_name(f"{token}.used"))  # the first child has taken it
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1 and "used" in out["error"]
    assert not (runs / "results" / f"{token}.json").exists()
    assert IG.main(["--status", token, "--runs", str(runs)]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "running"}


def test_losing_the_used_rename_race_leaves_status_running(vault, runs, doc, capsys, monkeypatch):
    token = _dry(capsys, vault, runs, doc)
    real = IG.preflight

    def racing(*a, **k):
        plan = runs / "plans" / f"{token}.json"
        plan.replace(plan.with_name(f"{token}.used"))  # another child got there first
        return real(*a, **k)

    monkeypatch.setattr(IG, "preflight", racing)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1 and "used" in out["error"]
    assert not (runs / "results" / f"{token}.json").exists()


def test_an_error_before_apply_leaves_a_result(vault, runs, doc, capsys, monkeypatch):
    token = _dry(capsys, vault, runs, doc)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(IG, "assess", boom)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1
    assert IG.main(["--status", token, "--runs", str(runs)]) == 0
    done = json.loads(capsys.readouterr().out)
    assert done["status"].startswith("error:") and "boom" in done["status"]


# --- what a mutation of the code showed untested -----------------------------------------------------------


def test_cache_creation_counts_and_cache_reads_do_not():
    meter = IG.Meter({"sonnet": 100, "opus": 100})
    meter.add("sonnet", {"cache_creation_input_tokens": 60, "cache_read_input_tokens": 500})
    assert meter.spent("sonnet") == 60
    meter.add("sonnet", {"cache_creation_input_tokens": 40})
    with pytest.raises(IG.BudgetStop):
        meter.check("sonnet")


def test_each_call_is_checked_not_only_each_source(tmp_path):
    seen = []

    def model(prompt):
        seen.append(prompt)
        return {"usage": {"input_tokens": 150}}

    meter = IG.Meter({"sonnet": 100, "opus": 100})
    call = IG.metered(model, meter, "sonnet", tmp_path)
    call("one")
    with pytest.raises(IG.BudgetStop):
        call("two")
    assert seen == ["one"]


def test_failed_secret_stops_the_batch(vault, runs, doc, capsys, monkeypatch):
    seen = []

    def fold_source(vault_, domain, slug, model, **kw):
        seen.append(slug)
        return {"status": "FAILED secret", "problems": ["a secret in a page"]}

    monkeypatch.setattr(IG.FD, "fold_source", fold_source)
    code, out = run(capsys, args(vault, runs, *both(doc)), hooks(vault))
    assert code == 1
    assert out["status"] == "stopped: FAILED secret"
    assert seen == [VIDEO_SLUG]


def test_a_plan_for_another_domain_or_knowledge_folder_is_refused(vault, runs, doc, capsys):
    token = _dry(capsys, vault, runs, doc)
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok",
                                 domain="bread-baking"), hooks(vault))
    assert code == 1 and "for the domain" in out["error"]
    code, out = run(capsys, args(vault, runs, "--plan", token, "--private-ok", "--knowledge",
                                 "Other Folder"), hooks(vault))
    assert code == 1 and "Knowledge folder" in out["error"]


def test_apply_checks_the_scratch_copy_again_before_writing(vault, runs, doc, capsys,
                                                            monkeypatch):
    token = _dry(capsys, vault, runs, doc)
    real = IG.preflight

    def then_change(*a, **k):  # after load_plan and the estimate, before apply
        src = runs / "plans" / token / "Sources" / "Library" / DOMAIN / TEXT_SLUG / "source.md"
        src.chmod(stat.S_IWRITE | stat.S_IREAD)
        src.write_text(src.read_text(encoding="utf-8") + "\nPlanted. ^p99\n", encoding="utf-8")
        return real(*a, **k)

    monkeypatch.setattr(IG, "preflight", then_change)
    code, _ = run(capsys, args(vault, runs, "--plan", token, "--private-ok"), hooks(vault))
    assert code == 1
    assert not (vault / "Sources" / "Library" / DOMAIN / TEXT_SLUG).exists()


def test_the_default_apply_line_does_not_pass_private_ok():
    text = COMMAND.read_text(encoding="utf-8")
    applies = [line for b in _fenced(text) for line in b.splitlines() if "--plan" in line]
    assert applies and "--private-ok" not in applies[0]
    assert any("--private-ok" in line for line in applies[1:])
