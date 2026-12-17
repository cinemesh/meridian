. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
# Which sessions capture skips, and which may start a vault pass, is the user's own setting:
# <capture home>\session-exclude-patterns.txt. The plugin ships none, so with no file nothing is excluded.
# A file that exists but cannot be read, a rule outside the regex subset, or a match that times out
# fails closed. The fixture rules are an invented example: the sessions of a made-up orchestrator, Acme.
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[X]]**: a fact. (stated)`n  answers: q?`n  atoms: a", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null
$rulesFile = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'session-exclude-patterns.txt'
$example = [IO.File]::ReadAllText((Join-Path $Fixtures 'session-exclude-patterns.txt'), $Utf8)
function Set-Rules([string]$Text) {
  if (Test-Path -LiteralPath $rulesFile) { Remove-Item -LiteralPath $rulesFile -Recurse -Force }
  if ($Text) { [IO.File]::WriteAllText($rulesFile, $Text, $Utf8) }
}
$sid = 'eeeeeeee-1111-2222-3333-444444444444'
function U([string]$text) { ConvertTo-Json -Compress -InputObject @{ type = 'user'; entrypoint = 'cli'; sessionId = $sid; message = @{ role = 'user'; content = $text } } }
function A([string]$name) { ConvertTo-Json -Compress -InputObject @{ type = 'agent-setting'; agentSetting = $name; sessionId = $sid } }
function Write-Session([string]$Name, [string[]]$Lines) {
  $p = Join-Path $proj "$Name.jsonl"
  [IO.File]::WriteAllText($p, (($Lines -join "`n") + "`n"), $Utf8)
  $p
}
function Last-Run { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1]) }
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path $f) { @(Get-Content $f).Count } else { 0 } }
function Hook($h) { [pscustomobject]$h }
$real = @('we decided the nightly runs at 03:30', 'ok ship it', 'and log it') | ForEach-Object { U $_ }
$preamble = 'Acme task card: build the parser and report back.'
Remove-Item Env:\ACME_JOB_ID -ErrorAction SilentlyContinue

# ---- 1. No file: nothing excluded, stripped or barred ----
Set-Rules ''
$r = Get-SessionRules
T 'no file: the rules do not fail and hold nothing' (-not $r.Failed -and -not $r.Any)
$wk = Write-Session 'nf-worker' (@(A 'acme-orchestrator:worker-1') + $real)
$np = Write-Session 'nf-preamble' (@(U $preamble) + $real)
T 'no file: a worker agent setting decides nothing' ($null -eq (Get-SessionRule $wk))
T 'no file: the worker brief decides nothing' ($null -eq (Get-SessionRule $np))
T 'no file: the brief session is captured' ((Invoke-Capture $np 'test') -eq 'written')
T 'no file: a notice line is kept' ((Remove-StrippedText "ok`n[acme] 1 new message") -eq "ok`n[acme] 1 new message")
$env:ACME_JOB_ID = 'job_test'
T 'no file: the job variable bars nothing' (-not (Test-PassBarred (Hook @{ agent_type = 'acme-orchestrator:worker-1'; transcript_path = $wk })))
Remove-Item Env:\ACME_JOB_ID

# ---- 2. The example rules: a worker brief is excluded; a notice is stripped from a kept session ----
Set-Rules $example
$r = Get-SessionRules
T 'example: every rule is usable' (-not $r.Failed -and $r.First.Count -eq 2 -and $r.Agent.Count -eq 2 -and $r.Keep.Count -eq 1 -and $r.Strip.Count -eq 1 -and @($r.Env) -join ',' -eq 'ACME_JOB_ID')
$p = Write-Session 'preamble' (@((U '<system-reminder>ctx</system-reminder>'), (U $preamble)) + $real)
$calls = Calls
T 'example: the worker brief session is excluded' ((Get-SessionRule $p) -eq 'excluded')
T 'example: capture skips it as skipped:session-rule' ((Invoke-Capture $p 'test') -eq 'skipped:session-rule')
T 'example: the model was not called' ((Calls) -eq $calls)
T 'example: the ledger is at the end' ((Get-Ledger 'preamble').offset -eq (Get-Item $p).Length)
T 'example: the run log says skipped:session-rule' ((Last-Run).outcome -eq 'skipped:session-rule')
$k = Write-Session 'kept' (@((A 'acme-orchestrator:coordinator'), (U "HUMAN-A got`n[acme] 1 new message, read it")) + $real)
T 'example: the coordinator is kept' ((Get-SessionRule $k) -eq 'kept')
T 'example: the kept session is captured' ((Invoke-Capture $k 'test') -eq 'written')
# The model sees the Episode section, through the extract.
T 'example: the kept session is extracted' ((Invoke-Extract $k 'test') -eq 'extracted')
$sent = [IO.File]::ReadAllText((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin'), $Utf8)
T 'example: the strip rule took the notice line out of the kept turn' ($sent.Contains('USER: HUMAN-A got') -and -not $sent.Contains('new message'))

# ---- 3. The pass bar: agent_type from the hook input first, then the transcript, then env: ----
T 'hook agent_type matching agent: bars the pass' (Test-PassBarred (Hook @{ agent_type = 'acme-orchestrator:worker-1' }))
$env:ACME_JOB_ID = 'job_test'
T 'hook agent_type matching keep-agent: allows it, with the env: variable set' (-not (Test-PassBarred (Hook @{ agent_type = 'acme-orchestrator:coordinator' })))
T 'env: set, no transcript yet: barred' (Test-PassBarred (Hook @{ transcript_path = (Join-Path $proj 'not-yet.jsonl') }))
T 'env: set, a kept transcript: allowed' (-not (Test-PassBarred (Hook @{ transcript_path = $k })))
$own = Write-Session 'own' $real
T 'env: set, a transcript no rule decides: barred' (Test-PassBarred (Hook @{ transcript_path = $own }))
T 'env: set, keep-agent: wins over an excluded transcript in the hook input' (-not (Test-PassBarred (Hook @{ agent_type = 'acme-orchestrator:coordinator'; transcript_path = $p })))
Remove-Item Env:\ACME_JOB_ID
T 'env: unset, a transcript no rule decides: allowed' (-not (Test-PassBarred (Hook @{ transcript_path = $own })))
T 'env: unset, an excluded transcript: barred' (Test-PassBarred (Hook @{ transcript_path = $p }))

# ---- 4. A file that exists but cannot be read fails closed, and keeps the ledger ----
$u = Write-Session 'unreadable' $real
$fs = [IO.File]::Open($rulesFile, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
try {
  $r = Get-SessionRules
  T 'unreadable: the rules fail' ($r.Failed -and $r.Unreadable)
  T 'unreadable: an ordinary session is excluded' ((Get-SessionRule $u) -eq 'excluded')
  T 'unreadable: capture skips it as skipped:session-rules-unusable' ((Invoke-Capture $u 'test') -eq 'skipped:session-rules-unusable')
  T 'unreadable: the ledger did not move (captured once the file is fixed)' ((Get-Ledger 'unreadable').offset -eq 0)
  T 'unreadable: the run log has a warning' ([IO.File]::ReadAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8).Contains('cannot be read'))
  T 'unreadable: no pass starts' (Test-PassBarred (Hook @{ transcript_path = $own }))
  T 'unreadable: every user turn is dropped' ((Remove-StrippedText 'hello there') -eq '')
} finally { $fs.Close() }
T 'readable again: the same session is captured' ((Invoke-Capture $u 'test') -eq 'written')

# ---- 5. A rule outside the subset fails closed and is named in the run log ----
Set-Rules ($example + "first:(a+)+`$`n")
$r = Get-SessionRules
T 'invalid: the rules fail, the bad rule is named' ($r.Failed -and @($r.Invalid).Count -eq 1 -and @($r.Invalid)[0].Contains('(a+)+$'))
$v = Write-Session 'invalid' $real
T 'invalid: an ordinary session is excluded' ((Get-SessionRule $v) -eq 'excluded')
T 'invalid: capture skips it as skipped:session-rules-unusable' ((Invoke-Capture $v 'test') -eq 'skipped:session-rules-unusable')
T 'invalid: the run log names the rule' ([IO.File]::ReadAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8).Contains('(a+)+$'))
T 'invalid: no pass starts' (Test-PassBarred (Hook @{ agent_type = 'acme-orchestrator:coordinator' }))
foreach ($bad in '(?<=a)b', 'a*+', '\p{L}', '(?<n>a)', '(?>a)', 'x(?i)y', 'a{,3}') {
  T "invalid: $bad is outside the subset" ([bool](Get-SessionRuleProblem $bad))
}

# ---- 6. A match that times out (200 ms): the session is skipped for now, never lost ----
# first:, agent: and keep-agent: rules that could time out are refused by the cost check (section 9), so a
# slow one is put in place here directly; strip: rules have no cost check, so a real file is used for them.
$slow = 'a' + (' ' * 400) + 'c'
$rx = '^a\s*\s*\s*\s*\s*\s*\s*\s*\s*\s*b'
T 'a first: rule with ten unbounded repeats is refused' ([bool](Get-SessionRuleProblem "first:$rx"))
T 'the same as a strip: rule is allowed (capture times it out)' (-not (Get-SessionRuleProblem "strip:$rx"))
Set-Rules ''
$base = Get-SessionRules
$slowFirst = $base.Clone(); $slowFirst.First = @(New-SessionRegex $rx); $slowFirst.Any = $true
$slowKeep = $base.Clone(); $slowKeep.Keep = @(New-SessionRegex $rx); $slowKeep.Any = $true
$sl = Write-Session 'slow' (@(U $slow) + $real)
$sw = [Diagnostics.Stopwatch]::StartNew()
T 'timeout: a first: match that times out decides timeout, not excluded' ((Get-SessionRule $sl $slowFirst) -eq 'timeout')
T 'timeout: within a second' ($sw.ElapsedMilliseconds -lt 1500)
$ka = Write-Session 'slow-agent' (@(A $slow) + $real)
T 'timeout: a keep-agent: match that times out decides timeout' ((Get-SessionRule $ka $slowKeep) -eq 'timeout')
T 'timeout: a first: match on a turn gives $null (not a dropped turn)' ($null -eq (Remove-StrippedText $slow $slowFirst))
# Capture with the slow first: rule in place of the file's rules.
$realRules = ${function:Get-SessionRules}
${function:Get-SessionRules} = { $r = & $realRules; $r.First = @(New-SessionRegex $rx); $r.Any = $true; $r }
$calls = Calls
T 'timeout: capture says skipped:session-rule-timeout' ((Invoke-Capture $sl 'test') -eq 'skipped:session-rule-timeout')
T 'timeout: the ledger did not move (a later sweep retries it)' ((Get-Ledger 'slow').offset -eq 0)
T 'timeout: the run log says timeout, not a rule match' ((Last-Run).outcome -eq 'skipped:session-rule-timeout')
T 'timeout: the model was not called' ((Calls) -eq $calls)
T 'timeout: no pass starts from it' (Test-PassBarred (Hook @{ transcript_path = $sl }))
${function:Get-SessionRules} = $realRules
T 'timeout gone: the same session is captured' ((Invoke-Capture $sl 'test') -eq 'written')
# A strip: rule that times out on a kept session's turn: the capture waits, nothing is half-captured.
Set-Rules "strip:$rx`n"
T 'timeout: a strip: match that times out gives $null' ($null -eq (Remove-StrippedText $slow))
$st = Write-Session 'slow-strip' (@((U 'start on the lock tests'), (U $slow)) + $real)
$eps = Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\Episodes'
$before = if (Test-Path $eps) { @(Get-ChildItem $eps).Count } else { 0 }
T 'strip timeout: capture says skipped:session-rule-timeout' ((Invoke-Capture $st 'test') -eq 'skipped:session-rule-timeout')
T 'strip timeout: the ledger did not move' ((Get-Ledger 'slow-strip').offset -eq 0 -and (Get-Ledger 'slow-strip').ep -eq 0)
T 'strip timeout: no episode was written' ($(if (Test-Path $eps) { @(Get-ChildItem $eps).Count } else { 0 }) -eq $before)

# ---- 7. Install reports the rules, and says so when there are none ----
Set-Rules ($example + "agent:(?<=x)y`n")
$settings = Join-Path $sb 'settings.json'
[IO.File]::WriteAllText($settings, '{ "env": { "MERIDIAN_MEM_VAULT_PATH": "x" } }', $Utf8)
function Install-Out { @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $CaptureDir 'install.ps1') -SettingsPath $settings -Target (Join-Path $sb 'installed')) }
$out = Install-Out
T 'install names the rule outside the subset' (@($out | Where-Object { $_ -like '*session rule not usable*(?<=x)y*' }).Count -eq 1)
Set-Rules $example
$out = Install-Out
T 'install says how many rules it read' (@($out | Where-Object { $_ -like 'session rules: 7 read from*' }).Count -eq 1)
Set-Rules ''
$out = Install-Out
T 'install with no file says there are none, and where it looked' (@($out | Where-Object { $_ -like "session rules: none (no $rulesFile)*every session is captured*" }).Count -eq 1)
Set-Rules "# only a comment`n`n"
$out = Install-Out
T 'install with a file of comments only says there are none' (@($out | Where-Object { $_ -like "session rules: none in $rulesFile*every session is captured*" }).Count -eq 1)

# ---- 8. File mode reads no session rules ----
$fv = Join-Path $sb 'file vault'
New-Item -ItemType Directory -Force -Path $fv | Out-Null
$ft = Join-Path $sb 'bench.jsonl'
[IO.File]::WriteAllText($ft, ((@((U $preamble)) + $real) -join "`n") + "`n", $Utf8)
foreach ($c in @(@('example', $example), @('broken', "first:(a+)+`$`n"))) {
  Set-Rules $c[1]
  Remove-Item -LiteralPath $env:FAKE_CLAUDE_LOG -Recurse -Force -ErrorAction SilentlyContinue
  $fr = Invoke-CaptureFile $ft $fv '2023-05-08' "fm$($c[0])"
  # File mode writes only the Episode (no model call): the turns are checked there.
  $sent = if ($fr.Path -and (Test-Path -LiteralPath $fr.Path)) { [IO.File]::ReadAllText($fr.Path, $Utf8) } else { '' }
  T "file mode with $($c[0]) rules: written, every USER turn kept" ($fr.Outcome -eq 'written' -and $sent.Contains('USER: Acme task card') -and $sent.Contains('USER: and log it'))
}

Remove-Item -Recurse -Force $sb
Done
