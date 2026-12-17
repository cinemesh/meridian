# Install brain-capture for the current user: copy the script, wire the SessionStart and
# SessionEnd hooks into Claude Code's settings.json, seed the ledger. -Uninstall removes the hooks
# (captured data under the target folder is kept), wherever they run from. -DryRun prints each change
# and makes none. setup.ps1 runs this with its own -Target (the runner folder), which is also the default.
[CmdletBinding()]
param(
  [switch]$Uninstall,
  # Claude Code's settings.json: under CLAUDE_CONFIG_DIR when it is set, as claude plugin install uses it.
  [string]$SettingsPath = (Join-Path $(if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' }) 'settings.json'),
  [string]$Target = (Join-Path $env:USERPROFILE '.claude\meridian-memory'),
  [switch]$DryRun,
  # setup.ps1 writes the vault key in the same run (under its -DryRun, not yet), so no warning that it is missing.
  [switch]$VaultSetBySetup
)
$ErrorActionPreference = 'Stop'
$Utf8 = New-Object Text.UTF8Encoding($false)
. (Join-Path $PSScriptRoot 'settings-json.ps1')
function Hook-Command([string]$Mode) {
  'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + ((Join-Path $Target 'brain-capture.ps1') -replace '\\', '/') + '" -' + $Mode
}
if (-not (Test-Path -LiteralPath $SettingsPath)) { throw "no settings file at $SettingsPath - start Claude Code once first" }
$raw = [IO.File]::ReadAllText($SettingsPath, $Utf8)
$s = ConvertFrom-Json -InputObject $raw
if (-not $s.PSObject.Properties['hooks']) { $s | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{}) }
foreach ($ev in 'SessionStart', 'SessionEnd') {
  $mine = $null
  if (-not $Uninstall) { $mine = [pscustomobject]@{ hooks = @([pscustomobject]@{ type = 'command'; command = (Hook-Command $ev); timeout = 30 }) } }
  # A capture group already there keeps its place among the event's other hooks.
  $groups = @(); $found = $false
  if ($s.hooks.PSObject.Properties[$ev]) {
    $groups = @(foreach ($g in @($s.hooks.$ev)) {
        if (@($g.hooks) | Where-Object { [string]$_.command -like '*brain-capture.ps1*' }) { if ($mine -and -not $found) { $mine }; $found = $true } else { $g }
      })
  }
  if ($mine -and -not $found) { $groups += $mine }
  if ($s.hooks.PSObject.Properties[$ev]) { $s.hooks.$ev = $groups } else { $s.hooks | Add-Member -NotePropertyName $ev -NotePropertyValue $groups }
}
if (-not $Uninstall) {
  foreach ($n in 'MERIDIAN_MEM_BG_AGENT_ENABLED', 'OBSIDIAN_BG_AGENT_ENABLED') {
    if ($s.PSObject.Properties['env'] -and $s.env.PSObject.Properties[$n]) {
      $s.env.PSObject.Properties.Remove($n)
      "$(if ($DryRun) { 'would remove' } else { 'removed' }) env $n (the plugin background agent would duplicate capture)"
    }
  }
  if (-not $s.PSObject.Properties['cleanupPeriodDays']) {
    $s | Add-Member -NotePropertyName cleanupPeriodDays -NotePropertyValue 365
    "$(if ($DryRun) { 'would set' } else { 'set' }) cleanupPeriodDays = 365 (transcripts are the capture source; Claude Code deletes them after 30 days by default)"
  } else {
    "cleanupPeriodDays is $($s.cleanupPeriodDays) - left as you set it"
  }
  if (-not $VaultSetBySetup -and -not ($s.PSObject.Properties['env'] -and ($s.env.MERIDIAN_MEM_VAULT_PATH -or $s.env.OBSIDIAN_VAULT_PATH))) {
    Write-Warning 'env.MERIDIAN_MEM_VAULT_PATH (or the old env.OBSIDIAN_VAULT_PATH) is not set in settings.json; every capture will fail (and say so) until it is'
  }
  # layout.ps1 (one folder up) carries the vault folder names brain-capture.ps1 loads; it goes
  # first, so a hook that fires mid-install never finds the script without it.
  $files = @('..\layout.ps1', 'brain-capture.ps1', 'prompt.md')
  if ($DryRun) { "would copy to $($Target): layout.ps1, brain-capture.ps1, prompt.md" }
  else {
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    foreach ($f in $files) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $f) -Destination $Target -Force }
    "installed: $Target"
  }
  # Seed the ledger where the hooks will read it: Get-CapHome (MERIDIAN_MEM_CAPTURE_HOME or the old
  # BRAIN_CAPTURE_HOME, else the folder that holds ledger\, else %USERPROFILE%\.claude\brain-capture if it
  # exists, else %USERPROFILE%\.claude\meridian-memory\capture), not $Target. setup.ps1 installs the script into
  # the runner folder, and seeding there left every older transcript "waiting".
  # First install only: on a re-run, a transcript with no ledger entry is a session capture has
  # not reached yet (live, or waiting for the sweep), and seeding it would skip it for good.
  # A dry run copied nothing, so it loads the copy beside this script (the same code).
  # Its own -DryRun is set here by the dot-source (to off), so it is put back after.
  $dryRunAsked = $DryRun.IsPresent
  . (Join-Path $(if ($DryRun) { $PSScriptRoot } else { $Target }) 'brain-capture.ps1') -Lib
  $DryRun = [switch]$dryRunAsked
  if (Test-Path -LiteralPath (Join-Path (Get-CapHome) 'ledger')) {
    "ledger: kept as is in $(Get-CapHome) (seeded at first install; sessions it has not reached are still captured)"
  } elseif ($DryRun) {
    "would seed the ledger in $(Get-CapHome) (existing transcripts start at their current size)"
  } else {
    $n = Initialize-Ledger
    New-Item -ItemType Directory -Force -Path (Join-Path (Get-CapHome) 'ledger') | Out-Null
    "ledger: $n existing transcripts start at their current size in $(Get-CapHome) (only new work is captured)"
  }
  # The user's session rules (session-exclude-patterns.txt): how many were read, or which cannot be used.
  Get-SessionRulesReport
}
if ($DryRun) {
  if (Test-SettingsChanged $raw $s) { "would write $($SettingsPath):"; Write-SettingsDiff $raw $s } else { 'settings.json: capture hooks already as set, would not be written' }
  return
}
$backup = Save-Settings $SettingsPath $raw $s 'meridian-capture'
if ($backup) { "backup: $backup" } else { 'settings.json: capture hooks already as set, not written' }
if ($Uninstall) { "hooks removed; captured data kept in $Target" } else { 'hooks: SessionStart + SessionEnd -> brain-capture.ps1' }
