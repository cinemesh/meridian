# Vault folder names, in one place. Dot-source it: . "$PSScriptRoot\layout.ps1"
# scripts/vault_layout.py and integrations/obsidian-mcp-server/vault_layout.py carry the same values;
# tests/test_layout_parity.py fails when any one differs. Paths use forward slashes, relative to the vault root.
# One 'key = value' pair per line: the parity test reads them line by line.
$VaultLayout = [ordered]@{
  projects = 'Projects'
  knowledge = 'Knowledge'
  journal = 'Journal'
  tasks = 'Tasks'
  tasks_human = 'Tasks/Human'
  tasks_archive = 'Tasks/Archive'
  sources_inbox = 'Sources/inbox'
  sources_sessions = 'Sources/Sessions'
  sources_episodes = 'Sources/Episodes'
  sources_library = 'Sources/Library'
  archive = 'Archive'
  bases = '_system/Bases'
  templates = '_system/Templates'
  schemas = '_system/schemas'
  log_file = 'log.md'
}
