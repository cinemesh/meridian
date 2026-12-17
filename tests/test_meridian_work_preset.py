"""The work preset is the one shipped layout: seven rooms, owner items by code, deposits kept."""
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FOLDERS = ["Projects", "Knowledge", "Journal", "Tasks/Human", "Tasks/Archive", "Sources/inbox",
           "Sources/Sessions", "Archive", "_system/Bases", "_system/Templates"]
GONE = ["Daily", "Dev Logs", "Entities", "Logs", "People", "Reviews", "Ideas", "Tasks/Agent", "Templates",
        "Bases"]


def _boot(tmp_path):
    v = tmp_path / "Brain"
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "bootstrap_vault.py"), "--path", str(v),
                        "--name", "Test User", "--preset", "work"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr[-2000:]
    return v


def test_work_preset_folders(tmp_path):
    v = _boot(tmp_path)
    missing = [f for f in FOLDERS if not (v / f).is_dir()]
    assert not missing, missing
    present = [f for f in GONE if (v / f).exists()]
    assert not present, present


def test_work_preset_rules_and_views(tmp_path):
    v = _boot(tmp_path)
    rules = (v / "_CLAUDE.md").read_text(encoding="utf-8")
    assert "## To-dos, next steps and deposits" in rules
    assert "--requested" in rules and "--reason blocked" in rules
    base = (v / "_system" / "Bases" / "Tasks.base").read_text(encoding="utf-8")
    for view in ("name: Human", "name: Archive", "name: All"):
        assert view in base
    assert "deposit" in (v / "Sources" / "inbox" / "README.md").read_text(encoding="utf-8")


def test_work_preset_rerun_never_overwrites(tmp_path):
    v = _boot(tmp_path)
    (v / "_CLAUDE.md").write_text("mine\n", encoding="utf-8")
    _boot(tmp_path)
    assert (v / "_CLAUDE.md").read_text(encoding="utf-8") == "mine\n"


def test_work_preset_archives_absorbed_inbox_files_never_deletes(tmp_path):
    # The runner archives absorbed deposits to Sources/Sessions/; the vault's rules and the inbox
    # README say so and never tell agents the files are deleted.
    v = _boot(tmp_path)
    readme = (v / "Sources" / "inbox" / "README.md").read_text(encoding="utf-8")
    assert "Sources/Sessions/" in readme
    assert "never deleted" in readme
    # R10: an absorbed session extract the git snapshot holds is deleted, so the README must not
    # say that no deposit ever is.
    assert "deposits are never deleted" not in readme
    assert "git snapshot" in readme
    rules = (v / "_CLAUDE.md").read_text(encoding="utf-8")
    assert "Sources/Sessions/" in rules
    assert "never deleted" in rules
    assert "Keep the specifics" in rules
    assert (v / "Sources" / "Sessions").is_dir()
