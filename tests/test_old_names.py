"""Where a name from before the rename may still stand.

The plugin id and the task names an older install used stand on the two update pages, for someone moving such an
install, and on no other page. A name that may stand nowhere is a private term (tests/test_no_private_names.py).
"""

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OLD_ID = re.compile(r"second-brain|SecondBrain-")
UPDATE_PAGES = {"docs/install.md", "site/src/pages/update-and-remove.md"}


def _tracked() -> dict[str, str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout
    found = {}
    for rel in filter(None, out.decode("utf-8").split("\0")):
        path = REPO / rel
        if path.is_file():
            data = path.read_bytes()
            if b"\0" not in data[:8192]:
                found[rel] = data.decode("utf-8-sig", errors="replace")
    return found


FILES = _tracked()


def test_old_install_names_stand_only_on_the_update_pages():
    pages = [rel for rel in FILES if rel.endswith(".md") and not rel.startswith("tests/")]
    assert {"README.md", "CHANGELOG.md", "windows/README.md"} | UPDATE_PAGES <= set(pages)
    named = {rel for rel in pages if OLD_ID.search(FILES[rel])}
    # site/FACTS.md lists the claims of the update page, with the code line behind each.
    assert named - {"site/FACTS.md"} == UPDATE_PAGES


def test_the_update_pages_name_what_an_old_install_must_remove():
    for rel in sorted(UPDATE_PAGES):
        for needed in ("second-brain@second-brain", "-RemoveOldPlugin", "-RemoveScheduledTasks",
                       *(f"SecondBrain-{n}" for n in ("Morning", "Nightly", "Weekly", "Health"))):
            assert needed in FILES[rel], (rel, needed)
