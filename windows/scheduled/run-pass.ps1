# Due-based vault pass: no scheduled task. Started detached and hidden by the SessionStart
# hook and by a finished capture worker (brain-capture.ps1, Invoke-DueTrigger) when a stage is due;
# also safe to run by hand. Installed by windows/setup.ps1 next to run-agent.ps1 and brain-capture.ps1.
#
# One pass per vault at a time: a named mutex (Get-PassLockName), which Windows releases by itself when
# the holder dies; a second pass exits at once. While it runs the machine is kept awake
# (SetThreadExecutionState on this thread). It runs the due stages in order (nightly, then morning,
# then weekly, health), each through run-agent.ps1 in this process (so the lock and keep-awake cover
# it), re-reading the records after each. A failed stage is not tried again in the same pass: it is
# retried after the backoff, at most twice a day (Get-DueStages), and morning waits for it meanwhile. The sequence gets $PassLimitSec (2 hours); a due stage
# that would start with less than $PassMinStageSec left gets a BUDGET record and waits for the next
# trigger. Log: <vault>\.claude-runs\pass-<date>.log; state while running: pass.json.
param(
  # Default: MERIDIAN_MEM_VAULT_PATH, else the old OBSIDIAN_VAULT_PATH (Get-MeridianEnv, below).
  [string]$Vault,
  [string]$Trigger = 'manual',
  # Benchmark harness: each stage runs Isolated (throwaway vault, never pushed, a protected vault refused).
  [switch]$Isolated,
  # Stop the pass that is running on this vault (kills its process tree, releases the lock, records STOPPED).
  [switch]$Stop,
  # Claude Code's profile folder (CLAUDE_CONFIG_DIR) from the hook that started this pass: a WMI child does
  # not inherit it. Set first, for run-agent.ps1 and the claude it starts.
  [string]$ClaudeConfigDir
)
if ($ClaudeConfigDir) { $env:CLAUDE_CONFIG_DIR = $ClaudeConfigDir }
$PassStarted = Get-Date
if (-not $Vault) { $Vault = & { . (Join-Path $PSScriptRoot 'brain-capture.ps1') -Lib; Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH' } }
if (-not $Vault -or -not (Test-Path -LiteralPath $Vault -PathType Container)) { exit 2 }
$Vault = (Resolve-Path -LiteralPath $Vault).ProviderPath
# The library's own parameters land in this scope when it is dot-sourced: pass ours through.
. (Join-Path $PSScriptRoot 'brain-capture.ps1') -Lib -Vault $Vault -Trigger $Trigger
$guard = Get-VaultGuard $Vault -Strict   # a folder that holds a protected vault, or a drive root, is refused too
if ($guard -ne 'clear' -and ($Isolated -or $guard -ne 'root')) { exit 2 }
# An -Isolated pass with an empty protected set refuses nothing: it says so (warning stream and the pass log).
$noSetMsg = if ($Isolated) { Get-NoProtectedSetMessage 'run-pass -Isolated' } else { '' }

$LogDir = Join-Path $Vault '.claude-runs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$PassLog = Join-Path $LogDir ('pass-' + $PassStarted.ToString('yyyy-MM-dd') + '.log')
$StatusFile = Join-Path $LogDir 'last-run.txt'
$InfoFile = Join-Path $LogDir 'pass.json'
function Write-PassLog([string]$Text) { "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))  $Text" | Out-File -FilePath $PassLog -Append -Encoding utf8 }
if ($noSetMsg) { Write-Warning $noSetMsg; Write-PassLog "WARNING $noSetMsg" }
function Write-PassInfo([string]$Stage) {
  $o = [ordered]@{ pid = $PID; started = $PassStarted.ToString('o'); trigger = $Trigger; stage = $Stage }
  [IO.File]::WriteAllText($InfoFile, (ConvertTo-Json -Compress -InputObject $o), $Utf8)
}

# -Stop: end the running pass and exit. The lock is a named mutex: it goes with the killed holder. The
# stage that was running gets a STOPPED record in last-run.txt and an end line in its runner log (so
# the next run does not file it as DIED); STOPPED is not a failed attempt, and it keeps the triggers
# from starting another pass today. What the agent had written stays in the vault uncommitted until the
# next pass's snapshot commit.
if ($Stop) {
  if (-not (Test-PassRunning $Vault)) { Write-PassLog 'STOP requested: no pass is running'; 'No pass is running.'; exit 0 }
  $pi = Get-PassInfo $Vault
  $target = if ($pi -and $pi.pid) { [int]$pi.pid } else { 0 }
  $proc = if ($target -and $target -ne $PID) { Get-CimInstance Win32_Process -Filter "ProcessId=$target" -ErrorAction SilentlyContinue } else { $null }
  if (-not $proc -or -not $proc.CommandLine -or $proc.CommandLine.IndexOf('run-pass.ps1', [StringComparison]::OrdinalIgnoreCase) -lt 0) {
    Write-PassLog 'STOP requested: the lock is held but pass.json names no live run-pass.ps1; nothing killed'
    'A pass holds the lock but pass.json does not name a live run-pass.ps1; nothing was killed.'
    exit 3
  }
  $stage = [string]$pi.stage
  Write-PassLog "STOP requested: ending pass pid=$target (stage '$stage')"
  & taskkill.exe /PID $target /T /F 2>&1 | Out-Null
  $end = (Get-Date).AddSeconds(20)
  while ((Test-PassRunning $Vault) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 200 }
  if (Test-PassRunning $Vault) { Write-PassLog 'STOP failed: the lock is still held'; 'The pass is still running after the kill.'; exit 1 }
  $mode = if ($stage) { $stage } else { 'pass' }
  $line = '{0}  {1,-7} {2,-9} exit={3}  {4}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $mode, 'STOPPED', '-', 'stopped by run-pass.ps1 -Stop'
  $line | Out-File -FilePath $StatusFile -Append -Encoding utf8
  if ($stage) {
    $rl = Get-ChildItem -LiteralPath $LogDir -Filter "scheduled-$stage-*.log" -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
    if ($rl) { $line | Out-File -FilePath $rl.FullName -Append -Encoding utf8 }
  }
  Remove-Item -LiteralPath $InfoFile, (Join-Path $LogDir 'current-run.txt') -Force -ErrorAction SilentlyContinue
  Write-PassLog "STOPPED pass pid=$target (stage '$stage'); lock released"
  "Stopped the pass (stage '$stage'). The lock is free; no automatic pass starts again today."
  exit 0
}

Write-PassLog "=== pass pid=$PID trigger=$Trigger isolated=$([bool]$Isolated)"
$mx = New-Object Threading.Mutex($false, (Get-PassLockName $Vault))
$got = $false
try { $got = $mx.WaitOne(0) }
catch [Threading.AbandonedMutexException] { $got = $true; Write-PassLog 'LOCK the previous holder died without releasing it' }
if (-not $got) { Write-PassLog 'LOCK held by another pass - nothing to do'; $mx.Dispose(); exit 0 }
Write-PassLog "LOCK taken ($(Get-PassLockName $Vault))"

try {
  # Proof for the log that no window shows: this process's own console, as Windows sees it.
  try { Write-PassLog "WINDOW console visible=$(Get-ConsoleVisible)" } catch { Write-PassLog "WINDOW check failed: $_" }
  $prev = Set-KeepAwake $true
  Write-PassLog ('AWAKE on (ES_CONTINUOUS|ES_SYSTEM_REQUIRED; previous 0x{0:X8})' -f $prev)
  Write-PassInfo ''
  $tried = @{}
  while ($true) {
    $stages = @(Get-DueStages $Vault)
    $summary = ($stages | Where-Object { $_.Due } | ForEach-Object { "$($_.Stage)=$($_.Action)" }) -join ' '
    $next = @($stages | Where-Object { $_.Action -eq 'run' -and -not $tried.ContainsKey($_.Stage) } | Select-Object -First 1)
    if (-not $next.Count) { Write-PassLog "nothing due to run now$(if ($summary) { " ($summary)" })"; break }
    $left = $PassLimitSec - [int]((Get-Date) - $PassStarted).TotalSeconds
    if ($left -lt $PassMinStageSec) {
      foreach ($s in @($stages | Where-Object { $_.Action -eq 'run' -and -not $tried.ContainsKey($_.Stage) })) {
        ('{0}  {1,-7} {2,-9} exit={3}  {4}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $s.Stage, 'BUDGET', '-', "the 2-hour pass limit ran out before this stage ($left s left)") | Out-File -FilePath $StatusFile -Append -Encoding utf8
        Write-PassLog "BUDGET $($s.Stage) not started: $left s left of $PassLimitSec"
      }
      break
    }
    $st = $next[0].Stage
    $tried[$st] = $true
    Write-PassInfo $st
    Write-PassLog "STAGE $st start (budget $left s): $($next[0].Reason)"
    $a = @{ Mode = $st; Vault = $Vault; BudgetSec = $left }
    if ($Isolated) { $a.Isolated = $true }
    # In this process: run-agent.ps1 takes the same mutex (this thread owns it, so it re-enters) and
    # its exit returns here with the code.
    $global:LASTEXITCODE = $null
    try { $null = & (Join-Path $PSScriptRoot 'run-agent.ps1') @a } catch { Write-PassLog "STAGE $st threw: $_" }
    $code = $LASTEXITCODE
    Write-PassLog "STAGE $st end exit=$code"
    # A failed stage is not tried again in this pass; the loop re-reads the records, so a stage that
    # waits for it (morning for nightly) waits while it will be retried, and runs once it gave up.
    if ($code -ne 0) { Write-PassLog "after a failed $st`: it is retried after the backoff (at most $PassMaxFailsPerDay failed attempts a day)" }
  }
} finally {
  try { $was = Set-KeepAwake $false; Write-PassLog ('AWAKE off (was 0x{0:X8})' -f $was) } catch { }
  Remove-Item -LiteralPath $InfoFile -Force -ErrorAction SilentlyContinue
  try { $mx.ReleaseMutex() } catch { }
  $mx.Dispose()
  Write-PassLog "=== pass end after $([int]((Get-Date) - $PassStarted).TotalSeconds) s"
}
exit 0
