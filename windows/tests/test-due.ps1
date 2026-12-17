# The due check (brain-capture.ps1 lib). Which stages are due, from the last OK run per stage
# in <vault>\.claude-runs\last-run.txt; the attempt cap and backoff; morning after nightly; the named
# lock; the session-start watchdog lines; and the cost of the check (it runs in the SessionStart hook).
$ErrorActionPreference = 'Continue'
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$Win = Split-Path -Parent $PSScriptRoot
# Preflight before anything runs: the process env is a throwaway sandbox (never the real profile, ~\.claude or a protected vault).
. (Join-Path $Win 'capture\tests\common.ps1')
$null = New-Sandbox
. (Join-Path $Win 'capture\brain-capture.ps1') -Lib
$root = Join-Path $env:TEMP ("due test " + [guid]::NewGuid().ToString('N').Substring(0, 8))
$vault = Join-Path $root 'vault'
$runs = Join-Path $vault '.claude-runs'
New-Item -ItemType Directory -Force -Path $runs | Out-Null
$lastRun = Join-Path $runs 'last-run.txt'
$now = [datetime]'2026-12-02 15:00:00'
function Rec([datetime]$At, [string]$Mode, [string]$State, [string]$Detail = 'x') {
  $code = if ($State -eq 'OK') { '0' } elseif ($State -in 'DIED', 'BUDGET') { '-' } else { '1' }
  '{0}  {1,-7} {2,-9} exit={3}  {4}' -f $At.ToString('yyyy-MM-dd HH:mm:ss'), $Mode, $State, $code, $Detail
}
function Set-Records([string[]]$Lines) { [IO.File]::WriteAllText($lastRun, (($Lines -join "`n") + "`n"), $Utf8) }
function Due { $d = @(Get-DueStages $vault $now); $h = @{}; foreach ($s in $d) { $h[$s.Stage] = $s }; $h }
# Every stage just ran OK, so only what a case changes is due.
function Fresh { @((Rec $now.AddHours(-2) 'nightly' 'OK'), (Rec $now.AddHours(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK')) }

# ---- the schedule ----
Remove-Item -LiteralPath $lastRun -ErrorAction SilentlyContinue
$d = @(Get-DueStages $vault $now)
T 'order: nightly, morning, weekly, health' ((($d | ForEach-Object Stage) -join ',') -eq 'nightly,morning,weekly,health')
T 'no records at all: every stage is due' (@($d | Where-Object { $_.Due }).Count -eq 4)
T 'no records: nightly runs first; morning waits for it' ($d[0].Action -eq 'run' -and $d[1].Action -eq 'wait')
T 'no records: weekly and health run' ($d[2].Action -eq 'run' -and $d[3].Action -eq 'run')

Set-Records (Fresh)
$h = Due
T 'all fresh: nothing due' (-not (@($h.Values | Where-Object { $_.Due }).Count))
T 'all fresh: Test-PassDue says no' (-not (Test-PassDue @(Get-DueStages $vault $now)))

Set-Records @((Rec $now.AddHours(-21) 'nightly' 'OK'), (Rec $now.AddHours(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
$h = Due
T 'nightly: last OK 21 h ago is due (over 20 h)' ($h.nightly.Due -and $h.nightly.Action -eq 'run')
T 'nightly due: Test-PassDue says yes' (Test-PassDue @(Get-DueStages $vault $now))
Set-Records @((Rec $now.AddHours(-19) 'nightly' 'OK'), (Rec $now.AddHours(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
T 'nightly: last OK 19 h ago is not due' (-not (Due).nightly.Due)

Set-Records @((Rec $now.AddHours(-2) 'nightly' 'OK'), (Rec $now.Date.AddMinutes(-30) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
$h = Due
T 'morning: last OK yesterday (23:30) is due today' ($h.morning.Due -and $h.morning.Action -eq 'run')
Set-Records @((Rec $now.AddHours(-2) 'nightly' 'OK'), (Rec $now.Date.AddMinutes(5) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
T 'morning: last OK today (00:05) is not due' (-not (Due).morning.Due)

Set-Records @((Rec $now.AddHours(-2) 'nightly' 'OK'), (Rec $now.AddHours(-1) 'morning' 'OK'), (Rec $now.AddDays(-6) 'weekly' 'OK'), (Rec $now.AddDays(-8) 'health' 'OK'))
$h = Due
T 'weekly: last OK 6 days ago is not due' (-not $h.weekly.Due)
T 'health: last OK 8 days ago is due' ($h.health.Due -and $h.health.Action -eq 'run')

# Only OK counts as a run: a DRYRUN or a failure is not one.
Set-Records @((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddHours(-2) 'nightly' 'DRYRUN'))
T 'a DRYRUN is not an OK run (nightly still due)' ((Due).nightly.Due)

# ---- attempts: at most 2 failed per stage per day, with backoff ----
$base = @((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddHours(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
Set-Records ($base + (Rec $now.AddMinutes(-10) 'nightly' 'EXIT' 'claude exited 1'))
$h = Due
T 'one failure 10 min ago: backoff, not run' ($h.nightly.Action -eq 'backoff' -and $h.nightly.Fails -eq 1)
T 'backoff: Until is the failure time plus the backoff' ($h.nightly.Until -eq $now.AddMinutes(-10).AddMinutes($PassBackoffMin))
T 'backoff: Test-PassDue says no (nothing to start now)' (-not (Test-PassDue @(Get-DueStages $vault $now)))
Set-Records ($base + (Rec $now.AddMinutes(-($PassBackoffMin + 1)) 'nightly' 'EXIT' 'claude exited 1'))
T 'one failure past the backoff: run again' ((Due).nightly.Action -eq 'run')
Set-Records ($base + (Rec $now.AddHours(-5) 'nightly' 'TIMEOUT' 't') + (Rec $now.AddHours(-3) 'nightly' 'NOARTIFACT' 'Logs\x.md missing'))
$h = Due
T 'two failures today: gave up' ($h.nightly.Action -eq 'gave-up' -and $h.nightly.Fails -eq 2)
T 'gave up: the reason names the last failure' ($h.nightly.Reason -match 'NOARTIFACT')
Set-Records ($base + (Rec $now.AddDays(-1).Date.AddHours(9) 'nightly' 'TIMEOUT' 't') + (Rec $now.AddDays(-1).Date.AddHours(12) 'nightly' 'EXIT' 'e'))
T 'two failures yesterday: a new day, run again' ((Due).nightly.Action -eq 'run')
Set-Records ($base + (Rec $now.AddHours(-5) 'nightly' 'DIED' 'started=x lastbeat=none') + (Rec $now.AddHours(-3) 'nightly' 'AGENTFAIL' 'a'))
T 'a DIED run counts as a failed attempt' ((Due).nightly.Action -eq 'gave-up')
Set-Records ($base + (Rec $now.AddHours(-5) 'nightly' 'BUSY' 'b') + (Rec $now.AddHours(-4) 'nightly' 'BUDGET' 'b') + (Rec $now.AddHours(-3) 'nightly' 'DRYRUN' 'd'))
$h = Due
T 'BUSY, BUDGET and DRYRUN are not attempts' ($h.nightly.Action -eq 'run' -and $h.nightly.Fails -eq 0)
T 'LastState is the newest record of the stage' ($h.nightly.LastState -eq 'DRYRUN')
Set-Records @((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddHours(-6) 'nightly' 'EXIT' 'e'), (Rec $now.AddHours(-5) 'nightly' 'EXIT' 'e'), (Rec $now.AddHours(-4) 'nightly' 'OK'))
T 'failures before a later OK today do not count' (-not (Due).nightly.Due)

# ---- morning comes after nightly ----
Set-Records @((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddDays(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
$h = Due
T 'nightly and morning both due: nightly runs, morning waits' ($h.nightly.Action -eq 'run' -and $h.morning.Due -and $h.morning.Action -eq 'wait')
Set-Records @((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddMinutes(-5) 'nightly' 'EXIT' 'e'), (Rec $now.AddDays(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
T 'nightly in backoff: morning still waits for it' ((Due).morning.Action -eq 'wait')
Set-Records @((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddHours(-5) 'nightly' 'EXIT' 'e'), (Rec $now.AddHours(-3) 'nightly' 'EXIT' 'e'), (Rec $now.AddDays(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK'))
$h = Due
T 'nightly gave up: morning runs on its own (its prompt has the fallback consolidation)' ($h.nightly.Action -eq 'gave-up' -and $h.morning.Action -eq 'run')

# Lines that are not records are skipped; a missing file is "never ran".
[IO.File]::WriteAllText($lastRun, "garbage`n`n2026-13-45 99:00:00  nightly OK exit=0  x`n" + (Rec $now.AddHours(-2) 'nightly' 'OK') + "`n", $Utf8)
T 'garbage lines are skipped' (-not (Due).nightly.Due)

# ---- the named lock ----
$n1 = Get-PassLockName $vault
T 'lock name: Local\ namespace, then the vault path with / for \' ($n1 -eq ('Local\SecondBrainPass-' + $vault.ToLowerInvariant().Replace('\', '/')))
T 'lock name: a path too long for a name is hashed' ((Get-PassLockName ('C:\' + ('x' * 240))) -match '^Local\\SecondBrainPass-[0-9a-f]{16}$')
T 'lock name: same vault, other spelling (case, trailing slash) -> same name' ((Get-PassLockName ($vault.ToUpper() + '\')) -eq $n1)
$short = $null
try { $short = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($vault).ShortPath } catch { }
if ($short -and $short -ine $vault) { T 'lock name: same vault, its 8.3 short spelling -> same name' ((Get-PassLockName $short) -eq $n1) }
else { 'SKIP lock name 8.3 spelling: short names are not generated on this volume' }
T 'lock name: another vault -> another name' ((Get-PassLockName (Join-Path $root 'other')) -ne $n1)
T 'lock free: Test-PassRunning is false' (-not (Test-PassRunning $vault))
$job = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 20 } -ArgumentList $n1
$null = $job | Wait-Job -Timeout 1
$t0 = Get-Date; while (-not ((Receive-Job $job -Keep) -contains 'held') -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
T 'lock held by another process: Test-PassRunning is true' (Test-PassRunning $vault)
T 'probing does not take the lock from its holder' (Test-PassRunning $vault)
Stop-Job $job; Remove-Job $job -Force
T 'holder process gone (abandoned mutex): Test-PassRunning is false again' (-not (Test-PassRunning $vault))

# ---- cost: the check runs in the SessionStart hook ----
$big = New-Object System.Collections.Generic.List[string]
foreach ($i in 1..2000) { $big.Add((Rec $now.AddHours(-2000 + $i) @('nightly', 'morning', 'weekly', 'health')[$i % 4] @('OK', 'EXIT')[[int]($i % 7 -eq 0)])) }
Set-Records $big.ToArray()
$sw = [Diagnostics.Stopwatch]::StartNew()
$d = @(Get-DueStages $vault $now); $null = Test-PassRunning $vault; $null = Get-WatchdogLines @{ Result = 'nothing-due'; Due = $d }
$sw.Stop()
"INFO due check + lock probe + watchdog on 2000 records: $($sw.ElapsedMilliseconds) ms"
T 'due check + lock probe + watchdog on 2000 records: under 300 ms' ($sw.ElapsedMilliseconds -lt 300)

# ---- the watchdog: "stale" now says why a due stage could not run ----
$env:MERIDIAN_MEM_VAULT_PATH = $vault
$real = Get-Date
function RecR([double]$HoursAgo, [string]$Mode, [string]$State, [string]$Detail = 'x') { Rec $real.AddHours(-$HoursAgo) $Mode $State $Detail }
Set-Records @((RecR 31 'nightly' 'OK'), (RecR 1 'morning' 'OK'), (RecR 24 'weekly' 'OK'), (RecR 24 'health' 'OK'))
$d = @(Get-DueStages $vault)
$l = @(Get-WatchdogLines @{ Result = 'started'; Due = $d })
T 'stale nightly, pass started now: one line, says a pass is starting' ($l.Count -eq 1 -and $l[0].StartsWith('Meridian: last OK nightly was 31 h ago') -and $l[0].Contains('starting a pass now'))
$l = @(Get-WatchdogLines @{ Result = 'running'; Since = $real.AddMinutes(-20); Due = $d })
T 'stale nightly, a pass already running: says since when' ($l.Count -eq 1 -and $l[0].Contains('a pass is running since ' + $real.AddMinutes(-20).ToString('HH:mm')))
$l = @(Get-WatchdogLines @{ Result = 'running'; Since = $real.AddSeconds(-($PassLimitSec + 1200)); Due = $d })
T 'lock held past the 2-hour limit: a line says so' (@($l | Where-Object { $_ -match '^Meridian: a pass has held the lock since \d\d:\d\d, past the 2-hour limit' }).Count -eq 1)
$l = @(Get-WatchdogLines @{ Result = 'barred'; Due = $d })
T 'stale nightly in an Acme worker session: says it was not started from here' ($l.Count -eq 1 -and $l[0].Contains('not started from this session'))
$l = @(Get-WatchdogLines $null)
T 'no due info: the plain stale line (as before)' ($l.Count -eq 1 -and $l[0].StartsWith('Meridian: last OK nightly was 31 h ago') -and $l[0].EndsWith("- see $lastRun"))

Set-Records @((RecR 31 'nightly' 'OK'), (RecR 3 'nightly' 'TIMEOUT' 'agent exceeded'), (RecR 2 'nightly' 'EXIT' 'claude exited 1'), (RecR 1 'morning' 'OK'), (RecR 24 'weekly' 'OK'), (RecR 24 'health' 'OK'))
if ($real.AddHours(-3).Date -eq $real.Date) {
  $d = @(Get-DueStages $vault)
  $l = @(Get-WatchdogLines @{ Result = 'nothing-due'; Due = $d })
  T 'gave up: a "needs you" line naming the stage, the count and the last failure' (@($l | Where-Object { $_ -match '^Meridian: nightly gave up for today after 2 failed attempts \(last: EXIT claude exited 1\) - needs you' }).Count -eq 1)
  T 'gave up: the stale line gives the reason too' (@($l | Where-Object { $_.StartsWith('Meridian: last OK nightly was 31 h ago') -and $_.Contains('gave up for today') }).Count -eq 1)
} else { 'SKIP gave-up watchdog (too close to midnight for two failures today)' }

Set-Records @((RecR 31 'nightly' 'OK'), (RecR 0.5 'nightly' 'EXIT' 'claude exited 1'), (RecR 1 'morning' 'OK'), (RecR 24 'weekly' 'OK'), (RecR 24 'health' 'OK'))
if ($real.AddHours(-0.5).Date -eq $real.Date) {
  $d = @(Get-DueStages $vault)
  $l = @(Get-WatchdogLines @{ Result = 'nothing-due'; Due = $d })
  T 'backoff: the stale line says when the next try is' ($l.Count -eq 1 -and $l[0].Contains('next try after ' + $real.AddHours(-0.5).AddMinutes($PassBackoffMin).ToString('HH:mm')))
} else { 'SKIP backoff watchdog (too close to midnight)' }

Set-Records @((RecR 10 'nightly' 'OK'), (RecR 9 'morning' 'BUDGET' 'the 2-hour pass limit ran out before this stage'), (RecR 24 'weekly' 'OK'), (RecR 24 'health' 'OK'))
$d = @(Get-DueStages $vault)
if (@($d | Where-Object { $_.Stage -eq 'morning' -and $_.Due }).Count) {
  $l = @(Get-WatchdogLines @{ Result = 'running'; Since = $real.AddMinutes(-5); Due = $d })
  T 'budget: a due stage cut by the 2-hour limit gets a line' (@($l | Where-Object { $_ -match '^Meridian: morning could not run: the 2-hour pass limit ran out' }).Count -eq 1)
  $l = @(Get-WatchdogLines @{ Result = 'started'; Due = $d })
  T 'budget: no line when a pass is starting now (it will run it)' (-not @($l | Where-Object { $_ -match 'could not run' }).Count)
} else { 'SKIP budget watchdog (morning not due: OK earlier today)' }

Set-Records @((RecR 2 'nightly' 'OK'), (RecR 1 'morning' 'OK'), (RecR 24 'weekly' 'OK'), (RecR 24 'health' 'OK'))
$l = @(Get-WatchdogLines @{ Result = 'nothing-due'; Due = @(Get-DueStages $vault) })
T 'healthy: silent' ($l.Count -eq 0)

Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($fail) { "FAILED: $fail"; exit 1 } else { "all passed" }
