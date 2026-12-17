"""After a write, one log.md line (`## [YYYY-MM-DD] <kind> | <text>`) and the
optional post-write command; BOOKKEEPING=0 turns both off."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from _vault import ENGINE_DIR, note

LINE = re.compile(r"^## \[\d{4}-\d{2}-\d{2}\] [a-z]+ \| .+$")


def _log_lines(v):
    log = v / "log.md"
    if not log.exists():
        return []
    return [ln for ln in log.read_text(encoding="utf-8-sig").splitlines() if ln.startswith("## [")]


def test_save_writes_one_log_line(engine):
    vo, v = engine
    out = vo.save_note("Kestrel", "body")
    lines = _log_lines(v)
    assert len(lines) == 1 and LINE.match(lines[0]), lines
    assert lines[0] == f"## [{date.today().isoformat()}] save | {out['saved']}"
    assert out["log"]["line"] == lines[0]


def test_bookkeeping_off_writes_no_line(engine, monkeypatch):
    vo, v = engine
    monkeypatch.setenv("MERIDIAN_MEM_BOOKKEEPING", "0")
    out = vo.save_note("Kestrel", "body")
    assert "saved" in out and "log" not in out
    assert not (v / "log.md").exists()


def test_each_kind_of_write_logs_once_and_keeps_old_lines(engine):
    vo, v = engine
    (v / "log.md").write_bytes(b"# Log\r\n\r\n## [2026-01-01] init | vault\r\n")
    note(v, "Knowledge/A.md", "alpha")
    vo.update_note("Knowledge/A.md", append="more")
    vo.replace_text("Knowledge/A.md", "alpha", "beta")
    vo.move_note("Knowledge/A.md", "Knowledge/B.md")
    vo.capture_idea("an idea")
    data = (v / "log.md").read_bytes()
    assert data.startswith(b"# Log\r\n\r\n## [2026-01-01] init | vault\r\n")
    assert b"\n" not in data.replace(b"\r\n", b"")
    kinds = [ln.split("] ", 1)[1].split(" |")[0] for ln in _log_lines(v)]
    assert kinds == ["init", "updated", "replaced", "moved", "capture"]


def test_writes_to_log_and_index_are_not_logged(engine):
    vo, v = engine
    note(v, "index.md", "catalog")
    (v / "log.md").write_text("## [2026-01-01] init | vault\n", encoding="utf-8")
    vo.update_note("index.md", append="- [[New]]")
    vo.update_note("log.md", set_fields={"type": "log"})
    assert len(_log_lines(v)) == 1


def test_post_write_command_gets_vault_note_and_action(engine, monkeypatch, tmp_path):
    vo, v = engine
    record = tmp_path / "args.txt"
    script = tmp_path / "hook.py"
    script.write_text("import sys, pathlib\npathlib.Path(sys.argv[1]).write_text('\\n'.join(sys.argv[2:]))\n",
                      encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_POST_WRITE_CMD", f'"{sys.executable}" "{script}" "{record}"')
    out = vo.save_note("Kestrel", "body")
    assert out["post_write"]["ok"] is True
    assert record.read_text(encoding="utf-8").splitlines() == [str(v), out["saved"], "save"]


def test_post_write_failure_is_reported_not_raised(engine, monkeypatch, tmp_path):
    vo, v = engine
    monkeypatch.setenv("MERIDIAN_MEM_POST_WRITE_CMD", f'"{sys.executable}" -c "import sys; sys.exit(3)"')
    out = vo.save_note("Kestrel", "body")
    assert out["saved"] and out["post_write"]["ok"] is False and out["post_write"]["returncode"] == 3
    monkeypatch.setenv("MERIDIAN_MEM_POST_WRITE_CMD", str(tmp_path / "no-such-program.exe"))
    out = vo.save_note("Kestrel two", "body")
    assert out["saved"] and out["post_write"]["ok"] is False and "error" in out["post_write"]


def test_a_line_appended_by_another_writer_meanwhile_is_kept(engine, monkeypatch):
    """The line goes on the end of the file as it is when written, not on the copy read before."""
    vo, v = engine
    log = v / "log.md"
    log.write_bytes(b"## [2026-01-01] init | vault\n")
    real_read = vo._read_bytes

    appended = []

    def read_then_someone_appends(path):
        data = real_read(path)
        if Path(path).name == "log.md" and not appended:
            appended.append(path)
            with log.open("ab") as other:
                other.write(b"\n## [2026-01-02] save | Knowledge/Other.md\n")
        return data

    monkeypatch.setattr(vo, "_read_bytes", read_then_someone_appends)
    out = vo.save_note("Kestrel", "body")
    lines = _log_lines(v)
    assert lines[:2] == ["## [2026-01-01] init | vault", "## [2026-01-02] save | Knowledge/Other.md"]
    assert lines[2:] == [out["log"]["line"]]


def test_a_log_without_a_final_newline_gets_one_before_the_line(engine):
    vo, v = engine
    (v / "log.md").write_bytes(b"\xef\xbb\xbf## [2026-01-01] init | vault")
    vo.save_note("Kestrel", "body")
    data = (v / "log.md").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf## [2026-01-01] init | vault\n")
    assert len(_log_lines(v)) == 2


WRITER = """
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import vault_ops
start, who, count = float(sys.argv[2]), sys.argv[3], int(sys.argv[4])
while time.time() < start:
    time.sleep(0.001)
saved = []
for i in range(count):
    out = vault_ops.save_note(f"Writer {who} note {i}", "body")
    saved.append(out["log"]["line"] if "line" in out.get("log", {}) else json.dumps(out))
print(json.dumps(saved))
"""


def test_concurrent_writers_lose_no_log_line(engine):
    """4 processes save at once; every save that reports a line has it in log.md."""
    vo, v = engine
    import json

    procs, count = 4, 15
    start = time.time() + 3.0
    env = dict(os.environ)
    workers = [subprocess.Popen([sys.executable, "-c", WRITER, str(ENGINE_DIR), str(start), str(n), str(count)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
               for n in range(procs)]
    reported = []
    for w in workers:
        out, err = w.communicate(timeout=300)
        assert w.returncode == 0, err
        reported += json.loads(out)
    assert all(r.startswith("## [") for r in reported), [r for r in reported if not r.startswith("## [")]
    assert len(reported) == procs * count
    assert sorted(_log_lines(v)) == sorted(reported)
