# run-pass.ps1, the due-based pass. One named lock (a mutex) per vault, keep-awake while it
# runs, due stages in order (nightly, then morning), a stop after a failed stage, the 2-hour limit
# (BUDGET), and run-agent.ps1 taking the same lock when it runs on its own. Real scripts, a sandbox
# USERPROFILE and vault, and the fake claude.
$ErrorActionPreference = 'Continue'
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$Win = Split-Path -Parent $PSScriptRoot
# Preflight before anything runs: the process env is a throwaway sandbox (never the real profile, ~\.claude or a protected vault).
. (Join-Path $Win 'capture\tests\common.ps1')
$null = New-Sandbox
$root = Join-Path $env:TEMP ("pass test " + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $root | Out-Null
$Utf8 = New-Object Text.UTF8Encoding($false)
$today = Get-Date -Format 'yyyy-MM-dd'
. (Join-Path $Win 'capture\brain-capture.ps1') -Lib

function Rec([datetime]$At, [string]$Mode, [string]$State) {
  '{0}  {1,-7} {2,-9} exit={3}  {4}' -f $At.ToString('yyyy-MM-dd HH:mm:ss'), $Mode, $State, $(if ($State -eq 'OK') { 0 } else { 1 }), 'seeded'
}
# A sandbox install: the scripts side by side as setup.ps1 copies them, constants the tests shorten
# replaced in the copies, and a vault whose records make only nightly and morning due.
function New-Rig([string]$Name, [hashtable]$Replace = @{}) {
  $r = Join-Path $root $Name
  $h = Join-Path $r 'home'; $bin = Join-Path $r 'bin'; $v = Join-Path $r 'vault'
  New-Item -ItemType Directory -Force -Path "$h\AppData\Local\Microsoft\Windows\PowerShell", "$h\AppData\Roaming", "$h\.claude\plugins", "$h\.claude\second-brain", $bin, "$v\.claude-runs", "$v\Logs\inbox" | Out-Null
  [IO.File]::WriteAllText("$h\.claude\plugins\installed_plugins.json", (ConvertTo-Json -Depth 6 @{ plugins = @{ 'second-brain@second-brain' = @(@{ installPath = (Join-Path $r 'skill') }) } }))
  $exp = [DateTimeOffset]::UtcNow.AddDays(30).ToUnixTimeMilliseconds()
  [IO.File]::WriteAllText("$h\.claude\.credentials.json", (ConvertTo-Json -Depth 4 @{ claudeAiOauth = @{ accessToken = 'x'; refreshToken = 'y'; expiresAt = $exp } }))
  foreach ($f in 'layout.ps1', 'capture\brain-capture.ps1', 'capture\prompt.md', 'scheduled\run-agent.ps1', 'scheduled\run-pass.ps1', 'scheduled\plugin-root.ps1', 'tasks\tasks-tidy.ps1', 'tasks\tasks-lib.ps1') {
    Copy-Item -LiteralPath (Join-Path $Win $f) -Destination $bin
  }
  foreach ($k in $Replace.Keys) {
    $file, $from = $k -split '\|', 2
    $p = Join-Path $bin $file
    $t = [IO.File]::ReadAllText($p)
    $t2 = $t.Replace($from, $Replace[$k])
    if ($t2 -eq $t) { throw "constant not found in $file`: $from" }
    [IO.File]::WriteAllText($p, $t2)
  }
  $now = Get-Date
  [IO.File]::WriteAllText("$v\.claude-runs\last-run.txt", ((@((Rec $now.AddHours(-30) 'nightly' 'OK'), (Rec $now.AddDays(-1) 'morning' 'OK'), (Rec $now.AddDays(-1) 'weekly' 'OK'), (Rec $now.AddDays(-1) 'health' 'OK')) -join "`n") + "`n"), $Utf8)
  [pscustomobject]@{ Root = $r; Home = $h; Bin = $bin; Vault = $v; Calls = (Join-Path $r 'calls.txt') }
}
$envNames = 'LOCALAPPDATA', 'APPDATA', 'USERPROFILE', 'MERIDIAN_MEM_CAPTURE_CLAUDE', 'MERIDIAN_MEM_CAPTURE_HOME', 'FAKE_ARTIFACT', 'FAKE_CALLS', 'FAKE_REC', 'FAKE_SLEEP', 'FAKE_MODES', 'MERIDIAN_MEM_PLUGIN_ROOT', 'MERIDIAN_MEM_PROTECTED_VAULTS'
function Set-RigEnv($rig, [string]$Artifact, [string]$Sleep) {
  $save = @{}; foreach ($n in $envNames) { $save[$n] = [Environment]::GetEnvironmentVariable($n) }
  $env:USERPROFILE = $rig.Home; $env:LOCALAPPDATA = "$($rig.Home)\AppData\Local"; $env:APPDATA = "$($rig.Home)\AppData\Roaming"
  $env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-agent.cmd'
  $env:MERIDIAN_MEM_CAPTURE_HOME = Join-Path $rig.Home '.claude\brain-capture'
  $env:FAKE_ARTIFACT = $Artifact; $env:FAKE_CALLS = $rig.Calls; $env:FAKE_REC = Join-Path $rig.Root 'rec'; $env:FAKE_SLEEP = $Sleep
  # An -Isolated stage reads no plugin registry and no settings.json: it is handed the plugin root and a protected list.
  $skill = Join-Path $rig.Root 'skill'; New-Item -ItemType Directory -Force -Path $skill | Out-Null
  $env:MERIDIAN_MEM_PLUGIN_ROOT = $skill
  if (-not $env:MERIDIAN_MEM_PROTECTED_VAULTS) { $env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $rig.Root 'protected-stand-in' }
  $save
}
function Restore-Env($save) { foreach ($n in $save.Keys) { [Environment]::SetEnvironmentVariable($n, $save[$n]) } }
$both = "Journal\$today.md;log.md>>## [$today] nightly | x"
function Invoke-Pass($rig, [string]$Artifact = $both, [string]$Sleep = '', [switch]$NotIsolated) {
  $save = Set-RigEnv $rig $Artifact $Sleep
  $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $rig.Bin 'run-pass.ps1'), '-Vault', $rig.Vault, '-Trigger', 'test')
  if (-not $NotIsolated) { $a += '-Isolated' }
  & powershell @a | Out-Null
  $code = $LASTEXITCODE
  Restore-Env $save
  $code
}
function Start-PassBg($rig, [string]$Artifact = $both, [string]$Sleep = '') {
  $save = Set-RigEnv $rig $Artifact $Sleep
  $p = Start-Process -FilePath powershell.exe -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $rig.Bin 'run-pass.ps1') + '"'), '-Vault', ('"' + $rig.Vault + '"'), '-Trigger', 'test', '-Isolated')
  Restore-Env $save
  $p
}
# Read while a running pass may hold the file open for writing.
function Read-Shared([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return '' }
  $fs = [IO.File]::Open($Path, 'Open', 'Read', 'ReadWrite'); try { (New-Object IO.StreamReader($fs)).ReadToEnd() } finally { $fs.Close() }
}
function PassLog($rig) { Read-Shared (Join-Path $rig.Vault ".claude-runs\pass-$today.log") }
function Records($rig) { @(Read-RunRecords $rig.Vault | Where-Object { $_.Detail -ne 'seeded' }) }
function Calls($rig) { if (Test-Path -LiteralPath $rig.Calls) { @(Get-Content -LiteralPath $rig.Calls).Count } else { 0 } }
function Wait-Until([scriptblock]$Cond, [int]$Sec = 60) {
  $end = (Get-Date).AddSeconds($Sec)
  while ((Get-Date) -lt $end) { if (& $Cond) { return $true }; Start-Sleep -Milliseconds 250 }
  $false
}

# ---- a stale nightly: nightly, then morning, in one pass ----
$rig = New-Rig 'seq'
$code = Invoke-Pass $rig
$recs = Records $rig
$log = PassLog $rig
T 'pass exits 0' ($code -eq 0)
T 'nightly then morning, both OK, in that order' ((($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:OK,morning:OK')
T 'weekly and health were not due and did not run' ((Calls $rig) -eq 2)
T 'the pass log: start, the lock taken, each stage, the end' ($log -match '=== pass pid=\d+ trigger=test' -and $log -match 'LOCK taken' -and $log -match 'STAGE nightly start' -and $log -match 'STAGE morning start' -and $log -match '=== pass end')
T 'the pass log names what was due and why' ($log -match 'STAGE nightly start \(budget \d+ s\): last OK')
T 'keep-awake on while it ran, off at the end (the thread state was set the whole time)' ($log -match 'AWAKE on' -and $log -match 'AWAKE off \(was 0x80000001\)')
T 'the pass logs that its console shows no window (none here: run under the test; the e2e test covers the hook launch)' ($log -match 'WINDOW console visible=(False|none)')
T 'lock released at the end' (-not (Test-PassRunning $rig.Vault))
T 'pass.json removed at the end' (-not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\pass.json')))
T 'each stage logged its own run (scheduled-<mode>-<date>.log)' ((Test-Path -LiteralPath (Join-Path $rig.Vault ".claude-runs\scheduled-nightly-$today.log")) -and (Test-Path -LiteralPath (Join-Path $rig.Vault ".claude-runs\scheduled-morning-$today.log")))
$code = Invoke-Pass $rig
T 'a second pass right after: nothing due, no agent' ($code -eq 0 -and (Calls $rig) -eq 2 -and (PassLog $rig) -match 'nothing due')

# ---- the lock: a second pass while one holds it does nothing ----
$rig = New-Rig 'held'
$name = Get-PassLockName $rig.Vault
$job = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 60 } -ArgumentList $name
$null = Wait-Until { (Receive-Job $job -Keep) -contains 'held' } 20
$code = Invoke-Pass $rig
T 'lock held elsewhere: the pass exits 0 at once' ($code -eq 0)
T 'lock held elsewhere: no agent, no record, the log says why' ((Calls $rig) -eq 0 -and (Records $rig).Count -eq 0 -and (PassLog $rig) -match 'LOCK held by another pass')
# run-agent.ps1 on its own (a manual or harness run) takes the same lock: it waits, then BUSY.
$save = Set-RigEnv $rig "Journal\$today.md" ''
$ra = Join-Path $rig.Bin 'run-agent.ps1'
$t = [IO.File]::ReadAllText($ra); [IO.File]::WriteAllText($ra, $t.Replace('AddMinutes(25)', 'AddSeconds(3)').Replace('Start-Sleep -Seconds 30', 'Start-Sleep -Seconds 1'))
& powershell -NoProfile -ExecutionPolicy Bypass -File $ra -Mode morning -Vault $rig.Vault -Isolated | Out-Null
$code = $LASTEXITCODE
Restore-Env $save
$mlog = [IO.File]::ReadAllText((Join-Path $rig.Vault ".claude-runs\scheduled-morning-$today.log"))
T 'run-agent alone while a pass holds the lock: waits, then BUSY, no agent' ($code -eq 1 -and $mlog -match 'LOCK held by another pass - waiting' -and $mlog -match 'BUSY' -and (Calls $rig) -eq 0)
Stop-Job $job; Remove-Job $job -Force
# The holder died without releasing it (abandoned): the next pass takes it over and runs.
$code = Invoke-Pass $rig
T 'abandoned lock (holder process gone): taken over, the pass runs' ($code -eq 0 -and (PassLog $rig) -match 'LOCK taken' -and ((Records $rig | Where-Object { $_.State -eq 'OK' }).Count -eq 2))

# ---- run-agent.ps1 alone takes and releases the mutex ----
$rig = New-Rig 'alone'
$save = Set-RigEnv $rig "Journal\$today.md" '6'
$p = Start-Process -FilePath powershell.exe -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $rig.Bin 'run-agent.ps1') + '"'), '-Mode', 'morning', '-Vault', ('"' + $rig.Vault + '"'), '-Isolated')
Restore-Env $save
$saw = Wait-Until { Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\current-run.txt') } 40
T 'run-agent alone holds the pass lock while it runs' ($saw -and (Test-PassRunning $rig.Vault))
$cr = if ($saw) { [IO.File]::ReadAllText((Join-Path $rig.Vault '.claude-runs\current-run.txt')) } else { '' }
T 'current-run.txt names its pid, mode and start (the old lock record, now info only)' ($cr -match "^$($p.Id) morning \S+")
$null = $p.WaitForExit(90000)
T 'run-agent alone: lock and current-run.txt released at the end' (-not (Test-PassRunning $rig.Vault) -and -not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\current-run.txt')))
T 'no run-agent.lock file any more' (-not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\run-agent.lock')))

# ---- a failed stage ends the pass; it is retried after the backoff, then gives up ----
$rig = New-Rig 'fail' -Replace @{ 'brain-capture.ps1|$PassBackoffMin = 60' = '$PassBackoffMin = 0' }
$code = Invoke-Pass $rig "Journal\$today.md"
$recs = Records $rig
T 'nightly NOARTIFACT: not tried again in this pass, morning waits for the retry' ($code -eq 0 -and (($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:NOARTIFACT' -and (PassLog $rig) -match 'after a failed nightly' -and (PassLog $rig) -match 'morning=wait')
$code = Invoke-Pass $rig "Journal\$today.md"
$recs = Records $rig
T 'second attempt (backoff 0 in this rig) fails too: gave up, so morning runs on its own' ((($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:NOARTIFACT,nightly:NOARTIFACT,morning:OK')
$code = Invoke-Pass $rig "Journal\$today.md"
T 'third pass the same day: nightly not tried again (2 failed attempts a day)' (@((Records $rig) | Where-Object { $_.Mode -eq 'nightly' }).Count -eq 2 -and (PassLog $rig) -match 'gave-up')

$rig = New-Rig 'backoff'
$null = Invoke-Pass $rig "Journal\$today.md"
$null = Invoke-Pass $rig "Journal\$today.md"
T 'real backoff: a pass right after a failure does not retry the stage' (@((Records $rig) | Where-Object { $_.Mode -eq 'nightly' }).Count -eq 1 -and (Calls $rig) -eq 1)

# ---- the 2-hour limit for the sequence ----
$rig = New-Rig 'budget' -Replace @{ 'brain-capture.ps1|$PassLimitSec = 7200' = '$PassLimitSec = 40'; 'brain-capture.ps1|$PassMinStageSec = 600' = '$PassMinStageSec = 30' }
$code = Invoke-Pass $rig $both '15'
$recs = Records $rig
T 'budget: nightly ran OK, then the limit left too little for morning: BUDGET record' ($code -eq 0 -and (($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:OK,morning:BUDGET')
T 'budget: the BUDGET record says why' ((@($recs | Where-Object { $_.State -eq 'BUDGET' })[0].Detail) -match '2-hour pass limit')
T 'budget: the stage got the remaining budget, not its own limit' ([IO.File]::ReadAllText((Join-Path $rig.Vault ".claude-runs\scheduled-nightly-$today.log")) -match 'BUDGET pass gives this stage \d+ s')
$d = @(Get-DueStages $rig.Vault)
T 'budget: morning is still due afterwards (not an attempt)' (@($d | Where-Object { $_.Stage -eq 'morning' -and $_.Action -eq 'run' }).Count -eq 1)

# ---- killed mid-stage (by PID): the lock is abandoned, the next pass runs and reports the dead run ----
$rig = New-Rig 'killed'
$p = Start-PassBg $rig $both '60'
$seen = Wait-Until { (PassLog $rig) -match 'STAGE nightly start' -and (Read-Shared (Join-Path $rig.Vault ".claude-runs\scheduled-nightly-$today.log")) -match 'launching agent' } 60
T 'kill: the pass got into its nightly stage' $seen
T 'kill: pass.json says which stage is running' ((Read-Shared (Join-Path $rig.Vault '.claude-runs\pass.json') | ConvertFrom-Json).stage -eq 'nightly')
& taskkill.exe /PID $p.Id /T /F 2>$null | Out-Null
$null = $p.WaitForExit(15000)
T 'kill: lock free once the pass process is gone' (Wait-Until { -not (Test-PassRunning $rig.Vault) } 15)
$code = Invoke-Pass $rig
$recs = Records $rig
T 'kill: the next pass records the dead nightly as DIED, then runs nightly and morning OK' ((($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:DIED,nightly:OK,morning:OK')

# ---- stop: run-pass.ps1 -Stop ends a running pass cleanly ----
function Invoke-Stop($rig) {
  $save = Set-RigEnv $rig $both ''
  $o = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $rig.Bin 'run-pass.ps1') -Vault $rig.Vault -Stop
  $code = $LASTEXITCODE
  Restore-Env $save
  @{ Code = $code; Out = (@($o) -join ' ') }
}
$rig = New-Rig 'stop'
$s0 = Invoke-Stop $rig
T 'stop with no pass running: says so, exit 0, nothing recorded' ($s0.Code -eq 0 -and $s0.Out -match 'No pass is running' -and (Records $rig).Count -eq 0)
$p = Start-PassBg $rig $both '60'
$seen = Wait-Until { (PassLog $rig) -match 'STAGE nightly start' -and (Read-Shared (Join-Path $rig.Vault ".claude-runs\scheduled-nightly-$today.log")) -match 'launching agent' } 60
T 'stop: the pass got into its nightly stage (agent launched)' $seen
$s1 = Invoke-Stop $rig
T 'stop: exits 0 and says it stopped the nightly stage' ($s1.Code -eq 0 -and $s1.Out -match "Stopped the pass \(stage 'nightly'\)")
T 'stop: the pass process is gone' ($p.WaitForExit(15000))
T 'stop: the lock is released' (-not (Test-PassRunning $rig.Vault))
T 'stop: pass.json and current-run.txt are removed' (-not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\pass.json')) -and -not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\current-run.txt')))
$left = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($rig.Root, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
T 'stop: no process of the pass tree is left (the fake agent died with it)' ($left.Count -eq 0)
$recs = Records $rig
T 'stop: a STOPPED record for the stage, and nothing else' ((($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:STOPPED')
T 'stop: the pass log says STOP requested and STOPPED' ((PassLog $rig) -match 'STOP requested: ending pass pid=' -and (PassLog $rig) -match 'STOPPED pass pid=')
$d = @(Get-DueStages $rig.Vault)
T 'stop: STOPPED is not a failed attempt (nightly still due, no fails)' ($d[0].Action -eq 'run' -and $d[0].Fails -eq 0)
$code = Invoke-Pass $rig
$recs = Records $rig
T 'stop: a manual pass afterwards runs normally; the stopped run is not filed as DIED' ($code -eq 0 -and (($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:STOPPED,nightly:OK,morning:OK')
# A lock held by something that is not a pass (no pass.json): nothing is killed.
$rig = New-Rig 'stopforeign'
$job = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 60 } -ArgumentList (Get-PassLockName $rig.Vault)
$null = Wait-Until { (Receive-Job $job -Keep) -contains 'held' } 20
$s2 = Invoke-Stop $rig
T 'stop with the lock held by a non-pass (no pass.json): exit 3, nothing killed, no record' ($s2.Code -eq 3 -and $job.State -eq 'Running' -and (Records $rig).Count -eq 0)
Stop-Job $job; Remove-Job $job -Force
# A stale pass.json whose pid now belongs to an unrelated live process (pid reuse): the command-line check
# must refuse before taskkill /T /F, or Stop would kill that process and its children.
$rig = New-Rig 'stopreused'
$victim = Start-Process -FilePath powershell.exe -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-Command', 'Start-Sleep -Seconds 120')
$job = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 60 } -ArgumentList (Get-PassLockName $rig.Vault)
$null = Wait-Until { (Receive-Job $job -Keep) -contains 'held' } 20
[IO.File]::WriteAllText((Join-Path $rig.Vault '.claude-runs\pass.json'), (ConvertTo-Json -Compress -InputObject ([ordered]@{ pid = $victim.Id; started = (Get-Date).ToString('o'); trigger = 'test'; stage = 'nightly' })), $Utf8)
$s3 = Invoke-Stop $rig
$victim.Refresh()
T 'stop with pass.json naming a live process that is not run-pass.ps1 (reused pid): exit 3, that process is not killed, no record' ($s3.Code -eq 3 -and -not $victim.HasExited -and $job.State -eq 'Running' -and (Records $rig).Count -eq 0)
Stop-Process -Id $victim.Id -Force -ErrorAction SilentlyContinue
Stop-Job $job; Remove-Job $job -Force

# ---- not Isolated on a protected vault: refused (the guard is the runner's) ----
$rig = New-Rig 'prot'
$env:MERIDIAN_MEM_PROTECTED_VAULTS = $rig.Vault
$code = Invoke-Pass $rig
T 'Isolated pass on a protected vault: exit 2, nothing run' ($code -eq 2 -and (Calls $rig) -eq 0)
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS

Get-Job | Remove-Job -Force -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($fail) { "FAILED: $fail"; exit 1 } else { "all passed" }
