# -Backfill writes Episodes, with no model, for interactive sessions live capture never wrote (or
# for the transcript bytes it passed over), sets the ledger to the file end so no extract follows, and
# -DryRun lists what it would do. The claude stand-in counts every call: a backfill makes none.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$vault = $env:MERIDIAN_MEM_VAULT_PATH
$eps = Join-Path $vault 'Sources\Episodes'
$capHome = $env:MERIDIAN_MEM_CAPTURE_HOME
New-Item -ItemType Directory -Force -Path $capHome | Out-Null
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[Nightly]]**: runs at 03:30. (stated)`n  answers: when?`n  atoms: 03:30", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
function Read-U([string]$p) { if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p, $Utf8) } else { '' } }
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path -LiteralPath $f) { @([IO.File]::ReadAllLines($f)).Count } else { 0 } }
function Reset-Calls { if (Test-Path -LiteralPath $env:FAKE_CLAUDE_LOG) { Remove-Item -Recurse -Force -LiteralPath $env:FAKE_CLAUDE_LOG } }
function New-Vault([string]$Name) { $v = Join-Path $sb $Name; New-Item -ItemType Directory -Force -Path (Join-Path $v 'Sources\inbox') | Out-Null; $v }
function Use-Projects([string]$Name) { $p = Join-Path $sb "$Name\C--proj"; New-Item -ItemType Directory -Force -Path $p | Out-Null; $env:MERIDIAN_MEM_CAPTURE_PROJECTS = Join-Path $sb $Name; $p }
function TLine([string]$type, [string]$sid, [string]$content, [string]$ts, [string]$Entry = 'cli', [string]$Cwd = '') {
  $c = ConvertTo-Json -Compress -InputObject $content
  $cw = if ($Cwd) { ',"cwd":' + (ConvertTo-Json -Compress -InputObject $Cwd) } else { '' }
  '{"type":"' + $type + '","entrypoint":"' + $Entry + '","sessionId":"' + $sid + '"' + $cw + ',"timestamp":"' + $ts + '","message":{"role":"' + $type + '","content":' + $c + '}}'
}
# A transcript of alternating user and assistant turns, idle $IdleMinutes (30: past the 15 min a backfill waits).
function New-Session([string]$Dir, [string]$sid, [string[]]$Texts, [double]$IdleMinutes = 30, [string]$Ts = '2026-12-03T12:00:00.000Z', [string]$Entry = 'cli', [string]$Cwd = 'C:\Work\Proj') {
  $p = Join-Path $Dir "$sid.jsonl"
  $i = 0
  $lines = foreach ($x in $Texts) { $i++; TLine $(if ($i % 2) { 'user' } else { 'assistant' }) $sid $x $Ts $Entry $(if ($i -eq 1) { $Cwd } else { '' }) }
  [IO.File]::WriteAllText($p, ($lines -join "`n") + "`n", $Utf8)
  Set-Idle $p $IdleMinutes
  $p
}
function Grow([string]$p, [string]$sid, [string[]]$Texts, [string]$Ts = '2026-12-04T12:00:00.000Z') {
  $i = 0
  $lines = foreach ($x in $Texts) { $i++; TLine $(if ($i % 2) { 'user' } else { 'assistant' }) $sid $x $Ts }
  [IO.File]::AppendAllText($p, ($lines -join "`n") + "`n", $Utf8)
  Set-Idle $p 30
}
function Set-Idle([string]$p, [double]$IdleMinutes) { (Get-Item -LiteralPath $p).LastWriteTime = (Get-Date).AddMinutes(-$IdleMinutes) }
function Copy-Fixture([string]$Dir, [string]$Name, [string]$sid) { $p = Join-Path $Dir "$sid.jsonl"; Copy-Item (Join-Path $Fixtures $Name) $p; Set-Idle $p 30; $p }
# Every file under a folder: path, size, hash and write time. Equal snapshots: nothing was written.
function Snap([string]$Dir) {
  if (-not (Test-Path -LiteralPath $Dir)) { return '<none>' }
  (@(Get-ChildItem -LiteralPath $Dir -Recurse -File | Sort-Object FullName | ForEach-Object {
        "$($_.FullName.Substring($Dir.Length))|$($_.Length)|$((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash)|$($_.LastWriteTimeUtc.Ticks)" })) -join "`n"
}
function Episodes([string]$V, [string]$id8) { @(Get-ChildItem -LiteralPath (Join-Path $V 'Sources\Episodes') -File -Filter "*-$id8*.md" -ErrorAction SilentlyContinue) }
function Entry($Res, [string]$sid) { @($Res.Plan | Where-Object { $_.Id -eq $sid })[0] }
function Raw-Ledger([string]$Dir, [string]$sid) { ConvertFrom-Json -InputObject (Read-U (Join-Path $Dir "$sid.json")) }
function Hold([string]$Name) {
  $j = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 120 } -ArgumentList $Name
  $t0 = Get-Date; while (-not ((Receive-Job $j -Keep) -contains 'held') -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
  $j
}

# ---- the user's exclusion files, all three -----------------------------------------------------------
Copy-Item (Join-Path $Fixtures 'session-exclude-patterns.txt') (Join-Path $capHome 'session-exclude-patterns.txt')
[IO.File]::WriteAllText((Join-Path $capHome 'capture-exclude.txt'), "C:\Secret`n", $Utf8)
$idD = 'd0d0d0d0-1111-2222-3333-444444444444'   # named whole in episode-exclude.txt
$idE = 'e0e0e0e0-1111-2222-3333-444444444444'   # named by an 8-character prefix
[IO.File]::WriteAllText((Join-Path $capHome 'episode-exclude.txt'), "# private sessions`n$idD`ne0e0e0e0`n", $Utf8)

# ---- phase 1: a scratch run (its own vault and ledger folder) and its dry run --------------------------
$proj = Use-Projects 'projects'
$idA = 'a0a0a0a0-1111-2222-3333-444444444444'   # interactive, never captured: a new Episode
$tA = New-Session $proj $idA @(
  'we decided the nightly runs at 03:30; my notes <private>PRIVATE-START',
  'PRIVATE-END</private> Noted: nightly at 03:30.',
  'the db is psql --password Sup3rS3cret -h db1 and {"api_key":"zzJSONkey998877"}',
  'ok, I will not repeat those.',
  'export GITHUB_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789 then ship it')
$idB = 'dddddddd-1111-2222-3333-444444444444'   # an Acme worker: excluded by a session rule
$tB = Copy-Fixture $proj 'session-acme-worker.jsonl' $idB
$idFm = 'cccccccc-1111-2222-3333-444444444444'  # the coordinator: kept by keep-agent:
$null = Copy-Fixture $proj 'session-coordinator.jsonl' $idFm
$idC = 'c0c0c0c0-1111-2222-3333-444444444444'   # in a project capture-exclude.txt names
$null = New-Session $proj $idC @('SECRET-PROJECT words', 'ok') -Cwd 'C:\Secret\Proj'
$null = New-Session $proj $idD @('EPISODE-EXCLUDED-D words', 'ok')
$null = New-Session $proj $idE @('EPISODE-EXCLUDED-E words', 'ok')
$idF = 'bbbbbbbb-1111-2222-3333-444444444444'   # headless (sdk-cli)
$null = Copy-Fixture $proj 'session-sdk.jsonl' $idF
$idK = 'f0f0f0f0-1111-2222-3333-444444444444'   # written to a minute ago: live capture's, not the backfill's
$null = New-Session $proj $idK @('ACTIVE-K still typing', 'ok') -IdleMinutes 1
$idI = '10101010-1111-2222-3333-444444444444'   # a ledger shaped like the 74: offset < seen = Length, no ep, no ex
$tI = New-Session $proj $idI @('SHORT-I a one-line decision: use port 8080', 'ok')
$lenI = (Get-Item -LiteralPath $tI).Length
$idG = '20202020-1111-2222-3333-444444444444'   # captured live already: its Episode is present
$tG = New-Session $proj $idG @('PRESENT-G captured live', 'ok')

# Live capture of A into another vault, to compare with; G into the scratch vault, so its Episode is present.
$liveVault = New-Vault 'live'
$env:MERIDIAN_MEM_VAULT_PATH = $liveVault
T 'setup: live capture writes A''s Episode' ((Invoke-Capture $tA 'test') -eq 'written')
$env:MERIDIAN_MEM_VAULT_PATH = $vault
T 'setup: live capture writes G''s Episode' ((Invoke-Capture $tG 'test') -eq 'written')
Reset-Calls

$scratch = Join-Path $sb 'scratch'
$scratchLedger = Join-Path $scratch 'ledger'
New-Item -ItemType Directory -Force -Path $scratchLedger | Out-Null
[IO.File]::WriteAllText((Join-Path $scratchLedger "$idI.json"), "{`"offset`":10,`"seen`":$lenI,`"ts`":`"2026-11-01T00:00:00`"}", $Utf8)
$realLedger = Join-Path $capHome 'ledger'
$snapVault = Snap $vault; $snapScratch = Snap $scratch; $snapReal = Snap $realLedger

# -DryRun: lists, writes nothing.
$dry = Invoke-Backfill -Vault $vault -LedgerDir $scratchLedger -DryRun
T 'dry run: not refused' (-not $dry.Refused)
$e = Entry $dry $idA
T 'dry run: A is selected and new' ($e.Status -eq 'selected' -and -not $e.Present)
T 'dry run: A lists its kind, user turns and bytes' ($e.Kind -eq 'cli' -and $e.UserTurns -eq 3 -and $e.Bytes -eq (Get-Item -LiteralPath $tA).Length)
T 'dry run: A gives the size of its Episode text' ($e.EpisodeBytes -gt 100)
$e = Entry $dry $idFm
T 'dry run: the coordinator is selected, its agent setting in its kind' ($e.Status -eq 'selected' -and $e.Kind -eq 'cli agent=acme-orchestrator:coordinator')
T 'dry run: G is selected, its Episode already present, nothing to add' ((Entry $dry $idG).Status -eq 'selected' -and (Entry $dry $idG).Present -and (Entry $dry $idG).GapBytes -eq 0)
T 'dry run: I (the 74 shape) is selected and new' ((Entry $dry $idI).Status -eq 'selected' -and -not (Entry $dry $idI).Present)
foreach ($c in @(@($idB, 'session-rule'), @($idC, 'excluded-project'), @($idD, 'episode-exclude'), @($idE, 'episode-exclude'), @($idF, 'entrypoint'), @($idK, 'active'))) {
  $x = Entry $dry $c[0]
  T "dry run: $($c[0].Substring(0, 8)) is excluded, reason $($c[1])" ($x.Status -eq 'excluded' -and $x.Reason -eq $c[1])
}
$lines = @(Format-BackfillReport $dry)
T 'dry run report: a selected line with id, kind, user turns and bytes' (@($lines | Where-Object { $_ -like "selected`t$idA`tcli`t3`t$((Get-Item -LiteralPath $tA).Length)`t*" }).Count -eq 1)
T 'dry run report: an excluded line with its reason' (@($lines | Where-Object { $_ -ceq "excluded`t$idB`tsession-rule" }).Count -eq 1)
T 'dry run report: the present Episode is named' (@($lines | Where-Object { $_ -like "selected`t$idG`t*`tpresent`t0`t*" }).Count -eq 1)
T 'dry run report: a summary line' (@($lines | Where-Object { $_ -like 'summary selected=4 new=3 present=1 excluded=6 *' }).Count -eq 1)
T 'dry run: the vault is untouched' ((Snap $vault) -ceq $snapVault)
T 'dry run: the ledger folder is untouched (an old ledger is not even rewritten as v 2)' ((Snap $scratch) -ceq $snapScratch)
T 'dry run: the capture home''s ledger is untouched' ((Snap $realLedger) -ceq $snapReal)
T 'dry run: no model call' ((Calls) -eq 0)

# The run.
$res = Invoke-Backfill -Vault $vault -LedgerDir $scratchLedger
T 'run: not refused' (-not $res.Refused)
$fA = @(Episodes $vault 'a0a0a0a0')
$fLive = @(Episodes $liveVault 'a0a0a0a0')
T 'run: A gets one Episode file' ($fA.Count -eq 1 -and $fLive.Count -eq 1 -and $fA[0].Name -eq $fLive[0].Name)
T 'run: redaction is byte-identical to live capture (the whole file)' ([IO.File]::ReadAllBytes($fA[0].FullName).Length -gt 0 -and ((Get-FileHash -LiteralPath $fA[0].FullName).Hash -eq (Get-FileHash -LiteralPath $fLive[0].FullName).Hash))
$ta = Read-U $fA[0].FullName
T 'run: the secrets are gone' (-not ($ta.Contains('Sup3rS3cret') -or $ta.Contains('zzJSONkey998877') -or $ta.Contains('ghp_abcdefghij') -or $ta.Contains('PRIVATE-START') -or $ta.Contains('PRIVATE-END')))
T 'run: the section is dated by its turns' ($ta.Contains('## Session 2026-12-03 ') -and $fA[0].Name.StartsWith('2026-12-03-'))
T 'run: I (the 74 shape) gets its Episode' ((Episodes $vault '10101010').Count -eq 1)
T 'run: the coordinator gets its Episode' ((Episodes $vault 'cccccccc').Count -eq 1)
foreach ($c in @(@($idB, 'session rule'), @($idC, 'capture-exclude.txt project'), @($idD, 'episode-exclude.txt id'), @($idE, 'episode-exclude.txt prefix'), @($idF, 'headless'), @($idK, 'active'))) {
  T "run: no Episode for the $($c[1]) session" ((Episodes $vault $c[0].Substring(0, 8)).Count -eq 0)
}
T 'run: G''s present Episode is not rewritten' (@(Episodes $vault '20202020').Count -eq 1 -and ((Read-U (Episodes $vault '20202020')[0].FullName).Split([string[]]@('## Session '), 'None').Count -eq 2))
T 'run: the excluded worker''s words are nowhere in the vault' (-not (@(Get-ChildItem -LiteralPath $eps -File | Where-Object { (Read-U $_.FullName).Contains('WORKER-TURN') }).Count))
foreach ($s in $idA, $idI, $idG, $idFm) {
  $j = Raw-Ledger $scratchLedger $s
  $end = (Get-Item -LiteralPath (Join-Path $proj "$s.jsonl")).Length
  T "run: ledger of $($s.Substring(0, 8)) is ep = ex = offset = seen = file end" ($j.v -eq 2 -and $j.ep -eq $end -and $j.ex -eq $end -and $j.offset -eq $end -and $j.seen -eq $end)
}
T 'run: excluded sessions get no ledger in the scratch folder' (-not (Test-Path -LiteralPath (Join-Path $scratchLedger "$idB.json")) -and -not (Test-Path -LiteralPath (Join-Path $scratchLedger "$idK.json")))
T 'run: the capture home''s ledger is untouched (a separate ledger folder)' ((Snap $realLedger) -ceq $snapReal)
T 'run: no model call' ((Calls) -eq 0)
T 'run: no inbox file' (@(Get-ChildItem -LiteralPath (Join-Path $vault 'Sources\inbox') -File).Count -eq 0)
# The manifest and the ledger backup.
T 'run: a manifest' ($res.Manifest -and (Test-Path -LiteralPath $res.Manifest))
$m = ConvertFrom-Json -InputObject (Read-U $res.Manifest)
T 'manifest: next to the ledger folder, not in the vault' ((Split-Path -Parent (Split-Path -Parent $res.Manifest)) -eq $scratch)
T 'manifest: status done, vault and ledger folder named' ($m.status -eq 'done' -and $m.vault -eq $vault -and $m.ledger_dir -eq $scratchLedger)
$files = @($m.files | ForEach-Object { $_.path })
T 'manifest: the 3 files written, each as new' ($files.Count -eq 3 -and @($m.files | Where-Object { $_.action -ne 'new' }).Count -eq 0 -and $files -contains ('Sources/Episodes/' + $fA[0].Name))
T 'manifest: one entry per selected session, with its outcome' (@($m.sessions).Count -eq 4 -and (@($m.sessions | Where-Object { $_.session -eq $idG })[0].outcome -eq 'present'))
$bk = Join-Path (Split-Path -Parent $res.Manifest) 'ledger'
T 'backup: the ledger as it was before the run' ((Read-U (Join-Path $bk "$idI.json")) -ceq "{`"offset`":10,`"seen`":$lenI,`"ts`":`"2026-11-01T00:00:00`"}")

# A second backfill writes nothing.
$snapVault = Snap $vault; $snapLed = Snap $scratchLedger
$res2 = Invoke-Backfill -Vault $vault -LedgerDir $scratchLedger
T 'second run: the vault is unchanged' ((Snap $vault) -ceq $snapVault)
T 'second run: the ledger folder is unchanged' ((Snap $scratchLedger) -ceq $snapLed)
T 'second run: nothing to do, so no manifest and no backup' (-not $res2.Manifest -and @(Get-ChildItem -LiteralPath $scratch -Directory -Filter 'backfill-*').Count -eq 1)
T 'second run: every selected session is present' (@($res2.Plan | Where-Object { $_.Status -eq 'selected' -and -not $_.Present }).Count -eq 0)

# ---- phase 2: after a backfill, -Sweep queues no extract and calls no model ----------------------
$proj2 = Use-Projects 'projects2'
$v2 = New-Vault 'vault2'
$env:MERIDIAN_MEM_VAULT_PATH = $v2
$n1 = '30303030-1111-2222-3333-444444444444'   # no ledger
$t1 = New-Session $proj2 $n1 @('NEW-1 never captured', 'ok', 'more', 'ok')
$n2 = '40404040-1111-2222-3333-444444444444'   # an older ledger, and the transcript grew after it
$t2 = New-Session $proj2 $n2 @('OLD-2 captured before the split', 'ok')
$len2 = (Get-Item -LiteralPath $t2).Length
Write-Text (Get-LedgerPath $n2) "{`"offset`":$len2,`"seen`":$len2,`"ep`":$len2,`"ts`":`"2026-11-01T00:00:00`"}"
Grow $t2 $n2 @('GROWN-2 after', 'ok')
$n3 = '50505050-1111-2222-3333-444444444444'   # the 74 shape
$t3 = New-Session $proj2 $n3 @('SHORT-3', 'ok')
Write-Text (Get-LedgerPath $n3) "{`"offset`":5,`"seen`":$((Get-Item -LiteralPath $t3).Length),`"ts`":`"2026-11-01T00:00:00`"}"
$env:MERIDIAN_MEM_CAPTURE_IDLE_HOURS = '0.1'
$env:MERIDIAN_MEM_CAPTURE_SWEEP_PIECES = '50'
T 'control: before the backfill, the sweep would take the new and the grown session' (@(Find-Pending -Max 20 | ForEach-Object { $_.BaseName }) -contains $n1 -and @(Find-Pending -Max 20 | ForEach-Object { $_.BaseName }) -contains $n2)
Reset-Calls
$r = Invoke-Backfill -Vault $v2 -LedgerDir (Join-Path $capHome 'ledger')
T 'backfill into the capture home''s ledger: not refused, 3 new Episodes' (-not $r.Refused -and @($r.Plan | Where-Object { $_.Status -eq 'selected' -and -not $_.Present }).Count -eq 3)
T 'after the backfill: nothing pending' (@(Find-Pending -Max 20).Count -eq 0)
Invoke-Sweep
Invoke-Sweep
T 'after the backfill: two sweeps make 0 model calls (budget 50 pieces)' ((Calls) -eq 0)
T 'after the backfill: no extract file' (@(Get-ChildItem -LiteralPath (Join-Path $v2 'Sources\inbox') -File).Count -eq 0)
foreach ($s in $n1, $n2, $n3) { $l = Get-Ledger $s; T "after the backfill: $($s.Substring(0, 8)) has ep = ex" ($l.ep -eq $l.ex -and $l.ep -eq (Get-Item -LiteralPath (Join-Path $proj2 "$s.jsonl")).Length) }
T 'the grown older session''s Episode holds all its bytes' ((Read-U (Episodes $v2 '40404040')[0].FullName).Contains('OLD-2') -and (Read-U (Episodes $v2 '40404040')[0].FullName).Contains('GROWN-2'))
# New bytes after the backfill are live capture's again: an Episode section and one extract.
Grow $t1 $n1 @('AFTER-1 the session resumed', 'ok')
Invoke-Sweep
T 'after the backfill: bytes added later are captured and extracted as usual' ((Calls) -eq 1 -and (Read-U (Episodes $v2 '30303030')[0].FullName).Contains('AFTER-1'))
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_IDLE_HOURS, Env:\MERIDIAN_MEM_CAPTURE_SWEEP_PIECES

# ---- phase 3: a git vault; the backfill needs the ignore line, and replays what live capture passed over ---
$proj3 = Use-Projects 'projects3'
$gv = New-Vault 'gitvault'
& git -C $gv init -q 2>$null
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), ".claude-runs/`n", $Utf8)
$env:MERIDIAN_MEM_VAULT_PATH = $gv
$idH = '60606060-1111-2222-3333-444444444444'
$tH = New-Session $proj3 $idH @('EARLY-1 said before the ignore line existed', 'ok EARLY')
T 'not ignored: live capture skips it' ((Invoke-Capture $tH 'test') -eq 'skipped:not-ignored')
$ledDir = Join-Path $capHome 'ledger'
$snapL = Snap $ledDir; $snapG = Snap (Join-Path $gv 'Sources')
$r = Invoke-Backfill -Vault $gv -LedgerDir $ledDir
T 'not ignored: the backfill refuses' ($r.Refused -like '*not git-ignored*')
T 'not ignored: refused before writing (no Episode, ledger unchanged, no manifest)' ((Snap $ledDir) -ceq $snapL -and (Snap (Join-Path $gv 'Sources')) -ceq $snapG -and -not $r.Manifest)
T 'not ignored: the dry run refuses too' ((Invoke-Backfill -Vault $gv -LedgerDir $ledDir -DryRun).Refused -like '*not git-ignored*')
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), ".claude-runs/`n/Sources/Episodes/`n", $Utf8)
$endEarly = (Get-Item -LiteralPath $tH).Length
Grow $tH $idH @('LATE-2 said after the ignore line', 'ok LATE')
T 'ignored now: live capture writes the new bytes only' ((Invoke-Capture $tH 'test') -eq 'written' -and -not (Read-U (Episodes $gv '60606060')[0].FullName).Contains('EARLY-1'))
$r = Invoke-Backfill -Vault $gv -LedgerDir $ledDir -DryRun
T 'an extract still pending: the backfill leaves the session to live capture' ((Entry $r $idH).Status -eq 'excluded' -and (Entry $r $idH).Reason -eq 'extract-pending')
Reset-Calls
T 'the sweep-or-worker extract runs as usual' ((Invoke-Extract $tH 'test') -eq 'extracted' -and (Calls) -eq 1)
Reset-Calls
$fH = (Episodes $gv '60606060')[0].FullName
$before = Read-U $fH
$r = Invoke-Backfill -Vault $gv -LedgerDir $ledDir -DryRun
T 'dry run: H is present, with the passed-over bytes to add' ((Entry $r $idH).Status -eq 'selected' -and (Entry $r $idH).Present -and (Entry $r $idH).GapBytes -eq $endEarly)
$r = Invoke-Backfill -Vault $gv -LedgerDir $ledDir
$after = Read-U $fH
T 'replay: the passed-over bytes are added to the same file' (@(Episodes $gv '60606060').Count -eq 1 -and $after.StartsWith($before.TrimEnd()) -and $after.Contains('EARLY-1') -and $after.Contains('LATE-2'))
T 'replay: the added section names its bytes and is dated by its turns' ($after.Contains("## Session 2026-12-03 ") -and $after.Contains("(transcript bytes 0-$endEarly)"))
$ids = @([regex]::Matches($after, '(?m)^\^t([0-9]+)$') | ForEach-Object { [int]$_.Groups[1].Value })
T 'replay: turn anchors continue, with no gap or repeat' ($ids.Count -eq 4 -and (($ids -join ',') -eq '1,2,3,4'))
$m = ConvertFrom-Json -InputObject (Read-U $r.Manifest)
T 'replay: the manifest says append' (@($m.files).Count -eq 1 -and $m.files[0].action -eq 'append')
$bkE = Join-Path (Split-Path -Parent $r.Manifest) ('episodes\' + (Split-Path -Leaf $fH))
T 'replay: the Episode as it was is backed up before the append' ((Read-U $bkE) -ceq $before)
T 'replay: no model call' ((Calls) -eq 0)
$snapG = Snap $gv
$null = Invoke-Backfill -Vault $gv -LedgerDir $ledDir
T 'replay: a second backfill writes nothing' ((Snap $gv) -ceq $snapG)
T 'git: the Episode is ignored, nothing to stage' (-not ((& git -C $gv status --porcelain --untracked-files=all -- Sources/Episodes 2>$null) -join '') -and ((& git -C $gv status --porcelain --ignored -- Sources/Episodes 2>$null) -join '') -like '*Sources/Episodes*')

# ---- phase 4: refusals and guards ----------------------------------------------------------------------
$env:MERIDIAN_MEM_VAULT_PATH = $vault
$proj4 = Use-Projects 'projects4'
$idL = '70707070-1111-2222-3333-444444444444'
$tL = New-Session $proj4 $idL @('LOCKED-L words', 'ok')
$idM = '80808080-1111-2222-3333-444444444444'
$null = New-Session $proj4 $idM @('MIGRATION-M words', 'ok')
$scr4 = Join-Path $sb 'scratch4\ledger'
New-Item -ItemType Directory -Force -Path (Join-Path $sb 'scratch4\locks') | Out-Null
[IO.File]::WriteAllText((Join-Path $sb "scratch4\locks\$idL.lock"), '', $Utf8)
$r = Invoke-Backfill -Vault $vault -LedgerDir $scr4 -DryRun
T 'a session another worker holds is left alone (locked)' ((Entry $r $idL).Status -eq 'excluded' -and (Entry $r $idL).Reason -eq 'locked')
Remove-Item -LiteralPath (Join-Path $sb "scratch4\locks\$idL.lock")

$snap = Snap $vault
$j = Hold (Get-MigrationLockName $vault)
$r = Invoke-Backfill -Vault $vault -LedgerDir $scr4
T 'migration lock held: refused' ($r.Refused -like '*migration*')
T 'migration lock held: nothing written' ((Snap $vault) -ceq $snap -and -not (Test-Path -LiteralPath $scr4))
Stop-Job $j; Remove-Job $j -Force

$gdir = (& git -C $gv rev-parse --absolute-git-dir 2>$null).Trim()
[IO.File]::WriteAllText((Join-Path $gdir 'meridian-e124-apply.json'), '{}', $Utf8)
$snapG = Snap $gv
$r = Invoke-Backfill -Vault $gv -LedgerDir $scr4
T 'migration marker present: refused' ($r.Refused -like '*migration*')
T 'migration marker present: the dry run refuses too' ((Invoke-Backfill -Vault $gv -LedgerDir $scr4 -DryRun).Refused -like '*migration*')
T 'migration marker present: nothing written' ((Snap $gv) -ceq $snapG -and -not (Test-Path -LiteralPath $scr4))
Remove-Item -LiteralPath (Join-Path $gdir 'meridian-e124-apply.json')

$rulesFile = Join-Path $capHome 'session-exclude-patterns.txt'
$keep = Read-U $rulesFile
[IO.File]::WriteAllText($rulesFile, "first:(?<=x)y`n", $Utf8)
$r = Invoke-Backfill -Vault $vault -LedgerDir $scr4
T 'an unusable session rule: refused, nothing written' ($r.Refused -like '*session rule*' -and -not (Test-Path -LiteralPath $scr4))
[IO.File]::WriteAllText($rulesFile, $keep, $Utf8)

# ---- the command line ----------------------------------------------------------------------------------
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Backfill -Vault $vault 2>&1
T 'cli: -Backfill with no -LedgerDir is refused, exit 1' ($LASTEXITCODE -eq 1 -and (($out -join "`n") -like '*-LedgerDir*'))
$out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Backfill -DryRun -Vault $vault -LedgerDir $scr4 2>&1 | ForEach-Object { "$_" })
T 'cli: -Backfill -DryRun exits 0' ($LASTEXITCODE -eq 0)
T 'cli: the dry run prints a selected line per session and a summary' (@($out | Where-Object { $_ -like "selected`t$idL`tcli`t1`t*" }).Count -eq 1 -and @($out | Where-Object { $_ -like 'summary selected=2 *' }).Count -eq 1)
T 'cli: the dry run wrote nothing' (-not (Test-Path -LiteralPath $scr4))
$out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $script -Backfill -Vault $vault -LedgerDir $scr4 2>&1 | ForEach-Object { "$_" })
T 'cli: -Backfill exits 0 and names its manifest' ($LASTEXITCODE -eq 0 -and @($out | Where-Object { $_ -like 'manifest *manifest.json' }).Count -eq 1)
T 'cli: the Episodes are written' ((Episodes $vault '70707070').Count -eq 1 -and (Episodes $vault '80808080').Count -eq 1)

# ---- a session live capture writes between the plan and the write is left alone ----------------------------
$proj5 = Use-Projects 'projects5'
$idN = '90909090-1111-2222-3333-444444444444'
$tN = New-Session $proj5 $idN @('RACE-N words', 'ok')
$plan = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch5\ledger') -DryRun
$eN = Entry $plan $idN
T 'race: planned as new' ($eN.Status -eq 'selected' -and -not $eN.Present)
T 'race: live capture writes its Episode after the plan' ((Invoke-Capture $tN 'test') -eq 'written')
$fl = New-Object Collections.Generic.List[object]
T 'race: the write sees the change and writes nothing (skipped:changed)' ((Write-BackfillSession $eN $vault $fl) -eq 'skipped:changed' -and $fl.Count -eq 0)
T 'race: the Episode holds one section, not two' (((Read-U (Episodes $vault '90909090')[0].FullName).Split([string[]]@('## Session '), 'None').Count -eq 2))
# ==== dry run, ledger, backup, days ==============================================================
# A hash of every file and folder under the sandbox but the profile (where PowerShell keeps its own caches).
function Tree-Hash {
  $items = @(Get-ChildItem -LiteralPath $sb -Recurse -Force | Where-Object { $_.FullName -notlike "$sb\profile*" } | Sort-Object FullName | ForEach-Object {
      $rel = $_.FullName.Substring($sb.Length)
      if ($_.PSIsContainer) { "D|$rel" } else { "F|$rel|$($_.Length)|$((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash)|$($_.LastWriteTimeUtc.Ticks)" } })
  $ms = New-Object IO.MemoryStream (, $Utf8.GetBytes($items -join "`n"))
  (Get-FileHash -InputStream $ms -Algorithm SHA256).Hash
}

# ---- a dry run writes nothing, not even runs.jsonl, when capture-exclude.txt has an unusable rule --------
$proj6 = Use-Projects 'projects6'
$idQ = 'a1a1a1a1-1111-2222-3333-444444444444'
$null = New-Session $proj6 $idQ @('DRYRUN-Q words', 'ok')
$cx = Join-Path $capHome 'capture-exclude.txt'
$cxKeep = Read-U $cx
[IO.File]::WriteAllText($cx, "C:\Secret`nSecretWord`n", $Utf8)
$script:WarnedRules = @{}   # as in a fresh process: the bare word has never been warned about
$h0 = Tree-Hash
$r = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch6\ledger') -DryRun
T 'the dry run with an unusable capture-exclude rule is not refused' (-not $r.Refused -and (Entry $r $idQ).Status -eq 'selected')
T 'the dry run wrote nothing anywhere (tree hash, runs.jsonl included)' ((Tree-Hash) -ceq $h0)
$lines = @(Format-BackfillReport $r)
T 'the unusable rule is named in the report instead' (@($lines | Where-Object { $_ -like '# rules capture-exclude.txt: 2 rules, 1 unusable*SecretWord*' }).Count -eq 1)
$out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $CaptureDir 'brain-capture.ps1') -Backfill -DryRun -Vault $vault -LedgerDir (Join-Path $sb 'scratch6\ledger') 2>&1 | ForEach-Object { "$_" })
T 'the command-line dry run exits 0' ($LASTEXITCODE -eq 0)
T 'the command-line dry run wrote nothing anywhere (tree hash)' ((Tree-Hash) -ceq $h0)
T 'the command-line dry run names the unusable rule' (@($out | Where-Object { $_ -like '# rules capture-exclude.txt: *SecretWord*' }).Count -eq 1)

# ---- the dry run names the rule files it read, and flags sessions whose cwd is gone ---------------------
T 'the session rule file is named with its rule count' (@($lines | Where-Object { $_ -match '^# rules session-exclude-patterns\.txt: [1-9][0-9]* rules \(' }).Count -eq 1)
T 'the episode-exclude file is named with its entries' (@($lines | Where-Object { $_ -like '# rules episode-exclude.txt: 2 entries (*' }).Count -eq 1)
$idR = 'b1b1b1b1-1111-2222-3333-444444444444'
$null = New-Session $proj6 $idR @('CWD-HERE-R words', 'ok') -Cwd $sb
$r = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch6\ledger') -DryRun
T 'a session whose cwd no longer exists is flagged' ((Entry $r $idQ).Cwd -eq 'gone')
T 'a session whose cwd exists is not' ((Entry $r $idR).Cwd -eq 'ok')
$lines = @(Format-BackfillReport $r)
T 'the report line carries the flag' (@($lines | Where-Object { $_ -like "selected`t$idQ`t*`tcwd-gone" }).Count -eq 1 -and @($lines | Where-Object { $_ -like "selected`t$idR`t*`tcwd-ok" }).Count -eq 1)
T 'the summary counts them' (@($lines | Where-Object { $_ -like 'summary *cwd-gone=1*' }).Count -eq 1)
$sr = Join-Path $capHome 'session-exclude-patterns.txt'
Rename-Item -LiteralPath $sr 'session-exclude-patterns.off'
$lines = @(Format-BackfillReport (Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch6\ledger') -DryRun))
T 'no session rule file: the dry run says none' (@($lines | Where-Object { $_ -like '# rules session-exclude-patterns.txt: none*' }).Count -eq 1)
Rename-Item -LiteralPath (Join-Path $capHome 'session-exclude-patterns.off') 'session-exclude-patterns.txt'
[IO.File]::WriteAllText($cx, $cxKeep, $Utf8)

# ---- a -LedgerDir whose backup would land inside the vault is refused -----------------------------------
$snap = Snap $vault
foreach ($ld in @((Join-Path $vault 'sub\ledger'), (Join-Path $vault 'ledger'), (Join-Path $vault.ToUpperInvariant() 'x\ledger'))) {
  $r = Invoke-Backfill -Vault $vault -LedgerDir $ld
  T "-LedgerDir $($ld.Substring($sb.Length)) is refused (its backup would be in the vault)" ($r.Refused -like '*inside the vault*' -and -not $r.Manifest)
}
T 'the dry run refuses it too' ((Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $vault 'sub\ledger') -DryRun).Refused -like '*inside the vault*')
T 'nothing was written to the vault' ((Snap $vault) -ceq $snap)

# ---- the ledger is set before the Episode is written; a sweep after a failure neither duplicates nor calls -
$proj7 = Use-Projects 'projects7'
$idS = 'c1c1c1c1-1111-2222-3333-444444444444'
$tS = New-Session $proj7 $idS @('KILLED-S said once', 'ok', 'more', 'ok')
$led7 = Join-Path $capHome 'ledger'
$keepWE = ${function:Write-Episode}
${function:Write-Episode} = { throw 'killed between the ledger and the Episode' }
$r = Invoke-Backfill -Vault $vault -LedgerDir $led7
${function:Write-Episode} = $keepWE
T 'the interrupted session fails' ((Entry $r $idS).Outcome -like 'failed:*')
T 'its ledger is already at the file end' (Test-LedgerAt $idS (Get-Item -LiteralPath $tS).Length)
$env:MERIDIAN_MEM_CAPTURE_IDLE_HOURS = '0.1'
Reset-Calls
T 'live capture has nothing pending for it' (-not (@(Find-Pending -Max 20 | ForEach-Object { $_.BaseName }) -contains $idS))
Invoke-Sweep
T 'a sweep after the failure writes no section and makes no model call' ((Episodes $vault 'c1c1c1c1').Count -eq 0 -and (Calls) -eq 0)
$r = Invoke-Backfill -Vault $vault -LedgerDir $led7
$fS = @(Episodes $vault 'c1c1c1c1')
T 'the re-run writes the Episode, one section' ((Entry $r $idS).Outcome -eq 'written' -and $fS.Count -eq 1 -and ((Read-U $fS[0].FullName).Split([string[]]@('## Session '), 'None').Count -eq 2))
Invoke-Sweep
T 'a sweep after the re-run still makes no model call and adds no section' ((Calls) -eq 0 -and ((Read-U $fS[0].FullName).Split([string[]]@('## Session '), 'None').Count -eq 2))
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_IDLE_HOURS

# ---- the backup holds the ledgers of the manifest's sessions only, and the manifest says how to roll back --
$m = ConvertFrom-Json -InputObject (Read-U $r.Manifest)
$bkL = @(Get-ChildItem -LiteralPath (Join-Path $r.Backup 'ledger') -File | ForEach-Object { $_.Name })
T 'the capture home holds other sessions'' ledgers' (@(Get-ChildItem -LiteralPath $led7 -File).Count -gt 3)
T 'the backup holds only the manifest session''s ledger' ($bkL.Count -eq 1 -and $bkL[0] -eq "$idS.json")
T 'each manifest session names its ledger backup' (@($m.sessions).Count -eq 1 -and $m.sessions[0].ledger_backup -eq "ledger/$idS.json")
T 'the manifest''s rollback restores the manifest sessions'' ledgers only' ($m.rollback -like '*manifest*sessions*only*')
$proj8 = Use-Projects 'projects8'
$idU = 'd1d1d1d1-1111-2222-3333-444444444444'
$null = New-Session $proj8 $idU @('NO-LEDGER-U words', 'ok')
$r = Invoke-Backfill -Vault $vault -LedgerDir $led7
$m = ConvertFrom-Json -InputObject (Read-U $r.Manifest)
T 'a session that had no ledger has none to restore (delete it on rollback)' ($null -eq $m.sessions[0].ledger_backup -and -not (Test-Path -LiteralPath (Join-Path $r.Backup "ledger\$idU.json")))
T 'the README says to restore the manifest sessions'' ledgers only' ((Read-U (Join-Path (Split-Path -Parent $CaptureDir) 'README.md')) -like '*ledger files of the manifest''s sessions only*')

# ---- a gap is split at local-day boundaries, one dated section per day ----------------------------------
$proj9 = Use-Projects 'projects9'
$idP = 'e1e1e1e1-1111-2222-3333-444444444444'
$tP = New-Session $proj9 $idP @('DAY-ONE first words', 'ok one') -Ts '2026-12-03T12:00:00.000Z'
$cut1 = (Get-Item -LiteralPath $tP).Length
Grow $tP $idP @('DAY-TWO resumed', 'ok two') -Ts '2026-12-04T12:00:00.000Z'
$cut2 = (Get-Item -LiteralPath $tP).Length
Grow $tP $idP @('DAY-THREE resumed again', 'ok three') -Ts '2026-12-05T12:00:00.000Z'
$endP = (Get-Item -LiteralPath $tP).Length
$r = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch9\ledger') -DryRun
T 'the dry run plans three pieces, one per day' (@((Entry $r $idP).Gaps).Count -eq 3)
$r = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch9\ledger')
$fP = @(Episodes $vault 'e1e1e1e1')
$tp = Read-U $fP[0].FullName
T 'one Episode file, named by the first day' ($fP.Count -eq 1 -and $fP[0].Name.StartsWith('2026-12-03-'))
T 'three sections, the first dated by the first day, bytes 0 to its end' ($tp -match "## Session 2026-12-03 \d\d:\d\d \(transcript bytes 0-$cut1\)" -and ($tp.Split([string[]]@('## Session '), 'None').Count -eq 4))
T 'the second and third days' ($tp -match "## Session 2026-12-04 \d\d:\d\d \(transcript bytes $cut1-$cut2\)" -and $tp -match "## Session 2026-12-05 \d\d:\d\d \(transcript bytes $cut2-$endP\)")
T 'each day''s words sit under its own heading' ($tp.IndexOf('DAY-ONE') -lt $tp.IndexOf('## Session 2026-12-04') -and $tp.IndexOf('DAY-TWO') -gt $tp.IndexOf('## Session 2026-12-04') -and $tp.IndexOf('DAY-THREE') -gt $tp.IndexOf('## Session 2026-12-05'))
$ids = @([regex]::Matches($tp, '(?m)^\^t([0-9]+)$') | ForEach-Object { [int]$_.Groups[1].Value })
T 'turn anchors run across the sections' (($ids -join ',') -eq '1,2,3,4,5,6')
$m = ConvertFrom-Json -InputObject (Read-U $r.Manifest)
T 'the manifest lists the three pieces' (@($m.sessions[0].gaps).Count -eq 3)
$snapV = Snap $vault
$r2 = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch9\ledger')
T 'a second run writes nothing' ((Snap $vault) -ceq $snapV -and -not $r2.Manifest)
# ---- \\?\ and \\.\ cwds make the exclusion check throw; that session is skipped -----
# with a reason that carries the message, and the rest of the plan goes on.
$projN = Use-Projects 'projects-n1'
$idN1 = '30303030-1111-2222-3333-444444444444'
$null = New-Session $projN $idN1 @('DEVICE-PATH-N1 words', 'ok') -Cwd '\\?\C:\Work\Proj'
$idN2 = '40404040-1111-2222-3333-444444444444'
$null = New-Session $projN $idN2 @('PLAIN-N2 words', 'ok')
$idN3 = '50505050-1111-2222-3333-444444444444'
$null = New-Session $projN $idN3 @('DEVICE-PATH-N3 words', 'ok') -Cwd '\\.\C:\Work'
$rn = $null
try { $rn = Invoke-Backfill -Vault $vault -LedgerDir (Join-Path $sb 'scratch-n1\ledger') -DryRun } catch { "  (threw: $($_.Exception.Message))" }
T 'n1: \\?\ and \\.\ cwds do not abort the plan' ($null -ne $rn -and -not $rn.Refused)
foreach ($id in $idN1, $idN3) {
  $x = if ($rn) { Entry $rn $id } else { $null }
  T "n1: $($id.Substring(0, 8)) is excluded, reason error with its message" ($null -ne $x -and $x.Status -eq 'excluded' -and $x.Reason -match '^error: \S' -and $x.Reason -notmatch "[`t`r`n]")
  "  (reason: $(if ($x) { $x.Reason }))"
}
T 'n1: the other session is still selected' ($null -ne $rn -and (Entry $rn $idN2).Status -eq 'selected')
$lines = if ($rn) { @(Format-BackfillReport $rn) } else { @() }
T 'the report line carries the message' (@($lines | Where-Object { $_ -like "excluded`t$idN1`terror: ?*" }).Count -eq 1)
T 'the summary counts the error rows' (@($lines | Where-Object { $_ -like 'summary *error=2*' }).Count -eq 1)
"  (summary: $(@($lines | Where-Object { $_ -like 'summary *' }) -join ' / '))"
Done
