# A compaction (-Worker -Trigger compact, for the compaction pointer) writes the Episode and stops. It makes no
# model call (Invoke-Extract is skipped), so a compaction never stalls; the session's end-of-session worker or
# the sweep extracts it later, once. Every other trigger runs capture and extract as before.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[Nightly]]**: runs at 03:30. (stated)`n  answers: when does the nightly run?`n  atoms: 03:30", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
$day = Get-Date -Format 'yyyy-MM-dd'
$vault = $env:MERIDIAN_MEM_VAULT_PATH
$runs = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path -LiteralPath $f) { @([IO.File]::ReadAllLines($f)).Count } else { 0 } }
function Records([string]$sid) {
  if (-not (Test-Path -LiteralPath $runs)) { return @() }
  @([IO.File]::ReadAllLines($runs, $Utf8) | Where-Object { $_ } | ForEach-Object { ConvertFrom-Json -InputObject $_ } | Where-Object { $_.session -eq $sid })
}
function Run-Worker([string]$Path, [string]$Trigger) {
  & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Worker $Path -Trigger $Trigger -Vault $vault
  $LASTEXITCODE
}
function New-Session([string]$sid) {
  $p = Join-Path $proj "$sid.jsonl"
  [IO.File]::WriteAllText($p, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', $sid), $Utf8)
  $p
}
function Episode([string]$id8) { @(Get-ChildItem -LiteralPath (Join-Path $vault $VaultLayout.sources_episodes) -Filter "*-$id8.md" -ErrorAction SilentlyContinue) }
function Extracts([string]$id8) { @(Get-ChildItem -LiteralPath (Join-Path $vault 'Sources\inbox') -Filter "extract-*-$id8-*.md" -ErrorAction SilentlyContinue) }

# (1) -Trigger compact: the Episode is written, the model is not called, the extract is left pending.
$sidA = 'aaaaaaaa-1111-2222-3333-444444444444'
$a = New-Session $sidA
T 'compact: worker exits 0' ((Run-Worker $a 'compact') -eq 0)
T 'compact: the Episode is written' ((Episode 'aaaaaaaa').Count -eq 1)
T 'compact: 0 model calls (shim count)' ((Calls) -eq 0)
T 'compact: no extract file in the inbox' ((Extracts 'aaaaaaaa').Count -eq 0)
$led = Get-Ledger $sidA
T 'compact: ledger ep at the end of the file, ex still 0 (extract pending)' ($led.ep -eq (Get-Item $a).Length -and $led.ex -eq 0)
$rec = @(Records $sidA)
T 'compact: one run-log record, the capture one: written, trigger compact, no step' ($rec.Count -eq 1 -and $rec[0].outcome -eq 'written' -and $rec[0].trigger -eq 'compact' -and -not $rec[0].PSObject.Properties['step'])
$ep1 = [IO.File]::ReadAllText((Episode 'aaaaaaaa')[0].FullName, $Utf8)

# A second compaction of the same session, nothing new: still no model call, no second Episode.
T 'compact again: exits 0' ((Run-Worker $a 'compact') -eq 0)
T 'compact again: still 0 model calls, one Episode, same text' ((Calls) -eq 0 -and (Episode 'aaaaaaaa').Count -eq 1 -and [IO.File]::ReadAllText((Episode 'aaaaaaaa')[0].FullName, $Utf8) -eq $ep1)

# (2) A later normal run extracts that session exactly once.
T 'session-end after compact: worker exits 0' ((Run-Worker $a 'session-end') -eq 0)
T 'session-end after compact: exactly 1 model call' ((Calls) -eq 1)
T 'session-end after compact: the extract is written, once' ((Extracts 'aaaaaaaa').Count -eq 1)
$led = Get-Ledger $sidA
T 'session-end after compact: ledger ex caught up to ep' ($led.ex -eq $led.ep -and $led.ep -eq (Get-Item $a).Length)
$ex = @(Records $sidA | Where-Object { $_.PSObject.Properties['step'] -and $_.step -eq 'extract' })
T 'session-end after compact: one extract record, extracted' ($ex.Count -eq 1 -and $ex[0].outcome -eq 'extracted' -and $ex[0].trigger -eq 'session-end')
T 'a repeat of the normal run makes no second call and no second file' ((Run-Worker $a 'session-end') -eq 0 -and (Calls) -eq 1 -and (Extracts 'aaaaaaaa').Count -eq 1)

# (2b) A later sweep extracts a compacted session that never reached SessionEnd, exactly once.
$sidB = 'bbbbbbbb-1111-2222-3333-444444444444'
$b = New-Session $sidB
$before = Calls
T 'compact (session B): Episode written, 0 new model calls' ((Run-Worker $b 'compact') -eq 0 -and (Episode 'bbbbbbbb').Count -eq 1 -and (Calls) -eq $before)
(Get-Item $b).LastWriteTime = (Get-Date).AddHours(-3)
Invoke-Sweep | Out-Null
T 'sweep after compact: extracts the session (1 call, 1 file)' ((Calls) -eq $before + 1 -and (Extracts 'bbbbbbbb').Count -eq 1)
Invoke-Sweep | Out-Null
T 'a second sweep extracts nothing more' ((Calls) -eq $before + 1 -and (Extracts 'bbbbbbbb').Count -eq 1)

# (2c) The compaction's capture does not hide a later turn: new lines after the compaction are in the next Episode
# section and extracted by the end-of-session run.
$sidC = 'cccccccc-1111-2222-3333-444444444444'
$c = New-Session $sidC
Run-Worker $c 'compact' | Out-Null
$more = 1..3 | ForEach-Object { '{"type":"user","entrypoint":"cli","sessionId":"' + $sidC + '","message":{"role":"user","content":"after the compaction message ' + $_ + '"}}' }
[IO.File]::AppendAllText($c, (($more -join "`n") + "`n"), $Utf8)
$before = Calls
Run-Worker $c 'session-end' | Out-Null
$stdin = $Utf8.GetString([IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')))
T 'after compact then more turns: the end-of-session extract sends the whole Episode and makes 1 call' ((Calls) -eq $before + 1 -and $stdin.Contains('after the compaction message 1') -and $stdin.Contains('nightly runs at 03:30'))
$ledC = Get-Ledger $sidC
T 'after compact then more turns: 1 extract file, and the ledger closes (ex = ep = file length)' ((Extracts 'cccccccc').Count -eq 1 -and $ledC.ex -eq $ledC.ep -and $ledC.ep -eq (Get-Item $c).Length)

# (3) Other triggers are unchanged: each writes the Episode and extracts (one call).
foreach ($tr in 'session-end', 'manual', 'catch-up', 'compaction') {
  $sid = ($tr.Substring(0, 1).ToLower() + $tr.Substring($tr.Length - 1) + '000000' + '-1111-2222-3333-444444444444')
  $p = New-Session $sid
  $before = Calls
  $code = Run-Worker $p $tr
  $id8 = $sid.Substring(0, 8)
  T "trigger '$tr': worker exits 0, Episode written, extract made (1 call)" ($code -eq 0 -and (Episode $id8).Count -eq 1 -and (Calls) -eq $before + 1 -and (Extracts $id8).Count -eq 1)
}
$recM = @(Records ('ml000000-1111-2222-3333-444444444444'))
T "trigger 'manual': capture record then extract record, both under that trigger" ($recM.Count -eq 2 -and $recM[0].outcome -eq 'written' -and $recM[1].step -eq 'extract' -and $recM[1].outcome -eq 'extracted')

# (4) A span with no entrypoint line after a compaction (skipped:entrypoint) keeps the pending
# extract. The ledger's ex stays where it was, and the end-of-session run still extracts the session, once.
$sidE = 'eeeeeeee-1111-2222-3333-444444444444'
$e = New-Session $sidE
Run-Worker $e 'compact' | Out-Null
$exBefore = (Get-Ledger $sidE).ex
[IO.File]::AppendAllText($e, '{"type":"last-prompt","sessionId":"' + $sidE + '","lastPrompt":"x"}' + "`n", $Utf8)
$before = Calls
Run-Worker $e 'session-end' | Out-Null
$recE = @(Records $sidE)
T 'the span with no entrypoint line is skipped:entrypoint' (@($recE | Where-Object { $_.outcome -eq 'skipped:entrypoint' }).Count -eq 1)
T 'the extract pending since the compaction is made anyway (1 call, 1 file)' ((Calls) -eq $before + 1 -and (Extracts 'eeeeeeee').Count -eq 1)
$ledE = Get-Ledger $sidE
T 'then the ledger closes at the file end' ($exBefore -eq 0 -and $ledE.ex -eq $ledE.ep -and $ledE.ep -eq (Get-Item $e).Length)
# The skip alone (no extract after it) leaves ex where it was.
$sidF = 'ffffffff-1111-2222-3333-444444444444'
$fp = New-Session $sidF
Run-Worker $fp 'compact' | Out-Null
[IO.File]::AppendAllText($fp, '{"type":"last-prompt","sessionId":"' + $sidF + '","lastPrompt":"x"}' + "`n", $Utf8)
$ledF0 = Get-Ledger $sidF
T 'Invoke-Capture on that span returns skipped:entrypoint' ((Invoke-Capture $fp 'manual') -eq 'skipped:entrypoint')
$ledF = Get-Ledger $sidF
T 'and keeps ex (the pending extract) while ep moves to the end' ($ledF.ex -eq $ledF0.ex -and $ledF.ex -lt $ledF.ep -and $ledF.ep -eq (Get-Item $fp).Length)

if ($sb -and $sb.StartsWith($env:TEMP)) { Remove-Item -LiteralPath $sb -Recurse -Force }
Done
