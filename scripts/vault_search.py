"""Shell entry to the vault engine: run one query, print the hits as a JSON list.

Usage: vault_search.py QUERY... [--limit N] [--lexical]

The words of QUERY are joined with spaces. N is 1 to 20 (6 when not given). With --lexical the
ranking is keyword only, as recall gets it: no vectors, and with the local index on, the index
still answers; without it, vectors join when the index has them. The vault is the
configured one. Hits are JSON with every non-ASCII character escaped, so a console on any code
page shows valid JSON. Exit 0 with the list; exit 2 with a reason on stderr for a bad argument
or a vault that is missing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

USAGE = "usage: vault_search.py QUERY... [--limit N] [--lexical]"
ENGINE_HOME = Path(__file__).resolve().parents[1] / "integrations" / "obsidian-mcp-server"


class BadArguments(Exception):
    """The command line asks for something this script cannot do."""


def read_arguments(argv: list[str]) -> tuple[str, int, bool]:
    """(query, how many hits, keyword only) from the words after the script name."""
    words: list[str] = []
    count = 6
    keyword_only = False
    pending = list(argv)
    while pending:
        word = pending.pop(0)
        if word == "--lexical":
            keyword_only = True
        elif word == "--limit" or word.startswith("--limit="):
            value = word.partition("=")[2] if "=" in word else (pending.pop(0) if pending else "")
            if not value.isdigit() or not 1 <= int(value) <= 20:
                raise BadArguments(f"--limit takes a whole number from 1 to 20, not {value!r}")
            count = int(value)
        elif word.startswith("--"):
            raise BadArguments(f"unknown option {word}")
        else:
            words.append(word)
    if not words:
        raise BadArguments("no query given")
    return " ".join(words), count, keyword_only


def main(argv: list[str]) -> int:
    try:
        query, count, keyword_only = read_arguments(argv)
    except BadArguments as problem:
        print(f"{USAGE}\nvault_search: {problem}", file=sys.stderr)
        return 2
    sys.path.insert(0, str(ENGINE_HOME))
    import vault_ops

    try:
        found = vault_ops.search(query, limit=count, semantic=False if keyword_only else None)
    except RuntimeError as problem:
        print(f"vault_search: {problem}", file=sys.stderr)
        return 2
    sys.stdout.write(json.dumps(found, ensure_ascii=True, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
