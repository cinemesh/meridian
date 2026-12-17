# The layout migration wrapper. Run it from a plain PowerShell window with Claude Code and Obsidian
# closed. One process holds two locks for the whole run and logs 'LOCK taken': the vault's pass lock (the
# named mutex from Get-PassLockName, as run-pass.ps1 takes it), so no pass starts mid-move, and the
# migration lock (windows/migrate-lock.ps1, taken by nothing else), which capture checks so that it writes
# nothing to the vault while a migration runs.
#
# Both modes start with the migrator's --recover. An Apply that was stopped partway (a kill, a closed
# window, a crash) leaves a marker in the vault's .git folder; --recover rolls that Apply back to the
# commit it started from, and the run stops with exit 5 (RECOVERED) before anything else: no snapshot
# commit is ever made of a half-moved tree. Run it again to start over.
#
# The migration handles only the plugin's own layout. A file the layout does not name stays where it is,
# and nothing outside the repo changes what the migration does.
#
# Default mode (the Apply):
#   1 snapshot commit if the tree is dirty   2 tag pre-e124
#   3 dry run (scripts/migrate_layout.py), printed with its manifest path
#   4 pause: the operator types APPLY
#   5-8 the migrator's --apply: C2 the ignore line, Episodes plain-moved, C3 renames, C4 links and pages.
#     If it does not finish, it rolls itself back (or --recover does), exit 1: the vault is at pre-e124
#     again.
#   9 pause: the operator installs the plugin from the live folder and re-indexes, then types DONE
#   10 the lock is released
# -Rollback (with the manifest of the Apply; the newest applied one when -Manifest is not given):
#   1 Sources/Episodes and the untracked files in Sources/inbox (capture output since the Apply)
#     plain-moved back to Episodes and Logs/inbox first
#   2 the clean-window test: clean -> git revert C4 C3 (C2, the ignore commit, is kept);
#     not clean -> migrate_layout.py --reverse, committed
#   3 checks: nothing under Episodes/ or Sources/Episodes/ is tracked or stageable, both are ignored
#   4 pause: the operator reinstalls the previous plugin from the live folder, then types DONE
#   5 the checks again, and the lock is released
#
# The plugin moves only one way: a tag checked out in the live folder plus setup
# run from that folder. This script never runs setup itself, never touches a clone of the plugin and
# never reverts plugin commits: its only revert is of the vault's own migration commits. The live folder is
# also where this script runs from, and the rollback pause checks out another commit there, so
# after a pause this script runs nothing from its own folder: the migrator and the lock functions are
# loaded or finished before it.
param(
  [Parameter(Mandatory = $true)][string]$Vault,
  [switch]$Rollback,
  [string]$Manifest,
  # A folder of pages (Home, bases, _CLAUDE.md drafts, .obsidian json) installed in C4 at the same paths.
  [string]$Pages,
  # Default: the folder this script runs from, normally the pinned live folder.
  [string]$LiveFolder = '',
  # The tag a rollback returns the live folder to. Default: the newest live-* tag in the live folder's
  # history before the commit it holds now, read when the run starts.
  [string]$PreviousTag = ''
)
$ErrorActionPreference = 'Continue'
$Started = Get-Date
if (-not (Test-Path -LiteralPath $Vault -PathType Container)) { "ERROR no vault at $Vault"; exit 2 }
$Vault = (Resolve-Path -LiteralPath $Vault).ProviderPath
# The library's own parameters land in this scope when it is dot-sourced: pass ours through. Loaded before the first
# git call: it keeps programs from being taken from the vault or the current folder.
. (Join-Path $PSScriptRoot 'capture\brain-capture.ps1') -Lib -Vault $Vault
$Repo = Split-Path -Parent $PSScriptRoot
# The migrator runs in $Repo, so a path given relative to this folder is made whole first.
if ($Manifest) { $Manifest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Manifest) }
if ($Pages) { $Pages = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Pages) }
if (-not $LiveFolder) { $LiveFolder = $Repo }
if (-not $PreviousTag) {
  $PreviousTag = [string](@(& git -C $LiveFolder describe --tags --abbrev=0 --match 'live-*' 'HEAD^' 2>$null) | Select-Object -First 1)
  if ($LASTEXITCODE -ne 0 -or -not $PreviousTag.Trim()) { $PreviousTag = '<the previous live tag>' }
  $PreviousTag = $PreviousTag.Trim()
}
$Migrator = Join-Path $Repo 'scripts\migrate_layout.py'
. (Join-Path $PSScriptRoot 'migrate-lock.ps1')
. (Join-Path $PSScriptRoot 'layout.ps1')
# Folder names: the new ones from layout.ps1, the old ones as the vaults have them before the migration.
$NewEpisodes = $VaultLayout.sources_episodes
$NewInbox = $VaultLayout.sources_inbox
$OldEpisodes = 'Episodes'
$OldInbox = 'Logs/inbox'
$Utf8 = New-Object Text.UTF8Encoding($false)
[Console]::OutputEncoding = $Utf8
$env:PYTHONIOENCODING = 'utf-8'
$LogDir = Join-Path $Vault '.claude-runs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$MigLog = Join-Path $LogDir ('migrate-layout-' + $Started.ToString('yyyy-MM-dd') + '.log')
$ModeName = if ($Rollback) { 'rollback' } else { 'apply' }

function Write-MigLog([string]$Text) {
  $line = "$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))  $Text"
  [IO.File]::AppendAllText($MigLog, $line + "`r`n", $Utf8)
  [Console]::Out.WriteLine($Text)
}
function Invoke-VaultGit([string[]]$GitArgs) {
  $out = @(& git -c core.quotepath=false -C $Vault @GitArgs 2>&1 | ForEach-Object { "$_" })
  [pscustomobject]@{ Code = $LASTEXITCODE; Out = $out }
}
function Invoke-Migrator([string[]]$MigArgs) {
  $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
  if (-not $uv) { Write-MigLog 'ERROR uv not found on PATH'; return 2 }
  # --directory: uv would use a .venv it finds in the current folder.
  & $uv run --directory $Repo --no-project --quiet --python 3.13 --with pyyaml python $Migrator --path $Vault @MigArgs 2>&1 | ForEach-Object { Write-MigLog "  $_" }
  $LASTEXITCODE
}
function Read-Answer([string]$Expect, [string[]]$Lines) {
  foreach ($l in $Lines) { Write-MigLog $l }
  $a = [Console]::In.ReadLine()
  # A piped answer can arrive behind a byte-order mark: anything before the first printable character is dropped.
  $a = if ($null -eq $a) { '' } else { ($a -replace '^[^!-~]+', '').Trim() }
  Write-MigLog "ANSWER '$a'"
  $a -ceq $Expect
}
# The rollback checks; all functions and git, nothing from this script's folder.
function Test-EpisodesSafe {
  $ok = $true
  $st = Invoke-VaultGit @('status', '--porcelain', '--untracked-files=all')
  $epRe = '(^|[ /"])(' + [regex]::Escape($OldEpisodes) + '|' + [regex]::Escape($NewEpisodes) + ')/'
  $bad = @($st.Out | Where-Object { $_ -match $epRe })
  if ($st.Code -ne 0 -or $bad.Count) { Write-MigLog "CHECK failed: git status lists Episode paths: $($bad -join '; ')"; $ok = $false }
  foreach ($p in "$OldEpisodes/x.md", "$NewEpisodes/x.md") {
    $ci = Invoke-VaultGit @('check-ignore', '-q', $p)
    if ($ci.Code -ne 0) { Write-MigLog "CHECK failed: $p is not ignored"; $ok = $false }
  }
  $add = Invoke-VaultGit @('add', '-A', '--dry-run')
  $staged = @($add.Out | Where-Object { $_ -match $epRe })
  if ($staged.Count) { Write-MigLog "CHECK failed: git add -A would stage: $($staged -join '; ')"; $ok = $false }
  $tracked = Invoke-VaultGit @('ls-files', '--', $OldEpisodes, $NewEpisodes)
  if (@($tracked.Out | Where-Object { $_ }).Count) { Write-MigLog "CHECK failed: tracked Episode files: $($tracked.Out -join '; ')"; $ok = $false }
  $ok
}
# Plain-move every file under one folder that git does not track (untracked or ignored) to another.
# $true when every file moved (or stayed because its name is taken); $false after it logged, by name,
# each file it could not move. (No local may be named $to or $from: PowerShell names ignore case, and
# one would overwrite the parameter.)
function Move-Untracked([string]$From, [string]$To, [string]$Label) {
  $src = Join-Path $Vault ($From -replace '/', '\')
  if (-not (Test-Path -LiteralPath $src)) { Write-MigLog "$Label moved back: 0"; return $true }
  $ls = Invoke-VaultGit @('ls-files', '--others', '--', $From)
  if ($ls.Code -ne 0) { Write-MigLog "ERROR $Label`: git ls-files $From failed: $($ls.Out -join ' ')"; return $false }
  $n = 0
  $failed = 0
  foreach ($rel in @($ls.Out | Where-Object { $_ })) {
    $rest = $rel.Substring($From.Length).TrimStart('/')
    $dest = Join-Path $Vault (($To + '/' + $rest) -replace '/', '\')
    if (Test-Path -LiteralPath $dest) { Write-MigLog "$Label kept in place (name taken in $To): $rest"; continue }
    try {
      New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) -ErrorAction Stop | Out-Null
      Move-Item -LiteralPath (Join-Path $Vault ($rel -replace '/', '\')) -Destination $dest -ErrorAction Stop
      $n++
    } catch {
      Write-MigLog "ERROR $Label not moved: $rel -> $To/$rest ($($_.Exception.Message))"
      $failed++
    }
  }
  # Folders the moves emptied go too, deepest first: a tracked file can still sit in $src until the
  # route moves it, and an empty subfolder would keep git from removing the folder then.
  $dirs = @(Get-ChildItem -LiteralPath $src -Recurse -Directory -Force | Sort-Object { $_.FullName.Length } -Descending) + @(Get-Item -LiteralPath $src -Force)
  foreach ($d in $dirs) { if (-not @(Get-ChildItem -LiteralPath $d.FullName -Force).Count) { Remove-Item -LiteralPath $d.FullName -Force } }
  Write-MigLog "$Label moved back: $n"
  if ($failed) {
    Write-MigLog "ERROR $Label`: $failed file(s) not moved (named above); nothing else done. Close what holds them, then run this script again: it moves the rest."
    return $false
  }
  $true
}
function Save-Snapshot([string]$Message) {
  $st = Invoke-VaultGit @('status', '--porcelain')
  if (@($st.Out | Where-Object { $_ }).Count) {
    $null = Invoke-VaultGit @('add', '-A')
    $c = Invoke-VaultGit @('commit', '-q', '--no-verify', '-m', $Message)
    if ($c.Code -ne 0) { Write-MigLog "ERROR snapshot commit failed: $($c.Out -join ' ')"; return $false }
    Write-MigLog "SNAPSHOT committed: $Message"
  }
  $true
}
function Get-AppliedManifest {
  if ($Manifest) { return $Manifest }
  $c = @(Get-ChildItem -LiteralPath $LogDir -Filter 'e124-manifest-*.json' -File -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
  foreach ($f in $c) {
    try { $j = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($f.FullName, $Utf8)); if ($j.applied -and $j.applied.commits.c4) { return $f.FullName } } catch { }
  }
  $null
}

Write-MigLog "=== migrate-layout pid=$PID mode=$ModeName vault=$Vault repo=$Repo"
if (-not (Test-Path -LiteralPath (Join-Path $Vault '.git'))) { Write-MigLog 'ERROR the vault is not a git repository'; exit 2 }
if (-not (Get-Command Get-PassLockName -ErrorAction SilentlyContinue) -or -not (Get-Command Get-MigrateLockName -ErrorAction SilentlyContinue) -or -not $NewEpisodes -or -not $NewInbox) {
  Write-MigLog 'ERROR the lock libraries did not load: no lock, nothing done'; exit 2
}
# The migration lock first: a second migration on the same vault stops here.
$migName = Get-MigrateLockName $Vault
$mig = New-Object Threading.Mutex($false, $migName)
$got = $false
try { $got = $mig.WaitOne(0) }
catch [Threading.AbandonedMutexException] { $got = $true; Write-MigLog 'LOCK the previous migration died without releasing its lock' }
if (-not $got) { Write-MigLog 'LOCK held by another migration - nothing done'; $mig.Dispose(); exit 3 }
$lockName = Get-PassLockName $Vault
$mx = New-Object Threading.Mutex($false, $lockName)
$got = $false
try { $got = $mx.WaitOne(0) }
catch [Threading.AbandonedMutexException] { $got = $true; Write-MigLog 'LOCK the previous holder died without releasing it' }
if (-not $got) {
  Write-MigLog 'LOCK held by another pass - nothing done'
  $mx.Dispose(); $mig.ReleaseMutex(); $mig.Dispose(); exit 3
}
Write-MigLog "LOCK taken ($lockName; $migName)"
$installLines = @(
  "  The target tag is already checked out in the live folder: git -C $LiveFolder checkout --detach live-N.",
  "  1. powershell -NoProfile -ExecutionPolicy Bypass -File $LiveFolder\windows\setup.ps1 -ReinstallPlugin",
  "  2. Re-index: `$env:MERIDIAN_MEM_INDEX='1'; `$env:MERIDIAN_MEM_VAULT_PATH='$Vault'; uv run --directory $LiveFolder python scripts\vault_search.py `"reindex`" --limit 1",
  '     (twice: the second run returns at once).',
  '  Setup runs only from the live folder, never from a development clone.'
)
# The run itself; it returns the exit code.
function Invoke-Migration {
  # 0: an Apply stopped partway is rolled back before anything else, and nothing else runs.
  $rc = Invoke-Migrator @('--recover')
  if ($rc -eq 5) {
    Write-MigLog 'RECOVERED: an Apply that was stopped partway is rolled back; the vault is at pre-e124 again. Nothing else was done: read the log, then run this script again.'
    return 5
  }
  if ($rc -ne 0) {
    Write-MigLog "ERROR an Apply was stopped partway and could not be rolled back (exit $rc): nothing done. Read the lines above; the marker in .git keeps every other run out until it is resolved."
    return 2
  }
  if (-not $Rollback) {
    # 1-2: snapshot, tag.
    if (-not (Save-Snapshot 'Snapshot before the layout migration')) { return 1 }
    $tag = Invoke-VaultGit @('rev-parse', '-q', '--verify', 'refs/tags/pre-e124')
    if ($tag.Code -eq 0) { Write-MigLog "TAG pre-e124 exists ($($tag.Out[0])); kept" }
    else {
      $t = Invoke-VaultGit @('tag', 'pre-e124')
      if ($t.Code -ne 0) { Write-MigLog "ERROR tag failed: $($t.Out -join ' ')"; return 1 }
      Write-MigLog "TAG pre-e124 at $((Invoke-VaultGit @('rev-parse', 'HEAD')).Out[0])"
    }
    $startHead = (Invoke-VaultGit @('rev-parse', 'HEAD')).Out[0]
    if (-not $Pages) {
      Write-MigLog 'WARN no -Pages: the Apply installs no new Home, _CLAUDE.md, bases or .obsidian settings (the new pages). Stop at the pause unless that is meant.'
    }
    # 3: the dry run.
    if (-not $Manifest) { $Manifest = Join-Path $LogDir ('e124-manifest-' + (Get-Date).ToString('yyyyMMdd-HHmmss') + '.json') }
    $pageArgs = if ($Pages) { @('--pages', $Pages) } else { @() }
    Write-MigLog "DRY RUN (manifest $Manifest)"
    $r = Invoke-Migrator (@('--manifest', $Manifest) + $pageArgs)
    if ($r -ne 0) { Write-MigLog "ERROR the dry run failed (exit $r)"; return 1 }
    $plan = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($Manifest, $Utf8))
    if ([int]$plan.to_do -eq 0) { Write-MigLog 'NOTHING TO DO: the vault is already in the five rooms'; return 0 }
    # 4: the operator reads the counts.
    if (-not (Read-Answer 'APPLY' @('PAUSE: read the dry run above. Type APPLY to migrate, anything else to stop.'))) {
      Write-MigLog 'ABORTED: no APPLY'
      return 4
    }
    # 5-8.
    $r = Invoke-Migrator (@('--apply', '--manifest', $Manifest) + $pageArgs)
    if ($r -ne 0) {
      # The migrator rolls itself back when it can; after a kill its marker remains: --recover does it.
      $rc = Invoke-Migrator @('--recover')
      $head = (Invoke-VaultGit @('rev-parse', 'HEAD')).Out[0]
      $st = @((Invoke-VaultGit @('status', '--porcelain')).Out | Where-Object { $_ })
      if (($rc -eq 0 -or $rc -eq 5) -and $head -eq $startHead -and -not $st.Count) {
        Write-MigLog "ROLLED BACK: the Apply did not finish (exit $r); the vault is at pre-e124 again. Read the error above, fix it, then run this script again."
        return 1
      }
      Write-MigLog "ERROR the Apply did not finish (exit $r) and the vault is not back at $startHead (recover exit $rc, HEAD $head, $($st.Count) changed paths): nothing else done. Run this script again: it rolls back a recorded partial Apply before anything else."
      return 1
    }
    Write-MigLog "APPLIED (manifest $Manifest)"
    # 9: install, from the live folder only.
    $null = Read-Answer 'DONE' (@('PAUSE: install the matching plugin from the live folder, then type DONE.') + $installLines)
    Write-MigLog 'DONE'
  } else {
    $mf = Get-AppliedManifest
    if (-not $mf -or -not (Test-Path -LiteralPath $mf)) { Write-MigLog 'ERROR no manifest with an Apply in it (give -Manifest)'; return 2 }
    $m = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($mf, $Utf8))
    $cm = $m.applied.commits
    Write-MigLog "ROLLBACK manifest $mf (c3=$($cm.c3) c4=$($cm.c4))"
    # 1: Episodes back first, plain (they are ignored and never staged). Then what capture wrote to the
    #    new inbox since the Apply and no pass has committed: the old runner reads only the old inbox.
    if (-not (Move-Untracked $NewEpisodes $OldEpisodes 'EPISODES')) { return 1 }
    if (-not (Move-Untracked $NewInbox $OldInbox 'INBOX')) { return 1 }
    if (-not (Save-Snapshot 'Pre-rollback snapshot')) { return 1 }
    # 2: the clean window decides the route.
    $r = Invoke-Migrator @('--clean-window', '--manifest', $mf)
    if ($r -eq 0) {
      $revert = @($cm.c4, $cm.c3 | Where-Object { $_ })
      Write-MigLog "ROUTE revert ($($revert -join ' '))"
      $rv = Invoke-VaultGit (@('revert', '--no-edit') + $revert)
      if ($rv.Code -ne 0) {
        Write-MigLog "ERROR git revert failed: $($rv.Out -join ' ')"
        $null = Invoke-VaultGit @('revert', '--abort')
        return 1
      }
    } elseif ($r -eq 1) {
      Write-MigLog 'ROUTE reverse (migrate_layout.py --reverse)'
      $rr = Invoke-Migrator @('--reverse', '--manifest', $mf)
      if ($rr -ne 0) { Write-MigLog "ERROR --reverse failed (exit $rr)"; return 1 }
    } else { Write-MigLog "ERROR the clean-window test failed (exit $r)"; return 1 }
    # 3: checks.
    if (-not (Test-EpisodesSafe)) { return 1 }
    Write-MigLog "CHECK ok: no Episode path tracked or stageable; $OldEpisodes/ and $NewEpisodes/ ignored"
    # 4: the previous plugin, from the live folder only.
    $null = Read-Answer 'DONE' @(
      'PAUSE: reinstall the previous plugin from the live folder, then type DONE.',
      "  1. git -C $LiveFolder checkout --detach $PreviousTag   (or the previous live-N)",
      "  2. powershell -NoProfile -ExecutionPolicy Bypass -File $LiveFolder\windows\setup.ps1 -ReinstallPlugin",
      '  Setup runs only from the live folder.'
    )
    Write-MigLog 'DONE'
    # 5: the checks once more, after the live folder moved.
    if (-not (Test-EpisodesSafe)) { return 1 }
    Write-MigLog 'CHECK final ok'
  }
  0
}
$code = 1
try {
  $code = Invoke-Migration
} catch {
  # Nothing ends the run without a line in the log that says what failed.
  Write-MigLog "ERROR unexpected failure in the $ModeName run: $($_.Exception.Message) (at $($_.InvocationInfo.PositionMessage -replace '\s+', ' '))"
  $code = 1
} finally {
  try { $mx.ReleaseMutex() } catch { }
  $mx.Dispose()
  try { $mig.ReleaseMutex() } catch { }
  $mig.Dispose()
  Write-MigLog "LOCK released; === migrate-layout end exit=$code after $([int]((Get-Date) - $Started).TotalSeconds) s"
}
exit $code
