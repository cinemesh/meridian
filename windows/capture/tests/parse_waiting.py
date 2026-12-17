"""Prints the entries agent_next.py reads from one extract file, as JSON.

Usage: parse_waiting.py <scripts folder> <file>
Used by extract-checks.ps1: the model run checks that the waiting: and done: lines an answer holds
are the ones agent_next.py parse_waiting_lines reads.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import agent_next  # noqa: E402

p = Path(sys.argv[2])
print(json.dumps(agent_next.parse_waiting_lines(p.read_text(encoding="utf-8"), p.name)))
