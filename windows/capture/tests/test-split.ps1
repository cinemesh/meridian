# Capture is split from extraction. Invoke-Capture writes only the Episode section, with no model.
# Invoke-Extract reads a section back from the Episode file, cuts it at turn boundaries into pieces of at
# most 100,000 characters and writes one inbox file per piece. The ledger's ex field (bytes extracted) and
# the rule for ledgers written before the split decide what is pending; the claude stand-in counts every call.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$vault = $env:MERIDIAN_MEM_VAULT_PATH
$eps = Join-Path $vault 'Sources\Episodes'
$inbox = Join-Path $vault 'Sources\inbox'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[Nightly]]**: runs at 03:30. (stated)`n  answers: when does the nightly run?`n  atoms: 03:30", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
function Read-U([string]$p) { if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p, $Utf8) } else { '' } }
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path -LiteralPath $f) { @([IO.File]::ReadAllLines($f)).Count } else { 0 } }
function Reset-Calls { if (Test-Path -LiteralPath $env:FAKE_CLAUDE_LOG) { Remove-Item -Recurse -Force -LiteralPath $env:FAKE_CLAUDE_LOG } }
function Stdin([int]$n) { $Utf8.GetString([IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG "stdin-$n.bin"))) }
function Extracts([string]$id8) { @(Get-ChildItem -LiteralPath $inbox -File -Filter "extract-*-$id8-*.md" -ErrorAction SilentlyContinue | Sort-Object Name) }
function Raw-Ledger([string]$sid) { ConvertFrom-Json -InputObject (Read-U (Get-LedgerPath $sid)) }
function Put-Ledger([string]$sid, [string]$json) { Write-Text (Get-LedgerPath $sid) $json }
function Last-Runs([int]$n) { @([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8) | Select-Object -Last $n | ForEach-Object { ConvertFrom-Json -InputObject $_ }) }
function TLine([string]$type, [string]$sid, [string]$content, [string]$ts = '2026-12-03T12:00:00.000Z') {
  $c = ConvertTo-Json -Compress -InputObject $content
  '{"type":"' + $type + '","entrypoint":"cli","sessionId":"' + $sid + '","timestamp":"' + $ts + '","message":{"role":"' + $type + '","content":' + $c + '}}'
}
function New-Session([string]$sid, [string[]]$Texts, [double]$IdleMinutes = 0) {
  $p = Join-Path $proj "$sid.jsonl"
  $i = 0
  $lines = foreach ($x in $Texts) { $i++; TLine $(if ($i % 2) { 'user' } else { 'assistant' }) $sid $x }
  [IO.File]::WriteAllText($p, ($lines -join "`n") + "`n", $Utf8)
  (Get-Item -LiteralPath $p).LastWriteTime = (Get-Date).AddMinutes(-$IdleMinutes)
  $p
}
function Grow([string]$p, [string]$sid, [string[]]$Texts, [double]$IdleMinutes = 0) {
  $i = 0
  $lines = foreach ($x in $Texts) { $i++; TLine $(if ($i % 2) { 'user' } else { 'assistant' }) $sid $x '2026-12-04T12:00:00.000Z' }
  [IO.File]::AppendAllText($p, ($lines -join "`n") + "`n", $Utf8)
  (Get-Item -LiteralPath $p).LastWriteTime = (Get-Date).AddMinutes(-$IdleMinutes)
}
function Age([string]$p, [double]$IdleMinutes) { (Get-Item -LiteralPath $p).LastWriteTime = (Get-Date).AddMinutes(-$IdleMinutes) }

# ---- the ledger: new sessions, and the rule for ledgers written before the split --------------------------
$l = Get-Ledger 'never-seen'
T 'ledger: a new session starts with every field 0' ($l.offset -eq 0 -and $l.seen -eq 0 -and $l.ep -eq 0 -and $l.ex -eq 0)
Set-Ledger 'v2-sess' 300 200
$j = Raw-Ledger 'v2-sess'
T 'ledger: a write is v 2 and carries ep and ex' ($j.v -eq 2 -and $j.ep -eq 300 -and $j.ex -eq 200)

Put-Ledger 'old-full' '{"offset":100,"seen":300,"ep":200,"ts":"2026-12-01T00:00:00"}'
$l = Get-Ledger 'old-full'
T 'old ledger: ep = ex = max(ep, offset, seen)' ($l.ep -eq 300 -and $l.ex -eq 300)
T 'old ledger: offset and seen are kept' ($l.offset -eq 100 -and $l.seen -eq 300)
$j = Raw-Ledger 'old-full'
T 'old ledger: written back on its first read, with v 2' ($j.v -eq 2 -and $j.ep -eq 300 -and $j.ex -eq 300 -and $j.offset -eq 100 -and $j.seen -eq 300)
Put-Ledger 'old-noep' '{"offset":50,"seen":400,"ts":"2026-12-01T00:00:00"}'
$l = Get-Ledger 'old-noep'
T 'old ledger with no ep (the 74): ep = ex = seen' ($l.ep -eq 400 -and $l.ex -eq 400 -and $l.offset -eq 50)
Put-Ledger 'old-epmax' '{"offset":10,"seen":20,"ep":900,"ts":"2026-12-01T00:00:00"}'
T 'old ledger: ep can be the max' ((Get-Ledger 'old-epmax').ex -eq 900)
Put-Ledger 'old-tmo' '{"offset":10,"seen":20,"ep":30,"tmo":2,"tmoAt":"2026-12-01T00:00:00","ts":"2026-12-01T00:00:00"}'
$l = Get-Ledger 'old-tmo'
T 'old ledger: a rule-timeout count survives the rewrite' ($l.tmo -eq 2 -and $l.tmoAt -eq '2026-12-01T00:00:00' -and $l.ex -eq 30)

# ---- Invoke-Capture writes the Episode only; no model ------------------------------------------------
Reset-Calls
$s1 = 'a1a1a1a1-1111-2222-3333-444444444444'
$t1 = New-Session $s1 @('we decided the nightly runs at 03:30', 'Noted: nightly at 03:30.', 'part XQ-0042-ZZ costs 56.97', 'ok', 'ok ship it')
T 'capture: the Episode section is written' ((Invoke-Capture $t1 'test') -eq 'written')
T 'capture: no model call, even with 3 user turns' ((Calls) -eq 0)
T 'capture: no inbox file of any kind' (@(Get-ChildItem -LiteralPath $inbox -File).Count -eq 0)
$l = Get-Ledger $s1
$len1 = (Get-Item -LiteralPath $t1).Length
T 'capture: ep moves to the end, ex stays 0' ($l.ep -eq $len1 -and $l.ex -eq 0)

# ---- Invoke-Extract: one file per piece, with episode:, section: and piece: --------------------------
T 'extract: written' ((Invoke-Extract $t1 'test') -eq 'extracted')
T 'extract: one model call' ((Calls) -eq 1)
$x = @(Extracts 'a1a1a1a1')
T 'extract: one file, extract-<day>-<id8>-s1-p1.md' ($x.Count -eq 1 -and $x[0].Name -eq 'extract-2026-12-03-a1a1a1a1-s1-p1.md')
$xt = Read-U $x[0].FullName
foreach ($k in 'type: extract', 'ai-first: true', 'date: 2026-12-03', "session: `"$s1`"", 'episode: "[[Sources/Episodes/2026-12-03-a1a1a1a1]]"', 'section: 1', 'piece: 1', 'pieces: 1', 'turns: "^t1-^t5"', '## For future agent') {
  T "extract file has $k" ($xt.Contains($k))
}
$xPre = [regex]::Match($xt, '(?s)## For future agent.*?(?=\r?\n## Extract )').Value
T 'extract preamble names no internal plan id (it lands in every vault)' ($xPre.Length -gt 0 -and $xPre -cnotmatch '\b[A-Z]\d+\b')
T 'extract file holds the model answer' ($xt.Contains('**[[Nightly]]**: runs at 03:30.'))
$in1 = Stdin 1
T 'extract: the model gets the section text with its anchors' ($in1.Contains('USER: we decided the nightly runs at 03:30') -and $in1.Contains('^t5') -and $in1.Contains('<transcript>'))
T 'extract: the model is told the session date' ($in1.Contains('Session date: 2026-12-03.'))
$l = Get-Ledger $s1
T 'extract: ex reaches ep' ($l.ex -eq $len1 -and $l.ep -eq $len1)
$r = Last-Runs 1
T 'extract: one run-log line, step extract' ($r[0].step -eq 'extract' -and $r[0].outcome -eq 'extracted')
T 'extract again: nothing pending, no call' ((Invoke-Extract $t1 'test') -eq 'skipped:empty' -and (Calls) -eq 1)

# A resumed session: the second section is extracted on its own, as s2; s1 is not sent again.
Grow $t1 $s1 @('resumed: the nightly moves to 04:00', 'Noted, 04:00.')
T 'resume: capture written' ((Invoke-Capture $t1 'test') -eq 'written')
T 'resume: extract written' ((Invoke-Extract $t1 'test') -eq 'extracted')
$x = @(Extracts 'a1a1a1a1')
T 'resume: a second file for section 2' ($x.Count -eq 2 -and $x[1].Name -eq 'extract-2026-12-03-a1a1a1a1-s2-p1.md')
$in2 = Stdin 2
T 'resume: only the new section goes to the model' ($in2.Contains('moves to 04:00') -and -not $in2.Contains('XQ-0042-ZZ'))
T 'resume: dated by the new section''s turns' ($in2.Contains('Session date: 2026-12-04.') -and (Read-U $x[1].FullName).Contains('date: 2026-12-04'))
T 'resume: its turns continue the numbering' ((Read-U $x[1].FullName).Contains('turns: "^t6-^t7"'))

# NOTHING: no file, but the section counts as extracted.
Reset-Calls
$s2 = 'b2b2b2b2-1111-2222-3333-444444444444'
$t2 = New-Session $s2 @('hello', 'hi', 'bye')
$null = Invoke-Capture $t2 'test'
Remove-Item Env:\FAKE_CLAUDE_OUT
T 'NOTHING: outcome nothing' ((Invoke-Extract $t2 'test') -eq 'nothing')
$env:FAKE_CLAUDE_OUT = $answer
T 'NOTHING: no file' ((Extracts 'b2b2b2b2').Count -eq 0)
T 'NOTHING: ex reaches ep' ((Get-Ledger $s2).ex -eq (Get-Item -LiteralPath $t2).Length)

# ---- a 342k-character session: cut at turn boundaries, nothing dropped -------------------------------
$sBig = 'c3c3c3c3-1111-2222-3333-444444444444'
$texts = @('BIG-START-MARKER the very first words')
foreach ($i in 1..80) { $texts += "turn $i " + ('w' * 3990) + " end-of-turn-$i" }
$texts += 'GIANT ' + ((1..1500 | ForEach-Object { "giant line $_ " + ('g' * 90) }) -join "`n")   # one turn of about 150,000 characters
$texts += 'BIG-END-MARKER the last words'
$tB = New-Session $sBig $texts
$null = Invoke-Capture $tB 'test'
$epB = @(Get-ChildItem -LiteralPath $eps -Filter '*-c3c3c3c3.md')[0].FullName
$sec = @(Get-EpisodeSections (Read-U $epB))
T '342k: the Episode has one section' ($sec.Count -eq 1)
T '342k: the section is over 342,000 characters' ($sec[0].Body.Length -gt 342000)
$pieces = @(Split-ExtractPieces $sec[0].Body)
T '342k: cut into at least 4 pieces' ($pieces.Count -ge 4)
T '342k: every piece is at most 100,000 characters' (@($pieces | Where-Object { $_.Text.Length -gt 100000 }).Count -eq 0)
T '342k: the pieces put back together are the section, byte for byte' ((($pieces | ForEach-Object { $_.Text }) -join '') -ceq $sec[0].Body)
$whole = @($pieces | Where-Object { $_.Text -notmatch 'GIANT|giant line' })
T '342k: a piece of whole turns ends at a turn''s anchor' (@($whole | Where-Object { $_.Text.TrimEnd() -notmatch '\^t[0-9]+$' }).Count -eq 0)
T '342k: the giant turn is cut at line ends' (@($pieces | Where-Object { $_.Text -match 'giant line' -and $_.Text.TrimEnd() -notmatch '\^t[0-9]+$' } | Where-Object { -not $_.Text.EndsWith("`n") }).Count -eq 0)
T '342k: each piece names its turns' (@($pieces | Where-Object { -not $_.First -or -not $_.Last -or $_.First -gt $_.Last }).Count -eq 0)
Reset-Calls
T '342k: extract written' ((Invoke-Extract $tB 'test') -eq 'extracted')
T '342k: one model call per piece' ((Calls) -eq $pieces.Count)
$xB = @(Extracts 'c3c3c3c3')
T '342k: one file per piece, -p1 to -pN' ($xB.Count -eq $pieces.Count -and (@($xB | ForEach-Object { $_.Name }) -join ',') -ceq ((1..$pieces.Count | ForEach-Object { "extract-2026-12-03-c3c3c3c3-s1-p$_.md" }) -join ','))
$sent = (1..$pieces.Count | ForEach-Object { Stdin $_ }) -join "`n"
# What is sent is the Episode from the section's heading to its end, cut the same way.
$batchB = Get-ExtractBatch (Read-U $epB) 0 (Get-Item -LiteralPath $tB).Length
$bp = @(Split-ExtractPieces $batchB.Text)
T '342k: the batch is the section with its heading, as the Episode holds it' ($batchB.Text.StartsWith('## Session 2026-12-03') -and $batchB.Text.EndsWith($sec[0].Body) -and ((Read-U $epB) -replace "`r`n", "`n").Contains($batchB.Text))
$allIn = ($bp.Count -eq $pieces.Count)
for ($k = 0; $k -lt $bp.Count; $k++) { if (-not (Stdin ($k + 1)).Contains($bp[$k].Text)) { $allIn = $false } }
T '342k: every piece reached the model whole' $allIn
T '342k: the first and last words both reached the model' ($sent.Contains('BIG-START-MARKER') -and $sent.Contains('BIG-END-MARKER'))
T '342k: every turn reached the model' (@(1..80 | Where-Object { -not $sent.Contains("end-of-turn-$_") }).Count -eq 0)
T '342k: ex reaches ep' ((Get-Ledger $sBig).ex -eq (Get-Item -LiteralPath $tB).Length)

# ---- a failed extract is retried and never duplicated -----------------------------------------------
$sF = 'd4d4d4d4-1111-2222-3333-444444444444'
$tF = New-Session $sF $texts
$null = Invoke-Capture $tF 'test'
$nF = @(Split-ExtractPieces (Get-ExtractBatch (Read-U (@(Get-ChildItem -LiteralPath $eps -Filter '*-d4d4d4d4.md')[0].FullName)) 0 (Get-Item -LiteralPath $tF).Length).Text).Count
Reset-Calls
$env:FAKE_CLAUDE_FAIL_CALL = '2'
T 'retry: the 2nd piece fails, so the extract fails' ((Invoke-Extract $tF 'test') -eq 'failed:exit-1')
Remove-Item Env:\FAKE_CLAUDE_FAIL_CALL
T 'retry: piece 1 is written, nothing after it' ((@(Extracts 'd4d4d4d4') | ForEach-Object { $_.Name }) -join ',' -ceq 'extract-2026-12-03-d4d4d4d4-s1-p1.md')
$lF = Get-Ledger $sF
T 'retry: ex is not moved, the done piece is counted' ($lF.ex -eq 0 -and $lF.exp -eq 1 -and $lF.ep -eq (Get-Item -LiteralPath $tF).Length)
T 'retry: the failure is in the run log' ((Last-Runs 1)[0].outcome -eq 'failed:exit-1' -and (Last-Runs 1)[0].step -eq 'extract')
# The nightly folds piece 1 and deletes it before the retry: it must not come back.
Remove-Item -LiteralPath (@(Extracts 'd4d4d4d4')[0].FullName)
Reset-Calls
T 'retry: the next attempt is written' ((Invoke-Extract $tF 'test') -eq 'extracted')
T 'retry: only the pieces not yet done go to the model' ((Calls) -eq ($nF - 1))
$names = @(Extracts 'd4d4d4d4' | ForEach-Object { $_.Name })
T 'retry: piece 1 is not written again' ($names -notcontains 'extract-2026-12-03-d4d4d4d4-s1-p1.md')
T 'retry: pieces 2 to N are written once each' (($names -join ',') -ceq ((2..$nF | ForEach-Object { "extract-2026-12-03-d4d4d4d4-s1-p$_.md" }) -join ','))
T 'retry: ex reaches ep, the piece count is cleared' ((Get-Ledger $sF).ex -eq (Get-Item -LiteralPath $tF).Length -and (Get-Ledger $sF).exp -eq 0)
Reset-Calls
T 'retry: a third attempt has nothing to do and calls nothing' ((Invoke-Extract $tF 'test') -eq 'skipped:empty' -and (Calls) -eq 0)
# A piece whose file is still in the inbox (written, then the ledger write was lost) is not sent again.
$sP = 'e5e5e5e5-1111-2222-3333-444444444444'
$tP = New-Session $sP @('one', 'two', 'three')
$null = Invoke-Capture $tP 'test'
$pre = Join-Path $inbox 'extract-2026-12-03-e5e5e5e5-s1-p1.md'
Write-Text $pre "already here`n"
Reset-Calls
$null = Invoke-Extract $tP 'test'
T 'retry: a piece file already in the inbox is not called for, nor overwritten' ((Calls) -eq 0 -and (Read-U $pre) -eq "already here`n" -and (Get-Ledger $sP).ex -eq (Get-Item -LiteralPath $tP).Length)

# ---- pending: an Episode at 15 minutes with no model call, extracts at 2 hours -----------------------
$sI = 'f6f6f6f6-1111-2222-3333-444444444444'
$tI = New-Session $sI @('idle question one', 'answer', 'idle question two', 'answer', 'idle question three') 14
Reset-Calls
T 'pending: idle 14 minutes, nothing pending' (@(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sI }).Count -eq 0)
Age $tI 16
$p = @(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sI })
T 'pending: idle 16 minutes, its Episode is pending, no extract yet' ($p.Count -eq 1 -and $p[0].Episode -and -not $p[0].ExtractIdle)
Invoke-Sweep
T 'sweep at 16 minutes: the Episode is written' ((Read-U (Join-Path $eps '2026-12-03-f6f6f6f6.md')).Contains('idle question three'))
T 'sweep at 16 minutes: no model call' ((Calls) -eq 0)
T 'sweep at 16 minutes: no extract' ((Extracts 'f6f6f6f6').Count -eq 0 -and (Get-Ledger $sI).ex -eq 0)
T 'pending: after the Episode, nothing pending until 2 hours' (@(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sI }).Count -eq 0)
Age $tI 121
$p = @(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sI })
T 'pending: idle 2 hours, its extract is pending' ($p.Count -eq 1 -and -not $p[0].Episode -and $p[0].ExtractIdle)
Invoke-Sweep
T 'sweep at 2 hours: the extract is written' ((Extracts 'f6f6f6f6').Count -eq 1 -and (Calls) -eq 1)
T 'sweep at 2 hours: nothing left pending' (@(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sI }).Count -eq 0)

# A session that ends: the worker writes its Episode and extracts it at once.
Reset-Calls
$sW = '07070707-1111-2222-3333-444444444444'
$tW = New-Session $sW @('ended session one', 'answer', 'ended session two')
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $CaptureDir 'brain-capture.ps1') -Worker $tW -Trigger session-end
T 'session end: Episode and extract both written, one call' ((Read-U (Join-Path $eps '2026-12-03-07070707.md')).Contains('ended session two') -and (Extracts '07070707').Count -eq 1 -and (Calls) -eq 1)

# ---- ledgers written before the split ----------------------------------------------------------------------
# An older ledger (offset, seen, ep, no ex) and a transcript that grew since: only the new bytes.
$sO = '08080808-1111-2222-3333-444444444444'
$tO = New-Session $sO @('OLD-TEXT first part', 'answer', 'OLD-TEXT more')
$oldLen = (Get-Item -LiteralPath $tO).Length
Write-Text (Join-Path $eps '2026-12-03-08080808.md') "---`ntype: episode`ndate: 2026-12-03`nsession: `"$sO`"`n---`n`n## Session 2026-12-03 12:00 (transcript bytes 0-$oldLen)`n`nUSER: OLD-TEXT first part`n"
Put-Ledger $sO ('{"offset":' + ($oldLen - 40) + ',"seen":' + $oldLen + ',"ep":' + $oldLen + ',"ts":"2026-12-04T00:00:00"}')
Grow $tO $sO @('NEW-TEXT after the split', 'answer', 'NEW-TEXT again') 180
Reset-Calls
$p = @(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sO })
T 'older ledger, grown: pending' ($p.Count -eq 1)
Invoke-Sweep
$eo = Read-U (Join-Path $eps '2026-12-03-08080808.md')
T 'older ledger, grown: the new bytes are a second section, starting at the old end' ($eo -match "(?m)^## Session 2026-12-04 \d\d:\d\d \(transcript bytes $oldLen-\d+\)" -and $eo.Contains('NEW-TEXT again'))
T 'older ledger, grown: the old bytes are not written again' (([regex]::Matches($eo, 'OLD-TEXT more')).Count -eq 0)
$xo = @(Extracts '08080808')
T 'older ledger, grown: one extract, for section 2 only' ($xo.Count -eq 1 -and $xo[0].Name -eq 'extract-2026-12-03-08080808-s2-p1.md' -and (Calls) -eq 1)
T 'older ledger, grown: the model saw only the new bytes' ((Stdin 1).Contains('NEW-TEXT after the split') -and -not (Stdin 1).Contains('OLD-TEXT'))
$lo = Raw-Ledger $sO
T 'older ledger, grown: the ledger is v 2 at the end' ($lo.v -eq 2 -and $lo.ep -eq (Get-Item -LiteralPath $tO).Length -and $lo.ex -eq $lo.ep)

# An older ledger with no growth: nothing is queued.
$sN = '09090909-1111-2222-3333-444444444444'
$tN = New-Session $sN @('NOGROW one', 'answer', 'NOGROW two') 180
$nLen = (Get-Item -LiteralPath $tN).Length
Put-Ledger $sN ('{"offset":' + $nLen + ',"seen":' + $nLen + ',"ep":' + $nLen + ',"ts":"2026-12-04T00:00:00"}')
Reset-Calls
T 'older ledger, no growth: not pending' (@(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $sN }).Count -eq 0)
Invoke-Sweep
T 'older ledger, no growth: no Episode, no extract, no call' (-not (Test-Path -LiteralPath (Join-Path $eps '2026-12-03-09090909.md')) -and (Extracts '09090909').Count -eq 0 -and (Calls) -eq 0)

# The 74: skipped as short or failed before Episodes existed (offset < seen = Length, no ep, no ex).
$s74 = '74747474-1111-2222-3333-444444444444'
$t74 = New-Session $s74 @('SHORT74 a question', 'an answer') 180
$len74 = (Get-Item -LiteralPath $t74).Length
Put-Ledger $s74 ('{"offset":0,"seen":' + $len74 + ',"ts":"2026-11-20T00:00:00"}')
Reset-Calls
T 'the 74: not pending' (@(Find-Pending -Max 100 | Where-Object { $_.BaseName -eq $s74 }).Count -eq 0)
Invoke-Sweep
T 'the 74: no Episode' (-not (Test-Path -LiteralPath (Join-Path $eps '2026-12-03-74747474.md')))
T 'the 74: no extract' ((Extracts '74747474').Count -eq 0)
T 'the 74: the shim counts 0 calls' ((Calls) -eq 0)
T 'the 74: its ledger is v 2, ep = ex = seen' ((Raw-Ledger $s74).v -eq 2 -and (Raw-Ledger $s74).ep -eq $len74 -and (Raw-Ledger $s74).ex -eq $len74)

# ---- skips -----------------------------------------------------------------------------------------
# An Episode that is not written (excluded) leaves nothing to extract: ex moves with ep, no call.
$sX = '0a0a0a0a-1111-2222-3333-444444444444'
$tX = New-Session $sX @('private one', 'answer', 'private two')
[IO.File]::WriteAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'episode-exclude.txt'), "0a0a0a0a`n", $Utf8)
Reset-Calls
T 'episode-excluded: capture says skipped:excluded' ((Invoke-Capture $tX 'test') -eq 'skipped:excluded')
T 'episode-excluded: nothing pending, no call' ((Get-Ledger $sX).ex -eq (Get-Ledger $sX).ep -and (Invoke-Extract $tX 'test') -eq 'skipped:empty' -and (Calls) -eq 0)
Remove-Item -LiteralPath (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'episode-exclude.txt')
# A pending extract is not lost when a later span's Episode is skipped.
$sK = '0b0b0b0b-1111-2222-3333-444444444444'
$tK = New-Session $sK @('kept one', 'answer', 'kept two')
$null = Invoke-Capture $tK 'test'
$kEp = (Get-Ledger $sK).ep
[IO.File]::AppendAllText($tK, '{"type":"user","entrypoint":"cli","sessionId":"' + $sK + '","isMeta":true,"message":{"role":"user","content":"meta only"}}' + "`n", $Utf8)
$null = Invoke-Capture $tK 'test'
T 'an empty later span: ep moves, the pending extract stays' ((Get-Ledger $sK).ep -gt $kEp -and (Get-Ledger $sK).ex -eq 0)
T 'an empty later span: the earlier section is still extracted' ((Invoke-Extract $tK 'test') -eq 'extracted' -and (Get-Ledger $sK).ex -eq (Get-Ledger $sK).ep)

# The migration lock holds extraction too: nothing written, nothing called, the ledger kept.
$sL = '0c0c0c0c-1111-2222-3333-444444444444'
$tL = New-Session $sL @('locked one', 'answer', 'locked two')
$null = Invoke-Capture $tL 'test'
$job = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 120 } -ArgumentList (Get-MigrationLockName $vault)
$w0 = Get-Date; while (-not ((Receive-Job $job -Keep) -contains 'held') -and ((Get-Date) - $w0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
Reset-Calls
T 'migration lock: extract says skipped:migration-lock' ((Invoke-Extract $tL 'test') -eq 'skipped:migration-lock')
T 'migration lock: no extract, no call, ex kept' ((Extracts '0c0c0c0c').Count -eq 0 -and (Calls) -eq 0 -and (Get-Ledger $sL).ex -eq 0)
Stop-Job $job; Remove-Job $job -Force
Start-Sleep -Milliseconds 500
T 'migration lock released: extracted' ((Invoke-Extract $tL 'test') -eq 'extracted')

# A turn's own line shaped like a section heading does not split the section.
$sH = '0d0d0d0d-1111-2222-3333-444444444444'
$tH = New-Session $sH @("quoting a file:`n## Session 2026-01-01 00:00 (transcript bytes 0-5)`nthe end", 'answer', 'more')
$null = Invoke-Capture $tH 'test'
$hs = @(Get-EpisodeSections (Read-U (Join-Path $eps '2026-12-03-0d0d0d0d.md')))
T 'a heading-shaped line in a turn: still one section, with all its turns' ($hs.Count -eq 1 -and $hs[0].Body.Contains('the end') -and $hs[0].Body.Contains('more'))

# ---- The two ways a session ends with no extract are loud ------------------------------
T 'no WARN line before any' (-not ((Get-CaptureHealthLine) -match 'WARN'))
# A git vault that does not ignore Sources/Episodes: no Episode, so no extract either.
$gv = Join-Path $sb 'git vault'
New-Item -ItemType Directory -Force -Path (Join-Path $gv 'Sources\inbox') | Out-Null
& git -C $gv init -q 2>$null
$env:MERIDIAN_MEM_VAULT_PATH = $gv
$sG = '0e0e0e0e-1111-2222-3333-444444444444'
$tG = New-Session $sG @('unignored one', 'answer', 'unignored two')
Reset-Calls
T 'not-ignored: capture says skipped:not-ignored' ((Invoke-Capture $tG 'test') -eq 'skipped:not-ignored')
$r = (Last-Runs 1)[0]
T 'not-ignored: its run-log line is a WARN' ($r.level -eq 'WARN' -and $r.outcome -eq 'skipped:not-ignored')
T 'not-ignored: ...that says why and what to do' ($r.note -match 'not git-ignored' -and $r.note.Contains('/Sources/Episodes/'))
T 'not-ignored: nothing to extract, no call' ((Invoke-Extract $tG 'test') -eq 'skipped:empty' -and (Calls) -eq 0)
$h = Get-CaptureHealthLine
T 'not-ignored: the health line warns' ($h -match 'Meridian capture: WARN 1 session' -and $h -match 'not git-ignored')
T 'not-ignored: ...names the fix and the run log' ($h.Contains('/Sources/Episodes/') -and $h -match 'runs\.jsonl')
# The line the migration adds to the vault's .gitignore (scripts/migrate_layout.py): capture writes again.
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "/Episodes/`n/Sources/Episodes/`n", $Utf8)
Grow $tG $sG @('after the ignore line', 'answer')
T 'not-ignored: with /Sources/Episodes/ ignored, the next span is written' ((Invoke-Capture $tG 'test') -eq 'written' -and -not (Last-Runs 1)[0].level)
$env:MERIDIAN_MEM_VAULT_PATH = $vault

# The Episode is gone when its extract runs: the extract is dropped, and says so.
$sE = '0f0f0f0f-1111-2222-3333-444444444444'
$tE = New-Session $sE @('soon gone one', 'answer', 'soon gone two')
$null = Invoke-Capture $tE 'test'
Remove-Item -LiteralPath (Join-Path $eps '2026-12-03-0f0f0f0f.md')
Reset-Calls
T 'no-episode: extract says skipped:no-episode' ((Invoke-Extract $tE 'test') -eq 'skipped:no-episode')
$r = (Last-Runs 1)[0]
T 'no-episode: its run-log line is a WARN' ($r.level -eq 'WARN' -and $r.step -eq 'extract' -and $r.note -match 'no Episode section')
T 'no-episode: no call, and it moves on (ex = ep)' ((Calls) -eq 0 -and (Get-Ledger $sE).ex -eq (Get-Ledger $sE).ep)
$h = Get-CaptureHealthLine
T 'no-episode: the health line warns too' ($h -match 'Meridian capture: WARN 1 extract' -and $h -match 'no Episode section')
T 'both warnings show, one line each' (@($h -split "`n" | Where-Object { $_ -match '^Meridian capture: WARN' }).Count -eq 2)
$o = @('{"source":"startup"}' | & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $CaptureDir 'brain-capture.ps1') -SessionStart)
T 'the SessionStart hook prints both warnings' (@($o | Where-Object { $_ -match '^Meridian capture: WARN' }).Count -eq 2)
# A run-log line whose ts does not parse (or has none) is passed over; it cannot hide the rest.
$runsF = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
[IO.File]::AppendAllText($runsF, '{"ts":"not a time","session":"bad-ts","outcome":"failed:x","level":"WARN"}' + "`n" + '{"session":"no-ts","outcome":"skipped:no-episode","level":"WARN"}' + "`n", $Utf8)
$h = $null; $err = $null
try { $h = Get-CaptureHealthLine } catch { $err = $_ }
T 'nit: a line with a bad or missing ts does not break the health line' (-not $err -and @($h -split "`n" | Where-Object { $_ -match '^Meridian capture: WARN' }).Count -eq 2)
T 'nit: ...nor is it counted' ($h -match 'WARN 1 extract' -and $h -notmatch 'bad-ts')

# ---- The section heading does not depend on the culture's time separator ---------------
$sC = '11111111-aaaa-2222-3333-444444444444'
$tC = New-Session $sC @('culture one', 'answer', 'culture two')
$cul = New-Object Globalization.CultureInfo('en-US')
$cul.DateTimeFormat.TimeSeparator = '.'
$o = & { $old = [Threading.Thread]::CurrentThread.CurrentCulture; [Threading.Thread]::CurrentThread.CurrentCulture = $cul
  try { Invoke-Capture $tC 'test' } finally { [Threading.Thread]::CurrentThread.CurrentCulture = $old } }
T 'n5: written under a culture whose time separator is "."' ($o -eq 'written')
T 'n5: ...and its section heading still reads' (@(Get-EpisodeSections (Read-U (Join-Path $eps '2026-12-03-11111111.md'))).Count -eq 1)
T 'n5: ...so it is extracted' ((Invoke-Extract $tC 'test') -eq 'extracted')

# ---- One call across the pending sections of a session ---------------------
# A session worked in bursts: each burst's Episode section is written after 15 minutes idle, and the extract
# (2 hours idle) cuts all of them together, so three bursts are one call, named by its first section.
$sS = '12121212-1111-2222-3333-444444444444'
$tS = New-Session $sS @('BURST1 we pick option a', 'answer one')
$null = Invoke-Capture $tS 'test'
Grow $tS $sS @('BURST2 ok, the cap is 6', 'answer two')
$null = Invoke-Capture $tS 'test'
Grow $tS $sS @('BURST3 merge it', 'answer three')
$null = Invoke-Capture $tS 'test'
$epBurst = Join-Path $eps '2026-12-03-12121212.md'
T 'three bursts, three sections' (@(Get-EpisodeSections (Read-U $epBurst)).Count -eq 3)
Reset-Calls
T 'the three are extracted together' ((Invoke-Extract $tS 'test') -eq 'extracted')
T 'one model call for three sections' ((Calls) -eq 1)
$x = @(Extracts '12121212')
T 'one file, named by its first section' ($x.Count -eq 1 -and $x[0].Name -eq 'extract-2026-12-03-12121212-s1-p1.md')
$xt = Read-U $x[0].FullName
$lenS = (Get-Item -LiteralPath $tS).Length
foreach ($k in 'section: 1', 'sections: "1-3"', 'piece: 1', 'pieces: 1', 'turns: "^t1-^t6"', "transcript-bytes: `"0-$lenS`"", 'date: 2026-12-03', '(sections 1-3, piece 1 of 1)') {
  T "the file has $k" ($xt.Contains($k))
}
$in = Stdin 1
T 'the model sees every burst, each under its own heading' ($in.Contains('BURST1') -and $in.Contains('BURST2') -and $in.Contains('BURST3') -and ([regex]::Matches($in, '(?m)^## Session ')).Count -eq 3)
T 'the model is told the sections' ($in.Contains('sections 1-3, piece 1 of 1'))
T 'the header line names the turns the piece holds' ($in.Contains('sections 1-3, piece 1 of 1, turns ^t1-^t6.'))
T 'ex reaches ep' ((Get-Ledger $sS).ex -eq $lenS -and (Get-Ledger $sS).exp -eq 0)
Grow $tS $sS @('BURST4 later on', 'answer four')
$null = Invoke-Capture $tS 'test'
Reset-Calls
$null = Invoke-Extract $tS 'test'
$x = @(Extracts '12121212')
T 'a later burst is its own extract, s4' ((Calls) -eq 1 -and $x.Count -eq 2 -and $x[1].Name -eq 'extract-2026-12-03-12121212-s4-p1.md')
T '...and the earlier bursts are not sent again' (-not (Stdin 1).Contains('BURST1') -and (Stdin 1).Contains('BURST4'))

# Sections of 60k each: pieces cross section lines, are at most 100k, and put back together are the Episode.
$sM = '13131313-1111-2222-3333-444444444444'
function Burst([string]$tag) { @(1..15 | ForEach-Object { "$tag turn $_ " + ('m' * 3990) + " $tag-end-$_" }) }
$tM = New-Session $sM (Burst 'SEC1')
$null = Invoke-Capture $tM 'test'
Grow $tM $sM (Burst 'SEC2'); $null = Invoke-Capture $tM 'test'
Grow $tM $sM (Burst 'SEC3'); $null = Invoke-Capture $tM 'test'
$epM = Join-Path $eps '2026-12-03-13131313.md'
$lenM = (Get-Item -LiteralPath $tM).Length
$bM = Get-ExtractBatch (Read-U $epM) 0 $lenM
$pM = @(Split-ExtractPieces $bM.Text)
T 'cut: three sections in the batch' (@($bM.Sections).Count -eq 3)
T 'cut: the batch is the Episode from the first heading to the end' (((Read-U $epM) -replace "`r`n", "`n").TrimEnd().EndsWith($bM.Text) -and $bM.Text.StartsWith('## Session '))
T 'cut: fewer pieces than sections, each at most 100k' ($pM.Count -eq 2 -and @($pM | Where-Object { $_.Text.Length -gt 100000 }).Count -eq 0)
T 'cut: the pieces put back together are the batch, byte for byte' ((($pM | ForEach-Object { $_.Text }) -join '') -ceq $bM.Text)
# Budget 1: piece 1 now, the rest later; a new section arrives in between.
Reset-Calls
T 'cut: with a budget of 1 call, the extract stops after one piece' ((Invoke-Extract $tM 'test' -MaxCalls 1) -eq 'partial' -and (Calls) -eq 1)
T 'cut: ...ex kept, one piece counted' ((Get-Ledger $sM).ex -eq 0 -and (Get-Ledger $sM).exp -eq 1)
$r = (Last-Runs 1)[0]
T 'cut: ...and the run log says so' ($r.outcome -eq 'partial' -and $r.note -match 'budget')
$p1 = Read-U (Join-Path $inbox 'extract-2026-12-03-13131313-s1-p1.md')
Grow $tM $sM (Burst 'SEC4'); $null = Invoke-Capture $tM 'test'
$lenM = (Get-Item -LiteralPath $tM).Length
$bM2 = Get-ExtractBatch (Read-U $epM) 0 $lenM
$pM2 = @(Split-ExtractPieces $bM2.Text)
T 'cut: the new section does not move the piece already done' ($pM2[0].Text -ceq $pM[0].Text)
Reset-Calls
T 'cut: the rest is extracted' ((Invoke-Extract $tM 'test') -eq 'extracted')
T 'cut: only the pieces not done are sent' ((Calls) -eq ($pM2.Count - 1) -and -not (Stdin 1).Contains('SEC1 turn 1 '))
$names = @(Extracts '13131313' | ForEach-Object { $_.Name })
T 'cut: each piece is named by the section it starts in' ($names.Count -eq $pM2.Count -and $names[0] -eq 'extract-2026-12-03-13131313-s1-p1.md' -and @($names | Where-Object { $_ -match '-s2-p2\.md$' }).Count -eq 1)
T 'cut: piece 1 is not written again' ((Read-U (Join-Path $inbox 'extract-2026-12-03-13131313-s1-p1.md')) -ceq $p1)
T 'cut: every piece reached the model whole' (@(1..($pM2.Count - 1) | Where-Object { -not (Stdin $_).Contains($pM2[$_].Text) }).Count -eq 0)
T 'cut: ex reaches ep, the count is cleared' ((Get-Ledger $sM).ex -eq $lenM -and (Get-Ledger $sM).exp -eq 0)

# ---- A sweep sends at most MERIDIAN_MEM_CAPTURE_SWEEP_PIECES pieces (default 6) -----------------
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_SWEEP_PIECES -ErrorAction SilentlyContinue
T 'the default budget is 6 pieces a sweep' ((Get-SweepPieceBudget) -eq 6)
$env:MERIDIAN_MEM_CAPTURE_SWEEP_PIECES = '2'
T 'the knob sets it' ((Get-SweepPieceBudget) -eq 2)
$sQ1 = '14141414-1111-2222-3333-444444444444'; $sQ2 = '15151515-1111-2222-3333-444444444444'
$tQ1 = New-Session $sQ1 $texts 300
$tQ2 = New-Session $sQ2 $texts 200
Reset-Calls
Invoke-Sweep
$nQ = @(Split-ExtractPieces (Get-ExtractBatch (Read-U (Join-Path $eps '2026-12-03-14141414.md')) 0 (Get-Item -LiteralPath $tQ1).Length).Text).Count
T 'two huge sessions pending (more than 2 pieces each), one sweep sends 2 pieces' ($nQ -gt 2 -and (Calls) -eq 2)
T '...both Episodes are written all the same (no model)' ((Test-Path -LiteralPath (Join-Path $eps '2026-12-03-14141414.md')) -and (Test-Path -LiteralPath (Join-Path $eps '2026-12-03-15151515.md')))
T '...the oldest session got the pieces, the other waits' ((Extracts '14141414').Count -eq 2 -and (Extracts '15151515').Count -eq 0 -and (Get-Ledger $sQ1).exp -eq 2)
$sweeps = 1; $maxPer = 2
while (((Get-Ledger $sQ1).ex -lt (Get-Ledger $sQ1).ep -or (Get-Ledger $sQ2).ex -lt (Get-Ledger $sQ2).ep) -and $sweeps -lt 20) {
  $before = Calls; Invoke-Sweep; $sweeps++
  $maxPer = [Math]::Max($maxPer, (Calls) - $before)
}
T 'no sweep sends more than 2' ($maxPer -le 2 -and $sweeps -gt 2)
T 'the rest is sent by later sweeps, every piece once' ((Calls) -eq 2 * $nQ -and (Extracts '14141414').Count -eq $nQ -and (Extracts '15151515').Count -eq $nQ)
T 'both sessions end with nothing pending' ((Get-Ledger $sQ1).ex -eq (Get-Ledger $sQ1).ep -and (Get-Ledger $sQ2).ex -eq (Get-Ledger $sQ2).ep)
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_SWEEP_PIECES

# ---- A session whose last line never ends does not hold a sweep slot ---------------------
foreach ($i in 1..3) {
  $pp = Join-Path $proj "1616161$i-1111-2222-3333-444444444444.jsonl"
  [IO.File]::WriteAllText($pp, '{"type":"user","entrypoint":"cli","message":{"role":"user","content":"never ends', $Utf8)
  (Get-Item -LiteralPath $pp).LastWriteTime = (Get-Date).AddMinutes(-40 - $i)
}
$sR = '17171717-1111-2222-3333-444444444444'
$tR = New-Session $sR @('READY a normal session', 'answer') 20
Invoke-Sweep
T 'three partial-line sessions older than it do not starve a normal one' ((Read-U (Join-Path $eps '2026-12-03-17171717.md')).Contains('READY a normal session'))

if (-not $env:KEEP_SB) { Remove-Item -Recurse -Force $sb } else { "sandbox: $sb" }
Done
