# run-agent.ps1 one-pass lock (the pass's named mutex; BUSY, abandoned takeover),
# push setting (per-machine config.json, off by default), NOARTIFACT, Save-VaultCommit, -DryRun. Runs the real runner against a sandbox
# vault, a sandbox USERPROFILE and a fake claude.
$ErrorActionPreference = 'Continue'
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
$Win = Split-Path -Parent $PSScriptRoot
# Preflight before anything runs: the process env is a throwaway sandbox (never the real profile, ~\.claude or a protected vault).
. (Join-Path $Win 'capture\tests\common.ps1')
$null = New-Sandbox
$Src = Join-Path $Win 'scheduled\run-agent.ps1'
$root = Join-Path $env:TEMP ("runner test " + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $root | Out-Null
$today = Get-Date -Format 'yyyy-MM-dd'

# The lock is the pass's named mutex (Get-PassLockName, brain-capture.ps1); the lock-file liveness
# rules (PID + start time, holder limit) went with the lock file. Parsed for Get-PowerEvents below.
$ast = [Management.Automation.Language.Parser]::ParseFile($Src, [ref]$null, [ref]$null)
$dead = Start-Process -FilePath cmd.exe -ArgumentList '/c exit' -PassThru -Wait
. (Join-Path $Win 'capture\brain-capture.ps1') -Lib
function Hold-Lock($rig) {
  $j = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 120 } -ArgumentList (Get-PassLockName $rig.Vault)
  $t0 = Get-Date; while (-not ((Receive-Job $j -Keep) -contains 'held') -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
  $j
}
function Lock-Free($rig) { -not (Test-PassRunning $rig.Vault) -and -not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\current-run.txt')) }

# ---- the runner end to end ----
function New-Rig([string]$Name, [switch]$Origin, [string]$Config = $null, [switch]$FastBusy, [switch]$NoGit, [hashtable]$Replace = @{}, [switch]$NewRunnerDir, [string]$NewConfig = $null) {
  $r = Join-Path $root $Name
  $h = Join-Path $r 'home'; $bin = Join-Path $r 'bin'; $v = Join-Path $r 'vault'
  New-Item -ItemType Directory -Force -Path "$h\AppData\Local\Microsoft\Windows\PowerShell", "$h\AppData\Roaming", "$h\.claude\plugins","$h\.claude\second-brain", $bin, $v | Out-Null
  [IO.File]::WriteAllText("$h\.claude\plugins\installed_plugins.json", (ConvertTo-Json -Depth 6 @{ plugins = @{ 'second-brain@second-brain' = @(@{ installPath = (Join-Path $r 'skill') }) } }))
  $exp = [DateTimeOffset]::UtcNow.AddDays(30).ToUnixTimeMilliseconds()
  [IO.File]::WriteAllText("$h\.claude\.credentials.json", (ConvertTo-Json -Depth 4 @{ claudeAiOauth = @{ accessToken = 'x'; refreshToken = 'y'; expiresAt = $exp } }))
  $run = [IO.File]::ReadAllText($Src)
  # The push setting is per machine: <USERPROFILE>\.claude\second-brain\config.json, read by the runner.
  if ($Config) { [IO.File]::WriteAllText("$h\.claude\second-brain\config.json", $Config) }
  # The renamed runner folder; config.json is chosen per file, so the folder alone changes nothing.
  if ($NewRunnerDir -or $NewConfig) { New-Item -ItemType Directory -Force -Path "$h\.claude\meridian-memory" | Out-Null }
  if ($NewConfig) { [IO.File]::WriteAllText("$h\.claude\meridian-memory\config.json", $NewConfig) }
  if ($FastBusy) {
    $run2 = $run.Replace('AddMinutes(25)', 'AddSeconds(3)').Replace('Start-Sleep -Seconds 30', 'Start-Sleep -Seconds 1')
    if ($run2 -eq $run) { throw 'wait constants not found' }
    $run = $run2
  }
  foreach ($k in $Replace.Keys) {
    $run2 = $run.Replace($k, $Replace[$k])
    if ($run2 -eq $run) { throw "constant not found in the runner: $k" }
    $run = $run2
  }
  [IO.File]::WriteAllText("$bin\run-agent.ps1", $run)
  Copy-Item (Join-Path $Win 'capture\brain-capture.ps1') $bin
  Copy-Item (Join-Path $Win 'layout.ps1') $bin
  Copy-Item (Join-Path $Win 'scheduled\plugin-root.ps1') $bin
  if ($NoGit) { return [pscustomobject]@{ Root = $r; Home = $h; Bin = $bin; Vault = $v; Origin = (Join-Path $r 'origin.git'); Calls = (Join-Path $r 'calls.txt') } }
  & git -C $v init -q; & git -C $v config user.email t@t; & git -C $v config user.name t
  & git -C $v config commit.gpgsign false
  [IO.File]::WriteAllText("$v\.gitignore", ".claude-runs/`n"); [IO.File]::WriteAllText("$v\seed.md", "seed`n"); & git -C $v add -A; & git -C $v commit -q -m seed
  if ($Origin) { $o = Join-Path $r 'origin.git'; & git init -q --bare $o; & git -C $v remote add origin $o; & git -C $v push -q origin HEAD 2>$null }
  [pscustomobject]@{ Root = $r; Home = $h; Bin = $bin; Vault = $v; Origin = (Join-Path $r 'origin.git'); Calls = (Join-Path $r 'calls.txt') }
}
function Invoke-Rig($rig, [string]$Mode = 'morning', [string]$Artifact = '', [switch]$DryRun, [switch]$Isolated, [string]$VaultOverride = '', [string]$BenchDay = '', [string]$Protected = '', [string]$AgentOutput = '', [string]$ExtraProfiles = '', [string]$PluginRoot = '', [switch]$NoPluginRoot, [string]$PluginRootParam = '', [switch]$NoProtectedList, [switch]$NoVaultArg, [string]$WorkDir = '', [switch]$RecordRegistryPath, [string]$Claude = '', [string]$ConfigDir = '') {
  $save = @{ VP = $env:MERIDIAN_MEM_VAULT_PATH; PR = $env:MERIDIAN_MEM_PLUGIN_ROOT; X = $env:MERIDIAN_MEM_EXTRA_PROFILES; LA = $env:LOCALAPPDATA; AD = $env:APPDATA; UP = $env:USERPROFILE; BH = $env:MERIDIAN_MEM_CAPTURE_HOME; C = $env:MERIDIAN_MEM_CAPTURE_CLAUDE; A = $env:FAKE_ARTIFACT; K = $env:FAKE_CALLS; R = $env:FAKE_REC; P = $env:MERIDIAN_MEM_PROTECTED_VAULTS; O = $env:FAKE_OUTPUT }
  # Start-Job needs a real LOCALAPPDATA ("The Persistence Path does not exist" otherwise).
  $env:USERPROFILE = $rig.Home; $env:MERIDIAN_MEM_CAPTURE_HOME = Join-Path $rig.Home '.claude\brain-capture'; $env:LOCALAPPDATA = "$($rig.Home)\AppData\Local"; $env:APPDATA = "$($rig.Home)\AppData\Roaming"
  $env:MERIDIAN_MEM_CAPTURE_CLAUDE = if ($Claude) { $Claude } else { Join-Path $PSScriptRoot 'fake-agent.cmd' }
  $keepConfigDir = $env:CLAUDE_CONFIG_DIR; if ($ConfigDir) { $env:CLAUDE_CONFIG_DIR = $ConfigDir }
  $env:FAKE_ARTIFACT = $Artifact; $env:FAKE_CALLS = $rig.Calls; $env:FAKE_REC = Join-Path $rig.Root 'rec'
  # The protected-vault tests use a scratch vault, never the real one: the guard (the protected set) refuses it.
  $env:MERIDIAN_MEM_PROTECTED_VAULTS = $Protected
  # -Isolated reads no settings.json, so it needs a protected list of its own and refuses to run without one: a stand-in
  # (a folder that does not exist) unless the test gives one or -NoProtectedList.
  if ($Isolated -and -not $Protected -and -not $NoProtectedList) { $env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $rig.Root 'protected-stand-in' }
  $env:MERIDIAN_MEM_EXTRA_PROFILES = $ExtraProfiles   # a stand-in for the known-folder profile, which a rig cannot redirect
  $env:FAKE_OUTPUT = $AgentOutput
  # -Isolated reads no plugin registry: the harness names the plugin root. The rig's stand-in is the root its own
  # installed_plugins.json names (a sandbox file, read here and not by the runner); -PluginRoot overrides it and
  # -NoPluginRoot leaves it out, for the fail-closed cases.
  $env:MERIDIAN_MEM_PLUGIN_ROOT = ''
  if ($Isolated -and -not $NoPluginRoot) {
    $pr = $PluginRoot
    if (-not $pr) {
      $pr = [string]@((ConvertFrom-Json -InputObject ([IO.File]::ReadAllText("$($rig.Home)\.claude\plugins\installed_plugins.json"))).plugins.'second-brain@second-brain')[0].installPath
      if ($pr -and -not (Test-Path -LiteralPath $pr)) { New-Item -ItemType Directory -Force -Path $pr | Out-Null }
    }
    $env:MERIDIAN_MEM_PLUGIN_ROOT = $pr
  }
  $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $rig.Bin 'run-agent.ps1'), '-Mode', $Mode, '-Vault', $rig.Vault)
  if ($DryRun) { $a += '-DryRun' }
  if ($Isolated) { $a += '-Isolated' }
  if ($PluginRootParam) { $a += @('-PluginRoot', $PluginRootParam) }
  if ($BenchDay) { $a += @('-Today', $BenchDay) }
  if ($VaultOverride) { $a[$a.IndexOf('-Vault') + 1] = $VaultOverride }
  # -NoVaultArg: no -Vault on the command line, and the env names the rig's vault (the fallback an isolated run must not take).
  if ($NoVaultArg) { $i = $a.IndexOf('-Vault'); $a = @($a[0..($i - 1)]) + @($a[($i + 2)..($a.Count - 1)]); $env:MERIDIAN_MEM_VAULT_PATH = $rig.Vault }
  if ($WorkDir) { Push-Location -LiteralPath $WorkDir }
  # -RecordRegistryPath: the User and Machine PATH as run-agent reads them, read here under the rig's env. .NET
  # expands a REG_EXPAND_SZ entry (%USERPROFILE%\..., %APPDATA%\...) from the reading process's environment,
  # so a read under the test's own sandbox profile would expand to other folders than run-agent's.
  if ($RecordRegistryPath) { [IO.File]::WriteAllText((Join-Path $rig.Root 'registry-path.txt'), [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')) }
  $errFile = Join-Path $rig.Root 'stderr.txt'
  & powershell @a 2> $errFile | Out-Null
  $code = $LASTEXITCODE
  if ($WorkDir) { Pop-Location }
  $err = if (Test-Path -LiteralPath $errFile) { [IO.File]::ReadAllText($errFile) } else { '' }
  $env:MERIDIAN_MEM_VAULT_PATH = $save.VP; $env:CLAUDE_CONFIG_DIR = $keepConfigDir
  $env:LOCALAPPDATA = $save.LA; $env:APPDATA = $save.AD; $env:USERPROFILE = $save.UP; $env:MERIDIAN_MEM_CAPTURE_HOME = $save.BH; $env:MERIDIAN_MEM_CAPTURE_CLAUDE = $save.C; $env:FAKE_ARTIFACT = $save.A; $env:FAKE_CALLS = $save.K; $env:FAKE_REC = $save.R; $env:MERIDIAN_MEM_PROTECTED_VAULTS = $save.P; $env:FAKE_OUTPUT = $save.O; $env:MERIDIAN_MEM_EXTRA_PROFILES = $save.X; $env:MERIDIAN_MEM_PLUGIN_ROOT = $save.PR
  $log = Join-Path $rig.Vault ".claude-runs\scheduled-$Mode-$today.log"
  if ($env:RUNNER_TEST_DEBUG) { Write-Host "--- $Mode exit=$code"; if (Test-Path $log) { Write-Host (Get-Content $log -Raw) } }
  @{ Code = $code; Err = $err; Log = $(if (Test-Path $log) { [IO.File]::ReadAllText($log) } else { '' }) }
}
function Commits($rig) { @(& git -C $rig.Vault log --format=%s) }
$art = "Journal\$today.md"
# The nightly's artifact is a line in log.md (a content check), written by the fake agent.
$nightlyArt = "log.md>>## [$today] nightly | x"
$currentOf = { param($rig) Join-Path $rig.Vault '.claude-runs\current-run.txt' }

# ---- Heartbeat, resume, EXIT, PREVIOUS/DIED, power events, agent pid ----
# Constants the tests shorten are named variables in the runner ($HeartbeatSec, $ResumeGapSec).
function Start-RigBg($rig, [string]$Mode, [string]$Artifact) {
  $save = @{ LA = $env:LOCALAPPDATA; AD = $env:APPDATA; UP = $env:USERPROFILE; BH = $env:MERIDIAN_MEM_CAPTURE_HOME; C = $env:MERIDIAN_MEM_CAPTURE_CLAUDE; A = $env:FAKE_ARTIFACT; K = $env:FAKE_CALLS; R = $env:FAKE_REC }
  $env:USERPROFILE = $rig.Home; $env:MERIDIAN_MEM_CAPTURE_HOME = Join-Path $rig.Home '.claude\brain-capture'; $env:LOCALAPPDATA = "$($rig.Home)\AppData\Local"; $env:APPDATA = "$($rig.Home)\AppData\Roaming"
  $env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-agent.cmd'
  $env:FAKE_ARTIFACT = $Artifact; $env:FAKE_CALLS = $rig.Calls; $env:FAKE_REC = Join-Path $rig.Root 'rec'
  $p = Start-Process -FilePath powershell.exe -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $rig.Bin 'run-agent.ps1') + '"'), '-Mode', $Mode, '-Vault', ('"' + $rig.Vault + '"'))
  $env:LOCALAPPDATA = $save.LA; $env:APPDATA = $save.AD; $env:USERPROFILE = $save.UP; $env:MERIDIAN_MEM_CAPTURE_HOME = $save.BH; $env:MERIDIAN_MEM_CAPTURE_CLAUDE = $save.C; $env:FAKE_ARTIFACT = $save.A; $env:FAKE_CALLS = $save.K; $env:FAKE_REC = $save.R
  $p
}
function Wait-Until([scriptblock]$Cond, [int]$Sec = 40) {
  $end = (Get-Date).AddSeconds($Sec)
  while ((Get-Date) -lt $end) { if (& $Cond) { return $true }; Start-Sleep -Milliseconds 300 }
  $false
}
$runLog = { param($rig, $mode) Join-Path $rig.Vault ".claude-runs\scheduled-$mode-$today.log" }
$statusOf = { param($rig) Join-Path $rig.Vault '.claude-runs\last-run.txt' }
$short = @{ '$HeartbeatSec = 60' = '$HeartbeatSec = 2' }

# (a) heartbeat lines while the agent runs; (c) EXIT after the end line
$rig = New-Rig 'hb' -Replace $short
$env:FAKE_SLEEP = '7'
$r = Invoke-Rig $rig 'morning' $art
Remove-Item Env:\FAKE_SLEEP
$beats = @([regex]::Matches($r.Log, '(?m)^HEARTBEAT \d{4}-\d\d-\d\dT\S+ elapsed=\d+ job=Running\s*$'))
T 'heartbeat: a slow agent logs HEARTBEAT lines (iso, elapsed, job state)' ($r.Code -eq 0 -and $beats.Count -ge 2)
T 'heartbeat: a normal run is not logged as RESUMED' ($r.Log -cnotmatch '(?m)^RESUMED')
T 'EXIT: an OK pass ends with an EXIT OK line after the end line' ($r.Log -match '(?s)\sOK\s+exit=0.*\r?\nEXIT OK\s*$')
$rigN = New-Rig 'exit-noart'
$r = Invoke-Rig $rigN 'morning' ''
T 'EXIT: NOARTIFACT also writes EXIT NOARTIFACT' ($r.Log -match '(?m)^EXIT NOARTIFACT\s*$')

# (b) a gap between two slices beyond the threshold is logged as a suspend
$rig = New-Rig 'resume' -Replace @{ '$HeartbeatSec = 60' = '$HeartbeatSec = 2'; '$ResumeGapSec = 180' = '$ResumeGapSec = 1' }
$env:FAKE_SLEEP = '6'
$r = Invoke-Rig $rig 'morning' $art
Remove-Item Env:\FAKE_SLEEP
T 'resume: slices further apart than the threshold log RESUMED after <n> s suspended' ($r.Log -match '(?m)^RESUMED after \d+ s suspended\s*$')

# (d) a killed run leaves no end line; the next run reports it and appends DIED
$rig = New-Rig 'killed' -Replace $short
$env:FAKE_SLEEP = '90'
$p = Start-RigBg $rig 'morning' $art
Remove-Item Env:\FAKE_SLEEP
$logF = & $runLog $rig 'morning'
$sawBeat = Wait-Until { (Test-Path $logF) -and (([IO.File]::ReadAllText($logF)) -match 'HEARTBEAT') } 60
T 'kill test: the runner got as far as a heartbeat' $sawBeat
& taskkill.exe /PID $p.Id /T /F 2>$null | Out-Null
$null = $p.WaitForExit(15000)
$killedLog = [IO.File]::ReadAllText($logF)
$startIso = if ($killedLog -match '(?m)^=== morning run (\S+) ===') { $Matches[1] } else { 'none' }
$lastBeat = @([regex]::Matches($killedLog, '(?m)^HEARTBEAT (\S+) '))
T 'kill test: no end line and no EXIT line after the kill' ($killedLog -notmatch '(?m)exit=\d+' -and $killedLog -notmatch '(?m)^EXIT ')
$r = Invoke-Rig $rig 'morning' $art
T 'PREVIOUS: the next run logs it, with the start and the last heartbeat' ($r.Log.Contains("PREVIOUS morning run $startIso ended without an end line; last heartbeat $($lastBeat[-1].Groups[1].Value)"))
$st = [IO.File]::ReadAllText((& $statusOf $rig))
T 'PREVIOUS: a DIED line is appended to last-run.txt' ($st -match ('(?m)^\S+ \S+\s+morning\s+DIED\s+exit=-\s+started=' + [regex]::Escape($startIso)))
T 'PREVIOUS: the next run itself still completes OK' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
$r = Invoke-Rig $rig 'morning' $art
$st = [IO.File]::ReadAllText((& $statusOf $rig))
T 'PREVIOUS: reported once only (a third run adds no second DIED line)' (([regex]::Matches($st, 'DIED')).Count -eq 1 -and ([regex]::Matches($r.Log, 'PREVIOUS morning')).Count -eq 1)

# (d) synthetic logs: a dead pid is reported, a live pid that started before the run is not
$rig = New-Rig 'synth'
New-Item -ItemType Directory -Force -Path (Join-Path $rig.Vault '.claude-runs') | Out-Null
$t1 = (Get-Date).AddHours(-3).ToString('o'); $b1 = (Get-Date).AddHours(-3).AddMinutes(2).ToString('o')
[IO.File]::WriteAllText((Join-Path $rig.Vault ".claude-runs\scheduled-weekly-$today.log"), "=== weekly run $t1 ===`nrunner pid=$($dead.Id)`nHEARTBEAT $b1 elapsed=120 job=Running`n")
$t2 = (Get-Date).AddSeconds(-1).ToString('o')
[IO.File]::WriteAllText((Join-Path $rig.Vault ".claude-runs\scheduled-health-$today.log"), "=== health run $t2 ===`nrunner pid=$PID`n")
$t3 = (Get-Date).AddHours(-5).ToString('o')
[IO.File]::WriteAllText((Join-Path $rig.Vault ".claude-runs\scheduled-nightly-$today.log"), "=== nightly run $t3 ===`nrunner pid=$($dead.Id)`n2026-11-20 03:41:00  nightly  OK        exit=0  completed`nEXIT OK`n")
$r = Invoke-Rig $rig 'morning' $art
T 'PREVIOUS: a dead weekly run without an end line is reported with its last heartbeat' ($r.Log.Contains("PREVIOUS weekly run $t1 ended without an end line; last heartbeat $b1"))
T 'PREVIOUS: a run whose pid is alive (and started earlier) is not reported' ($r.Log -notmatch 'PREVIOUS health')
T 'PREVIOUS: a run that has an end line is not reported' ($r.Log -notmatch 'PREVIOUS nightly')
$st = [IO.File]::ReadAllText((& $statusOf $rig))
T 'PREVIOUS: DIED is written for the weekly run only' ($st -match 'weekly\s+DIED' -and $st -notmatch 'health\s+DIED' -and $st -notmatch 'nightly\s+DIED')

# (e) read-only power events since the previous start
T 'power: the log has a POWER events line' ($r.Log -match '(?m)^POWER events since \S+: \d+')
foreach ($f in $ast.FindAll({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-PowerEvents' }, $true)) { . ([scriptblock]::Create($f.Extent.Text)) }
$pe = $null
try { $pe = @(Get-PowerEvents (Get-Date).AddDays(-30)) } catch { $pe = $null }
T 'power: Get-PowerEvents runs read-only and returns only the five event ids, sorted' ($null -ne $pe -and -not (@($pe | Where-Object { $_.Id -notin 506, 507, 42, 107, 1 }).Count) -and (($pe | Sort-Object TimeCreated | ForEach-Object { $_.RecordId }) -join ',') -eq (($pe | ForEach-Object { $_.RecordId }) -join ','))

# (f) the agent child's pid and start time: in the log and in current-run.txt (the old lock record)
$rig = New-Rig 'agentpid'
$env:FAKE_SLEEP = '10'
$p = Start-RigBg $rig 'morning' $art
Remove-Item Env:\FAKE_SLEEP
$lockF = & $currentOf $rig
$got = Wait-Until { (Test-Path $lockF) -and (([IO.File]::ReadAllText($lockF)) -match 'agent=\d+@') } 40
$lockTxt = if (Test-Path $lockF) { [IO.File]::ReadAllText($lockF) } else { '' }
T 'agent pid: current-run.txt gains agent=<pid>@<start>' ($got -and $lockTxt -match '^\d+ morning \S+ agent=(\d+)@(\S+)$')
if ($lockTxt -match 'agent=(\d+)@(\S+)') {
  $ap = Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue
  T 'agent pid: it is a live process and the start time matches' ($ap -and ([datetimeoffset]$ap.StartTime).ToString('o') -eq $Matches[2])
}
$null = $p.WaitForExit(60000)
$agLog = [IO.File]::ReadAllText((& $runLog $rig 'morning'))
T 'agent pid: the run log has an AGENT line with pid and start time' ($agLog -match '(?m)^AGENT child pid=\d+ started=\S+')

# (a) the specified case: a fake agent that sleeps 150 s yields exactly 2 heartbeat lines (real 60 s slices)
if (-not $env:RUNNER_TEST_FAST) {
  $rig = New-Rig 'hb150'
  $env:FAKE_SLEEP = '150'
  $r = Invoke-Rig $rig 'morning' $art
  Remove-Item Env:\FAKE_SLEEP
  T '150 s agent: exactly 2 HEARTBEAT lines at the real 60 s slice, run OK, no RESUMED' ($r.Code -eq 0 -and ([regex]::Matches($r.Log, '(?m)^HEARTBEAT ')).Count -eq 2 -and $r.Log -cnotmatch '(?m)^RESUMED')
}

if ($env:RUNNER_TEST_ONLY -eq 'p0') { Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue; if ($fail) { "FAILED: $fail"; exit 1 } else { 'all passed (p0 only)'; exit 0 } }

# OK pass: agent writes the artifact; pre and post commits; lock released.
$rig = New-Rig 'ok'
[IO.File]::WriteAllText("$($rig.Vault)\dirty.md", "edited in obsidian`n")
$r = Invoke-Rig $rig 'morning' $art
T 'OK pass exits 0' ($r.Code -eq 0)
T 'OK pass log says OK' ($r.Log -match '\sOK\s')
$c = Commits $rig
T 'Save-VaultCommit: pre-pass snapshot commit of the dirty file' (@($c | Where-Object { $_ -like 'Pre-morning snapshot*' }).Count -eq 1)
T 'Save-VaultCommit: post-pass commit holds the artifact' (@($c | Where-Object { $_ -like 'morning *OK: agent pass' }).Count -eq 1 -and (& git -C $rig.Vault ls-files) -contains ($art -replace '\\', '/'))
T 'Save-VaultCommit: a clean tree makes no empty commit (seed, pre, post only)' ($c.Count -eq 3)
T 'lock released after the pass (mutex free, current-run.txt gone)' (Lock-Free $rig)
T 'agent was launched once' (@(Get-Content $rig.Calls).Count -eq 1)

# The agent job asks for JSON and logs the usage in the run log and in runs.jsonl.
$rig = New-Rig 'tokens'
$env:FAKE_JSON = '1'
$r = Invoke-Rig $rig 'morning' $art
Remove-Item Env:\FAKE_JSON
$runsF = Join-Path $rig.Home '.claude\brain-capture\runs.jsonl'
$lr = if (Test-Path $runsF) { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines($runsF)[-1]) } else { $null }
T 'tokens: the agent gets --output-format json' ((Get-Content (Join-Path $rig.Root 'rec\args.txt')) -contains '--output-format')
T 'tokens: run still OK on JSON output (RESULT/artifact logic sees the text)' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
T 'tokens: run log has a TOKENS line' ($r.Log -match 'TOKENS in=1234 out=56 cache_read=7890')
T 'tokens: the TOKENS line names cache creation' ($r.Log -match 'TOKENS in=1234 out=56 cache_read=7890 cache_creation=11')
T 'tokens: runs.jsonl has cache_creation_input_tokens' ($lr -and $lr.cache_creation_input_tokens -eq 11)
T 'tokens: the run log holds the answer text, not the JSON' ($r.Log.Contains('agent said ok') -and -not $r.Log.Contains('input_tokens'))
T 'tokens: runs.jsonl line has tokens_in/out/cache_read' ($lr -and $lr.tokens_in -eq 1234 -and $lr.tokens_out -eq 56 -and $lr.cache_read -eq 7890 -and $lr.session -eq 'scheduled-morning' -and $lr.outcome -eq 'agent:OK')
$lr0 = ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path (Join-Path $root 'ok') 'home\.claude\brain-capture\runs.jsonl'))[-1])
T 'tokens: plain-text agent output still works, runs.jsonl line without token fields' ($lr0.outcome -eq 'agent:OK' -and $null -eq $lr0.tokens_in)

# NOARTIFACT: agent exits 0 but the note is missing.
$rig = New-Rig 'noart'
$r = Invoke-Rig $rig 'morning' ''
T 'NOARTIFACT exits 1' ($r.Code -eq 1)
T 'NOARTIFACT is logged with the missing file name' ($r.Log -match 'NOARTIFACT' -and $r.Log.Contains("Journal/$today.md"))
T 'NOARTIFACT still releases the lock' (Lock-Free $rig)
T 'Save-VaultCommit: nothing changed = "nothing to commit" before and after, no empty commit' ((Commits $rig).Count -eq 1 -and ([regex]::Matches($r.Log, 'COMMIT nothing to commit')).Count -eq 2)
$rig2 = New-Rig 'noart-health'
$r = Invoke-Rig $rig2 'health' ''
T 'NOARTIFACT names the health note for health mode' ($r.Code -eq 1 -and $r.Log.Contains("Journal/$today - Vault Health.md"))

# Artifacts. The nightly's is a content check on log.md: today's '## [<today>] nightly |' line.
$yesterday = (Get-Date).AddDays(-1).ToString('yyyy-MM-dd')
$nightlyCases = @(
  @('nightly-line', "log.md>>## [$today] nightly | x", 0, 'OK'),
  @('nightly-none', '', 1, 'NOARTIFACT'),
  @('nightly-old', "log.md>>## [$yesterday] nightly | x", 1, 'NOARTIFACT'),
  @('nightly-other-mode', "log.md>>## [$today] morning | x", 1, 'NOARTIFACT')
)
foreach ($c in $nightlyCases) {
  $rig = New-Rig $c[0] -NoGit
  $r = Invoke-Rig $rig 'nightly' $c[1] -Isolated
  T "nightly artifact $($c[0]): $($c[3])" ($r.Code -eq $c[2] -and $r.Log -match "\s$($c[3])\s")
}
T 'nightly NOARTIFACT names the log line it looked for' ($r.Log.Contains("a line starting `"## [$today] nightly |`" in log.md"))
# A second nightly on the same day must add its own line; an earlier run's line does not count.
foreach ($c in @(@('nightly-second-none', '', 1, 'NOARTIFACT'), @('nightly-second-line', "log.md>>## [$today] nightly | second", 0, 'OK'))) {
  $rig = New-Rig $c[0] -NoGit
  [IO.File]::WriteAllText((Join-Path $rig.Vault 'log.md'), "## [$today] nightly | earlier`n")
  $r = Invoke-Rig $rig 'nightly' $c[1] -Isolated
  T "second nightly the same day, $($c[0]): $($c[3])" ($r.Code -eq $c[2] -and $r.Log -match "\s$($c[3])\s")
}
$artCases = @(
  @('weekly', "Journal\$today - Weekly Review.md", 0),
  @('weekly', "Reviews\$today - Weekly Review.md", 1),
  @('health', "Journal\$today - Vault Health.md", 0),
  @('health', "Journal\Vault Health $today.md", 1),
  @('health', "Knowledge\Vault Health $today.md", 1),
  @('morning', "Journal\$today.md", 0),
  @('morning', "Daily\$today.md", 1)
)
$i = 0
$modeArgs = @{}
foreach ($c in $artCases) {
  $i++
  $rig = New-Rig "art-$i" -NoGit
  $r = Invoke-Rig $rig $c[0] $c[1] -Isolated
  T "$($c[0]) artifact at $($c[1]): $(if ($c[2]) { 'NOARTIFACT' } else { 'OK' })" ($r.Code -eq $c[2] -and $r.Log -match $(if ($c[2]) { 'NOARTIFACT' } else { '\sOK\s' }))
  $modeArgs[$c[0]] = @(Get-Content (Join-Path $rig.Root 'rec\args.txt'))
}
$rig = New-Rig 'morning-bench' -NoGit
$r = Invoke-Rig $rig 'morning' 'Journal\2023-05-01.md' -Isolated -BenchDay '2023-05-01'
T 'Isolated -Today 2023-05-01 morning: OK when Journal/2023-05-01.md is written' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')

# Push is off unless this machine's config.json says { "push": true }. The runner text is the
# same in every case: the setting is data, not code.
$pushCases = @(
  @('push-off',       $null,                    $false, 'push=off (default)'),
  @('push-false',     '{ "push": false }',       $false, 'push=off (config.json)'),
  @('push-string',    '{ "push": "true" }',      $false, 'push=off (config.json)'),
  @('push-malformed', '{ push: oops',            $false, 'push=off (config.json unreadable)'),
  @('push-on',        '{ "push": true }',        $true,  'push=on (config.json)')
)
foreach ($c in $pushCases) {
  $rig = New-Rig $c[0] -Origin -Config $c[1]
  $before = (& git -C $rig.Origin rev-parse HEAD)
  $r = Invoke-Rig $rig 'morning' $art
  $after = (& git -C $rig.Origin rev-parse HEAD)
  T "$($c[0]): run succeeds" ($r.Code -eq 0)
  T "$($c[0]): log says '$($c[3])'" ($r.Log.Contains("config $($c[3])"))
  if ($c[2]) {
    T "$($c[0]): origin advances to the vault HEAD, PUSH OK logged" ($before -ne $after -and $after -eq (& git -C $rig.Vault rev-parse HEAD) -and $r.Log -match 'PUSH .*OK')
  } else {
    T "$($c[0]): origin did not move and the log has no PUSH line" ($before -eq $after -and $r.Log -notmatch 'PUSH ')
  }
}
# config.json is read per file: the new runner folder's file if it exists, else the old folder's, even when
# the new folder exists without one (setup never writes this file).
$rig = New-Rig 'push-new-folder-old-file' -Origin -Config '{ "push": true }' -NewRunnerDir
$before = (& git -C $rig.Origin rev-parse HEAD)
$r = Invoke-Rig $rig 'morning' $art
T 'new runner folder without config.json, old one says push: push stays on' ($r.Code -eq 0 -and $r.Log.Contains('config push=on (config.json)') -and $before -ne (& git -C $rig.Origin rev-parse HEAD))
$rig = New-Rig 'push-new-file-wins' -Origin -Config '{ "push": true }' -NewConfig '{ "push": false }'
$before = (& git -C $rig.Origin rev-parse HEAD)
$r = Invoke-Rig $rig 'morning' $art
T 'both config.json files: the new folder''s wins (push off)' ($r.Code -eq 0 -and $r.Log.Contains('config push=off (config.json)') -and $before -eq (& git -C $rig.Origin rev-parse HEAD))
$rig = New-Rig 'push-new-file-only' -Origin -NewConfig '{ "push": true }'
$r = Invoke-Rig $rig 'morning' $art
T 'only the new folder has config.json: it is read (push on)' ($r.Code -eq 0 -and $r.Log.Contains('config push=on (config.json)'))
$rig = New-Rig 'push-on-no-origin' -Config '{ "push": true }'
$r = Invoke-Rig $rig 'morning' $art
T 'push on without an origin: run succeeds, no PUSH line' ($r.Code -eq 0 -and $r.Log -notmatch 'PUSH ')
T 'the shipped runner has no hard-coded push switch' (([IO.File]::ReadAllText($Src)) -notmatch '\$PushEnabled = \$true')

# -DryRun: no agent, no commits, exit 0.
$rig = New-Rig 'dry'
[IO.File]::WriteAllText("$($rig.Vault)\dirty.md", "x`n")
$n0 = (Commits $rig).Count
$r = Invoke-Rig $rig 'morning' $art -DryRun
T 'DryRun exits 0 with a DRYRUN line' ($r.Code -eq 0 -and $r.Log -match 'DRYRUN')
T 'DryRun launches no agent' (-not (Test-Path $rig.Calls))
T 'DryRun makes no commit and leaves the dirty file alone' ((Commits $rig).Count -eq $n0 -and (& git -C $rig.Vault status --porcelain) -match 'dirty.md')
T 'DryRun releases the lock' (Lock-Free $rig)

# Lock held by a live pass: the second pass waits, then BUSY, and leaves the holder alone.
$rig = New-Rig 'busy' -FastBusy
$hold = Hold-Lock $rig
$r = Invoke-Rig $rig 'morning' $art
T 'BUSY exits 1' ($r.Code -eq 1)
T 'BUSY is logged, after a wait' ($r.Log -match 'BUSY' -and $r.Log -match 'LOCK held by another pass - waiting')
T 'BUSY: the holder still holds the lock' (Test-PassRunning $rig.Vault)
T 'BUSY: no agent launched, nothing committed by the waiting pass' (-not (Test-Path $rig.Calls) -and (Commits $rig).Count -eq 1)
Stop-Job $hold; Remove-Job $hold -Force

# A holder that died without releasing it (abandoned mutex): taken over, the pass runs.
$rig = New-Rig 'abandoned' -FastBusy
# The holder is its own powershell process, killed by PID: a stopped job gives the mutex up cleanly.
# A killed holder leaves it abandoned only while another handle keeps the mutex alive (a hook probing
# it, a waiting run): with none, Windows deletes it and the next run simply creates it. This test keeps
# a handle open across the kill so the abandoned branch runs; test-pass.ps1 covers the plain kill.
$heldFile = Join-Path $rig.Root 'held'
$hp = Start-Process -FilePath powershell.exe -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-Command', "`$m = New-Object Threading.Mutex(`$false, '$(Get-PassLockName $rig.Vault)'); `$null = `$m.WaitOne(0); Set-Content -LiteralPath '$heldFile' -Value held; Start-Sleep -Seconds 120")
$t0 = Get-Date; while (-not (Test-Path -LiteralPath $heldFile) -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
$keep = New-Object Threading.Mutex($false, (Get-PassLockName $rig.Vault))
Stop-Process -Id $hp.Id -Force; $null = $hp.WaitForExit(15000)
$r = Invoke-Rig $rig 'morning' $art
$keep.Dispose()
T 'abandoned lock is taken over and the pass runs' ($r.Code -eq 0 -and $r.Log -match 'LOCK the previous holder died' -and (Test-Path $rig.Calls))
T 'abandoned lock: released at the end' (Lock-Free $rig)


# -Isolated (benchmark harness): a throwaway vault, never pushed, git init'ed if needed, lock and
# commits inside the vault. Config says push=true on purpose: -Isolated must win.
$rig = New-Rig 'iso-dry' -NoGit -Config '{ "push": true }'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -DryRun -Isolated
T 'Isolated DryRun: exits 0 with DRYRUN, no agent' ($r.Code -eq 0 -and $r.Log -match 'DRYRUN' -and -not (Test-Path $rig.Calls))
T 'Isolated DryRun: log says push=off (isolated)' ($r.Log.Contains('config push=off (isolated)'))
T 'Isolated DryRun: writes nothing in the vault but the run log (no .git)' (-not (Test-Path (Join-Path $rig.Vault '.git')))
T 'Isolated DryRun: the lock is released' (Lock-Free $rig)

$rig = New-Rig 'iso-full' -NoGit -Config '{ "push": true }'
[IO.File]::WriteAllText("$($rig.Vault)\note.md", "bench note`n")
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated
T 'Isolated full pass: exits 0, agent launched once' ($r.Code -eq 0 -and @(Get-Content $rig.Calls).Count -eq 1)
T 'Isolated full pass: git init made inside the vault' (Test-Path (Join-Path $rig.Vault '.git'))
$c = Commits $rig
T 'Isolated full pass: pre and post commits in the vault' (@($c | Where-Object { $_ -like 'Pre-nightly snapshot*' }).Count -eq 1 -and @($c | Where-Object { $_ -like 'nightly *OK: agent pass' }).Count -eq 1)
T 'Isolated full pass: run log and lock are not committed' (-not ((& git -C $rig.Vault ls-files) -match '^\.claude-runs'))
T 'Isolated full pass: no PUSH line despite push=true' ($r.Log -notmatch 'PUSH ' -and $r.Log.Contains('config push=off (isolated)'))
T 'Isolated full pass: lock released' (Lock-Free $rig)

$rig = New-Rig 'iso-origin' -Origin -Config '{ "push": true }'
$before = (& git -C $rig.Origin rev-parse HEAD)
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated
T 'Isolated with an origin and push=true: origin does not move, no PUSH line' ($r.Code -eq 0 -and $before -eq (& git -C $rig.Origin rev-parse HEAD) -and $r.Log -notmatch 'PUSH ')

# The migration marker is there when the run starts: the pass does nothing at all - no tidy, no
# waiting apply, no agent, no commit, no push - and ends MARKER, naming the marker and the
# recovery. The vault has a half-moved commit (C3) that origin must never receive.
$rig = New-Rig 'apply-marker' -Origin -Config '{ "push": true }'
[IO.File]::WriteAllText("$($rig.Vault)\half-moved.md", "mid-migration`n")
& git -C $rig.Vault add -A 2>$null; & git -C $rig.Vault commit -q -m 'C3 half-moved' 2>$null
[IO.File]::WriteAllText((Join-Path $rig.Vault '.git\meridian-e124-apply.json'), "{}`n")
[IO.File]::WriteAllText("$($rig.Vault)\later.md", "after the kill`n")
$before = @(Commits $rig).Count
$originBefore = (& git -C $rig.Origin rev-parse HEAD)
$r = Invoke-Rig $rig 'nightly' $nightlyArt
T 'marker at start: the run ends MARKER, exit 1, "SKIPPED: migration marker"' ($r.Code -eq 1 -and $r.Log -match '\sMARKER\s+exit=1\s+SKIPPED: migration marker')
T 'marker at start: the log names the marker and the recovery command' ($r.Log.Contains('.git/meridian-e124-apply.json') -and $r.Log.Contains('migrate-layout.ps1 -Vault') -and $r.Log.Contains('--recover'))
T 'marker at start: no agent, no tidy, no waiting apply (nothing after the lock)' (-not (Test-Path $rig.Calls) -and $r.Log -notmatch 'WAITING call' -and $r.Log -notmatch 'preflight ok' -and $r.Log -notmatch 'tasks-tidy')
T 'marker at start: no commit' (@(Commits $rig).Count -eq $before)
T 'marker at start: no push, origin has not moved, the refusal is logged' ((& git -C $rig.Origin rev-parse HEAD) -eq $originBefore -and $r.Log -notmatch 'PUSH \S+\s+OK' -and $r.Log -match 'PUSH exit-MARKER refused: \.git/meridian-e124-apply\.json exists')
T 'marker at start: last-run.txt has the MARKER record' ([IO.File]::ReadAllText((Join-Path $rig.Vault '.claude-runs\last-run.txt')) -match 'nightly\s+MARKER\s+exit=1')
T 'marker at start: the lock is released' (Lock-Free $rig)

# The marker appears during the run (the fake agent writes it): the pre-agent push ran before it, but the
# post commit and the exit push are refused, so origin never gets the agent's work on a half-moved tree.
$rig = New-Rig 'apply-marker-during' -Origin -Config '{ "push": true }'
$originBefore = (& git -C $rig.Origin rev-parse HEAD)
$r = Invoke-Rig $rig 'morning' "$art;.git\meridian-e124-apply.json;after-marker.md"
T 'marker mid-run: the pass still ends OK' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
T 'marker mid-run: the pre-agent push ran; the exit push is refused' ($r.Log -match 'PUSH pre-agent\s+OK' -and $r.Log -match 'PUSH exit-OK refused: \.git/meridian-e124-apply\.json exists' -and $r.Log -notmatch 'PUSH exit-OK\s+OK')
T 'marker mid-run: the post commit is refused; origin has not moved' ($r.Log -match 'COMMIT refused: .*morning .* OK: agent pass' -and (& git -C $rig.Origin rev-parse HEAD) -eq $originBefore -and -not ((& git -C $rig.Vault ls-files) -contains 'after-marker.md'))

# The agent's Write tool can reach files that run code later: a git hook (run by the
# runner's own commit or push), the vault's git config (core.hooksPath and the like) and a Claude settings
# hook (loaded by the next pass). The runner hashes .git/hooks, .git/config and .claude/ before the pass;
# when the pass changed any of them it commits nothing, moves no inbox file, pushes nothing, logs a WARN
# naming the paths and ends GUARD, leaving the vault for the owner. How git runs hooks is not changed.
$guardCases = @(
  @{ Name = 'guard-hook'; Mode = 'morning'; Art = "$art;.git\hooks\post-commit;after-hook.md"; Path = '.git/hooks/post-commit' },
  @{ Name = 'guard-settings'; Mode = 'nightly'; Art = "$nightlyArt;.claude\settings.json;after-hook.md"; Path = '.claude/settings.json' },
  @{ Name = 'guard-config'; Mode = 'morning'; Art = "$art;after-hook.md"; Path = '.git/config'; Edit = ".git/config::[core]::[core]`n`thooksPath = planted-hooks" }
)
foreach ($g in $guardCases) {
  $rig = New-Rig $g.Name -Origin -Config '{ "push": true }'
  New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Sources\inbox" | Out-Null
  [IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\saved-x.md", "---`ntype: inbox`ndate: 2020-01-01`n---`n`n- **[[X]]**: a fact. (stated)`n")
  & git -C $rig.Vault add -A 2>$null; & git -C $rig.Vault commit -q -m 'inbox seed' 2>$null
  if ($g.Edit) { $env:FAKE_EDIT = $g.Edit }
  $r = Invoke-Rig $rig $g.Mode $g.Art -AgentOutput "RESULT-BEGIN`nABSORBED saved-x.md | Projects/X | skipped none`nRESULT-END"
  Remove-Item Env:\FAKE_EDIT -ErrorAction SilentlyContinue
  $n = $g.Name
  $planted = Join-Path $rig.Vault ($g.Path.Replace('/', '\'))
  T "${n}: the pass ends GUARD, exit 1" ($r.Code -eq 1 -and $r.Log -match "\s$($g.Mode)\s+GUARD\s+exit=1")
  T "${n}: a WARN names $($g.Path)" ($r.Log -match "(?m)^WARN GUARD .*$([regex]::Escape($g.Path))")
  T "${n}: no commit after the agent; its files stay uncommitted" (@(Commits $rig | Where-Object { $_ -like '*agent pass*' -or $_ -like '*archived*' }).Count -eq 0 -and
    -not ((& git -C $rig.Vault ls-files) -contains 'after-hook.md') -and $r.Log -match 'COMMIT refused: the pass changed')
  T "${n}: no exit push; origin holds nothing of the pass" ($r.Log -match "PUSH exit-GUARD refused: the pass changed" -and $r.Log -notmatch 'PUSH exit-GUARD\s+OK' -and
    -not (& git -C $rig.Origin log --all --format=%H -- after-hook.md))
  T "${n}: the vault is left as the pass left it, the inbox file included" ((Test-Path -LiteralPath $planted) -and (Test-Path -LiteralPath "$($rig.Vault)\after-hook.md") -and
    (Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\saved-x.md") -and -not (Test-Path -LiteralPath "$($rig.Vault)\Sources\Sessions") -and $r.Log -notmatch 'INBOX archive')
  T "${n}: the lock is released" (Lock-Free $rig)
}
# A .claude/ and a hook that were there before the pass, and that the pass leaves alone, change nothing.
$rig = New-Rig 'guard-quiet'
New-Item -ItemType Directory -Force -Path "$($rig.Vault)\.claude" | Out-Null
[IO.File]::WriteAllText("$($rig.Vault)\.claude\settings.json", "{}`n")
[IO.File]::WriteAllText("$($rig.Vault)\.git\hooks\owner-note.txt", "the owner's own file`n")
$r = Invoke-Rig $rig 'morning' $art
T 'guard: an unchanged .claude/ and .git/hooks/ let the pass commit as usual' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and $r.Log -notmatch 'WARN GUARD' -and
  @(Commits $rig | Where-Object { $_ -like 'morning *OK: agent pass' }).Count -eq 1)

# The isolated agent must not load the user's capture and recall wiring: a --settings file pins
# MERIDIAN_MEM_VAULT_PATH to the bench vault and sets MERIDIAN_MEM_CAPTURE_CHILD, so the capture hooks exit at once.
$rig = New-Rig 'iso-settings' -NoGit
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated
$argv = @(Get-Content (Join-Path $rig.Root 'rec\args.txt'))
$si = [array]::IndexOf($argv, '--settings')
$sj = if ($si -ge 0 -and $si + 1 -lt $argv.Count -and (Test-Path -LiteralPath $argv[$si + 1])) { [IO.File]::ReadAllText($argv[$si + 1]) | ConvertFrom-Json } else { $null }
T 'Isolated: the agent gets --settings with a readable file' ($r.Code -eq 0 -and $sj)
T 'Isolated: settings pin MERIDIAN_MEM_VAULT_PATH to the bench vault' ($sj -and $sj.env.MERIDIAN_MEM_VAULT_PATH -eq [IO.Path]::GetFullPath($rig.Vault))
T 'Isolated: settings set MERIDIAN_MEM_CAPTURE_CHILD=1 (capture hooks exit at once)' ($sj -and $sj.env.MERIDIAN_MEM_CAPTURE_CHILD -eq '1')
T 'Isolated: the agent process itself has MERIDIAN_MEM_CAPTURE_CHILD=1' ((Get-Content (Join-Path $rig.Root 'rec\env.txt') -Raw) -eq 'MERIDIAN_MEM_CAPTURE_CHILD=1')
T 'Isolated: the settings file sits in .claude-runs, not committed' ($argv[$si + 1] -like "*\.claude-runs\*" -and -not ((& git -C $rig.Vault ls-files) -match '^\.claude-runs'))

# PATH: the runner reloads the User and Machine PATH (a scheduled task starts with a stale one), and keeps
# the absolute folders its own PATH holds that those lack: a run from a shell, such as a hand run, a CI job
# whose uv and Python are on the process PATH only, or this test. Without them uv is not found and the
# waiting apply, the fold check and the folder notes step all fail. A relative entry is not kept.
$extra = Join-Path $root 'process-only bin'
$relative = @('.', 'rel only\bin', '\rooted-no-drive', 'C:drive-relative')
$rig = New-Rig 'path-keep' -NoGit
$keepPath = $env:PATH; $env:PATH = (@($extra) + $relative + @($env:PATH)) -join ';'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -RecordRegistryPath
$env:PATH = $keepPath
$seen = @(([string](Get-Content -LiteralPath (Join-Path $rig.Root 'rec\path.txt') -Raw -ErrorAction SilentlyContinue)) -split ';' | Where-Object { $_ })
$reg = @(([string](Get-Content -LiteralPath (Join-Path $rig.Root 'registry-path.txt') -Raw -ErrorAction SilentlyContinue)) -split ';' | Where-Object { $_ })
T 'PATH: a folder only on the caller''s PATH still reaches the agent' ($r.Code -eq 0 -and $seen -contains $extra)
T 'PATH: a relative entry on the caller''s PATH does not reach the agent' ($seen.Count -gt 0 -and @($seen | Where-Object { $relative -contains $_ }).Count -eq 0)
T 'PATH: the User and Machine PATH come first, in their order' ($reg.Count -gt 0 -and $seen.Count -ge $reg.Count -and (($seen[0..($reg.Count - 1)]) -join ';') -eq ($reg -join ';'))
# --allowedTools only pre-approves; --tools is what limits the agent to these five, so no
# pass has Bash or PowerShell. Every mode goes through the one launch.
$modeArgs['nightly'] = $argv
foreach ($m in 'nightly', 'morning', 'weekly', 'health') {
  $a = @($modeArgs[$m])
  $ti = [array]::IndexOf($a, '--tools')
  T "$m`: the agent gets --tools Read,Write,Edit,Glob,Grep and nothing else beside them" ($ti -ge 0 -and $ti + 1 -lt $a.Count -and $a[$ti + 1] -eq 'Read,Write,Edit,Glob,Grep' -and
    @($a | Where-Object { $_ -eq '--tools' }).Count -eq 1)
}
$okArgs = @(Get-Content (Join-Path (Join-Path $root 'ok') 'rec\args.txt'))
T 'not Isolated: the scheduled agent gets no --settings (home wiring as before)' ($okArgs.Count -gt 0 -and $okArgs -notcontains '--settings' -and (Get-Content (Join-Path (Join-Path $root 'ok') 'rec\env.txt') -Raw) -eq 'MERIDIAN_MEM_CAPTURE_CHILD=')

# -Today: the benchmark date drives the prompt, the expected artifact and tasks-tidy.
$rig = New-Rig 'iso-today' -NoGit
Copy-Item (Join-Path $Win 'tasks\tasks-tidy.ps1'), (Join-Path $Win 'tasks\tasks-lib.ps1') $rig.Bin
New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Tasks\Agent" | Out-Null
# Active a week before the bench date: idle for years by the real clock, so a real-date tidy archives it.
[IO.File]::WriteAllText("$($rig.Vault)\Tasks\Agent\Bench card.md", "---`ntype: task`ndate: 2023-05-01`nupdated: 2023-05-01`nstatus: open`n---`n`n## For future agent`n`nbody`n")
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -BenchDay '2023-05-08'
T 'Today: DryRun expects the bench date''s nightly line in log.md' ($r.Code -eq 0 -and $r.Log.Contains('expected artifact a line starting "## [2023-05-08] nightly |" in log.md'))
T 'Today: tasks-tidy ran on the bench date (the card is not idle)' ($r.Log -match 'tasks-tidy: archived 0 agent' -and $r.Log -notmatch 'archive agent Bench card')
$r = Invoke-Rig $rig 'nightly' 'log.md>>## [2023-05-08] nightly | bench' -Isolated -BenchDay '2023-05-08'
T 'Today: full pass is OK with the bench-date artifact' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
T 'Today: the prompt starts with the bench date' ((Get-Content (Join-Path $rig.Root 'rec\stdin.txt') -Raw).StartsWith('Today is 2023-05-08.'))
T 'Today: the card is still open in Tasks/Agent' (Test-Path -LiteralPath "$($rig.Vault)\Tasks\Agent\Bench card.md")
$r = Invoke-Rig $rig 'nightly' '' -DryRun -BenchDay '2023-05-08'
T 'Today without -Isolated: refused (exit 2)' ($r.Code -eq 2)
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -BenchDay '2023-13-45'
T 'Today 2023-13-45: refused (exit 2)' ($r.Code -eq 2)

# Archive, never delete: an Isolated nightly whose agent reports an inbox file ABSORBED leaves
# it in Sources/Sessions/ as a session note, committed; the inbox copy is gone, its text is not.
$rig = New-Rig 'iso-archive' -NoGit
New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Sources\inbox" | Out-Null
$cap = "---`ntype: inbox`nsource: auto-capture`ndate: 2023-07-20`ntags: [inbox, auto-capture]`nai-first: true`nsession: `"conv26s9`"`n---`n`n## For future agent`n`nAutomatic capture.`n`n## Capture 2023-07-20 20:00 (transcript bytes 0-9)`n`n- **[[Melanie]]**: takes her kids to the beach only once or twice a year. (stated)`n  answers: How often does Melanie go to the beach with her kids?`n"
[IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\auto-2023-07-20-conv26s9.md", $cap)
[IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\auto-2023-07-20-other000.md", "---`ntype: inbox`ndate: 2023-07-20`n---`n`nnot absorbed`n")
$r = Invoke-Rig $rig 'nightly' 'log.md>>## [2023-07-20] nightly | archive' -Isolated -BenchDay '2023-07-20' -AgentOutput "RESULT-BEGIN`nABSORBED auto-2023-07-20-conv26s9.md`nRESULT-END"
$arc = "$($rig.Vault)\Sources\Sessions\2023-07-20 - Session conv26s9.md"
T 'archive: the nightly pass is OK' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
T 'archive: the absorbed file left the inbox, the other stayed' (-not (Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\auto-2023-07-20-conv26s9.md") -and (Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\auto-2023-07-20-other000.md"))
$at = if (Test-Path -LiteralPath $arc) { [IO.File]::ReadAllText($arc) } else { '' }
T 'archive: Sources/Sessions/2023-07-20 - Session conv26s9.md holds the detail as a session note' ($at.Contains('once or twice a year') -and $at -match '(?m)^type: session$' -and $at -match '(?m)^archived: 2023-07-20$')
T 'archive: committed, and the log says archive, never delete' (((& git -C $rig.Vault ls-files) -contains 'Sources/Sessions/2023-07-20 - Session conv26s9.md') -and $r.Log -match 'INBOX archive' -and $r.Log -notmatch 'INBOX delete')

# The migration marker and the inbox. Case 1: there before the run, so the run stops at the start and no
# inbox step runs. Case 2: it appears during the run (the fake agent writes it), after the snapshot was
# taken: the move and the archive commit are refused, each logged, and the pass still ends OK.
foreach ($c in @(@('apply-inbox-before', $true), @('apply-inbox-during', $false))) {
  $rig = New-Rig $c[0]
  New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Sources\inbox" | Out-Null
  [IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\auto-2023-07-20-conv26s9.md", $cap)
  $artArg = 'log.md>>## [2023-07-20] nightly | marker'
  if ($c[1]) { [IO.File]::WriteAllText((Join-Path $rig.Vault '.git\meridian-e124-apply.json'), "{}`n") }
  else { $artArg += ';.git\meridian-e124-apply.json' }
  $before = @(Commits $rig).Count
  $r = Invoke-Rig $rig 'nightly' $artArg -Isolated -BenchDay '2023-07-20' -AgentOutput "RESULT-BEGIN`nABSORBED auto-2023-07-20-conv26s9.md`nRESULT-END"
  $n = $c[0]
  T "${n}: the inbox file stays, nothing in Sources/Sessions" ((Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\auto-2023-07-20-conv26s9.md") -and -not (Test-Path -LiteralPath "$($rig.Vault)\Sources\Sessions"))
  if ($c[1]) {
    T "${n}: the run stops at the start: MARKER, no inbox step, no commit" ($r.Code -eq 1 -and $r.Log -match '\sMARKER\s' -and $r.Log -notmatch 'INBOX ' -and @(Commits $rig).Count -eq $before)
  } else {
    T "${n}: the pass still ends OK" ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
    T "${n}: the move is refused and logged with the marker" ($r.Log -match 'INBOX move refused: \.git/meridian-e124-apply\.json exists' -and $r.Log -notmatch 'INBOX archive ')
    T "${n}: only the pre-run commits, none after the marker appeared" (@(Commits $rig | Where-Object { $_ -like 'nightly *agent pass' -or $_ -like '*archived*' }).Count -eq 0 -and $r.Log -match 'INBOX snapshot at [0-9a-f]{7}')
  }
}

# Same archive, but the agent answers with --output-format json: the RESULT block sits inside
# the JSON result field, and the archive step must read the parsed answer text, not the raw JSON.
$rig = New-Rig 'iso-archive-json' -NoGit
New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Sources\inbox" | Out-Null
[IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\auto-2023-07-20-conv26s9.md", $cap)
[IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\auto-2023-07-20-other000.md", "---`ntype: inbox`ndate: 2023-07-20`n---`n`nnot absorbed`n")
$env:FAKE_JSON = '1'
$r = Invoke-Rig $rig 'nightly' 'log.md>>## [2023-07-20] nightly | archive' -Isolated -BenchDay '2023-07-20' -AgentOutput "RESULT-BEGIN`nABSORBED auto-2023-07-20-conv26s9.md`nRESULT-END"
Remove-Item Env:\FAKE_JSON
T 'archive (JSON output): the nightly pass is OK and the log has TOKENS' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and $r.Log -match 'TOKENS in=1234')
T 'archive (JSON output): the absorbed file is archived, the other stays in the inbox' ((Test-Path -LiteralPath "$($rig.Vault)\Sources\Sessions\2023-07-20 - Session conv26s9.md") -and -not (Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\auto-2023-07-20-conv26s9.md") -and (Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\auto-2023-07-20-other000.md"))

# Protected vaults. A scratch vault stands in for the real one (MERIDIAN_MEM_PROTECTED_VAULTS names it; no vault is
# hard-coded), so a regression here can only ever write into the test folder.
$rig = New-Rig 'prot-root' -NoGit
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Protected $rig.Vault
T 'protected root, not Isolated: the scheduled run still goes (DryRun exit 0)' ($r.Code -eq 0 -and $r.Log -match 'DRYRUN')
$rig = New-Rig 'prot' -NoGit
$pv = $rig.Vault
New-Item -ItemType Directory -Force -Path "$pv\Journal" | Out-Null
$jn = Join-Path $rig.Root 'jn'
cmd /c mklink /J "$jn" "$pv" | Out-Null
$spell = [ordered]@{
  'root' = $pv; 'subfolder' = "$pv\Journal"; 'device \\?\' = ('\\?\' + $pv); 'device \\.\' = ('\\.\' + $pv)
  'junction' = $jn; 'provider path' = "Microsoft.PowerShell.Core\FileSystem::$pv"
}
if ($pv -match '^([A-Za-z]):\\(.*)$') { $spell['UNC admin share'] = "\\localhost\$($Matches[1])`$\$($Matches[2])" }
# A letter no drive uses (a disconnected mapped drive fails Test-Path but still holds its letter).
$used = @([IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.Substring(0, 1) }) + @(Get-PSDrive -PSProvider FileSystem | ForEach-Object { $_.Name })
$letter = [char[]]'QRSTUVW' | Where-Object { $used -notcontains [string]$_ } | Select-Object -Last 1
if ($letter) { & subst "${letter}:" "$pv" | Out-Null; if (Test-Path -LiteralPath "${letter}:\Journal") { $spell['subst drive'] = "${letter}:\" } else { 'SKIP subst drive: subst failed'; $letter = $null } }
try {
  foreach ($k in $spell.Keys) {
    $r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -VaultOverride $spell[$k] -Protected $pv
    T "protected vault, Isolated, $k`: exit 2" ($r.Code -eq 2)
  }
  foreach ($k in 'subfolder', 'provider path') {
    $r = Invoke-Rig $rig 'nightly' '' -DryRun -VaultOverride $spell[$k] -Protected $pv
    T "protected vault, not Isolated, $k`: exit 2" ($r.Code -eq 2)
  }
  T 'protected vault: no agent, and no .claude-runs (nothing written) by any spelling' (-not (Test-Path $rig.Calls) -and -not (Test-Path -LiteralPath "$pv\.claude-runs"))
} finally {
  if ($letter) { & subst "${letter}:" /D | Out-Null }
  cmd /c rmdir "$jn" | Out-Null
}
$storm = "${pv}storm"
New-Item -ItemType Directory -Force -Path $storm | Out-Null
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -VaultOverride $storm -Protected $pv
T 'a sibling whose name starts with the protected name is not refused' ($r.Code -eq 0)

# The vault settings.json names is protected too, with no list set anywhere. The real runner reads it from
# the profile it runs under (the rig's home). A run in that vault itself stays allowed unless Isolated.
$rig = New-Rig 'prot-settings' -NoGit
$cv = $rig.Vault
New-Item -ItemType Directory -Force -Path "$cv\Journal", "$($rig.Home)\.claude" | Out-Null
[IO.File]::WriteAllText("$($rig.Home)\.claude\settings.json", (ConvertTo-Json @{ env = @{ MERIDIAN_MEM_VAULT_PATH = $cv } }), (New-Object Text.UTF8Encoding($false)))
$r = Invoke-Rig $rig 'nightly' '' -DryRun
T 'settings.json names the vault, not Isolated: the scheduled run still goes (DryRun exit 0)' ($r.Code -eq 0 -and $r.Log -match 'DRYRUN')
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated
T 'settings.json names the vault, Isolated: settings.json is not read, so it does not refuse' ($r.Code -eq 0 -and $r.Log -match 'DRYRUN')
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -Protected $cv
T 'settings.json names the vault, Isolated, and the env list names it too: exit 2' ($r.Code -eq 2)
$r = Invoke-Rig $rig 'nightly' '' -DryRun -VaultOverride "$cv\Journal"
T 'settings.json names the vault, a subfolder of it: exit 2' ($r.Code -eq 2)
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -Protected $cv -VaultOverride ($cv.ToUpperInvariant() + '\')
T 'settings.json names the vault, Isolated, the env list too, other case and a trailing slash: exit 2' ($r.Code -eq 2)
T 'settings.json names the vault: no agent was run by the refused runs' (-not (Test-Path $rig.Calls))
$rig = New-Rig 'prot-none' -NoGit
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated
T 'a protected list that names some other vault: an Isolated run on a scratch vault goes (no vault is hard-coded)' ($r.Code -eq 0)
# An isolated run reads no settings.json, so with no list in the env it has nothing to refuse with: it stops. (The
# User-scope env counts as a list; on a machine that sets it the case cannot be built.) Only the User scope is asked: the
# test process's own list is the sandbox stand-in (common.ps1), which -NoProtectedList clears for the child.
if (-not (@('MERIDIAN_MEM_PROTECTED_VAULTS', 'BRAIN_PROTECTED_VAULTS', 'MERIDIAN_MEM_VAULT_PATH', 'OBSIDIAN_VAULT_PATH') | Where-Object { Get-UserScopeEnv $_ })) {
  $r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -NoProtectedList
  T 'fail closed: no protected list anywhere: exit 2, no agent, the log says what to set' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and $r.Log -match 'no protected vault is named' -and $r.Log.Contains('MERIDIAN_MEM_PROTECTED_VAULTS'))
} else { 'SKIP fail closed: this machine names a protected vault in the User-scope env' }

# USERPROFILE is the rig's home (no settings.json), but the known-folder profile is the real one and a rig
# cannot move it. MERIDIAN_MEM_EXTRA_PROFILES stands in for it here: its settings.json names the vault, so the
# runner must refuse as it would with the real profile.
$rig = New-Rig 'prot-known' -NoGit
$cv = $rig.Vault
New-Item -ItemType Directory -Force -Path "$cv\Journal", (Join-Path $rig.Root 'known\.claude') | Out-Null
[IO.File]::WriteAllText((Join-Path $rig.Root 'known\.claude\settings.json'), (ConvertTo-Json @{ env = @{ MERIDIAN_MEM_VAULT_PATH = $cv } }), (New-Object Text.UTF8Encoding($false)))
$kn = Join-Path $rig.Root 'known'
T 'setup: the rig home has no settings.json' (-not (Test-Path "$($rig.Home)\.claude\settings.json"))
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated
T 'no profile names that vault: Isolated on it goes (baseline for the cases below)' ($r.Code -eq 0)
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -ExtraProfiles $kn
T 'known-folder settings.json names the vault, Isolated: not read, so it does not refuse' ($r.Code -eq 0)
$r = Invoke-Rig $rig 'nightly' '' -DryRun -ExtraProfiles $kn
T 'known-folder settings.json names the vault, not Isolated: the scheduled run still goes' ($r.Code -eq 0 -and $r.Log -match 'DRYRUN')
$r = Invoke-Rig $rig 'nightly' '' -DryRun -ExtraProfiles $kn -VaultOverride "$cv\Journal"
T 'known-folder settings.json names the vault, a subfolder of it: exit 2' ($r.Code -eq 2)
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated -ExtraProfiles $kn -Protected $cv -VaultOverride ($cv.ToUpperInvariant() + '')
T 'known-folder settings.json and the env list name the vault, Isolated, other case and a trailing slash: exit 2' ($r.Code -eq 2)
T 'no agent was run by the refused runs' (-not (Test-Path $rig.Calls))

# Waiting on you: the runner applies the inbox's waiting:/done: lines by code, under the pass lock
# and before the agent prompt, for the nightly and the morning. The rig's plugin root is this repo, so the
# real agent_next.py runs against the sandbox vault.
$Repo = Split-Path -Parent $Win
function New-WaitingRig([string]$Name) {
  $rig = New-Rig $Name -NoGit
  [IO.File]::WriteAllText("$($rig.Home)\.claude\plugins\installed_plugins.json", (ConvertTo-Json -Depth 6 @{ plugins = @{ 'second-brain@second-brain' = @(@{ installPath = $Repo }) } }))
  New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Sources\inbox", "$($rig.Vault)\Tasks\Human", "$($rig.Vault)\Projects" | Out-Null
  [IO.File]::WriteAllText("$($rig.Vault)\Projects\Alpha.md", "---`ntype: project`nstatus: active`n---`n`nAlpha.`n")
  [IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\$today - s.md", "---`ntype: inbox`ndate: $today`n---`n`n- **[[Alpha]]**: the domain lapses soon. (stated)`n  waiting: `"Renew the alpha domain at the registrar`"`n  reason: blocked`n")
  $rig
}
foreach ($m in 'nightly', 'morning') {
  $rig = New-WaitingRig "waiting-$m"
  $r = Invoke-Rig $rig $m "Journal\$today.md;log.md>>## [$today] $m | x" -Isolated
  $wi = $r.Log.IndexOf('WAITING rc=0'); $li = $r.Log.IndexOf('launching agent')
  T "${m}: waiting apply runs before the agent prompt" ($r.Code -eq 0 -and $wi -ge 0 -and $li -gt $wi)
  T "${m}: it created the item from the inbox's waiting: line" ($r.Log -match 'waiting: created 1' -and @(Get-ChildItem -LiteralPath "$($rig.Vault)\Tasks\Human" -Filter '*.md').Count -eq 1)
}
$rig = New-WaitingRig 'waiting-weekly'
$r = Invoke-Rig $rig 'weekly' '' -DryRun -Isolated
T 'weekly: waiting apply does not run' ($r.Log -notmatch 'WAITING')
$rig = New-WaitingRig 'waiting-dry'
$r = Invoke-Rig $rig 'nightly' '' -DryRun -Isolated
T 'DryRun: waiting apply runs as a dry run and writes nothing' ($r.Log -match 'WAITING rc=0' -and $r.Log -match 'dry run: nothing written' -and @(Get-ChildItem -LiteralPath "$($rig.Vault)\Tasks\Human" -Filter '*.md').Count -eq 0)
T 'DryRun nightly: the log shows the waiting call with the layout folders' ($r.Log -match '(?m)^WAITING call .*--inbox Sources/inbox --human-dir Tasks/Human --archive-dir Tasks/Archive --log log\.md')

# End to end with the real fold_check (the rig's plugin root is this repo). A git vault, so the pass
# has a pre-pass commit to compare with.
function New-FoldRig([string]$Name) {
  $rig = New-Rig $Name
  [IO.File]::WriteAllText("$($rig.Home)\.claude\plugins\installed_plugins.json", (ConvertTo-Json -Depth 6 @{ plugins = @{ 'second-brain@second-brain' = @(@{ installPath = $Repo }) } }))
  New-Item -ItemType Directory -Force -Path "$($rig.Vault)\Sources\inbox", "$($rig.Vault)\Knowledge" | Out-Null
  $rig
}
$utf8 = New-Object Text.UTF8Encoding($false)
$cafe = "Caf$([char]0xE9)"
$personNote = "---`ntype: person`ndate: 2026-11-20`ntags: [person]`nai-first: true`nrole: `"pump technician`"`n---`n`n## For future agent`n`nA person.`n"
# A pending ingest extract under .claude-runs/ingest/ survives a nightly untouched, even
# when the agent lists its path as absorbed.
$rig = New-FoldRig 'fold-claude-runs'
$pend = "$($rig.Vault)\.claude-runs\ingest\d\extracts\a.md"
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $pend) | Out-Null
[IO.File]::WriteAllText($pend, "---`ntype: extract`n---`npending ingest extract`n", $utf8)
$sha = (Get-FileHash -LiteralPath $pend -Algorithm SHA256).Hash
$r = Invoke-Rig $rig 'nightly' "log.md>>## [$today] nightly | absorbed 0, updated 0, unresolved 0" -Isolated -AgentOutput "RESULT-BEGIN`nABSORBED ../../.claude-runs/ingest/d/extracts/a.md | Projects/X | skipped none`nRESULT-END"
T 'a pending .claude-runs/ingest file listed as absorbed is refused' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and $r.Log -match 'INBOX keep\s+\.\./\.\./\.claude-runs/ingest/d/extracts/a\.md \(not an inbox file name\)')
T 'that file''s sha256 is unchanged after the nightly ' ((Test-Path -LiteralPath $pend) -and (Get-FileHash -LiteralPath $pend -Algorithm SHA256).Hash -eq $sha)
T 'no ingest line for it' (-not ([IO.File]::ReadAllText("$($rig.Vault)\log.md", $utf8) -match 'ingest'))
# A typed note whose identity field (person date:, immutable) differs from the pre-pass commit: one foldcheck
# line, read as UTF-8 (the note's name is not ASCII); the pass is still OK.
$rig = New-FoldRig 'fold-identity'
[IO.File]::WriteAllText("$($rig.Vault)\Knowledge\$cafe.md", $personNote, $utf8)
& git -C $rig.Vault add -A; & git -C $rig.Vault commit -q -m person
$env:FAKE_EDIT = "Knowledge\$cafe.md::date: 2026-11-20::date: 2026-11-01;;Knowledge\$cafe.md::pump technician::lead technician"
$r = Invoke-Rig $rig 'nightly' "log.md>>## [$today] nightly | absorbed 0, updated 1, unresolved 0" -Isolated -AgentOutput "RESULT-BEGIN`nRESULT-END"
Remove-Item Env:\FAKE_EDIT
$lm = [IO.File]::ReadAllText("$($rig.Vault)\log.md", $utf8)
$fcl = @($lm -split "`n" | Where-Object { $_ -match '\] foldcheck \|' })
T 'an identity change gives one foldcheck line naming the note and the field' ($fcl.Count -eq 1 -and $fcl[0] -eq "## [$today] foldcheck | [[Knowledge/$cafe]] | date")
T 'the pass result does not change (exit 0, OK)' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and $r.Log -match 'FOLDCHECK since [0-9a-f]{7}: 1 finding')
# (Compared through git, not by reading git show's text, which the console's code page would garble.)
& git -C $rig.Vault diff --quiet HEAD -- log.md
T 'the foldcheck line is committed with the pass' ($LASTEXITCODE -eq 0 -and ((& git -C $rig.Vault ls-files -- log.md) -eq 'log.md'))
# The full RESULT line end to end: an absorbed extract is deleted and gets its ingest line.
$rig = New-FoldRig 'fold-extract'
$exn = 'extract-2026-12-01-ab12cd34-s1-p1.md'
[IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\$exn", "---`ntype: extract`nsource: brain-capture`ndate: 2026-12-01`n---`n`n- **[[X]]**: flow 55. (stated)`n  from: ^t3-^t4`n", $utf8)
$r = Invoke-Rig $rig 'nightly' "log.md>>## [$today] nightly | absorbed 1, updated 2, unresolved 0" -Isolated -AgentOutput "RESULT-BEGIN`nABSORBED $exn | Projects/X; Knowledge/Y | skipped present=2`nRESULT-END"
$lm = [IO.File]::ReadAllText("$($rig.Vault)\log.md", $utf8)
T 'the absorbed extract is gone and the pass is OK' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and -not (Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\$exn") -and -not (Test-Path -LiteralPath "$($rig.Vault)\Sources\Sessions"))
T 'its ingest line names [[X]], [[Y]] and present=2' ($lm.Contains("## [$today] ingest | $exn | updated [[X]], [[Y]] | skipped present=2"))
# The marker appears mid-run (the fake agent writes it): no ingest line, no foldcheck line, both refused.
$rig = New-FoldRig 'fold-marker'
[IO.File]::WriteAllText("$($rig.Vault)\Knowledge\Ana.md", $personNote, $utf8)
[IO.File]::WriteAllText("$($rig.Vault)\Sources\inbox\$exn", "---`ntype: extract`nsource: brain-capture`ndate: 2026-12-01`n---`n`nx`n", $utf8)
& git -C $rig.Vault add -A; & git -C $rig.Vault commit -q -m base
$env:FAKE_EDIT = "Knowledge\Ana.md::date: 2026-11-20::date: 2026-11-01"
$r = Invoke-Rig $rig 'nightly' "log.md>>## [$today] nightly | m;.git\meridian-e124-apply.json" -Isolated -AgentOutput "RESULT-BEGIN`nABSORBED $exn | Projects/X | skipped none`nRESULT-END"
Remove-Item Env:\FAKE_EDIT
$lm = [IO.File]::ReadAllText("$($rig.Vault)\log.md", $utf8)
T 'marker mid-run, fold: the extract stays, no ingest or foldcheck line, both refused in the log' ((Test-Path -LiteralPath "$($rig.Vault)\Sources\inbox\$exn") -and $lm -notmatch 'ingest' -and $lm -notmatch 'foldcheck' -and
  $r.Log -match 'INBOX move refused' -and $r.Log -match 'FOLDCHECK refused')


# ---- -Isolated reads nothing under ~\.claude, so a benchmark's token count is its own ----
# The rig's home below has NO .claude folder at all: no plugin registry, no config.json, no settings.json and no
# credentials. An -Isolated run must still work from what it is handed (-Vault, the plugin root, the env), must
# create nothing under ~\.claude, and must leave its usage in the run folder. The same files, poisoned, must
# change nothing: a read of any of them would show.
function New-BareRig([string]$Name) {
  $rig = New-Rig $Name
  $c = Join-Path $rig.Home '.claude'
  if (-not $c.StartsWith($root)) { throw "refusing to remove $c" }
  Remove-Item -LiteralPath $c -Recurse -Force
  $rig
}
function Read-Usage([string]$VaultDir) {
  $f = Join-Path $VaultDir '.claude-runs\runs.jsonl'
  @(if (Test-Path -LiteralPath $f) { [IO.File]::ReadAllLines($f) | Where-Object { $_.Trim() } | ForEach-Object { ConvertFrom-Json -InputObject $_ } })
}
$planted = Join-Path $root 'planted-plugin'
New-Item -ItemType Directory -Force -Path "$planted\scripts" | Out-Null
[IO.File]::WriteAllText("$planted\scripts\vault_health.py", "# planted`n")
$explicit = Join-Path $root 'explicit-plugin'
New-Item -ItemType Directory -Force -Path $explicit | Out-Null

$rig = New-BareRig 'bare-iso'
$env:FAKE_JSON = '1'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -PluginRoot $explicit
Remove-Item Env:\FAKE_JSON
T 'bare profile: an Isolated pass runs with no ~\.claude at all (no credentials, registry, config or settings)' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and @(Get-Content $rig.Calls).Count -eq 1)
T 'bare profile: nothing is created under ~\.claude' (-not (Test-Path -LiteralPath "$($rig.Home)\.claude"))
T 'bare profile: the log names the explicit plugin root and says ~\.claude is not read' ($r.Log.Contains("ISOLATED plugin root $explicit") -and $r.Log -match 'are not read')
T 'bare profile: the log says the sign-in check is left to the agent' ($r.Log -match 'PREFLIGHT credentials not read')
$ul = @(Read-Usage $rig.Vault)
T 'usage: the Isolated pass writes one usage line into its run folder (.claude-runs\runs.jsonl)' ($ul.Count -eq 1)
T 'usage: the line holds the four token counts, the mode, the outcome and the seconds' ($ul.Count -eq 1 -and $ul[0].tokens_in -eq 1234 -and $ul[0].tokens_out -eq 56 -and $ul[0].cache_read -eq 7890 -and $ul[0].cache_creation_input_tokens -eq 11 -and $ul[0].session -eq 'scheduled-nightly' -and $ul[0].outcome -eq 'agent:OK' -and $null -ne $ul[0].secs)
T 'usage: the run folder is outside git, so the usage file is not a vault file' (-not ((& git -C $rig.Vault ls-files) -match '^\.claude-runs'))
# A second pass in the same vault appends: the inspection sums the lines.
$env:FAKE_JSON = '1'
$r2 = Invoke-Rig $rig 'morning' $art -Isolated -PluginRoot $explicit
Remove-Item Env:\FAKE_JSON
$ul2 = @(Read-Usage $rig.Vault)
T 'usage: a second pass appends a line (two lines, in order, the sums add up)' ($r2.Code -eq 0 -and $ul2.Count -eq 2 -and $ul2[1].session -eq 'scheduled-morning' -and (($ul2 | Measure-Object tokens_in -Sum).Sum) -eq 2468)
# A pass that gave no usage (plain text from the CLI) leaves a line with no token fields, so a sum can tell it from zero.
$rigP = New-BareRig 'bare-nousage'
$r = Invoke-Rig $rigP 'morning' $art -Isolated -PluginRoot $explicit
$up = @(Read-Usage $rigP.Vault)
T 'usage: a pass with no usage in the CLI output leaves a line without token fields (not a zero)' ($r.Code -eq 0 -and $up.Count -eq 1 -and $null -eq $up[0].tokens_in -and $up[0].outcome -eq 'agent:OK')
# A failed pass is logged too, with whatever usage it had: the tokens were spent.
$rigF = New-BareRig 'bare-failed'
$env:FAKE_JSON = '1'
$r = Invoke-Rig $rigF 'morning' '' -Isolated -PluginRoot $explicit
Remove-Item Env:\FAKE_JSON
$uf = @(Read-Usage $rigF.Vault)
T 'usage: a NOARTIFACT pass still logs its usage' ($r.Code -eq 1 -and $uf.Count -eq 1 -and $uf[0].outcome -eq 'agent:NOARTIFACT' -and $uf[0].tokens_out -eq 56)

# The files an Isolated run used to read, present and poisoned. Each would change the run if it were read.
$rig = New-BareRig 'bare-poison'
$cl = Join-Path $rig.Home '.claude'
New-Item -ItemType Directory -Force -Path "$cl\plugins", "$cl\meridian-memory", "$cl\second-brain" | Out-Null
$o = Join-Path $rig.Root 'origin.git'; & git init -q --bare $o; & git -C $rig.Vault remote add origin $o
[IO.File]::WriteAllText("$cl\meridian-memory\config.json", '{ "push": true }')
[IO.File]::WriteAllText("$cl\second-brain\config.json", '{ "push": true }')
[IO.File]::WriteAllText("$cl\plugins\installed_plugins.json", (ConvertTo-Json -Depth 6 @{ plugins = @{ 'meridian-memory@meridian-memory' = @(@{ installPath = $planted }) } }))
[IO.File]::WriteAllText("$cl\plugins\known_marketplaces.json", (ConvertTo-Json -Depth 6 @{ 'meridian-memory' = @{ source = @{ source = 'directory'; path = $planted } } }))
[IO.File]::WriteAllText("$cl\settings.json", (ConvertTo-Json @{ env = @{ MERIDIAN_MEM_VAULT_PATH = $rig.Vault } }), (New-Object Text.UTF8Encoding($false)))
[IO.File]::WriteAllText("$cl\.credentials.json", '{ "claudeAiOauth": { "accessToken": "", "refreshToken": "", "expiresAt": 0 } }')
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -PluginRoot $explicit
T 'poisoned ~\.claude: the pass still runs (empty access token, a settings.json naming this vault, push true: none was read)' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')
T 'poisoned ~\.claude: the plugin root is the explicit one, not the registry''s or the marketplace''s' ($r.Log.Contains("ISOLATED plugin root $explicit") -and -not $r.Log.Contains($planted))
T 'poisoned ~\.claude: push stays off and nothing reached the origin' ($r.Log.Contains('config push=off (isolated)') -and $r.Log -notmatch 'PUSH ' -and -not (& git -C $o rev-parse --verify --quiet HEAD))
# The same poison, not Isolated: the registry and the credentials ARE read, as before (stopped at the empty token).
$r = Invoke-Rig $rig 'nightly' $nightlyArt
T 'not Isolated is unchanged: the same poisoned credentials still stop it (SKIPPED, accessToken is empty)' ($r.Code -eq 1 -and $r.Log -match 'SKIPPED' -and $r.Log -match 'accessToken is empty')
# The source: the config.json read sits behind the Isolated switch.
T 'source: the config.json read is skipped under -Isolated' ([IO.File]::ReadAllText($Src) -match '\$RunnerConfig = if \(\$Isolated\) \{ \$null \} else \{')

# Fail closed: the plugin root is the one thing the runner cannot do without, and it is never guessed.
$rig = New-BareRig 'bare-noroot'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -NoPluginRoot
T 'fail closed: no plugin root (no -PluginRoot, no MERIDIAN_MEM_PLUGIN_ROOT): exit 2, no agent' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls))
T 'fail closed: the log names the missing plugin root and both ways to give it' ($r.Log -match 'no plugin root' -and $r.Log.Contains('-PluginRoot') -and $r.Log.Contains('MERIDIAN_MEM_PLUGIN_ROOT'))
T 'fail closed: it took no lock and left no current-run file' (Lock-Free $rig)
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -PluginRoot (Join-Path $root 'no such folder')
T 'fail closed: a plugin root that is not a folder: exit 2, no agent' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and $r.Log -match 'is not a folder')
$r = Invoke-Rig $rig 'nightly' $nightlyArt -DryRun -Isolated -NoPluginRoot
T 'fail closed: -DryRun needs the plugin root too (it runs the health and waiting steps)' ($r.Code -eq 2)
# The parameter wins over the env.
$other = Join-Path $root 'other-plugin'
New-Item -ItemType Directory -Force -Path $other | Out-Null
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -PluginRoot $other -PluginRootParam $explicit
T '-PluginRoot beats MERIDIAN_MEM_PLUGIN_ROOT' ($r.Code -eq 0 -and $r.Log.Contains("ISOLATED plugin root $explicit") -and -not $r.Log.Contains("plugin root $other"))
# Not Isolated, nothing given: the registry is still the source, the capture folder still takes the usage line.
$rig = New-Rig 'bare-notiso'
$r = Invoke-Rig $rig 'morning' $art
T 'not Isolated is unchanged: the rig''s registry and credentials are used and the pass is OK' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and $r.Log -notmatch 'ISOLATED plugin root' -and $r.Log -notmatch 'PREFLIGHT credentials not read')
T 'not Isolated is unchanged: the usage line goes to the capture folder, none to the run folder' (-not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs\runs.jsonl')) -and (Test-Path -LiteralPath (Join-Path $rig.Home '.claude\brain-capture\runs.jsonl')))

# ---- Isolated: no vault fallback, what the vault guard refuses, the folder-notes flag, the usage line ----
# An -Isolated run is told its vault. Without -Vault it must not take the one the env names.
$rig = New-Rig 'iso-no-vault'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -NoVaultArg
T '-Isolated with no -Vault (the env names a vault): exit 2, no agent' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls))
T 'the message names -Vault and says the env is not used' ($r.Err -match '-Vault' -and $r.Err -match 'MERIDIAN_MEM_VAULT_PATH' -and $r.Err -match 'refused')
T 'nothing was written in the env''s vault (no run folder, no log)' (-not (Test-Path -LiteralPath (Join-Path $rig.Vault '.claude-runs')))
$r = Invoke-Rig $rig 'morning' $art -NoVaultArg
T 'not Isolated, no -Vault: the env''s vault is still the default (unchanged)' ($r.Code -eq 0 -and $r.Log -match '\sOK\s')

# The guard refuses a folder that holds a protected vault, a relative path that lands on one, and a drive root.
$rig = New-Rig 'iso-guard'
$holder = Join-Path $rig.Root 'holder'
$held = Join-Path $holder 'inner vault'
New-Item -ItemType Directory -Force -Path $held | Out-Null
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -Protected $held -VaultOverride $holder
T '-Isolated, -Vault is a folder that holds the protected vault: exit 2, no agent, nothing written there' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and -not (Test-Path -LiteralPath (Join-Path $holder '.claude-runs')))
T 'the message says it holds a protected vault' ($r.Err -match 'holds a protected vault')
$r = Invoke-Rig $rig 'morning' $art -Protected $held -VaultOverride $holder
T 'not Isolated: the same folder is refused too' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and -not (Test-Path -LiteralPath (Join-Path $holder '.claude-runs')))
$r = Invoke-Rig $rig 'morning' $art -Protected $held -VaultOverride $held
T 'not Isolated: the protected vault itself is still allowed (the scheduled tasks pass it)' ($r.Code -eq 0)
$rig = New-Rig 'iso-guard-b'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -Protected $rig.Vault -VaultOverride 'vault' -WorkDir $rig.Root
T 'a relative -Vault that lands on the protected vault is refused' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls))
$hold2 = Join-Path $rig.Root 'wide'; $in2 = Join-Path $hold2 'v'; New-Item -ItemType Directory -Force -Path $in2 | Out-Null
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -Protected $in2 -VaultOverride '..\wide' -WorkDir $in2
T 'a relative -Vault (..\wide) that is the parent of the protected vault is refused' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and -not (Test-Path -LiteralPath (Join-Path $hold2 '.claude-runs')))
# A drive root, through a subst drive that points into the rig, so the real C:\ is never the target.
$letter = ('Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z') | Where-Object { -not (Test-Path -LiteralPath "${_}:\") } | Select-Object -First 1
if ($letter) {
  $drv = Join-Path $root 'iso-drive'; New-Item -ItemType Directory -Force -Path $drv | Out-Null
  & subst "${letter}:" $drv | Out-Null
  try {
    $rig = New-Rig 'iso-guard-c'
    $r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -VaultOverride "${letter}:\"
    T '-Isolated, -Vault is a drive root: exit 2, no agent, no run folder at the root' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and -not (Test-Path -LiteralPath (Join-Path $drv '.claude-runs')))
    T 'the message says it is a drive or share root' ($r.Err -match 'drive or share root')
    $r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -VaultOverride '\' -WorkDir "${letter}:\"
    T '-Vault ''\'' (the current drive''s root) is refused the same way' ($r.Code -eq 2 -and -not (Test-Path $rig.Calls) -and -not (Test-Path -LiteralPath (Join-Path $drv '.claude-runs')))
    $r = Invoke-Rig $rig 'morning' $art -VaultOverride "${letter}:\"
    T 'not Isolated: a drive root is refused too' ($r.Code -eq 2 -and -not (Test-Path -LiteralPath (Join-Path $drv '.claude-runs')))
  } finally { & subst "${letter}:" /d | Out-Null }
} else { 'SKIP drive root: no free drive letter for a subst drive' }

# The nightly's folder-notes step tells the script it is isolated, and only then.
$rig = New-BareRig 'iso-flag'
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Isolated -PluginRoot $explicit
T 'an Isolated nightly calls folder_notes.py with --isolated (the probe then opens nothing under ~\.claude)' ($r.Log -match '(?m)^FOLDER-NOTES call: .*--isolated')
$rig = New-Rig 'iso-flag-b'
$r = Invoke-Rig $rig 'nightly' $nightlyArt
T 'a nightly that is not Isolated calls it without the flag' ($r.Log -match '(?m)^FOLDER-NOTES call: ' -and $r.Log -notmatch '(?m)^FOLDER-NOTES call: .*--isolated')

# ---- A program planted in the vault ----
# The pass runs claude with the vault as its current folder, and the agent can write files there. A claude.cmd of an
# older npm package starts plain `node`, which cmd.exe looks for in the current folder first. The variable that turns
# that off is cleared here: a pass started through WMI does not have it, a test run from Claude Code does.
$rig = New-Rig 'planted node'
$ran = Join-Path $rig.Root 'planted-ran.txt'; $reached = Join-Path $rig.Root 'shim-reached.txt'
foreach ($n in 'node.cmd', 'git.cmd', 'uv.cmd', 'python.cmd', 'claude.cmd') { [IO.File]::WriteAllText((Join-Path $rig.Vault $n), "@echo $n>>`"$ran`"`r`n") }
$shim = Join-Path $rig.Root 'claude.cmd'
[IO.File]::WriteAllText($shim, "@echo off`r`necho x>>`"$reached`"`r`ncall node --version >nul 2>&1`r`ncall `"$PSScriptRoot\fake-agent.cmd`" %*`r`n")
$keepNoCwd = $env:NoDefaultCurrentDirectoryInExePath; $env:NoDefaultCurrentDirectoryInExePath = $null
$r = Invoke-Rig $rig 'nightly' $nightlyArt -Claude $shim -WorkDir $rig.Vault
$env:NoDefaultCurrentDirectoryInExePath = $keepNoCwd
T 'planted: the pass ran claude through the shim and ended OK' ($r.Code -eq 0 -and (Test-Path -LiteralPath $reached) -and $r.Log -match '\sOK\s')
T 'planted: no node, git, uv, python or claude file in the vault was run' (-not (Test-Path -LiteralPath $ran))

# ---- The sign-in under CLAUDE_CONFIG_DIR ----
# Claude Code keeps .credentials.json in that folder when it is set, and the preflight must read it there only.
$rig = New-Rig 'moved sign-in'
$moved = Join-Path $rig.Root 'moved profile'
New-Item -ItemType Directory -Force -Path "$moved\plugins" | Out-Null
Copy-Item "$($rig.Home)\.claude\plugins\installed_plugins.json" "$moved\plugins"
$r = Invoke-Rig $rig 'morning' $art -ConfigDir $moved
T 'CLAUDE_CONFIG_DIR: a sign-in in %USERPROFILE%\.claude only does not count' ($r.Code -eq 1 -and $r.Log -match 'SKIPPED' -and $r.Log.Contains("credentials file not found at $moved\.credentials.json") -and -not (Test-Path -LiteralPath $rig.Calls))
Move-Item "$($rig.Home)\.claude\.credentials.json" $moved
$r = Invoke-Rig $rig 'morning' $art -ConfigDir $moved
T 'CLAUDE_CONFIG_DIR: the sign-in in that folder is read and the pass runs' ($r.Code -eq 0 -and $r.Log -match '\sOK\s' -and @(Get-Content $rig.Calls).Count -eq 1)
$r = Invoke-Rig $rig 'weekly'
T 'CLAUDE_CONFIG_DIR unset: the sign-in is looked for in %USERPROFILE%\.claude' ($r.Code -eq 1 -and $r.Log.Contains("credentials file not found at $($rig.Home)\.claude\.credentials.json"))

# The usage line is written where it is told, and the process env is not touched to say so.
$ud = Join-Path $root 'iso-usage'; $rd = Join-Path $ud '.claude-runs'; New-Item -ItemType Directory -Force -Path $rd | Out-Null
$capBefore = $env:MERIDIAN_MEM_CAPTURE_HOME
try { Write-RunLog 'scheduled-x' 'scheduled-agent' 'agent:OK' 1.5 0 $null -RunsDir $rd } catch { "FAIL usage line: $_" }
T 'Write-RunLog -RunsDir writes runs.jsonl in that folder' (@(Read-Usage $ud).Count -eq 1)
T 'the capture-home setting of the process is not changed by it' ($env:MERIDIAN_MEM_CAPTURE_HOME -eq $capBefore)
$src = [IO.File]::ReadAllText($Src)
T 'run-agent.ps1 no longer sets MERIDIAN_MEM_CAPTURE_HOME' ($src -notmatch "Set-MeridianEnv 'MERIDIAN_MEM_CAPTURE_HOME'")

Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($fail) { "FAILED: $fail"; exit 1 } else { "all passed" }
