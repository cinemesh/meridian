# -Now: the fixture's clock, today's date at that time (e.g. -Now 00:30). It is handed to the script under
# test as MERIDIAN_MEM_CAPTURE_NOW, so the records and the due check agree whatever the real time is. Default: the
# real clock. Run it at 00:30 and at 12:00 too: an older fixture failed between 00:00 and 00:30.
param([string]$Now = '')
# The triggers. The SessionStart hook (startup, resume, compaction) and a finished capture
# worker run the due check and start run-pass.ps1 in the background when something is due. Never
# from an Acme worker session, never twice while a pass holds the lock, never without a vault. The
# spawn is intercepted here (MERIDIAN_MEM_PASS_SPAWN_LOG); windows\tests\test-pass-e2e.ps1 runs it for real.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
# The Acme rules are the user's (session-exclude-patterns.txt); the fixture is an invented example.
New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null
Copy-Item (Join-Path $Fixtures 'session-exclude-patterns.txt') (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'session-exclude-patterns.txt')
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$runPass = [IO.Path]::GetFullPath((Join-Path $CaptureDir '..\scheduled\run-pass.ps1'))
$vault = $env:MERIDIAN_MEM_VAULT_PATH
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$lastRun = Join-Path $vault '.claude-runs\last-run.txt'
New-Item -ItemType Directory -Force -Path (Split-Path $lastRun) | Out-Null
function Run-Hook([string]$Mode, [string]$Json) {
  $o = $Json | & powershell -NoProfile -ExecutionPolicy Bypass -File $script "-$Mode"
  @{ Out = @($o); Code = $LASTEXITCODE }
}
function Passes { if (Test-Path $env:MERIDIAN_MEM_PASS_SPAWN_LOG) { @([IO.File]::ReadAllLines($env:MERIDIAN_MEM_PASS_SPAWN_LOG) | Where-Object { $_ }) } else { @() } }
function Clear-Spawns { foreach ($f in $env:MERIDIAN_MEM_PASS_SPAWN_LOG, $env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG) { Remove-Item -LiteralPath $f -ErrorAction SilentlyContinue } }
function Rec([datetime]$At, [string]$Mode, [string]$State) { '{0}  {1,-7} {2,-9} exit={3}  {4}' -f $At.ToString('yyyy-MM-dd HH:mm:ss'), $Mode, $State, $(if ($State -eq 'OK') { 0 } else { 1 }), 'x' }
$n = if ($Now) { [datetime]::Today.Add([TimeSpan]::Parse($Now)) } else { Get-Date }
if ($Now) { $env:MERIDIAN_MEM_CAPTURE_NOW = $n.ToString('o'); $env:MERIDIAN_MEM_CAPTURE_TEST = '1' }   # the fixture clock needs both (Get-Now)
# Morning OK'd earlier today: 30 minutes ago, but never before today's midnight (morning is due once per calendar day).
# The same clamp for the manual stop: STOPPED earlier today, never before today's midnight (00:00-00:04:59).
$sAt = if ($n.AddMinutes(-5) -lt $n.Date) { $n.Date } else { $n.AddMinutes(-5) }
$mAt = if ($n.AddMinutes(-30) -lt $n.Date) { $n.Date } else { $n.AddMinutes(-30) }
$fresh = @((Rec $n.AddHours(-2) 'nightly' 'OK'), (Rec $mAt 'morning' 'OK'), (Rec $n.AddDays(-1) 'weekly' 'OK'), (Rec $n.AddDays(-1) 'health' 'OK'))
$stale = @((Rec $n.AddHours(-31) 'nightly' 'OK'), (Rec $mAt 'morning' 'OK'), (Rec $n.AddDays(-1) 'weekly' 'OK'), (Rec $n.AddDays(-1) 'health' 'OK'))
function Set-Records([string[]]$Lines) { [IO.File]::WriteAllText($lastRun, (($Lines -join "`n") + "`n"), $Utf8) }
$fm = Join-Path $proj 'cccccccc-1111-2222-3333-444444444444.jsonl'; Copy-Item (Join-Path $Fixtures 'session-coordinator.jsonl') $fm
$wk = Join-Path $proj 'dddddddd-1111-2222-3333-444444444444.jsonl'; Copy-Item (Join-Path $Fixtures 'session-acme-worker.jsonl') $wk
$cli = Join-Path $proj 'aaaaaaaa-1111-2222-3333-444444444444.jsonl'; Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $cli
# The same session with a cwd that exists (the fixture's own does not, and an unresolvable cwd counts as in the vault).
$out = Join-Path $proj 'ffffffff-1111-2222-3333-444444444444.jsonl'
[IO.File]::WriteAllText($out, ([IO.File]::ReadAllText($cli).Replace('C:\\Studio\\Proj', $proj.Replace('\', '\\')) -replace 'aaaaaaaa-1111', 'ffffffff-1111'), $Utf8)
function J($o) { ConvertTo-Json -Compress -InputObject $o }

T 'the test env intercepts both spawns and is not inside an Acme job' ($env:MERIDIAN_MEM_PASS_SPAWN_LOG -and $env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG -and -not $env:ACME_JOB_ID)

# ---- SessionStart ----
Set-Records $stale; Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli })
$p = @(Passes)
T 'stale nightly: SessionStart starts one pass' ($r.Code -eq 0 -and $p.Count -eq 1)
T 'the pass is run-pass.ps1 for this vault, trigger session-start' ($p.Count -and $p[0].Contains("-File `"$runPass`"") -and $p[0].Contains("-Vault `"$vault`"") -and $p[0].Contains('-Trigger session-start'))
T 'the pass command is a hidden powershell (the launch itself is hidden too: Start-Hidden)' ($p.Count -and $p[0].StartsWith('powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File'))
T 'not Isolated unless MERIDIAN_MEM_PASS_ISOLATED=1' ($p.Count -and -not $p[0].Contains('-Isolated'))
T 'the capture sweep still starts as before' ([IO.File]::ReadAllText($env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG).Contains('-Sweep'))
T 'the stale line says a pass is starting' (($r.Out -join "`n") -match '^Meridian: last OK nightly was 31 h ago .*starting a pass now')
T 'no CLAUDE_CONFIG_DIR: neither command names a profile folder' ($p.Count -and -not $p[0].Contains('-ClaudeConfigDir') -and -not [IO.File]::ReadAllText($env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG).Contains('-ClaudeConfigDir'))
# A WMI child does not inherit the session's env: a set CLAUDE_CONFIG_DIR goes on both command lines.
Set-Records $stale; Clear-Spawns
$env:CLAUDE_CONFIG_DIR = Join-Path $sb 'moved profile'
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli })
Remove-Item Env:\CLAUDE_CONFIG_DIR
$p = @(Passes)
T 'CLAUDE_CONFIG_DIR: the pass gets -ClaudeConfigDir' ($p.Count -eq 1 -and $p[0].EndsWith(" -ClaudeConfigDir `"$(Join-Path $sb 'moved profile')`""))
T 'CLAUDE_CONFIG_DIR: the sweep gets -ClaudeConfigDir' ([IO.File]::ReadAllText($env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG).Contains("-Sweep") -and [IO.File]::ReadAllText($env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG).Contains(" -ClaudeConfigDir `"$(Join-Path $sb 'moved profile')`""))

Set-Records $fresh; Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli })
T 'nothing due: no pass, silent' (@(Passes).Count -eq 0 -and -not ($r.Out -join ''))

Set-Records $stale; Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'compact'; transcript_path = $cli })
T 'after compaction (source compact): the same check, a pass starts' (@(Passes).Count -eq 1)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'resume'; transcript_path = $cli })
T 'on resume: a pass starts' (@(Passes).Count -eq 1)

Clear-Spawns; $env:MERIDIAN_MEM_PASS_ISOLATED = '1'
$r = Run-Hook 'SessionStart' (J @{ source = 'startup' })
T 'MERIDIAN_MEM_PASS_ISOLATED=1 (harness): the pass gets -Isolated' (@(Passes).Count -eq 1 -and @(Passes)[0].EndsWith('-Isolated'))
Remove-Item Env:\MERIDIAN_MEM_PASS_ISOLATED

# ---- Acme: worker sessions never trigger it (the same rule as capture) ----
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'compact'; transcript_path = $wk })
T 'Acme worker transcript: no pass' (@(Passes).Count -eq 0)
T 'Acme worker: the stale line says it was not started from this session' (($r.Out -join "`n") -match 'not started from this session')
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; agent_type = 'acme-orchestrator:worker-1' })
T 'hook input agent_type acme-orchestrator:worker-*: no pass' (@(Passes).Count -eq 0)
Clear-Spawns; $env:ACME_JOB_ID = 'job_test'
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = (Join-Path $proj 'new.jsonl') })
T 'inside an Acme job before the first turn (could be a worker whose brief is not in yet): no pass' (@(Passes).Count -eq 0)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'compact'; transcript_path = $fm })
T 'inside an Acme job, the coordinator transcript: a pass starts' (@(Passes).Count -eq 1)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; agent_type = 'acme-orchestrator:coordinator' })
T 'inside an Acme job, hook input agent_type coordinator: a pass starts' (@(Passes).Count -eq 1)
Remove-Item Env:\ACME_JOB_ID

# ---- the lock: no second runner while a pass holds it ----
$name = Get-PassLockName $vault
$job = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 60 } -ArgumentList $name
$t0 = Get-Date; while (-not ((Receive-Job $job -Keep) -contains 'held') -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli })
T 'a pass holds the lock: no second pass started' (@(Passes).Count -eq 0)
T 'a pass holds the lock: the stale line says one is running' (($r.Out -join "`n") -match 'a pass is running')
Stop-Job $job; Remove-Job $job -Force

# ---- no vault, capture child ----
Clear-Spawns; $v = $env:MERIDIAN_MEM_VAULT_PATH; Remove-Item Env:\MERIDIAN_MEM_VAULT_PATH
$r = Run-Hook 'SessionStart' (J @{ source = 'startup' })
T 'no MERIDIAN_MEM_VAULT_PATH: no pass' ($r.Code -eq 0 -and (Passes).Count -eq 0)
$env:MERIDIAN_MEM_VAULT_PATH = $v
Clear-Spawns; $env:MERIDIAN_MEM_CAPTURE_CHILD = '1'
$r = Run-Hook 'SessionStart' (J @{ source = 'startup' })
T 'inside a capture or pass child (MERIDIAN_MEM_CAPTURE_CHILD=1): no pass' (@(Passes).Count -eq 0)
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_CHILD

# ---- no pass from a session whose working directory is in the vault ----
$sub = Join-Path $vault 'Projects\deep'; New-Item -ItemType Directory -Force -Path $sub | Out-Null
$jn = Join-Path $sb 'junction to vault'
& cmd.exe /c mklink /J "$jn" "$vault" | Out-Null
Set-Records $stale; Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli; cwd = $vault })
T 'cwd is the vault: no pass' ($r.Code -eq 0 -and @(Passes).Count -eq 0)
T 'cwd is the vault: the stale line says why (open inside the vault)' (($r.Out -join "`n") -match '^Meridian: last OK nightly was 31 h ago .*open inside the vault')
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = $sub })
T 'cwd is a subfolder of the vault: no pass' (@(Passes).Count -eq 0)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = $vault.ToUpperInvariant() })
T 'cwd spelled in another case: no pass (compare is case-insensitive)' (@(Passes).Count -eq 0)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = ($vault.Replace('\', '/') + '/Projects/deep') })
T 'cwd with forward slashes: no pass' (@(Passes).Count -eq 0)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = (Join-Path $jn 'Projects') })
T 'cwd reached through a junction to the vault: no pass (identity, not spelling)' (@(Passes).Count -eq 0)
Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = $proj })
T 'cwd outside the vault: the pass starts as before' (@(Passes).Count -eq 1)
Clear-Spawns
New-Item -ItemType Directory -Force -Path ($vault + '-notes') | Out-Null
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = ($vault + '-notes') })
T 'cwd is a sibling that only shares the vault name as a prefix: the pass starts' (@(Passes).Count -eq 1)
$pvTrig = Join-Path $sb 'protected-elsewhere'
New-Item -ItemType Directory -Force -Path (Join-Path $pvTrig 'Logs') | Out-Null
$env:MERIDIAN_MEM_PROTECTED_VAULTS = $pvTrig
T 'Test-CwdInVault: empty cwd is not in the vault; a protected vault counts even when the pass vault is elsewhere' ((-not (Test-CwdInVault '' $vault)) -and (Test-CwdInVault (Join-Path $pvTrig 'Logs').ToUpperInvariant() $vault) -and -not (Test-CwdInVault $proj $vault))
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS
Set-Records $fresh; Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; cwd = $vault })
T 'cwd in the vault, nothing due: silent as always' (@(Passes).Count -eq 0 -and -not ($r.Out -join ''))
& cmd.exe /c rmdir "$jn" | Out-Null

# ---- stop: a pass stopped by hand today is not restarted by the triggers ----
Set-Records ($stale + (Rec $sAt 'nightly' 'STOPPED')); Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli; cwd = $proj })
T 'stopped by hand today: no automatic pass' (@(Passes).Count -eq 0)
T 'stopped by hand today: the stale line says so' (($r.Out -join "`n") -match 'stopped by you at \d\d:\d\d; no automatic pass again today')
Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $cli -Trigger session-end -Vault $vault
T 'stopped by hand today: a finished capture worker starts none either' (@(Passes).Count -eq 0)
Set-Records ($stale + ('{0}  {1,-7} {2,-9} exit={3}  {4}' -f $n.AddDays(-1).ToString('yyyy-MM-dd HH:mm:ss'), 'nightly', 'STOPPED', '-', 'x')); Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli; cwd = $proj })
T 'a STOPPED record from yesterday does not block today' (@(Passes).Count -eq 1)
# MARKER (the runner refused the run for the migration marker): like STOPPED, not a failed attempt, and
# no automatic start again that day; a MARKER from yesterday does not block today.
Set-Records ($stale + (Rec $sAt 'nightly' 'MARKER')); Clear-Spawns
$d = Get-DueStages $vault $n
T 'MARKER is not a failed attempt (nightly still due, no fails)' ($d[0].Action -eq 'run' -and $d[0].Fails -eq 0)
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli; cwd = $proj })
T 'MARKER today: no automatic pass again today' (@(Passes).Count -eq 0)
Set-Records ($stale + ('{0}  {1,-7} {2,-9} exit={3}  {4}' -f $n.AddDays(-1).ToString('yyyy-MM-dd HH:mm:ss'), 'nightly', 'MARKER', '1', 'x')); Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli; cwd = $proj })
T 'a MARKER record from yesterday does not block today' (@(Passes).Count -eq 1)
Set-Records $stale

# ---- a refused launch is reported, and Barred can be lazy ----
Set-Records $stale
function Start-Hidden([string]$CommandLine) { $null }   # a stand-in: WMI refusing the create; nothing is launched
$keepLog = $env:MERIDIAN_MEM_PASS_SPAWN_LOG; Remove-Item Env:\MERIDIAN_MEM_PASS_SPAWN_LOG
$res = Invoke-DueTrigger $vault 'session-start' $false
$env:MERIDIAN_MEM_PASS_SPAWN_LOG = $keepLog
T 'Start-Hidden returns no PID: the result is start-failed, not started' ($res.Result -eq 'start-failed')
T 'start-failed: the watchdog line says the launch was refused' ((@(Get-WatchdogLines $res)) -join ' ' -match 'launch was refused')
$script:asked = 0
$res = Invoke-DueTrigger $vault 'session-start' { $script:asked++; $true }
T 'Barred as a scriptblock: asked once when a stage can run, and honoured' ($script:asked -eq 1 -and $res.Result -eq 'barred')
Set-Records $fresh; $script:asked = 0
$res = Invoke-DueTrigger $vault 'session-start' { $script:asked++; $true }
T 'Barred as a scriptblock: not asked at all when nothing is due (no transcript read)' ($script:asked -eq 0 -and $res.Result -eq 'nothing-due')
Set-Records $stale
T 'Test-CwdInVault: a cwd that does not exist cannot be resolved, so it counts as in the vault (fail closed)' (Test-CwdInVault (Join-Path $sb 'no such folder') $vault)

# ---- the cost in the hook ----
Set-Records $stale; Clear-Spawns
# Best of 3: one slow run under a loaded machine (the full suite) is the machine, not the check.
$ms = @(); $res = $null
foreach ($i in 1..3) {
  Clear-Spawns
  $sw = [Diagnostics.Stopwatch]::StartNew(); $res = Invoke-DueTrigger $vault 'session-start' $false; $sw.Stop()
  $ms += $sw.ElapsedMilliseconds
}
"INFO Invoke-DueTrigger in-process (due, spawn intercepted): $($ms -join ', ') ms"
T 'Invoke-DueTrigger in-process: under 300 ms (best of 3)' ($res.Result -eq 'started' -and ($ms | Measure-Object -Minimum).Minimum -lt 300)
$wall = @()
foreach ($i in 1..5) {
  Clear-Spawns
  $sw = [Diagnostics.Stopwatch]::StartNew(); $null = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli }); $sw.Stop()
  $wall += $sw.ElapsedMilliseconds
}
"INFO SessionStart hook wall time, pass due (powershell start included, spawns intercepted): $($wall -join ', ') ms"
T 'SessionStart hook returns fast (< 5 s incl. powershell start, as before)' (($wall | Measure-Object -Maximum).Maximum -lt 5000)

# ---- capture finishing a session runs the same check ----
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
Set-Records $stale; Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $out -Trigger session-end -Vault $vault
$p = @(Passes)
T 'a finished capture worker starts a pass when one is due (trigger capture)' ($p.Count -eq 1 -and $p[0].Contains('-Trigger capture'))
Set-Records $fresh; Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $cli -Trigger session-end -Vault $vault
T 'a finished capture worker, nothing due: no pass' (@(Passes).Count -eq 0)
Set-Records $stale; Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $wk -Trigger session-end -Vault $vault
T 'an Acme worker session ending: no pass' (@(Passes).Count -eq 0)
# On this trigger too: /clear in a session open in the vault ends it, and the worker must not start a pass under it.
$inv = Join-Path $proj 'eeeeeeee-1111-2222-3333-444444444444.jsonl'
[IO.File]::WriteAllText($inv, ([IO.File]::ReadAllText($cli).Replace('C:\\Studio\\Proj', $vault.Replace('\', '\\')) -replace 'aaaaaaaa-1111', 'eeeeeeee-1111'), $Utf8)
T 'the vault-cwd transcript really carries the vault as its cwd' ((ConvertTo-Span ([IO.File]::ReadAllLines($inv))).Cwd -eq $vault)
Set-Records $stale; Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $inv -Trigger session-end -Vault $vault
T 'a captured session whose cwd is the vault starts no pass (the capture trigger)' (@(Passes).Count -eq 0)
Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $out -Trigger session-end -Vault $vault
T 'a captured session whose cwd is outside the vault still starts the pass' (@(Passes).Count -eq 1)
Clear-Spawns
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Sweep -Vault $vault
T 'the catch-up sweep does not start a pass (session start already checked)' (@(Passes).Count -eq 0)

# ---- Get-Now: the fixture clock needs the test variable too; a bad value is ignored with a warning ----
$saveNow = $env:MERIDIAN_MEM_CAPTURE_NOW; $saveTest = $env:MERIDIAN_MEM_CAPTURE_TEST
$env:MERIDIAN_MEM_CAPTURE_NOW = '2001-02-03T04:05:06'
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_TEST -ErrorAction SilentlyContinue
T 'Get-Now: MERIDIAN_MEM_CAPTURE_NOW alone is ignored (real clock)' (([datetime](Get-Now) - (Get-Date)).Duration().TotalMinutes -lt 5)
$env:MERIDIAN_MEM_CAPTURE_TEST = '1'
T 'Get-Now: with MERIDIAN_MEM_CAPTURE_TEST=1 it is honoured' ((Get-Now).Year -eq 2001)
$env:MERIDIAN_MEM_CAPTURE_NOW = 'not a time'
$w = $null; $gn = Get-Now 3>&1 2>&1
T 'Get-Now: an unparseable value gives the real clock' ((@($gn | Where-Object { $_ -is [datetime] })[0] - (Get-Date)).Duration().TotalMinutes -lt 5)
T 'Get-Now: ...and warns' (@($gn | Where-Object { $_ -isnot [datetime] }).Count -ge 1)
# End to end: a bad value must not hide the watchdog line or stop the due check.
$g = Get-Date   # records on the real clock: the bad value falls back to it
Set-Records @((Rec $g.AddHours(-31) 'nightly' 'OK'), (Rec $g.Date 'morning' 'OK'), (Rec $g.AddDays(-1) 'weekly' 'OK'), (Rec $g.AddDays(-1) 'health' 'OK')); Clear-Spawns
$r = Run-Hook 'SessionStart' (J @{ source = 'startup'; transcript_path = $cli })
T 'a bad MERIDIAN_MEM_CAPTURE_NOW: the stale line and the pass still come' (@(Passes).Count -eq 1 -and ($r.Out -join "`
") -match 'last OK nightly')
$env:MERIDIAN_MEM_CAPTURE_NOW = $saveNow; $env:MERIDIAN_MEM_CAPTURE_TEST = $saveTest
if (-not $saveNow) { Remove-Item Env:\MERIDIAN_MEM_CAPTURE_NOW -ErrorAction SilentlyContinue }
if (-not $saveTest) { Remove-Item Env:\MERIDIAN_MEM_CAPTURE_TEST -ErrorAction SilentlyContinue }

Remove-Item -Recurse -Force $sb
Done
