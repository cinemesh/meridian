# A rule match that times out is retried, but not for ever.
#  R1: the 3rd timeout of one session records skipped:session-rule-timeout-gave-up, moves its ledger on,
#      and Find-Pending no longer returns it. Fewer than 3 keep the ledger. A capture that works resets the count.
#  R2: a timeout while stripping the Episode range ($epSpan) skips the whole capture, as $span does.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[X]]**: a fact. (stated)`n  answers: q?`n  atoms: a", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null
$rulesFile = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'session-exclude-patterns.txt'
$sid = 'eeeeeeee-1111-2222-3333-444444444444'
function U([string]$text) { ConvertTo-Json -Compress -InputObject @{ type = 'user'; entrypoint = 'cli'; sessionId = $sid; message = @{ role = 'user'; content = $text } } }
function Write-Session([string]$Name, [string[]]$Lines) {
  $p = Join-Path $proj "$Name.jsonl"
  [IO.File]::WriteAllText($p, (($Lines -join "`n") + "`n"), $Utf8)
  $p
}
function Last-Run { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1]) }
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path $f) { @(Get-Content $f).Count } else { 0 } }
function Pending($name) { @(Find-Pending -IdleHours 0 -Max 10 | ForEach-Object BaseName) -contains $name }
$real = @('we decided the nightly runs at 03:30', 'ok ship it', 'and log it') | ForEach-Object { U $_ }
$slow = 'a' + (' ' * 400) + 'c'
$rx = '^a\s*\s*\s*\s*\s*\s*\s*\s*\s*\s*b'
# strip: rules have no cost check, so a real file puts a slow one in place.
[IO.File]::WriteAllText($rulesFile, "strip:$rx`n", $Utf8)

# ---- R1: the third timeout gives up ----
$s = Write-Session 'slow' (@((U 'start on the lock tests'), (U $slow)) + $real)
$calls = Calls
# Age the last counted timeout, so the next one is 'at least 10 minutes later'.
function Age-Timeout($name, [int]$Minutes = 11) {
  $f = Get-LedgerPath $name; $j = ConvertFrom-Json -InputObject (Read-Text $f)
  $j.tmoAt = (Get-Date).AddMinutes(-$Minutes).ToString('o'); Write-Text $f (ConvertTo-Json -Compress -InputObject $j)
}
T 'R1: timeout 1 is skipped:session-rule-timeout' ((Invoke-Capture $s 'test') -eq 'skipped:session-rule-timeout')
T 'R1: timeout 1 keeps the ledger' ((Get-Ledger 'slow').offset -eq 0 -and (Get-Ledger 'slow').seen -eq 0)
T 'R1: timeout 1: still pending' (Pending 'slow')
# A burst: 3 more attempts within a minute of the first count for nothing.
$burst = @(1..3 | ForEach-Object { Invoke-Capture $s 'test' })
T 'R1 burst: attempts inside 10 minutes stay plain timeouts' (@($burst | Where-Object { $_ -ne 'skipped:session-rule-timeout' }).Count -eq 0)
T 'R1 burst: the count is still 1' ((Get-Ledger 'slow').tmo -eq 1)
Age-Timeout 'slow'
T 'R1: timeout 2 is skipped:session-rule-timeout' ((Invoke-Capture $s 'test') -eq 'skipped:session-rule-timeout')
T 'R1: timeout 2: still pending' (Pending 'slow')
Age-Timeout 'slow'
T 'R1: timeout 3 gives up' ((Invoke-Capture $s 'test') -eq 'skipped:session-rule-timeout-gave-up')
T 'R1: the run log says gave-up' ((Last-Run).outcome -eq 'skipped:session-rule-timeout-gave-up')
$len = (Get-Item $s).Length
T 'R1: the ledger moved to the end of the file' ((Get-Ledger 'slow').offset -eq $len -and (Get-Ledger 'slow').seen -eq $len)
T 'R1: Find-Pending no longer returns it' (-not (Pending 'slow'))
T 'R1: the model was never called' ((Calls) -eq $calls)
# New turns after the give-up are captured again (the rule is fixed).
[IO.File]::WriteAllText($rulesFile, '', $Utf8)
[IO.File]::AppendAllText($s, ((U 'one more thing') + "`n"), $Utf8)
T 'R1: after the give-up, new content is pending again' (Pending 'slow')

# ---- R1: two timeouts and then a success reset the count ----
[IO.File]::WriteAllText($rulesFile, "strip:$rx`n", $Utf8)
$s2 = Write-Session 'flaky' (@((U 'start on the lock tests'), (U $slow)) + $real)
$null = Invoke-Capture $s2 'test'; Age-Timeout 'flaky'; $null = Invoke-Capture $s2 'test'
[IO.File]::WriteAllText($rulesFile, '', $Utf8)
T 'R1: the rule fixed: captured' ((Invoke-Capture $s2 'test') -eq 'written')
[IO.File]::WriteAllText($rulesFile, "strip:$rx`n", $Utf8)
[IO.File]::AppendAllText($s2, ((U $slow) + "`n"), $Utf8)
T 'R1: a success reset the count: the next timeout is a plain timeout' ((Invoke-Capture $s2 'test') -eq 'skipped:session-rule-timeout')

# ---- a give-up is never silent: the health line counts and names it ----
$h = Get-CaptureHealthLine
T 'the health line reports the give-up' ($h -and $h -match 'given up' -and $h -match '1 session')
T '...names the session' ($h -match 'slow')
T '...and points at runs.jsonl' ($h -match 'runs\.jsonl')

# ---- R2: the Episode span times out ----
# Capture reads one span, from ep (the Episode mark); a timeout on it skips the capture.
[IO.File]::WriteAllText($rulesFile, '', $Utf8)
$s3 = Write-Session 'ep' (@((U 'start on the lock tests')) + $real)
# ep is past the start (an earlier section was written) and nothing is extracted yet.
$firstLen = ([Text.Encoding]::UTF8.GetByteCount(((U 'start on the lock tests') + "`n")))
Set-Ledger 'ep' $firstLen 0
[IO.File]::WriteAllText($rulesFile, "strip:$rx`n", $Utf8)
# The stub is what makes the test: the span from ep (the Episode span) times out.
$realSpan = ${function:ConvertTo-Span}
$script:spanCalls = 0
${function:ConvertTo-Span} = { param($Lines, $Rules) $script:spanCalls++; $x = & $realSpan $Lines $Rules; if ($script:spanCalls -eq 1) { $x.RuleTimeout = $true }; $x }
$epDir = Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\Episodes'
$before = if (Test-Path $epDir) { @(Get-ChildItem $epDir).Count } else { 0 }
$calls = Calls
$o = Invoke-Capture $s3 'test'
${function:ConvertTo-Span} = $realSpan
T 'R2: an epSpan timeout skips the capture' ($o -eq 'skipped:session-rule-timeout')
T 'R2: no model call' ((Calls) -eq $calls)
T 'R2: the ledger is not lifted to the end' ((Get-Ledger 'ep').ex -eq 0 -and (Get-Ledger 'ep').ep -eq $firstLen)
T 'R2: no Episode was written' ($(if (Test-Path $epDir) { @(Get-ChildItem $epDir).Count } else { 0 }) -eq $before)
Done
