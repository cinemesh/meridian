# Absorbed inbox files are ARCHIVED to Sources/Sessions/, never deleted: only ABSORBED files the
# agent listed, only plain inbox names, only files unchanged since the run started. A file that cannot
# be archived stays in the inbox. Covers a git vault and a vault without git.
$ErrorActionPreference = 'Stop'
# Loads only the inbox functions from the runner, so nothing else in it runs. They take their folders
# from $VaultLayout, which the runner dot-sources from layout.ps1.
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'layout.ps1')
$src =Join-Path (Split-Path -Parent $PSScriptRoot) 'scheduled\run-agent.ps1'
$ast = [Management.Automation.Language.Parser]::ParseFile($src, [ref]$null, [ref]$null)
$want = 'Save-InboxSnapshot', 'Move-AbsorbedInbox', 'Test-ApplyMarker', 'Get-SessionArchiveName', 'ConvertTo-SessionNote', 'Read-AbsorbedLine', 'Test-CaptureExtract', 'Add-VaultLogLines',
  'Test-RunGuard', 'Get-RunGuardState'
$fns = $ast.FindAll({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $want }, $true)
foreach ($f in $fns) { . ([scriptblock]::Create($f.Extent.Text)) }
$markerText = @($ast.FindAll({ param($n) $n -is [Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$ApplyMarkerText' }, $true))
if ($markerText.Count -eq 1) { . ([scriptblock]::Create($markerText[0].Extent.Text)) }
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
T 'runner defines every inbox function' (@($fns).Count -eq $want.Count)
T 'runner defines $ApplyMarkerText once' ($markerText.Count -eq 1 -and $ApplyMarkerText -match 'meridian-e124-apply\.json')
T 'runner no longer has Remove-AbsorbedInbox' (-not ([IO.File]::ReadAllText($src) -match 'Remove-AbsorbedInbox'))
$Utf8 = New-Object Text.UTF8Encoding($false)
function Read-T([string]$p) { [IO.File]::ReadAllText($p, $Utf8) }

$root = Join-Path $env:TEMP "inbox-test-$(Get-Random)"
$Mode = 'nightly'
$Today = '2026-11-16'
$capture = "auto-2023-06-27-abcd1234.md"
$captureText = @"
---
type: inbox
source: auto-capture
date: 2023-06-27
tags: [inbox, auto-capture]
ai-first: true
session: "abcd1234-0000"
---

## For future agent

Automatic capture of one Claude Code session (brain-capture). Fold each item into the note it
names, merge its ``answers:`` and ``atoms:`` lines into that note, keep the session id as
provenance, then delete this file.

## Capture 2023-06-27 20:00 (transcript bytes 0-100)

- **[[Caroline]]**: hand-painted bowl that a friend made for her 18th birthday, ten years before 2023-06-27. It reminds her of art and self-expression. (stated)
  answers: How long ago was Caroline's 18th birthday?
  atoms: hand-painted bowl | ten years
"@ -replace "`r`n", "`n"
$out = @"
did things
RESULT-BEGIN
ABSORBED a.md
ABSORBED Sources/inbox/b.md
ABSORBED README.md
ABSORBED changed.md
ABSORBED ../evil.md
ABSORBED missing.md
ABSORBED $capture
ABSORBED 2026-11-15 - tool digest.md
RESULT-END
"@

foreach ($useGit in $true, $false) {
  $Vault = Join-Path $root ("v" + [int]$useGit)
  $inbox = Join-Path $Vault 'Sources\inbox'
  $sess = Join-Path $Vault 'Sources\Sessions'
  New-Item -ItemType Directory -Force $inbox | Out-Null
  $Log = Join-Path $Vault 'run.log'
  foreach ($n in 'a.md','b.md','README.md','changed.md','keep.md') { [IO.File]::WriteAllText((Join-Path $inbox $n), "x $n`n", $Utf8) }
  [IO.File]::WriteAllText((Join-Path $inbox $capture), $captureText, $Utf8)
  [IO.File]::WriteAllText((Join-Path $inbox '2026-11-15 - tool digest.md'), "---`ntype: inbox`nsource: other-tool`ndate: 2026-11-15`n---`n`nThe other tool ran 3 jobs.`n", $Utf8)
  # A session archived on an earlier night under the same name: the new one must not overwrite it.
  New-Item -ItemType Directory -Force $sess | Out-Null
  [IO.File]::WriteAllText((Join-Path $sess "$Today - a.md"), "older archive`n", $Utf8)
  if ($useGit) { git -C $Vault init -q; git -C $Vault config user.email t@t; git -C $Vault config user.name t; git -C $Vault config commit.gpgsign false; git -C $Vault config core.autocrlf false }
  Start-Sleep -Milliseconds 1100
  $Launch = Get-Date
  $snap = Save-InboxSnapshot
  Start-Sleep -Milliseconds 1100
  Add-Content -LiteralPath (Join-Path $inbox 'changed.md') -Value 'appended during run'
  Move-AbsorbedInbox $out $snap
  $tag = if ($useGit) { 'git' } else { 'nogit' }
  $left = (Get-ChildItem $inbox -Name | Sort-Object) -join ','
  T "$tag absorbed files left the inbox, others kept ($left)" ($left -eq 'changed.md,keep.md,README.md')
  $arch = @(Get-ChildItem $sess -Name | Sort-Object)
  T "$tag archive holds every absorbed file ($($arch -join ','))" (
    ($arch -contains "$Today - a.md") -and ($arch -contains "$Today - a (2).md") -and ($arch -contains "$Today - b.md") -and
    ($arch -contains '2023-06-27 - Session abcd1234.md') -and ($arch -contains '2026-11-15 - tool digest.md') -and $arch.Count -eq 5)
  T "$tag an earlier archive with the same name is untouched" ((Read-T (Join-Path $sess "$Today - a.md")) -eq "older archive`n")
  $a2 = Read-T (Join-Path $sess "$Today - a (2).md")
  T "$tag a file without frontmatter gets a session frontmatter and preamble, body kept" (
    $a2 -match '(?m)^type: session$' -and $a2 -match '(?m)^ai-first: true$' -and $a2 -match "(?m)^date: $Today$" -and
    $a2 -match '(?m)^archived-from: "Sources/inbox/a.md"$' -and $a2 -match '## For future agent' -and $a2.Contains("x a.md"))
  $c = Read-T (Join-Path $sess '2023-06-27 - Session abcd1234.md')
  T "$tag capture archive: type session, inbox tag replaced, date kept" (
    $c -match '(?m)^type: session$' -and $c -notmatch '(?m)^type: inbox$' -and $c -match '(?m)^tags: \[session, auto-capture\]$' -and $c -match '(?m)^date: 2023-06-27$')
  T "$tag capture archive: provenance fields" ($c -match '(?m)^archived-from: "Sources/inbox/auto-2023-06-27-abcd1234.md"$' -and $c -match "(?m)^archived: $Today$" -and $c -match '(?m)^session: "abcd1234-0000"$')
  T "$tag capture archive: every item kept verbatim" ($c.Contains('ten years before 2023-06-27. It reminds her of art and self-expression.') -and $c.Contains('atoms: hand-painted bowl | ten years'))
  T "$tag capture archive: preamble no longer says delete, says archived" ($c -notmatch 'delete this file' -and $c -match 'Archived session record' -and ([regex]::Matches($c, '## For future agent')).Count -eq 1)
  $g = Read-T (Join-Path $sess '2026-11-15 - tool digest.md')
  T "$tag digest from another tool archived with its source kept" ($g -match '(?m)^source: other-tool$' -and $g -match '(?m)^type: session$' -and $g.Contains('The other tool ran 3 jobs.'))
  T "$tag outside file untouched" (-not (Test-Path (Join-Path $Vault 'Sources\evil.md')))
  $logText = Read-T $Log
  T "$tag log says archive, never delete" ($logText -match 'INBOX archive' -and $logText -notmatch 'INBOX delete')
  if ($useGit) {
    T 'git snapshot is a sha' ($snap -match '^[0-9a-f]{40}$')
    T 'git archive committed in one commit after the snapshot' ((git -C $Vault log --oneline | Measure-Object).Count -eq 2 -and (git -C $Vault log -1 --format=%s) -match 'archived 4 absorbed inbox file')
    $tracked = @(git -C $Vault ls-files)
    T 'git archived files are tracked, inbox copies are not' ($tracked -contains 'Sources/Sessions/2023-06-27 - Session abcd1234.md' -and $tracked -notcontains "Sources/inbox/$capture")
    T 'git the inbox original is still in the snapshot' ((git -C $Vault show "${snap}:Sources/inbox/a.md") -eq 'x a.md')
  } else { T 'nogit snapshot is empty string' ($snap -eq '') }
}

# A file that cannot be archived stays in the inbox: Sources/Sessions is a FILE here, so no
# archive can be written. Nothing is lost and nothing is committed.
$Vault = Join-Path $root 'blocked'; $Log = Join-Path $Vault 'run.log'
New-Item -ItemType Directory -Force (Join-Path $Vault 'Sources\inbox'), (Join-Path $Vault 'Sources') | Out-Null
[IO.File]::WriteAllText((Join-Path $Vault 'Sources\Sessions'), "not a folder`n", $Utf8)
[IO.File]::WriteAllText((Join-Path $Vault 'Sources\inbox\a.md'), "x a.md`n", $Utf8)
git -C $Vault init -q; git -C $Vault config user.email t@t; git -C $Vault config user.name t; git -C $Vault config commit.gpgsign false; git -C $Vault config core.autocrlf false
$Launch = Get-Date
$snap = Save-InboxSnapshot
$n0 = (git -C $Vault log --oneline | Measure-Object).Count
Move-AbsorbedInbox "RESULT-BEGIN`nABSORBED a.md`nRESULT-END" $snap
T 'archive impossible: the inbox file stays, unchanged' ((Test-Path (Join-Path $Vault 'Sources\inbox\a.md')) -and (Read-T (Join-Path $Vault 'Sources\inbox\a.md')) -eq "x a.md`n")
T 'archive impossible: logged as keep, no commit' ((Read-T $Log) -match 'INBOX keep\s+a\.md \(archive failed' -and (git -C $Vault log --oneline | Measure-Object).Count -eq $n0)

# The migration marker: the snapshot makes no commit and gives no snapshot, and the move moves nothing,
# each with a log line. Also for a vault whose .git is a file (a separate git dir), found through git.
foreach ($kind in 'folder', 'gitfile') {
  $Vault = Join-Path $root "marker-$kind"; $Log = Join-Path $Vault 'run.log'
  New-Item -ItemType Directory -Force (Join-Path $Vault 'Sources\inbox') | Out-Null
  [IO.File]::WriteAllText((Join-Path $Vault 'Sources\inbox\m.md'), "m`n", $Utf8)
  if ($kind -eq 'folder') { git -C $Vault init -q; $gd = Join-Path $Vault '.git' }
  else { $gd = Join-Path $root "marker-sep.git"; git init -q --separate-git-dir $gd $Vault }
  git -C $Vault config user.email t@t; git -C $Vault config user.name t; git -C $Vault config commit.gpgsign false; git -C $Vault config core.autocrlf false
  [IO.File]::WriteAllText((Join-Path $gd 'meridian-e124-apply.json'), "{}`n", $Utf8)
  $Launch = Get-Date
  T "marker ($kind .git): Test-ApplyMarker sees it" (Test-ApplyMarker)
  $snap = Save-InboxSnapshot
  T "marker ($kind .git): no snapshot and no commit, logged" ($null -eq $snap -and -not (git -C $Vault rev-parse --verify --quiet HEAD) -and (Read-T $Log) -match 'INBOX snapshot refused: \.git/meridian-e124-apply\.json exists')
  Move-AbsorbedInbox "RESULT-BEGIN`nABSORBED m.md`nRESULT-END" 'deadbeef'
  T "marker ($kind .git): the move is refused, the file stays, logged" ((Test-Path (Join-Path $Vault 'Sources\inbox\m.md')) -and -not (Test-Path (Join-Path $Vault 'Sources\Sessions')) -and (Read-T $Log) -match 'INBOX move refused: \.git/meridian-e124-apply\.json exists')
  Remove-Item -LiteralPath (Join-Path $gd 'meridian-e124-apply.json')
  T "marker ($kind .git): gone again, Test-ApplyMarker is false" (-not (Test-ApplyMarker))
}

$Vault = Join-Path $root 'v1'; $Log = Join-Path $Vault 'run.log'
[IO.File]::WriteAllText((Join-Path $Vault 'Sources\inbox\c.md'), "c`n", $Utf8)
$before = (Get-ChildItem (Join-Path $Vault 'Sources\inbox') -Name).Count
Move-AbsorbedInbox "no block here" (Save-InboxSnapshot)
T 'no RESULT block archives nothing' ((Get-ChildItem (Join-Path $Vault 'Sources\inbox') -Name).Count -eq $before)
Move-AbsorbedInbox $out $null
T 'failed snapshot archives nothing' ((Get-ChildItem (Join-Path $Vault 'Sources\inbox') -Name).Count -eq $before)

# Naming: date from frontmatter, then from the file name, then today; the title drops auto-<date>-.
T 'name: capture file' ((Get-SessionArchiveName 'auto-2023-06-27-abcd1234.md' "---`ndate: 2023-06-27`n---`n") -eq '2023-06-27 - Session abcd1234')
T 'name: dated deposit keeps its title' ((Get-SessionArchiveName '2026-11-15 - tool digest.md' 'x') -eq '2026-11-15 - tool digest')
T 'name: frontmatter date wins over today' ((Get-SessionArchiveName 'notes.md' "---`ndate: 2024-01-02`n---`n") -eq '2024-01-02 - notes')
T 'name: no date anywhere -> today' ((Get-SessionArchiveName 'notes.md' 'plain') -eq "$Today - notes")
Remove-Item -Recurse -Force $root
if ($fail) { "FAILED: $fail"; exit 1 } else { 'all passed' }
