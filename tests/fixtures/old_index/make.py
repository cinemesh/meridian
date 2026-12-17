"""Make tests/fixtures/old_index/index-<version>.sqlite: the index a released Meridian wrote over the notes below.

A test of an update needs an index that release really made, not a new one edited to look old. From the repo root:

    git archive v0.1.1 --prefix=old/ | tar -x -C <a scratch folder>
    python tests/fixtures/old_index/make.py --engine <a scratch folder>/old --version 0.1.1

The notes are written again by the test, with the same bytes and the same file time, so nothing but the index's
own age can make a search rebuild it.
"""

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE_TIME_NS = 1_780_000_000_000_000_000  # 2026-05-28
NOTES = {
    "Logs/2026-06-01.md": "---\ntype: log\ndate: 2026-06-01\n---\n\nThe ferrule crimp die went back to the store.\n",
    "Journal/2026-06-02.md": "---\ndate: 2026-06-02\n---\n\nA new ferrule crimp die came.\n",
    "Knowledge/Mara Finch.md": "---\ntype: person\ndate: 2026-05-01\n---\n\nMara Finch keeps the ferrule crimp die.\n",
    "Knowledge/Old die.md": "---\ntype: concept\ndate: 2026-04-01\nstatus: superseded\n---\n\nThe ferrule crimp die of last year.\n",
    "Knowledge/Crimping.md": "---\ntype: concept\ndate: 2026-05-02\n---\n\nA ferrule crimp die squares the wire end.\n",
    "log.md": "- ferrule crimp die: note saved\n",
}
SEARCH = ("import sys; sys.path.insert(0, sys.argv[1]); import vault_ops;"
          " assert vault_ops.search('ferrule crimp die', semantic=False)")


def write_notes(vault: Path) -> None:
    for rel, text in NOTES.items():
        path = vault / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        os.utime(path, ns=(FILE_TIME_NS, FILE_TIME_NS))


def make(words: list) -> int:
    ap = argparse.ArgumentParser(description="Make the index a released Meridian wrote.")
    ap.add_argument("--engine", type=Path, required=True, help="plugin root of that release")
    ap.add_argument("--version", required=True)
    a = ap.parse_args(words)
    with tempfile.TemporaryDirectory(prefix="old-index-") as tmp:
        vault, index = Path(tmp) / "vault", Path(tmp) / "index"
        write_notes(vault)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MERIDIAN_", "CEREBRO_", "OBSIDIAN_"))}
        env.update(MERIDIAN_MEM_VAULT_PATH=str(vault), MERIDIAN_MEM_INDEX="1", MERIDIAN_MEM_INDEX_DIR=str(index),
                   MERIDIAN_MEM_ENV_FILE=str(Path(tmp) / "none" / ".env"))
        server = a.engine.resolve() / "integrations" / "obsidian-mcp-server"
        subprocess.run([sys.executable, "-c", SEARCH, str(server)], env=env, check=True)
        made, = index.glob("*.sqlite")
        con = sqlite3.connect(str(made))
        con.execute("PRAGMA journal_mode=DELETE")  # one file, with nothing left in a side file
        con.close()
        out = HERE / f"index-{a.version}.sqlite"
        shutil.copyfile(made, out)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(make(sys.argv[1:]))
