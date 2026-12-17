# The runner's side of the nightly fold: the RESULT line with notes and skip codes, the ingest line
# code writes to log.md for each absorbed file, an absorbed capture extract deleted (other files archived), and
# fold_check's findings as foldcheck lines. Loads the runner's functions only, so nothing else in it runs.
# Every vault here is a throwaway folder under TEMP.
$ErrorActionPreference = 'Stop'
$Win = Split-Path -Parent $PSScriptRoot
. (Join-Path $Win 'layout.ps1')
$src = Join-Path $Win 'scheduled\run-agent.ps1'
$ast = [Management.Automation.Language.Parser]::ParseFile($src, [ref]$null, [ref]$null)
foreach ($f in $ast.FindAll({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] }, $true)) { . ([scriptblock]::Create($f.Extent.Text)) }
foreach ($a in $ast.FindAll({ param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -in '$ApplyMarkerText', '$SkipCodes' }, $true)) { . ([scriptblock]::Create($a.Extent.Text)) }
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
$Utf8 = New-Object Text.UTF8Encoding($false)
function Read-T([string]$p) { if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p, $Utf8) } else { '' } }
function Write-T([string]$p, [string]$t) { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $p) | Out-Null; [IO.File]::WriteAllText($p, $t, $Utf8) }
function Get-Sha([string]$p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash }
function New-GitVault([string]$v) {
  New-Item -ItemType Directory -Force -Path $v | Out-Null
  git -C $v init -q; git -C $v config user.email t@t; git -C $v config user.name t; git -C $v config commit.gpgsign false; git -C $v config core.autocrlf false
  Write-T (Join-Path $v '.gitignore') ".claude-runs/`n"
}
T 'runner defines the fold helpers' ((Get-Command Read-AbsorbedLine, Add-VaultLogLines, Format-FoldCheckLine, Invoke-FoldCheck -ErrorAction SilentlyContinue).Count -eq 4)
T 'runner names the closed set of skip codes' (($SkipCodes -join ',') -eq 'present,addressed-to-agent,identity,no-home')

$root = Join-Path $env:TEMP "fold-test-$(Get-Random)"
$Mode = 'nightly'
$Today = '2026-12-02'
$ex1 = 'extract-2026-12-01-ab12cd34-s1-p1.md'
$ex2 = 'extract-2026-12-01-cd56ef78-s1-p1.md'
$exAlien = 'extract-2026-12-01-0000aaaa-s1-p1.md'
function Get-ExtractText([string]$id8) {
  "---`ntype: extract`nsource: brain-capture`ndate: 2026-12-01`ntags: [inbox, extract]`nai-first: true`nsession: `"$id8-0000`"`n" +
  "episode: `"[[Sources/Episodes/2026-12-01-$id8]]`"`nsection: 1`nsections: `"1`"`npiece: 1`npieces: 1`nturns: `"^t1-^t4`"`n---`n`n" +
  "## For future agent`n`nExtract.`n`n## Extract 2026-12-01 10:00 (section 1, piece 1 of 1)`n`n- **[[X]]**: flow is 55 L/min. (stated)`n  answers: flow`n  atoms: 55 L/min`n  from: ^t3-^t4`n"
}

# ---- the RESULT line ----
$e = Read-AbsorbedLine "ABSORBED $ex1 | Projects/X; Knowledge/Y | skipped present=2"
T 'RESULT: file, notes as their names, skips as given' ($e.Name -eq $ex1 -and ($e.Notes -join ',') -eq 'X,Y' -and ($e.Skips -join ',') -eq 'present=2' -and $e.Unknown.Count -eq 0)
$e = Read-AbsorbedLine 'ABSORBED saved-from-mcp.md'
T 'RESULT: a bare line still parses (no notes, no skips)' ($e.Name -eq 'saved-from-mcp.md' -and $e.Notes.Count -eq 0 -and $e.Skips.Count -eq 0 -and -not $e.Listed)
$e = Read-AbsorbedLine 'ABSORBED  a.md | [[Projects/X]]; [[Y.md]] | skipped none'
T 'RESULT: links and .md are stripped; skipped none is no skip' (($e.Notes -join ',') -eq 'X,Y' -and $e.Skips.Count -eq 0 -and $e.Listed)
$e = Read-AbsorbedLine 'ABSORBED a.md | Projects/X | skipped present=1, made-up=2, no-home=x'
T 'RESULT: an unknown code is kept as given and reported' (($e.Skips -join ', ') -eq 'present=1, made-up=2, no-home=x' -and ($e.Unknown -join ',') -eq 'made-up=2,no-home=x')
T 'RESULT: not an ABSORBED line' ($null -eq (Read-AbsorbedLine 'did things'))
# A link with an alias keeps its pipe inside the notes field.
$e = Read-AbsorbedLine 'ABSORBED a.md | [[Projects/X|the pump]]; [[Y|why]] | skipped present=1'
T 'RESULT: an aliased link names its note, the alias dropped' (($e.Notes -join ',') -eq 'X,Y' -and ($e.Skips -join ',') -eq 'present=1' -and $e.Unknown.Count -eq 0)

# ---- foldcheck lines ----
$cafe = "Knowledge/Caf$([char]0xE9)"
T 'foldcheck: a changed key' ((Format-FoldCheckLine "$cafe`tdate") -eq "## [$Today] foldcheck | [[$cafe]] | date")
T 'foldcheck: a deleted note keeps the marker' ((Format-FoldCheckLine "Knowledge/Ana`t(deleted)") -eq "## [$Today] foldcheck | [[Knowledge/Ana]] | (deleted)")
T 'foldcheck: a renamed note names the new path and keeps the marker' ((Format-FoldCheckLine "Knowledge/Ana R`t(renamed from Knowledge/Ana)") -eq "## [$Today] foldcheck | [[Knowledge/Ana R]] | (renamed from Knowledge/Ana)")
T 'foldcheck: a line with no tab is not a finding' ($null -eq (Format-FoldCheckLine 'fold_check: skipped unreadable schema'))

# ---- Move-AbsorbedInbox: extracts deleted, other files archived, one ingest line per absorbed file ----
foreach ($useGit in $true, $false) {
  $tag = if ($useGit) { 'git' } else { 'nogit' }
  $Vault = Join-Path $root $tag
  $inbox = Join-Path $Vault 'Sources\inbox'
  $Log = Join-Path $Vault 'run.log'
  if ($useGit) { New-GitVault $Vault } else { New-Item -ItemType Directory -Force -Path $Vault | Out-Null }
  Write-T (Join-Path $inbox $ex1) (Get-ExtractText 'ab12cd34')
  Write-T (Join-Path $inbox $ex2) (Get-ExtractText 'cd56ef78')
  # An extract's name but not capture's writer: keyed on source: brain-capture too, so it is archived.
  Write-T (Join-Path $inbox $exAlien) "---`ntype: extract`nsource: other-tool`ndate: 2026-12-01`n---`n`nkept by another tool`n"
  Write-T (Join-Path $inbox 'saved-from-mcp.md') "---`ntype: inbox`nsource: mcp`ndate: 2026-12-01`n---`n`n- **[[X]]**: lead time 3 weeks. (stated)`n"
  $pending = Join-Path $Vault '.claude-runs\ingest\d\extracts\a.md'
  Write-T $pending "---`ntype: extract`n---`npending ingest extract`n"
  $pendingSha = Get-Sha $pending
  Write-T (Join-Path $Vault 'log.md') "## [2026-12-01] nightly | absorbed 0, updated 0, unresolved 0"
  Start-Sleep -Milliseconds 1100
  $Launch = Get-Date
  $snap = Save-InboxSnapshot
  Start-Sleep -Milliseconds 1100
  Add-Content -LiteralPath (Join-Path $inbox $ex2) -Value '- **[[X]]**: appended by a live extract.'
  $out = "work`nRESULT-BEGIN`nABSORBED $ex1 | Projects/X; Knowledge/Y | skipped present=2`nABSORBED saved-from-mcp.md`n" +
    "ABSORBED $ex2 | Projects/X | skipped none`nABSORBED ../../.claude-runs/ingest/d/extracts/a.md | Projects/X | skipped none`n" +
    "ABSORBED $exAlien | Projects/X | skipped present=1, made-up=2`nRESULT-END"
  Move-AbsorbedInbox $out $snap
  $logMd = Read-T (Join-Path $Vault 'log.md')
  $run = Read-T $Log
  $ingest = @($logMd -split "`n" | Where-Object { $_ -match '^## \[2026-12-02\] ingest \| ' })
  $ex1Arch = Join-Path $Vault "Sources\Sessions\2026-12-01 - extract-2026-12-01-ab12cd34-s1-p1.md"
  if ($useGit) {
    T "$tag extract absorbed: deleted, not archived" (-not (Test-Path -LiteralPath (Join-Path $inbox $ex1)) -and -not (Test-Path -LiteralPath $ex1Arch))
    T "$tag extract absorbed: the run log says deleted" ($run -match "INBOX delete\s+$([regex]::Escape($ex1))")
  } else {
    # With no snapshot there is no recoverable copy, so an extract is archived like any other file.
    T "$tag extract absorbed: archived, not deleted (no git copy)" (-not (Test-Path -LiteralPath (Join-Path $inbox $ex1)) -and (Read-T $ex1Arch) -match 'flow is 55 L/min')
    T "$tag extract absorbed: the run log says archive, never delete" ($run -match "INBOX archive $([regex]::Escape($ex1)) ->" -and $run -notmatch 'INBOX delete')
  }
  T "$tag extract absorbed: its ingest line names [[X]], [[Y]] and present=2" ($ingest -contains "## [2026-12-02] ingest | $ex1 | updated [[X]], [[Y]] | skipped present=2")
  T "$tag bare ABSORBED: archived as Sources/Sessions/<date> - <title>.md" (-not (Test-Path -LiteralPath (Join-Path $inbox 'saved-from-mcp.md')) -and (Test-Path -LiteralPath (Join-Path $Vault 'Sources\Sessions\2026-12-01 - saved-from-mcp.md')))
  T "$tag bare ABSORBED: exactly one ingest line" (@($ingest | Where-Object { $_ -like '*| saved-from-mcp.md |*' }).Count -eq 1)
  T "$tag extract edited after the snapshot: kept, INBOX keep, no ingest line" ((Test-Path -LiteralPath (Join-Path $inbox $ex2)) -and $run -match "INBOX keep\s+$([regex]::Escape($ex2))" -and -not ($ingest -match [regex]::Escape($ex2)))
  T "$tag .claude-runs path: refused, unchanged, no ingest line" ($run -match 'INBOX keep\s+\.\./\.\./\.claude-runs/ingest/d/extracts/a\.md \(not an inbox file name\)' -and (Get-Sha $pending) -eq $pendingSha -and -not ($ingest -match 'claude-runs'))
  T "$tag an extract name without source: brain-capture is archived, not deleted" (Test-Path -LiteralPath (Join-Path $Vault "Sources\Sessions\2026-12-01 - $([IO.Path]::GetFileNameWithoutExtension($exAlien)).md"))
  T "$tag an unknown skip code is logged as given, with a WARN" ($ingest -contains "## [2026-12-02] ingest | $exAlien | updated [[X]] | skipped present=1, made-up=2" -and $run -match "WARN INBOX $([regex]::Escape($exAlien)): unknown skip code made-up=2")
  T "$tag three ingest lines in all, after the earlier log.md text" ($ingest.Count -eq 3 -and $logMd.StartsWith("## [2026-12-01] nightly | absorbed 0, updated 0, unresolved 0`n"))
  if ($useGit) {
    $tracked = @(git -C $Vault ls-files)
    T 'git the deletion and the archives are committed in one commit' ($tracked -notcontains "Sources/inbox/$ex1" -and $tracked -contains 'Sources/Sessions/2026-12-01 - saved-from-mcp.md' -and
      (git -C $Vault log -1 --format=%s) -match 'archived 2 absorbed inbox file\(s\) to Sources/Sessions; deleted 1 absorbed extract')
    T 'git the deleted extract survives in the snapshot commit' ((git -C $Vault show "${snap}:Sources/inbox/$ex1") -join "`n" -match 'flow is 55 L/min')
  }
}

# ---- A marker that appears while the files move: no commit, no ingest line ----
$Vault = Join-Path $root 'marker-mid'; $inbox = Join-Path $Vault 'Sources\inbox'; $Log = Join-Path $Vault 'run.log'
New-GitVault $Vault
Write-T (Join-Path $inbox 'saved-from-mcp.md') "---`ntype: inbox`nsource: mcp`ndate: 2026-12-01`n---`n`n- **[[X]]**: lead time 3 weeks. (stated)`n"
Write-T (Join-Path $Vault 'log.md') ''
$Launch = Get-Date
$snap = Save-InboxSnapshot
$origNote = ${function:ConvertTo-SessionNote}
${function:ConvertTo-SessionNote} = { [IO.File]::WriteAllText((Join-Path $Vault '.git\meridian-e124-apply.json'), "{}`n"); & $origNote @args }
Move-AbsorbedInbox "RESULT-BEGIN`nABSORBED saved-from-mcp.md | Projects/X | skipped none`nRESULT-END" $snap
${function:ConvertTo-SessionNote} = $origNote
T 'marker mid-move: the commit is refused and logged' ((git -C $Vault rev-parse HEAD).Trim() -eq $snap -and (Read-T $Log) -match 'INBOX commit refused: \.git/meridian-e124-apply\.json')
T 'marker mid-move: no ingest line' ((Read-T (Join-Path $Vault 'log.md')) -notmatch 'ingest')

# ---- A RESULT WARN line (a deposit with a bad or future date) is logged, and its file stays ----
$Vault = Join-Path $root 'warn-date'; $inbox = Join-Path $Vault 'Sources\inbox'; $Log = Join-Path $Vault 'run.log'
New-GitVault $Vault
Write-T (Join-Path $inbox 'saved-bad-date.md') "---`ntype: inbox`nsource: mcp`ndate: 2026-13-45`n---`n`n- **[[X]]**: mesh is 2 mm. (stated)`n"
Write-T (Join-Path $inbox 'saved-future-date.md') "---`ntype: inbox`nsource: mcp`ndate: 2027-06-01`n---`n`n- **[[X]]**: locker 7. (stated)`n"
Write-T (Join-Path $inbox 'saved-from-mcp.md') "---`ntype: inbox`nsource: mcp`ndate: 2026-12-01`n---`n`n- **[[X]]**: lead time 3 weeks. (stated)`n"
Write-T (Join-Path $Vault 'log.md') ''
$Launch = Get-Date
$snap = Save-InboxSnapshot
# The future-dated file is listed ABSORBED as well as WARN: the WARN wins and the file stays.
Move-AbsorbedInbox ("RESULT-BEGIN`nABSORBED saved-from-mcp.md | Projects/X | skipped none`nWARN saved-bad-date.md | date: 2026-13-45 is not a real date`n" +
  "WARN  saved-future-date.md | date: 2027-06-01 is after today`nABSORBED saved-future-date.md | Projects/X | skipped none`nRESULT-END") $snap
$run = Read-T $Log
$logMd = Read-T (Join-Path $Vault 'log.md')
T 'WARN line: logged as WARN INBOX with its reason, for each file' ($run -match 'WARN INBOX saved-bad-date\.md: date: 2026-13-45 is not a real date; left in the inbox' -and
  $run -match 'WARN INBOX saved-future-date\.md: date: 2027-06-01 is after today; left in the inbox')
T 'WARN line: both files stay in the inbox, unchanged' ((Read-T (Join-Path $inbox 'saved-bad-date.md')) -match 'mesh is 2 mm' -and (Read-T (Join-Path $inbox 'saved-future-date.md')) -match 'locker 7')
T 'WARN line: a file also listed ABSORBED is kept, not archived, and gets no ingest line' ($run -match 'INBOX keep\s+saved-future-date\.md \(the RESULT block gave it a WARN\)' -and
  -not (Test-Path -LiteralPath (Join-Path $Vault 'Sources\Sessions\2027-06-01 - saved-future-date.md')) -and $logMd -notmatch 'saved-future-date' -and $logMd -notmatch 'saved-bad-date')
T 'WARN line: the other absorbed file is still archived' (-not (Test-Path -LiteralPath (Join-Path $inbox 'saved-from-mcp.md')) -and $logMd -match 'ingest \| saved-from-mcp\.md')

# ---- fold_check through the runner: UTF-8 names, one line per finding, nothing when nothing changed ----
$SkillRoot = (Split-Path -Parent $Win).Replace('\', '/')
$Vault = Join-Path $root 'foldcheck'; $Log = Join-Path $Vault 'run.log'
New-GitVault $Vault
$person = "---`ntype: person`ndate: 2026-11-20`ntags: [person]`nai-first: true`nrole: `"pump technician`"`n---`n`n## For future agent`n`nA person.`n"
Write-T (Join-Path $Vault "$cafe.md") $person
Write-T (Join-Path $Vault 'Knowledge\Ana.md') $person
Write-T (Join-Path $Vault 'log.md') ''
git -C $Vault add -A; git -C $Vault commit -q -m base
$base = (git -C $Vault rev-parse HEAD).Trim()
$n = Invoke-FoldCheck $base
T 'foldcheck: nothing changed, no line' ($n -eq 0 -and (Read-T (Join-Path $Vault 'log.md')) -notmatch 'foldcheck' -and (Read-T $Log) -match 'FOLDCHECK .*0 finding')
Write-T (Join-Path $Vault "$cafe.md") ($person.Replace('date: 2026-11-20', 'date: 2026-11-01').Replace('pump technician', 'lead technician'))
Remove-Item -LiteralPath (Join-Path $Vault 'Knowledge\Ana.md')
$n = Invoke-FoldCheck $base
$fc = @((Read-T (Join-Path $Vault 'log.md')) -split "`n" | Where-Object { $_ -match 'foldcheck' })
T 'foldcheck: an identity change and a deletion, one line each, read as UTF-8' ($n -eq 2 -and $fc.Count -eq 2 -and
  ($fc -contains "## [$Today] foldcheck | [[$cafe]] | date") -and ($fc -contains "## [$Today] foldcheck | [[Knowledge/Ana]] | (deleted)"))
T 'foldcheck: a replace field (role) is not a finding' (-not ($fc -match 'role'))
T 'foldcheck: a bad commit is logged and writes no line' ((Invoke-FoldCheck 'not-a-sha') -eq 0 -and (Read-T $Log) -match 'FOLDCHECK skipped' -and @((Read-T (Join-Path $Vault 'log.md')) -split "`n" | Where-Object { $_ -match 'foldcheck' }).Count -eq 2)
# The migration marker: no foldcheck line is written under it.
[IO.File]::WriteAllText((Join-Path $Vault '.git\meridian-e124-apply.json'), "{}`n")
T 'foldcheck: refused under the migration marker' ((Invoke-FoldCheck $base) -eq 0 -and (Read-T $Log) -match 'FOLDCHECK refused: \.git/meridian-e124-apply\.json' -and @((Read-T (Join-Path $Vault 'log.md')) -split "`n" | Where-Object { $_ -match 'foldcheck' }).Count -eq 2)

Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue
if ($fail) { "FAILED: $fail"; exit 1 } else { 'all passed' }
