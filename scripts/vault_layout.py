"""Vault folder names, in one place.

windows/layout.ps1 and integrations/obsidian-mcp-server/vault_layout.py carry the
same values; tests/test_layout_parity.py fails when any one differs. Paths use
forward slashes and are relative to the vault root.
"""

from __future__ import annotations

LAYOUT = {
    "projects": "Projects",
    "knowledge": "Knowledge",
    "journal": "Journal",
    "tasks": "Tasks",
    "tasks_human": "Tasks/Human",
    "tasks_archive": "Tasks/Archive",
    "sources_inbox": "Sources/inbox",
    "sources_sessions": "Sources/Sessions",
    "sources_episodes": "Sources/Episodes",
    "sources_library": "Sources/Library",
    "archive": "Archive",
    "bases": "_system/Bases",
    "templates": "_system/Templates",
    "schemas": "_system/schemas",
    "log_file": "log.md",
}

PROJECTS = LAYOUT["projects"]
KNOWLEDGE = LAYOUT["knowledge"]
JOURNAL = LAYOUT["journal"]
TASKS = LAYOUT["tasks"]
TASKS_HUMAN = LAYOUT["tasks_human"]
TASKS_ARCHIVE = LAYOUT["tasks_archive"]
SOURCES_INBOX = LAYOUT["sources_inbox"]
SOURCES_SESSIONS = LAYOUT["sources_sessions"]
SOURCES_EPISODES = LAYOUT["sources_episodes"]
SOURCES_LIBRARY = LAYOUT["sources_library"]
ARCHIVE = LAYOUT["archive"]
BASES = LAYOUT["bases"]
TEMPLATES = LAYOUT["templates"]
SCHEMAS = LAYOUT["schemas"]
LOG_FILE = LAYOUT["log_file"]
