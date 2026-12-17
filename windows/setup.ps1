# Meridian setup for one Windows user (no admin). Run from a clone of the repo:
#   powershell -ExecutionPolicy Bypass -File <clone>\windows\setup.ps1
# -Uninstall removes the hooks (vault, captured data and the plugin are kept); it removes the recall and
# capture hooks wherever they run from, the runner folder an older setup used included.
# -DryRun prints each change setup would make (settings.json, plugin commands, folders, files, scheduled
# tasks) and changes nothing; it still reads settings.json and asks claude for the plugin list.
# -RemoveOldPlugin, once meridian-memory@meridian-memory is installed, uninstalls the plugin under its id
# from before the rename (second-brain@second-brain) and removes that marketplace (second-brain).
# The runner folder is %USERPROFILE%\.claude\meridian-memory. A setup from before the rename used
# .claude\second-brain; a rerun points the hooks at the new folder and leaves the old one, the old capture
# folder (its ledger keeps capture there) and the old data folder as they are.
# Re-running is safe: the plugin is reinstalled only with -ReinstallPlugin or when the installed
# version is not the repo's, and settings.json is written only when something in it changes.
# No scheduled tasks. The vault passes start from the SessionStart hook (and after capture)
# when they are due (run-pass.ps1). -RemoveScheduledTasks unregisters the four SecondBrain-* tasks an
# older setup registered, by exact name, once the hook is in place; -RegisterTasks and
# -NoScheduledTasks are accepted and do nothing (-NoScheduledTasks also skips the check for old tasks).
# -VaultPath defaults to the vault settings.json already names (MERIDIAN_MEM_VAULT_PATH, else the old
# OBSIDIAN_VAULT_PATH), else
# %USERPROFILE%\Brain; creating a vault elsewhere than the one named needs -NewVault.
# Env keys: each setting is written under every name settings.json already has for it (the Meridian
# name, the old one, or both), and under the Meridian name when it has neither.
# CmdletBinding: a switch this script does not know stops it, instead of being ignored (a -DryRun given
# to a setup without one would otherwise make every change).
[CmdletBinding()]
param(
  [string]$VaultPath,
  [string]$Name = $env:USERNAME,
  # Claude Code's settings.json: under CLAUDE_CONFIG_DIR when it is set, as claude plugin install uses it.
  [string]$SettingsPath = (Join-Path $(if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' }) 'settings.json'),
  [string]$Target = (Join-Path $env:USERPROFILE '.claude\meridian-memory'),
  [switch]$Uninstall, [switch]$NoScheduledTasks, [switch]$SkipPlugin,
  [switch]$ReinstallPlugin, [switch]$RegisterTasks, [switch]$NewVault, [switch]$RemoveScheduledTasks,
  [switch]$DryRun, [switch]$RemoveOldPlugin
)
$ErrorActionPreference = 'Stop'
$PluginId = 'meridian-memory@meridian-memory'
$OldPluginId = 'second-brain@second-brain'; $OldMarketplace = 'second-brain'
# The runner folder an older setup used: the one named second-brain beside -Target. Beside it, so a
# setup run against a sandbox target never matches the real profile's folder.
$OldTarget = Join-Path (Split-Path -Parent $Target) 'second-brain'
$Win = $PSScriptRoot
$Repo = Split-Path -Parent $Win
$Utf8 = New-Object Text.UTF8Encoding($false)
# brain-capture.ps1 has its own -DryRun, and dot-sourcing it sets that variable here too (to off).
$dryRunAsked = $DryRun.IsPresent
. (Join-Path $Win 'capture\brain-capture.ps1') -Lib
. (Join-Path $Win 'capture\settings-json.ps1')
$DryRun = [switch]$dryRunAsked

function Fail([string]$Why, [string]$Fix) { Write-Host "STOP: $Why" -ForegroundColor Red; Write-Host "  fix: $Fix"; exit 1 }
function Test-SettingsFile { if (-not (Test-Path -LiteralPath $SettingsPath)) { Fail "no settings file at $SettingsPath" 'start claude once and get past the theme screen, then re-run' } }
if ($DryRun) { 'dry run: nothing below is changed; each "would" line is a change a real run makes' }
if ($Uninstall -and $RemoveOldPlugin) { '-RemoveOldPlugin does nothing with -Uninstall (the plugins are kept)' }
# A claude call that changes the plugin state: run it, or under -DryRun only say it.
function Invoke-ClaudeChange([string[]]$CallArgs) {
  if ($DryRun) { "would run: claude $($CallArgs -join ' ')"; $global:LASTEXITCODE = 0; return }
  & $claude @CallArgs
}
function Get-PluginList {
  try { @(ConvertFrom-Json -InputObject ((& $claude plugin list --json) -join "`n")) } catch { @() }
}

# Read-Host stops an unattended run that has no console, and throws under -NonInteractive.
function Test-CanPrompt { [Environment]::UserInteractive -and -not [Console]::IsInputRedirected -and -not ([Environment]::GetCommandLineArgs() -match '^-noni') }

# The vault settings.json already points at is the default, and is never silently replaced:
# a run without -VaultPath used to create %USERPROFILE%\Brain and repoint Claude at it.
$currentVault = $null
if (Test-Path -LiteralPath $SettingsPath) {
  $pre = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($SettingsPath, $Utf8))
  if ($pre.PSObject.Properties['env']) {
    $currentVault = @(foreach ($n in 'MERIDIAN_MEM_VAULT_PATH', $MeridianEnvBefore['MERIDIAN_MEM_VAULT_PATH']) { if ([string]$pre.env.$n) { [string]$pre.env.$n } })[0]
  }
}
if (-not $VaultPath) { $VaultPath = if ($currentVault) { $currentVault } else { Join-Path $env:USERPROFILE 'Brain' } }
if (-not $Uninstall -and $currentVault -and $currentVault.TrimEnd('\') -ne $VaultPath.TrimEnd('\') -and -not (Test-Path -LiteralPath $VaultPath) -and -not $NewVault) {
  Fail "settings.json points at the vault $currentVault; setup would create a second vault at $VaultPath and switch to it" "leave out -VaultPath to keep $currentVault, or add -NewVault to create and switch"
}

Protect-ProgramSearch $VaultPath
if (-not $Uninstall) {
  $claude = Find-Claude
  if (-not $claude) { Fail 'Claude Code not found' 'winget install Anthropic.ClaudeCode   (or npm install -g @anthropic-ai/claude-code; then open a new terminal)' }
  if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail 'Git for Windows not found' 'winget install --id Git.Git -e --scope user   (then open a new terminal)' }
  $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
  if (-not $uvCmd) { Fail 'uv not found' 'winget install --id=astral-sh.uv -e   (then open a new terminal)' }
  $uv = $uvCmd.Source
  # Checked here, with the tools, so that a run that stops has not installed or made anything yet.
  # Collect all of uv's output before taking a line: Select-Object -First 1 in the pipeline
  # stopped uv early and left LASTEXITCODE at -1.
  $pyOut = @(& $uv python find --system 3.13)
  if ($LASTEXITCODE -ne 0 -or -not $pyOut) { Fail 'no Python 3.13 found' 'uv python install 3.13, then re-run' }
  $py = ([string]$pyOut[0]).Trim() -replace '\\', '/'
  Test-SettingsFile
  "claude: $claude"; "uv: $uv"; "settings: $SettingsPath"

  # Asked only when needed: -SkipPlugin alone leaves claude alone.
  $plugins = if (-not $SkipPlugin -or $RemoveOldPlugin) { @(Get-PluginList) } else { @() }
  $hasNew = [bool]@($plugins | Where-Object { $_.id -eq $PluginId }).Count
  if (-not $SkipPlugin) {
    $want = (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $Repo '.claude-plugin\plugin.json'), $Utf8))).version
    $have = @($plugins | Where-Object { $_.id -eq $PluginId })[0].version
    if ($have -eq $want -and -not $ReinstallPlugin) { "plugin $PluginId $want already installed (-ReinstallPlugin to reinstall)" }
    else {
      # This clone is the marketplace, so the install is whatever is checked out here.
      # Update: git pull, then re-run setup with -ReinstallPlugin.
      Invoke-ClaudeChange @('plugin', 'marketplace', 'add', $Repo)
      Invoke-ClaudeChange @('plugin', 'install', $PluginId)
      if ($LASTEXITCODE -ne 0) { Fail 'plugin install failed' "check claude plugin marketplace list shows meridian-memory at $Repo, then re-run" }
      $hasNew = $true
    }
  }
  if ($RemoveOldPlugin) {
    # Only once the new plugin is in: removing the old one first would leave no plugin at all.
    if (-not $hasNew) { "old plugin kept: $PluginId is not installed (run setup without -SkipPlugin, then -RemoveOldPlugin)" }
    else {
      if (@($plugins | Where-Object { $_.id -eq $OldPluginId }).Count) {
        Invoke-ClaudeChange @('plugin', 'uninstall', $OldPluginId)
        if ($LASTEXITCODE -ne 0) { Fail "uninstalling $OldPluginId failed" 'see the error above, then re-run' }
      } else { "plugin $OldPluginId is not installed" }
      Invoke-ClaudeChange @('plugin', 'marketplace', 'remove', $OldMarketplace)
      if ($LASTEXITCODE -ne 0) { "marketplace $OldMarketplace not removed (claude exit $LASTEXITCODE); it may be gone already" }
    }
  }

  if (Test-Path -LiteralPath $VaultPath) { "vault exists, left as is: $VaultPath" }
  elseif ($DryRun) { "would create the vault (work preset): $VaultPath" }
  else {
    # --directory: uv would use a .venv it finds in the current folder. A relative -VaultPath is made whole first.
    $vaultFull = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($VaultPath)
    & $uv run --directory $Repo --no-project --python 3.13 python (Join-Path $Repo 'scripts\bootstrap_vault.py') --path $vaultFull --name $Name --preset work
    if ($LASTEXITCODE -ne 0) { Fail 'vault bootstrap failed' 'see the error above' }
    "vault created: $VaultPath"
  }
  # .claude-runs/ holds run logs and run state, /Sources/Episodes/ is the capture's
  # verbatim session record (local only; the capture writes none in a git vault that does not ignore
  # it). The old top-level /Episodes/ keeps its line until the vault migration
  # moves the folder. In a git vault, each that git does not ignore yet gets its line, in the file's own
  # line ending.
  if (Test-Path -LiteralPath (Join-Path $VaultPath '.git')) { # as run-agent.ps1 decides to commit and push
    $gi = Join-Path $VaultPath '.gitignore'
    $add = @(@(@('.claude-runs/', '.claude-runs/x'), @('/Episodes/', 'Episodes/2026-01-01-probe000.md'), @("/$($VaultLayout.sources_episodes)/", "$($VaultLayout.sources_episodes)/2026-01-01-probe000.md")) | Where-Object { & git -C $VaultPath check-ignore -q --no-index -- $_[1] 2>$null; $LASTEXITCODE -ne 0 } | ForEach-Object { $_[0] })
    if ($add.Count -and $DryRun) { "would add to the vault .gitignore: $($add -join ', ')" }
    elseif ($add.Count) {
      $old = if (Test-Path -LiteralPath $gi) { [IO.File]::ReadAllText($gi, $Utf8) } else { '' }
      $eol = if ($old.Contains("`r`n")) { "`r`n" } else { "`n" }
      [IO.File]::WriteAllText($gi, $old + $(if ($old -and -not $old.EndsWith("`n")) { $eol }) + (($add | ForEach-Object { "$_$eol" }) -join ''), $Utf8)
      "vault .gitignore: added $($add -join ', ')"
    }
  }

  $runnerFiles = @('recall-shim.py', 'layout.ps1', 'tasks\tasks-lib.ps1', 'tasks\tasks-tidy.ps1', 'scheduled\run-agent.ps1', 'scheduled\run-pass.ps1', 'scheduled\plugin-root.ps1')
  if ($DryRun) { "would copy to $($Target): $(($runnerFiles | ForEach-Object { Split-Path -Leaf $_ }) -join ', ')" }
  else {
    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    foreach ($f in $runnerFiles) { Copy-Item -LiteralPath (Join-Path $Win $f) -Destination $Target -Force }
  }
}

Test-SettingsFile
$raw = [IO.File]::ReadAllText($SettingsPath, $Utf8)
$s = ConvertFrom-Json -InputObject $raw
if (-not $s.PSObject.Properties['hooks']) { $s | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{}) }
if (-not $s.PSObject.Properties['env']) { $s | Add-Member -NotePropertyName env -NotePropertyValue ([pscustomobject]@{}) }
$ev = 'UserPromptSubmit'
$mine = $null
if (-not $Uninstall) {
  $shim = (Join-Path $Target 'recall-shim.py') -replace '\\', '/'
  # The hook fires on every prompt and is stdlib-only, so it calls a fixed interpreter:
  # `uv run` paid its resolver start-up each time (~0.4-0.7 s a prompt).
  $mine = [pscustomobject]@{ hooks = @([pscustomobject]@{ type = 'command'; command = "`"$py`" `"$shim`"" }) }
  # Each setting under every name settings.json already has for it, else under the Meridian name: a
  # profile from before the rename keeps its keys, and a new one gets only the new names.
  foreach ($kv in @(@('MERIDIAN_MEM_VAULT_PATH', 'OBSIDIAN_VAULT_PATH', $VaultPath), @('MERIDIAN_MEM_RECALL_ENABLED', 'OBSIDIAN_RECALL_ENABLED', '1'), @('MERIDIAN_MEM_SEARCH_WHOLEWORD', 'OBSIDIAN_SEARCH_WHOLEWORD', '1'))) {
    $present = @($kv[0], $kv[1] | Where-Object { $s.env.PSObject.Properties[$_] })
    if ($present) { foreach ($n in $present) { $s.env.$n = $kv[2] } } else { $s.env | Add-Member -NotePropertyName $kv[0] -NotePropertyValue $kv[2] }
  }
} else {
  # Setup only ever added this key; a rollback must not leave whole-word matching switched on.
  foreach ($n in 'MERIDIAN_MEM_SEARCH_WHOLEWORD', 'OBSIDIAN_SEARCH_WHOLEWORD') { if ($s.env.PSObject.Properties[$n]) { $s.env.PSObject.Properties.Remove($n) } }
}
# The recall group keeps its place among the other UserPromptSubmit hooks.
$groups = @(); $found = $false
if ($s.hooks.PSObject.Properties[$ev]) {
  $groups = @(foreach ($g in @($s.hooks.$ev)) {
      if (@($g.hooks) | Where-Object { [string]$_.command -like '*recall-shim.py*' }) { if ($mine -and -not $found) { $mine }; $found = $true } else { $g }
    })
}
if ($mine -and -not $found) { $groups += $mine }
if ($s.hooks.PSObject.Properties[$ev]) { $s.hooks.$ev = $groups } else { $s.hooks | Add-Member -NotePropertyName $ev -NotePropertyValue $groups }
if ($DryRun) {
  if (Test-SettingsChanged $raw $s) { "would write $($SettingsPath):"; Write-SettingsDiff $raw $s } else { 'settings.json: recall hook and env already as set, would not be written' }
} else {
  $backup = Save-Settings $SettingsPath $raw $s 'meridian-memory'
  if (-not $backup) { 'settings.json: recall hook and env already as set, not written' }
  elseif ($Uninstall) { "recall hook removed (backup: $backup)" } else { "recall hook and env set (backup: $backup)" }
}

# Capture: its own installer (hooks, cleanupPeriodDays, ledger seeding, background-agent env off).
$capArgs = @('-SettingsPath', $SettingsPath, '-Target', $Target)
if ($Uninstall) { $capArgs += '-Uninstall' } else { $capArgs += '-VaultSetBySetup' }
if ($DryRun) { $capArgs += '-DryRun' }
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Win 'capture\install.ps1') @capArgs
if ($LASTEXITCODE -ne 0) { Fail 'capture install failed' 'see the error above' }

# No scheduled tasks. The four an older setup registered are removed only on request, by
# exact name at the root folder, only once the SessionStart hook that replaces them is installed, and
# only a task whose action runs run-agent.ps1 from this setup's own -Target or from the older runner
# folder beside it ($OldTarget): a setup run against a sandbox target (the tests) can never remove the
# real tasks. This script never registers a task.
$OldTasks = @('SecondBrain-Morning', 'SecondBrain-Nightly', 'SecondBrain-Weekly', 'SecondBrain-Health')
function Test-TaskRunsTarget($Task) {
  $want = @($Target, $OldTarget | ForEach-Object { [IO.Path]::GetFullPath((Join-Path $_ 'run-agent.ps1')) })
  foreach ($a in @($Task.Actions)) {
    if ([string]$a.Arguments -match '-File\s+"([^"]+)"') {
      $run = [IO.Path]::GetFullPath($Matches[1])
      if (@($want | Where-Object { [string]::Equals($run, $_, [StringComparison]::OrdinalIgnoreCase) }).Count) { return $true }
    }
  }
  $false
}
if ($RegisterTasks) { 'scheduled tasks are no longer registered: the vault passes start from the SessionStart hook when they are due (-RegisterTasks does nothing)' }
if (-not $NoScheduledTasks) {
  $present = @(foreach ($n in $OldTasks) { @(Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -ceq $n -and $_.TaskPath -eq '\' }) })
  if ($RemoveScheduledTasks) {
    $hooked = $false
    try {
      $now = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($SettingsPath, $Utf8))
      $hooked = [bool]@(@($now.hooks.SessionStart) | ForEach-Object { @($_.hooks) } | Where-Object { [string]$_.command -like '*brain-capture.ps1*-SessionStart*' }).Count
    } catch { }
    if (-not $hooked) { "scheduled tasks not removed: the SessionStart hook that starts the passes is not installed$(if ($present) { " ($(($present | ForEach-Object { $_.TaskName }) -join ', ') kept)" })" }
    elseif (-not $present) { 'scheduled tasks: none of the four SecondBrain-* tasks is registered' }
    else {
      foreach ($t in $present) {
        if (-not (Test-TaskRunsTarget $t)) { "scheduled task $($t.TaskName) kept: it does not run $(Join-Path $Target 'run-agent.ps1') or $(Join-Path $OldTarget 'run-agent.ps1'); remove it in Task Scheduler if it is yours"; continue }
        if ($DryRun) { "would remove scheduled task $($t.TaskName)"; continue }
        Unregister-ScheduledTask -TaskName $t.TaskName -TaskPath '\' -Confirm:$false -ErrorAction Stop; "removed scheduled task $($t.TaskName)"
      }
    }
  } elseif ($present -and -not $Uninstall) {
    "old scheduled tasks still registered: $(($present | ForEach-Object { $_.TaskName }) -join ', '); the passes now start from the SessionStart hook, so remove them with -RemoveScheduledTasks"
  }
}
if ($DryRun) { 'dry run done: nothing was changed' }
elseif ($Uninstall) { "uninstalled hooks; vault kept at $VaultPath, data kept in $Target" } else { "done. Open Claude Code; the vault is $VaultPath" }
