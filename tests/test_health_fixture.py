"""The planted fixture through the command line, and the CLI contract.

Rows: the fixture with --json finds each planted problem exactly once, in its label, exit 0;
--path to a missing folder exits 2 with a message on stderr; the scan stays fast.
"""

from __future__ import annotations

import json
from time import perf_counter

from _health_vault import PLANTED, build_fixture, put, run_cli


def _ran(vault, *flags):
    done = run_cli("--path", vault, *flags)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done


def _report(vault):
    return json.loads(_ran(vault, "--json").stdout.decode("utf-8"))


def test_each_planted_problem_found_once_in_its_label(tmp_path):
    report = _report(build_fixture(tmp_path / "v"))
    found = {k: v for k, v in report["counts"].items() if v}
    assert found == PLANTED, json.dumps(report["issues"], indent=1)
    assert report["total_issues"] == sum(PLANTED.values()) == len(report["issues"])


def test_json_shape(tmp_path):
    report = _report(build_fixture(tmp_path / "v"))
    assert set(report) >= {"vault", "scanned", "total_notes", "total_issues", "counts", "issues"}
    assert len(report["scanned"]) == 10 and report["scanned"][4] == "-"
    assert set(PLANTED) <= set(report["counts"])
    for finding in report["issues"]:
        assert finding["severity"] in ("error", "warning", "info") and finding["type"] in report["counts"]
        assert finding["message"] and (finding.get("path") or finding.get("files")), finding


def test_severities(tmp_path):
    report = _report(build_fixture(tmp_path / "v"))
    sev = {f["type"]: f["severity"] for f in report["issues"]}
    warn = {"wanted_note", "missing_attachment", "dangling_anchor", "frontmatter", "tag", "duplicate",
            "template_leftover"}
    assert sev == {t: ("warning" if t in warn else "info") for t in PLANTED}


def test_progress_goes_to_stderr_only(tmp_path):
    done = _ran(build_fixture(tmp_path / "v"), "--json")
    json.loads(done.stdout.decode("utf-8"))  # nothing but the document on stdout
    assert done.stderr.strip()


def test_text_form_is_utf8_whatever_the_console(tmp_path):
    v = tmp_path / "v"
    put(v, "Knowledge/Hub.md", "[[Gespräch 計画]]")
    assert "Gespräch 計画" in _ran(v).stdout.decode("utf-8")


def test_json_is_ascii_so_a_cp437_console_cannot_garble_it(tmp_path):
    # the runner reads stdout through PowerShell 5.1; escaped JSON survives any code page
    v = tmp_path / "v"
    put(v, "Knowledge/Café.md", "[[Gespräch 計画]]")
    out = _ran(v, "--json").stdout
    assert out.isascii()
    issues = json.loads(out)["issues"]
    assert any("Gespräch 計画" in i["message"] and i["path"] == "Knowledge/Café.md" for i in issues)


def test_a_clean_scan_still_exits_zero(tmp_path):
    v = tmp_path / "v"
    put(v, "index.md", "[[A]]", fm=None)
    put(v, "Knowledge/A.md", "back to [[index]]")
    assert _report(v)["total_issues"] == 0


def test_missing_folder_exits_2_with_a_message(tmp_path):
    done = run_cli("--path", tmp_path / "nope", "--json")
    assert (done.returncode, done.stdout) == (2, b"")
    assert b"nope" in done.stderr


def test_bad_arguments_exit_2(tmp_path):
    codes = {run_cli("--json").returncode, run_cli("--path", tmp_path, "--frobnicate").returncode}
    assert codes == {2}


def test_a_vault_the_size_of_the_live_one_scans_in_time(tmp_path):
    v = tmp_path / "v"
    size = 4000
    for k in range(size):
        targets = [j for j in (k + 1, k + 7, k * 3) if j < size]
        links = " ".join(f"[[Note {j}]]" for j in targets)
        put(v, f"Knowledge/Area {k % 40}/Note {k}.md", f"Body of note {k}. {links}\n" + "filler words " * 80)
    t0 = perf_counter()
    report = _report(v)
    elapsed = perf_counter() - t0
    assert report["total_notes"] == size
    assert elapsed < 60, elapsed
