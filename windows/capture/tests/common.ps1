# Shared by every capture test file: assertions, a sandbox, and the script's functions.
$ErrorActionPreference = 'Continue'
$CaptureDir = Split-Path -Parent $PSScriptRoot
$Fixtures = Join-Path $PSScriptRoot 'fixtures'
$script:fail = 0
# The sandboxes live under TEMP, and the tests compare the paths they build with the paths the scripts
# write. The scripts resolve a path with [IO.Path]::GetFullPath, which under Windows PowerShell expands
# 8.3 short names, so a TEMP given in its short spelling (a GitHub runner's, whose profile folder name
# is longer than 8 characters and appears in its 8.3 form) would make every such comparison fail. TEMP takes the
# spelling the scripts resolve it to, for this test and every process it starts.
foreach ($n in 'TEMP', 'TMP') {
  $v = [Environment]::GetEnvironmentVariable($n)
  if ($v) { [Environment]::SetEnvironmentVariable($n, [IO.Path]::GetFullPath($v)) }
}
function T($name, $cond) { if ($cond) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
# Every test file starts with:  trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
# An assertion whose expression throws never reaches T, so without it an error looks like a pass.
# (A trap does not carry across dot-sourcing, which is why it is not defined here.)
function New-Sandbox {
  # The space in the name is deliberate: every path the script builds must survive it.
  $d = Join-Path $env:TEMP ("brain cap " + [guid]::NewGuid().ToString('N').Substring(0, 8))
  # The scripts read the MERIDIAN_MEM_ name first, then the old one. Every old-family name goes, so a test that
  # clears a new name gets the default, never the outer env's old value (a Claude Code session carries the real
  # vault under the old name). The protected-vault lists stay: they only add protection, and the real roots are
  # worked out first, from the env as it was.
  $null = Get-RealRoots
  Get-ChildItem Env: | Where-Object { $_.Name -match $script:OldFamily } | ForEach-Object { Remove-Item -LiteralPath "Env:$($_.Name)" }
  $env:MERIDIAN_MEM_CAPTURE_HOME = Join-Path $d 'home'
  $env:MERIDIAN_MEM_CAPTURE_PROJECTS = Join-Path $d 'projects'
  $env:MERIDIAN_MEM_VAULT_PATH = Join-Path $d 'vault'
  # A hook or worker run here must never start a real pass (run-pass.ps1 with the real claude): the
  # pass spawn goes to this file instead. Not inside an Acme job unless a test says so.
  $env:MERIDIAN_MEM_PASS_SPAWN_LOG = Join-Path $d 'pass-spawn.log'
  # Same for the capture sweep: a real one reads the real ledger and transcripts (a test
  # without this captured a real session into its sandbox vault and advanced the real ledger).
  $env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG = Join-Path $d 'spawn.log'
  Remove-Item Env:\ACME_JOB_ID -ErrorAction SilentlyContinue
  # Claude Code's own profile folder, when set, is a real place (Get-RealRoots took it): defaults must fall to the
  # sandboxed USERPROFILE below instead.
  Remove-Item Env:\CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue
  # File mode reads no settings.json, so it needs a protected list in the env and refuses to run without one: a
  # stand-in that names no real vault (a test that wants another list, or none, sets or clears it).
  if (-not $env:MERIDIAN_MEM_PROTECTED_VAULTS -and -not $env:BRAIN_PROTECTED_VAULTS) { $env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $d 'protected-stand-in' }
  # A default path (%USERPROFILE%\.claude\..., ~\Brain) must land in the sandbox too.
  $env:USERPROFILE = Join-Path $d 'profile'; $env:HOME = $env:USERPROFILE
  # (Start-Job needs its persistence folder under the profile: "The Persistence Path does not exist".)
  New-Item -ItemType Directory -Force -Path (Join-Path $d 'vault\Sources\inbox'), (Join-Path $d 'projects\C--proj'), (Join-Path $env:USERPROFILE 'AppData\Local\Microsoft\Windows\PowerShell') | Out-Null
  Assert-Sandboxed $d
  $d
}
# The real places a test must never write to: the real profile's .claude (captured once, before any
# test moves USERPROFILE, and handed to child test processes) and every protected vault, from the same
# derived set the scripts use (Get-ProtectedRoots: process env, User-scope env, the real profile's
# settings.json). No vault is named here. Worked out on first use, before a test sets a scratch one.
if (-not $env:MERIDIAN_MEM_TEST_REAL_PROFILE) { $env:MERIDIAN_MEM_TEST_REAL_PROFILE = $env:USERPROFILE }
$script:RealRootsList = $null
$script:OldFamily = '^(BRAIN|OBSIDIAN|CEREBRO)_(?!PROTECTED_VAULTS$)'
function Get-RealRoots {
  if ($null -eq $script:RealRootsList) {
    $script:RealRootsList = @((Join-Path $env:MERIDIAN_MEM_TEST_REAL_PROFILE '.claude')) + @($env:CLAUDE_CONFIG_DIR | Where-Object { $_ }) + @(Get-ProtectedRoots -ProfileDir $env:MERIDIAN_MEM_TEST_REAL_PROFILE)
  }
  $script:RealRootsList
}
function Test-Under([string]$Path, [string]$Root) {
  $p = [IO.Path]::GetFullPath($Path).TrimEnd('\') + '\'; $r = [IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
  $p.StartsWith($r, [StringComparison]::OrdinalIgnoreCase)
}
# Preflight, before a test runs anything: every path the scripts write to comes from these variables
# (or defaults under USERPROFILE). Each must be set, inside the sandbox, and outside the real places.
# Stops the whole test file at once otherwise.
function Assert-Sandboxed([string]$Sandbox) {
  $bad = @()
  $roots = @(Get-RealRoots)
  foreach ($n in 'USERPROFILE', 'HOME', 'MERIDIAN_MEM_CAPTURE_HOME', 'MERIDIAN_MEM_CAPTURE_PROJECTS', 'MERIDIAN_MEM_VAULT_PATH', 'MERIDIAN_MEM_PASS_SPAWN_LOG', 'MERIDIAN_MEM_CAPTURE_SPAWN_LOG') {
    $v = [Environment]::GetEnvironmentVariable($n)
    if (-not $v) { $bad += "$n is not set"; continue }
    if (-not (Test-Under $v $Sandbox)) { $bad += "$n=$v is outside the sandbox" }
    foreach ($r in $roots) { if (Test-Under $v $r) { $bad += "$n=$v is under the real $r" } }
  }
  foreach ($n in @(Get-ChildItem Env: | Where-Object { $_.Name -match $script:OldFamily } | ForEach-Object Name)) {
    $bad += "$n is set (an old name the scripts would fall back to)"
  }
  if ($bad) {
    $none = if ($roots.Count -le 1) { ' (no protected vault is configured: set MERIDIAN_MEM_PROTECTED_VAULTS, or name the vault in settings.json, to guard it too)' } else { '' }
    "FAIL (preflight) the test env is not sandboxed: $($bad -join '; ')$none"; exit 1
  }
}
# Preflight for a test that runs setup.ps1 with Task Scheduler stand-ins: every *-ScheduledTask
# command setup.ps1 names must resolve to a function (a stand-in) here, never the real cmdlet.
function Assert-SchedulerMocked([string]$SetupPath) {
  $names = @([regex]::Matches([IO.File]::ReadAllText($SetupPath), '\b[A-Z][a-z]+-ScheduledTask\b') | ForEach-Object { $_.Value } | Sort-Object -Unique)
  $real = @($names | Where-Object { (Get-Command $_ -ErrorAction SilentlyContinue).CommandType -ne 'Function' })
  if ($real) { "FAIL (preflight) setup.ps1 would reach the real Task Scheduler: $($real -join ', ') not stubbed"; exit 1 }
  $names
}
function Done { if ($script:fail) { "FAILED: $script:fail"; exit 1 } else { "all passed" } }
. (Join-Path $CaptureDir 'brain-capture.ps1') -Lib
