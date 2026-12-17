. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'

$l = Get-Ledger 'nope'
T 'unknown session starts at zero' ($l.offset -eq 0 -and $l.seen -eq 0 -and $l.ep -eq 0 -and $l.ex -eq 0)
Set-Ledger 'sess1' 456 123 2
$l = Get-Ledger 'sess1'
T 'ledger round-trips ep, ex and exp' ($l.ep -eq 456 -and $l.ex -eq 123 -and $l.exp -eq 2)
T 'a v 2 write sets offset = ex and seen = ep' ($l.offset -eq 123 -and $l.seen -eq 456)

T 'first lock succeeds' (Enter-Lock 'sess1')
T 'second lock on the same session fails' (-not (Enter-Lock 'sess1'))
T 'a different session locks independently' (Enter-Lock 'sess2')
Exit-Lock 'sess1'
T 'lock can be taken again after release' (Enter-Lock 'sess1')
Exit-Lock 'sess1'
$lockFile = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'locks\stale.lock'
New-Item -ItemType File -Force -Path $lockFile | Out-Null
(Get-Item $lockFile).LastWriteTime = (Get-Date).AddMinutes(-20)
T 'a lock older than 15 minutes is taken over' (Enter-Lock 'stale')

function New-Transcript($dir, $name, $hoursOld) {
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $f = Join-Path $dir "$name.jsonl"
  [IO.File]::WriteAllText($f, "{`"type`":`"user`"}`n", $Utf8)
  (Get-Item $f).LastWriteTime = (Get-Date).AddHours(-$hoursOld)
  Get-Item $f
}
$old1 = New-Transcript $proj 'old1' 5
$old2 = New-Transcript $proj 'old2' 4
$done = New-Transcript $proj 'done' 6;  Set-Ledger 'done' $done.Length $done.Length
# An Episode written and extracted up to a point, idle 3 h: its extract is pending, not its Episode.
$half = New-Transcript $proj 'half' 3;  Set-Ledger 'half' $half.Length 0
$fresh = New-Transcript $proj 'fresh' 0
$sub = New-Transcript (Join-Path $proj 'x\subagents') 'agent1' 6

$p = @(Find-Pending -IdleHours 2 -Max 10)
$names = $p | ForEach-Object BaseName
T 'idle unprocessed transcripts are pending' ($names -contains 'old1' -and $names -contains 'old2')
T 'fully processed transcript is not pending' ($names -notcontains 'done')
$hp = @($p | Where-Object { $_.BaseName -eq 'half' })
T 'an Episode not yet extracted is pending, for its extract only' ($hp.Count -eq 1 -and -not $hp[0].Episode -and $hp[0].ExtractIdle)
T 'a transcript idle under 2 h is not pending' ($names -notcontains 'fresh')
T 'subagent transcripts are never pending' ($names -notcontains 'agent1')
T 'oldest first' ($names[0] -eq 'old1')
T 'Max limits the list' (@(Find-Pending -IdleHours 2 -Max 1).Count -eq 1)
$env:MERIDIAN_MEM_CAPTURE_IDLE_HOURS = '0'
T 'env override of the idle threshold' ((@(Find-Pending -Max 10) | ForEach-Object BaseName) -contains 'fresh')
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_IDLE_HOURS

# Without a ledger at this point: old1, old2, fresh (done/half have one; agent1 is a subagent).
$n = Initialize-Ledger
T 'seeding covers only transcripts without a ledger' ($n -eq 3)
T 'seeded transcripts are no longer pending' (@(Find-Pending -IdleHours 0 -Max 10 | Where-Object { $_.BaseName -ne 'half' }).Count -eq 0)
T 'a seeded ledger is done: ep = ex = the file size' ((Get-Ledger 'old1').ep -eq $old1.Length -and (Get-Ledger 'old1').ex -eq $old1.Length)
T 'seeding leaves an existing ledger alone' ((Get-Ledger 'sess1').ep -eq 456 -and (Get-Ledger 'half').ex -eq 0)

Remove-Item -Recurse -Force $sb
Done
