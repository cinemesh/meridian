# Resolve-PluginRoot: where Meridian's plugin code is. Dot-sourced by run-agent.ps1.
# Claude Code loads a folder-source marketplace plugin in place (`claude plugin list --json`
# shows it as readFromFolder) while installed_plugins.json can keep an installPath that points
# at an old cache. For each id, the plugin's own first and then the one it had before the rename:
# that folder (when it exists and holds the plugin), then installPath. The recall shim
# (recall-shim.py) reads the same ids in the same order. Reads the JSON files Claude Code writes;
# it does not run `claude`. They are under CLAUDE_CONFIG_DIR when it is set (as Claude Code reads it), else
# under $UserHome\.claude.
function Resolve-PluginRoot([string]$UserHome) {
  $cfg = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $UserHome '.claude' }
  $plug = Join-Path $cfg 'plugins'
  $known = $null; $reg = $null
  try { $known = Get-Content -LiteralPath (Join-Path $plug 'known_marketplaces.json') -Raw -ErrorAction Stop | ConvertFrom-Json } catch { }
  try { $reg = Get-Content -LiteralPath (Join-Path $plug 'installed_plugins.json') -Raw -ErrorAction Stop | ConvertFrom-Json } catch { }
  foreach ($key in 'meridian-memory@meridian-memory', 'second-brain@second-brain') {
    $root = $null
    try {
      $m = $known.($key.Split('@')[1])
      if ($m.source.source -eq 'directory') {
        $f = if ($m.source.path) { [string]$m.source.path } else { [string]$m.installLocation }
        if ($f -and [IO.Path]::IsPathRooted($f) -and (Test-Path -LiteralPath (Join-Path $f 'scripts\vault_health.py'))) { $root = $f }
      }
    } catch { }
    if (-not $root) { try { $root = [string]@($reg.plugins.$key)[0].installPath } catch { } }
    if ($root) { return $root.Replace('\', '/') }
  }
}
