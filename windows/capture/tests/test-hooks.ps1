. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG = Join-Path $sb 'spawn.log'
function Run-Hook([string]$Mode, [string]$Json) {
  $o = $Json | & powershell -NoProfile -ExecutionPolicy Bypass -File $script "-$Mode"
  @{ Out = @($o); Code = $LASTEXITCODE }
}
function Spawned { if (Test-Path $env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG) { [IO.File]::ReadAllText($env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG) } else { '' } }
$t = Join-Path $proj 'aaaaaaaa-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t
$json = ConvertTo-Json -Compress -InputObject @{ session_id = 'aaaaaaaa-1111-2222-3333-444444444444'; transcript_path = $t; cwd = 'C:\x'; hook_event_name = 'SessionEnd'; reason = 'other' }

$sw = [Diagnostics.Stopwatch]::StartNew()
$r = Run-Hook 'SessionEnd' $json
$sw.Stop()
T 'SessionEnd exits 0' ($r.Code -eq 0)
T 'SessionEnd prints nothing' (-not ($r.Out -join ''))
T 'SessionEnd returns fast (< 5 s incl. powershell start)' ($sw.Elapsed.TotalSeconds -lt 5)
$s = Spawned
T 'SessionEnd starts a worker for that transcript' ($s.Contains('-Worker "' + $t + '"') -and $s.Contains('-Trigger session-end'))
T 'the worker gets the vault path explicitly (quoted, space-safe)' ($s.Contains('-Vault "' + $env:MERIDIAN_MEM_VAULT_PATH + '"'))

Remove-Item $env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG
$env:MERIDIAN_MEM_CAPTURE_CHILD = '1'
$r = Run-Hook 'SessionEnd' $json
T 'inside the capture child, SessionEnd does nothing' ($r.Code -eq 0 -and -not (Spawned))
$r = Run-Hook 'SessionStart' '{}'
T 'inside the capture child, SessionStart does nothing' ($r.Code -eq 0 -and -not (Spawned) -and -not ($r.Out -join ''))
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_CHILD

$r = Run-Hook 'SessionEnd' 'not json at all'
T 'garbage input: exit 0, no worker' ($r.Code -eq 0 -and -not (Spawned))

$r = Run-Hook 'SessionStart' '{"source":"startup"}'
T 'SessionStart starts the sweep' ((Spawned).Contains('-Sweep'))
T 'SessionStart is silent when healthy' (-not ($r.Out -join ''))

$runs = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null
$old = ConvertTo-Json -Compress -InputObject ([ordered]@{ ts = (Get-Date).AddHours(-30).ToString('o'); session = 'x'; trigger = 't'; outcome = 'failed:timeout'; secs = 1; exit = -1 })
$new = ConvertTo-Json -Compress -InputObject ([ordered]@{ ts = (Get-Date).AddHours(-1).ToString('o'); session = 'y'; trigger = 't'; outcome = 'failed:claude-not-found'; secs = 0; exit = $null })
[IO.File]::WriteAllText($runs, "$old`n$new`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
$line = $r.Out -join "`n"
T 'one health line for a failure in the last 24 h' ($r.Out.Count -eq 1 -and $line.StartsWith('Meridian capture: 1 failure(s) since') -and $line.Contains('(claude-not-found)'))
$so = ConvertTo-Json -Compress -InputObject ([ordered]@{ ts = (Get-Date).AddHours(-1).ToString('o'); session = 'z'; trigger = 't'; outcome = 'failed:not-signed-in'; secs = 0; exit = 1 })
[IO.File]::WriteAllText($runs, "$so`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'signed out: the health line says Claude Code is not signed in' (($r.Out -join "`n") -match '^Meridian capture: 1 failure\(s\) since .*\(Claude Code is not signed in: run claude and sign in\)')
[IO.File]::WriteAllText($runs, "$old`n", $Utf8)
[IO.File]::WriteAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'pending.json'), '{"n":12,"ts":"2026-10-23T00:00:00"}', $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'health line when more than 10 sessions wait' (($r.Out -join '') -eq "Meridian capture: 12 sessions waiting for capture - see $runs")
Remove-Item (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'pending.json')

# The watchdog line. last-run.txt (the runner's status file, in the vault's .claude-runs) says
# when the last nightly was OK, and whether a run died (run-agent.ps1 appends a DIED line).
$runDir = Join-Path $env:MERIDIAN_MEM_VAULT_PATH '.claude-runs'
$lastRun = Join-Path $runDir 'last-run.txt'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
function Status-Line([datetime]$At, [string]$Mode, [string]$State, [string]$Detail = 'x') {
  ('{0}  {1,-7} {2,-9} exit={3}  {4}' -f $At.ToString('yyyy-MM-dd HH:mm:ss'), $Mode, $State, $(if ($State -eq 'OK') { 0 } else { 1 }), $Detail)
}
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: no last-run.txt at all: silent' (-not ($r.Out -join ''))
$ok31 = (Get-Date).AddHours(-31)
[IO.File]::WriteAllText($lastRun, ((Status-Line $ok31 'nightly' 'OK'), (Status-Line (Get-Date).AddHours(-2) 'morning' 'OK') -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: last OK nightly 31 h ago: one line says so' ($r.Out.Count -eq 1 -and ($r.Out -join '').StartsWith('Meridian: last OK nightly was 31 h ago') -and ($r.Out -join '').Contains($ok31.ToString('yyyy-MM-dd HH:mm')))
$ok2 = (Get-Date).AddHours(-2)
[IO.File]::WriteAllText($lastRun, ((Status-Line (Get-Date).AddHours(-40) 'nightly' 'TIMEOUT'), (Status-Line $ok2 'nightly' 'OK') -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: last OK nightly 2 h ago: silent' (-not ($r.Out -join ''))
[IO.File]::WriteAllText($lastRun, ((Status-Line (Get-Date).AddHours(-50) 'nightly' 'OK'), (Status-Line (Get-Date).AddHours(-3) 'nightly' 'TIMEOUT') -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: only failures since an old OK (over 30 h): the stale line' (($r.Out -join '').StartsWith('Meridian: last OK nightly was 50 h ago'))
$died = (Get-Date).AddHours(-4)
$diedLine = ('{0}  {1,-7} {2,-9} exit={3}  {4}' -f (Get-Date).AddHours(-1).ToString('yyyy-MM-dd HH:mm:ss'), 'nightly', 'DIED', '-', "started=$($died.AddMinutes(-20).ToString('o')) lastbeat=$($died.ToString('o'))")
[IO.File]::WriteAllText($lastRun, ((Status-Line (Get-Date).AddHours(-5) 'nightly' 'OK'), $diedLine -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: newest nightly line is DIED: "previous nightly died at <last heartbeat>"' ($r.Out.Count -eq 1 -and ($r.Out -join '') -eq "Meridian: previous nightly died at $($died.ToString('yyyy-MM-dd HH:mm')) - see $lastRun")
$diedNoBeat = ('{0}  {1,-7} {2,-9} exit={3}  {4}' -f (Get-Date).AddHours(-1).ToString('yyyy-MM-dd HH:mm:ss'), 'morning', 'DIED', '-', "started=$($died.ToString('o')) lastbeat=none")
[IO.File]::WriteAllText($lastRun, ((Status-Line (Get-Date).AddHours(-5) 'nightly' 'OK'), $diedNoBeat -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: DIED with no heartbeat falls back to the start time' (($r.Out -join '') -eq "Meridian: previous morning died at $($died.ToString('yyyy-MM-dd HH:mm')) - see $lastRun")
[IO.File]::WriteAllText($lastRun, ((Status-Line (Get-Date).AddHours(-5) 'nightly' 'OK'), $diedLine, (Status-Line (Get-Date).AddMinutes(-30) 'nightly' 'OK') -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: a later OK of that mode clears the DIED line' (-not ($r.Out -join ''))
[IO.File]::WriteAllText($lastRun, ((Status-Line $ok31 'nightly' 'OK'), $diedLine -join "`n") + "`n", $Utf8)
$r = Run-Hook 'SessionStart' '{}'
T 'watchdog: DIED and a stale nightly both apply: two lines, DIED first' ($r.Out.Count -eq 2 -and $r.Out[0].Contains('previous nightly died') -and $r.Out[1].StartsWith('Meridian: last OK nightly was'))
Remove-Item -LiteralPath $lastRun

# The detached modes, run directly: a worker and a sweep, with the fake claude.
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_SPAWN_LOG
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'; [IO.File]::WriteAllText($answer, "- **[[X]]**: y. (stated)`n  answers: z?`n  atoms: -", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
$vault = $env:MERIDIAN_MEM_VAULT_PATH; Remove-Item Env:\MERIDIAN_MEM_VAULT_PATH
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $t -Trigger session-end -Vault $vault
$day = Get-Date -Format 'yyyy-MM-dd'
# The worker writes the Episode, then the extract (one inbox file per piece).
T 'worker mode with -Vault writes the inbox file' (Test-Path -LiteralPath (Join-Path $vault "Sources\inbox\extract-$day-aaaaaaaa-s1-p1.md"))

foreach ($id in 'g1111111-0000-0000-0000-000000000000', 'g2222222-0000-0000-0000-000000000000') {
  $p = Join-Path $proj "$id.jsonl"
  [IO.File]::WriteAllText($p, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', $id), $Utf8)
  (Get-Item $p).LastWriteTime = (Get-Date).AddHours(-3)
}
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Sweep -Vault $vault
T 'sweep captures idle transcripts' ((Test-Path -LiteralPath (Join-Path $vault "Sources\inbox\extract-$day-g1111111-s1-p1.md")) -and (Test-Path -LiteralPath (Join-Path $vault "Sources\inbox\extract-$day-g2222222-s1-p1.md")))
$pj = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'pending.json'), $Utf8))
T 'sweep records how many are still waiting' ($pj.n -eq 0)

# Concurrent sweeps: the oldest pending session is held by another worker. The sweep passes it
# over (no skipped:locked run) and still captures three others, instead of stopping at the old 3.
$ids = 'h0000000', 'h1111111', 'h2222222', 'h3333333' | ForEach-Object { "$_-0000-0000-0000-000000000000" }
$h = 6
foreach ($id in $ids) {
  $p = Join-Path $proj "$id.jsonl"
  [IO.File]::WriteAllText($p, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', $id), $Utf8)
  (Get-Item $p).LastWriteTime = (Get-Date).AddHours(-$h); $h--
}
$held = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME "locks\$($ids[0]).lock"
New-Item -ItemType File -Force -Path $held | Out-Null
$before = @([IO.File]::ReadAllLines($runs, $Utf8)).Count
& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Sweep -Vault $vault
$new = @([IO.File]::ReadAllLines($runs, $Utf8) | Select-Object -Skip $before | ForEach-Object { ConvertFrom-Json -InputObject $_ })
T 'sweep passes over a session another worker holds' (-not ($new | Where-Object { $_.session -eq $ids[0] }))
T 'sweep still attempts three other sessions' (@($new | Where-Object { $_.trigger -eq 'catch-up' -and -not $_.step } | ForEach-Object { $_.session } | Select-Object -Unique).Count -eq 3 -and -not ($new | Where-Object { $_.outcome -eq 'skipped:locked' }))
T 'the held session is still waiting' (Test-Path -LiteralPath $held)
Remove-Item $held

Remove-Item -Recurse -Force $sb
Done
