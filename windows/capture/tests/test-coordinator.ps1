. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
# Acme's text must never reach the summariser as the user's words: worker sessions are skipped
# whole, and the coordinator (the user's own chat with Acme) is captured with Acme's turns stripped.
# By the user's session rules (session-exclude-patterns.txt; the fixture is an invented example).
$sb = New-Sandbox
New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null
Copy-Item (Join-Path $Fixtures 'session-exclude-patterns.txt') (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'session-exclude-patterns.txt')
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[X]]**: a fact. (stated)`n  answers: q?`n  atoms: a", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
$sid = 'bbbbbbbb-1111-2222-3333-444444444444'
function U([string]$text) { ConvertTo-Json -Compress -InputObject @{ type = 'user'; entrypoint = 'cli'; sessionId = $sid; message = @{ role = 'user'; content = $text } } }
function Write-Session([string]$Name, [string[]]$Lines) {
  $p = Join-Path $proj "$Name.jsonl"
  [IO.File]::WriteAllText($p, (($Lines -join "`n") + "`n"), $Utf8)
  $p
}
$real = 'we decided the nightly runs at 03:30', 'ok ship it', 'and log it'

# 1. Injected turns inside an ordinary session are stripped, the user's own turns kept.
$lines = @(U '[acme] 2 new messages waiting', U '[acme] 1 new message', U 'Acme task card: build the parser', U '[acme job 12] Tidy the release notes.') + @($real | ForEach-Object { U $_ })
$s = ConvertTo-Span $lines
T 'Acme notice turns are not USER text' (-not $s.Text.Contains('new message'))
T 'worker brief turns are not USER text' (-not $s.Text.Contains('task card') -and -not $s.Text.Contains('acme job'))
T 'only the three real turns are counted' ($s.UserCount -eq 3)
T 'the real turns survive' ($s.Text.Contains('nightly runs at 03:30'))
T 'a line that merely starts "[acme]" is kept' ((ConvertTo-Span @(U '[acme] notes on the lock fix')).UserCount -eq 1)

# 2. A worker: first real user turn is the Acme brief (no agent-setting line at all).
$p = Write-Session 'w1' (@('{"type":"mode","mode":"normal"}', (U '<system-reminder>ctx</system-reminder>'), (U 'Acme task card: build the parser and report back.')) + @($real | ForEach-Object { U $_ }))
T 'Get-SessionRule: brief-led session is excluded' ((Get-SessionRule $p) -eq 'excluded')
T 'worker session is skipped, nothing sent to the model' ((Invoke-Capture $p 'test') -eq 'skipped:session-rule' -and -not (Test-Path (Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')))
T 'worker skip advances the ledger to the end' ((Get-Ledger 'w1').offset -eq (Get-Item $p).Length)
T 'worker skip is in the run log' ((ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1])).outcome -eq 'skipped:session-rule')

# 3. Agent-setting marks worker roles and the coordinator, even without a brief. A worker is
# skipped whole; the coordinator is the user's own chat with Acme and is captured.
foreach ($c in @(@('reviewer', 'excluded', 'skipped:session-rule'), @('coordinator', 'kept', 'written'))) {
  $p = Write-Session "a-$($c[0])" (@(('{"type":"agent-setting","agentSetting":"acme-orchestrator:' + $c[0] + '"}')) + @($real | ForEach-Object { U $_ }))
  T "agent-setting acme-orchestrator:$($c[0]) is $($c[1])" ((Get-SessionRule $p) -eq $c[1])
  T "acme-orchestrator:$($c[0]) session is $($c[2])" ((Invoke-Capture $p 'test') -eq $c[2])
}

# 4. The user's own sessions are unaffected.
$p = Write-Session 'own' @($real | ForEach-Object { U $_ })
T 'an ordinary session has no Acme role' ($null -eq (Get-SessionRule $p))
T 'an ordinary session is still captured' ((Invoke-Capture $p 'test') -eq 'written')
$p = Write-Session 'own2' (@((U 'start on the lock tests, you have 3 files'), (U 'Acme task card: quoted later')) + @($real | ForEach-Object { U $_ }))
T 'an Acme phrase after the first real turn does not make the session a worker' ($null -eq (Get-SessionRule $p))
T 'a missing transcript has no role (no throw)' ($null -eq (Get-SessionRule (Join-Path $sb 'nope.jsonl')))

# 5. Fixture: a coordinator transcript mixing Acme's text with the user's own lines. Captured,
# and only the user's lines reach the summariser as USER.
function Get-UserLines { @(([IO.File]::ReadAllText((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin'), $Utf8) -split "`n") | Where-Object { $_.StartsWith('USER: ') }) }
$p = Join-Path $proj 'fm-fixture.jsonl'
Copy-Item (Join-Path $Fixtures 'session-coordinator.jsonl') $p
T 'fixture coordinator: it is kept' ((Get-SessionRule $p) -eq 'kept')
$s = ConvertTo-Span ([IO.File]::ReadAllLines($p, $Utf8))
T 'fixture coordinator: exactly the three human turns are counted' ($s.UserCount -eq 3)
T 'fixture coordinator: is captured' ((Invoke-Capture $p 'test') -eq 'written')
# What the model is given is the Episode section, through the extract.
T 'fixture coordinator: is extracted' ((Invoke-Extract $p 'test') -eq 'extracted')
$u = Get-UserLines
"  USER lines sent: " + ($u -join ' | ')
T 'fixture coordinator: USER lines are exactly the human ones' ($u.Count -eq 3 -and $u[0] -eq 'USER: HUMAN-1 set up the notes vault for the new project' -and $u[1] -eq 'USER: HUMAN-2 got' -and $u[2] -eq 'USER: HUMAN-3 agreed, go ahead')
$all = [IO.File]::ReadAllText((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin'), $Utf8)
T 'fixture coordinator: no Acme text, compact summary or tool output reaches the model' (-not ($all -match 'ACME-|new message|COMPACT-SUMMARY|task card|acme job'))
T 'fixture coordinator: the inbox note was written' (@(Get-ChildItem (Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\inbox') -Filter 'extract-*.md').Count -ge 1)

# 6. Fixture: an Acme worker transcript is skipped whole, nothing sent to the model.
$p = Join-Path $proj 'wk-fixture.jsonl'
Copy-Item (Join-Path $Fixtures 'session-acme-worker.jsonl') $p
$calls = @(Get-Content (Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt')).Count
T 'fixture worker: role is worker' ((Get-SessionRule $p) -eq 'excluded')
T 'fixture worker: skipped:session-rule' ((Invoke-Capture $p 'test') -eq 'skipped:session-rule')
T 'fixture worker: the model was not called' (@(Get-Content (Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt')).Count -eq $calls)
T 'fixture worker: ledger at the end' ((Get-Ledger 'wk-fixture').offset -eq (Get-Item $p).Length)

# 6b. A session led by an Acme job prompt is excluded too.
$p = Write-Session 'w-job' (@((U '[acme job 12] Tidy the release notes.')) + @($real | ForEach-Object { U $_ }))
T 'a job prompt session is excluded' ((Get-SessionRule $p) -eq 'excluded')
T 'a job prompt session is skipped' ((Invoke-Capture $p 'test') -eq 'skipped:session-rule')

# 7. A notice as the first real turn (no agent-setting) is not a worker brief: captured, notice stripped.
$p = Write-Session 'notice-first' (@((U '[acme] 2 new messages. Run `acme inbox`.')) + @($real | ForEach-Object { U $_ }))
T 'a notice-led session is not a worker' ($null -eq (Get-SessionRule $p))
T 'Remove-StrippedText keeps the human line around a notice' ((Remove-StrippedText "ok`n[acme] 1 new message, read it`nthen merge") -eq "ok`nthen merge")

Remove-Item -Recurse -Force $sb
Done
