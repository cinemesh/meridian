"""Hook marker for the launcher's probe. A script, never imported.

The launcher adds this script to every event of the run's recall-only plugin. Claude Code
runs it with the hook's JSON on stdin; it appends the event name to the file named by its
one argument, so the probe can list which hooks fired. Standard library only; it always
exits 0, so a marker can never fail or block the hook it rides along with.
"""

import json
import sys
from pathlib import Path

try:
    event = json.loads(sys.stdin.read() or "{}").get("hook_event_name") or "unknown"
except (ValueError, AttributeError):
    event = "unknown"
if len(sys.argv) == 2:
    try:
        with Path(sys.argv[1]).open("a", encoding="utf-8", newline="\n") as marks:
            marks.write(f"{event}\n")
    except OSError:
        pass
