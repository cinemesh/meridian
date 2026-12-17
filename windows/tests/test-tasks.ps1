. (Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\tests\common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$TasksDir = Join-Path (Split-Path -Parent $PSScriptRoot) 'tasks'
. (Join-Path $TasksDir 'tasks-lib.ps1')
$sb = New-Sandbox
$v = $env:MERIDIAN_MEM_VAULT_PATH
function New-Task([string]$Rel, [string]$Status, [string]$Updated, [string]$Extra = '', [string]$NL = "`n") {
  $p = Join-Path $v $Rel
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $p) | Out-Null
  $t = (@('---', 'type: task', 'date: 2026-09-01', "updated: $Updated", "status: $Status") + $(if ($Extra) { @($Extra) } else { @() }) + @('---', '', '## For future agent', '', 'body text', '')) -join $NL
  [IO.File]::WriteAllText($p, $t, $Utf8); $p
}
$today = '2026-10-26'

# Library
$p = New-Task 'Tasks/Agent/Crlf one.md' 'open' '2026-10-20' 'owner: agent' "`r`n"
$n = Read-Note $p
T 'reads frontmatter fields' ((Get-Field $n.Front 'status') -eq 'open' -and (Get-Field $n.Front 'owner') -eq 'agent')
$n.Front = Set-Field $n.Front 'status' 'done'
$n.Front = Set-Field $n.Front 'archived' '2026-10-26'
Write-Note $p $n
$back = [IO.File]::ReadAllText($p, $Utf8)
T 'Set-Field replaces and appends' ($back.Contains("status: done`r`n") -and $back.Contains("archived: 2026-10-26`r`n---"))
T 'CRLF file stays CRLF' (-not ($back -replace "`r`n", '').Contains("`n"))
Remove-Item $p

# Link rewrite on move
$a = New-Task 'Tasks/Agent/Alpha.md' 'open' '2026-10-25' 'owner: agent'
New-Task 'Tasks/Agent/Alphabet.md' 'open' '2026-10-25' 'owner: agent' | Out-Null
$ref = Join-Path $v 'Projects/P.md'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $ref) | Out-Null
[IO.File]::WriteAllText($ref, "see [[Tasks/Agent/Alpha]], [[Tasks/Agent/Alpha|the alpha]], [[Tasks/Agent/Alpha#Steps]] and [[Tasks/Agent/Alphabet]]`n", $Utf8)
$new = Move-Task $v 'Tasks/Agent/Alpha.md' 'Tasks/Archive'
$r = [IO.File]::ReadAllText($ref, $Utf8)
T 'Move-Task returns the new path' ($new -eq 'Tasks/Archive/Alpha.md' -and (Test-Path -LiteralPath (Join-Path $v $new)) -and -not (Test-Path -LiteralPath $a))
T 'plain, aliased and heading links follow the move' ($r -eq "see [[Tasks/Archive/Alpha]], [[Tasks/Archive/Alpha|the alpha]], [[Tasks/Archive/Alpha#Steps]] and [[Tasks/Agent/Alphabet]]`n")
Remove-Item (Join-Path $v 'Tasks') -Recurse -Force

# Tidy
$idle   = New-Task 'Tasks/Agent/Idle.md' 'open' '2026-10-05' 'owner: agent'
$fresh  = New-Task 'Tasks/Agent/Fresh.md' 'open' '2026-10-23' 'owner: agent'
$done   = New-Task 'Tasks/Agent/Done.md' 'done' '2026-10-25' 'owner: agent'
$hOld   = New-Task 'Tasks/Human/Old human.md' 'open' '2026-06-01' 'owner: human'
$hDone  = New-Task 'Tasks/Human/Human done.md' 'done' '2026-10-25' 'owner: human'
$hBad   = New-Task 'Tasks/Human/Sneaky.md' 'open' '2026-10-25' "owner: human`nsource: session abc"
$hBlock = New-Task 'Tasks/Human/Blocked.md' 'open' '2026-10-25' "owner: human`nsource: session abc`nreason: blocked"
$hOldBytes = [IO.File]::ReadAllBytes($hOld)
$tidy = Join-Path $TasksDir 'tasks-tidy.ps1'
$dry = & powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today -DryRun
T 'dry run changes nothing' ((Test-Path -LiteralPath $idle) -and (Test-Path -LiteralPath $done))
T 'dry run still reports' ((($dry -join "`n")).Contains('Idle'))
$out = (& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today) -join "`n"
$arch = Join-Path $v 'Tasks/Archive'
T 'agent task idle 21 days is archived' ((Test-Path -LiteralPath (Join-Path $arch 'Idle.md')) -and -not (Test-Path -LiteralPath $idle))
$ia = [IO.File]::ReadAllText((Join-Path $arch 'Idle.md'), $Utf8)
T 'archived task records date and reason' ($ia.Contains('archived: 2026-10-26') -and $ia.Contains('archived-reason: idle-14d'))
T 'recent agent task stays' (Test-Path -LiteralPath $fresh)
T 'done agent task is archived' ((Test-Path -LiteralPath (Join-Path $arch 'Done.md')) -and ([IO.File]::ReadAllText((Join-Path $arch 'Done.md'), $Utf8)).Contains('archived-reason: done'))
T 'old human task is never archived for age' (Test-Path -LiteralPath $hOld)
T 'human task bytes untouched' ([Convert]::ToBase64String([IO.File]::ReadAllBytes($hOld)) -eq [Convert]::ToBase64String($hOldBytes))
T 'human task marked done is archived' (Test-Path -LiteralPath (Join-Path $arch 'Human done.md'))
T 'agent-made human task without requested: is reported, not moved' ((Test-Path -LiteralPath $hBad) -and $out.Contains('WARN') -and $out.Contains('Sneaky'))
T 'a reason: blocked item without requested: raises no warning' ((Test-Path -LiteralPath $hBlock) -and -not ($out -match 'WARN.*Blocked'))
T 'the warning names both fields' ($out -match 'WARN human task made by an agent without requested: or reason: Sneaky')
T 'summary line' ($out -match 'tasks-tidy: archived \d+ agent, \d+ human; \d+ agent open; \d+ warning')

# Cap: 17 recent open agent tasks (none idle) -> the 2 least recently active (C16, C17) go
Remove-Item (Join-Path $v 'Tasks') -Recurse -Force
1..17 | ForEach-Object { New-Task ("Tasks/Agent/C{0:D2}.md" -f $_) 'open' ('2026-10-{0:D2}' -f [int](26 - [Math]::Floor($_ / 2))) 'owner: agent' | Out-Null }
& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today | Out-Null
T 'cap keeps 15 open agent tasks' (@(Get-ChildItem -LiteralPath (Join-Path $v 'Tasks/Agent') -Filter *.md).Count -eq 15)
T 'cap archives the least recently active' ((Test-Path -LiteralPath (Join-Path $v 'Tasks/Archive/C17.md')) -and ([IO.File]::ReadAllText((Join-Path $v 'Tasks/Archive/C17.md'), $Utf8)).Contains('archived-reason: cap'))
T 'tidy on a vault without the folders is a no-op' (((& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault (Join-Path $sb 'home') -Today $today) -join '') -match 'tasks-tidy: archived 0 agent, 0 human')

# -Task: archive one Agent card on request, touching nothing else
Remove-Item (Join-Path $v 'Tasks') -Recurse -Force -ErrorAction SilentlyContinue
foreach ($s in 'ready', 'running', 'review', 'approved', 'in-progress', 'blocked', 'open') {
  $p = New-Task "Tasks/Agent/St-$s.md" $s '2026-10-25' 'owner: agent'
  $out = (& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today -Task "Tasks/Agent/St-$s.md") -join "`n"
  $code = $LASTEXITCODE
  T "-Task refuses status $s (exit 2)" ($code -eq 2 -and $out -match "refused St-$s" -and (Test-Path -LiteralPath $p))
}
foreach ($s in 'done', 'cancelled') {
  $p = New-Task "Tasks/Agent/Done-$s.md" $s '2026-10-25' 'owner: agent'
  $out = (& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today -Task "Tasks/Agent/Done-$s.md") -join "`n"
  $code = $LASTEXITCODE
  $arch = Join-Path $v "Tasks/Archive/Done-$s.md"
  T "-Task archives status $s (exit 0)" ($code -eq 0 -and $out -eq "archived agent Done-$s ($s)" -and -not (Test-Path -LiteralPath $p) -and (Test-Path -LiteralPath $arch))
  $at = [IO.File]::ReadAllText($arch, $Utf8)
  T "-Task archive records date and reason ($s)" ($at.Contains("archived: $today") -and $at.Contains("archived-reason: $s"))
}

# path validation: only Tasks/Agent/<name>.md, no .., no other folder, file must exist
$pv = New-Task 'Tasks/Agent/Valid.md' 'done' '2026-10-25' 'owner: agent'
$badPaths = 'Tasks/Agent/../Valid.md', 'Tasks/Human/Old human.md', 'Tasks/Agent/sub/Valid.md', 'Tasks/Agent/Missing.md', 'Projects/P.md'
foreach ($bp in $badPaths) {
  $out = (& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today -Task $bp) -join "`n"
  T "-Task refuses bad path '$bp' (exit 1)" ($LASTEXITCODE -eq 1 -and $out -match 'refused')
}
T 'bad -Task paths touch nothing' (Test-Path -LiteralPath $pv)

# -Task touches nothing else: no idle/cap sweep, no Human tasks
Remove-Item (Join-Path $v 'Tasks') -Recurse -Force -ErrorAction SilentlyContinue
$untouchedIdle = New-Task 'Tasks/Agent/UntouchedIdle.md' 'open' '2026-10-01' 'owner: agent'
$untouchedHumanDone = New-Task 'Tasks/Human/UntouchedHumanDone.md' 'done' '2026-10-25' 'owner: human'
$onlyMe = New-Task 'Tasks/Agent/OnlyMe.md' 'done' '2026-10-25' 'owner: agent'
& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today -Task 'Tasks/Agent/OnlyMe.md' | Out-Null
T '-Task does not run the idle sweep' (Test-Path -LiteralPath $untouchedIdle)
T '-Task does not touch Human tasks' (Test-Path -LiteralPath $untouchedHumanDone)
T '-Task archives only the named card' ((Test-Path -LiteralPath (Join-Path $v 'Tasks/Archive/OnlyMe.md')) -and -not (Test-Path -LiteralPath $onlyMe))

# -DryRun works with -Task
$dryTarget = New-Task 'Tasks/Agent/DryDone.md' 'done' '2026-10-25' 'owner: agent'
$dryOut = (& powershell -NoProfile -ExecutionPolicy Bypass -File $tidy -Vault $v -Today $today -Task 'Tasks/Agent/DryDone.md' -DryRun) -join "`n"
T '-Task -DryRun reports the archive but changes nothing' ($LASTEXITCODE -eq 0 -and $dryOut -eq 'archived agent DryDone (done)' -and (Test-Path -LiteralPath $dryTarget) -and -not (Test-Path -LiteralPath (Join-Path $v 'Tasks/Archive/DryDone.md')))

Remove-Item (Join-Path $v 'Tasks') -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $sb
Done
