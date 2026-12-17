# windows/migrate-layout.ps1, the wrapper that holds the vault's pass lock around the layout
# migration. Real scripts on scratch vaults in a sandbox (never the real profile or a protected vault), with the
# answers to its two pauses typed on stdin. The wrapper runs from a throwaway "live folder" git repo, as the
# migration of a vault in daily use runs it from a checkout held at one commit, and the rollback test checks that
# folder out to another commit during the pause, as the real rollback does. The migration handles only the plugin's own layout:
# a root file the layout does not name (.feed-optin) and an inbox file another tool wrote stay as they are,
# and a migrate-layout.txt left in the capture home by an older build changes nothing.
$ErrorActionPreference = 'Continue'
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$Win = Split-Path -Parent $PSScriptRoot
$RepoRoot = Split-Path -Parent $Win
. (Join-Path $Win 'capture\tests\common.ps1')
$sb = New-Sandbox
$Utf8 = New-Object Text.UTF8Encoding($false)
$today = Get-Date -Format 'yyyy-MM-dd'
$Wrapper = Join-Path $Win 'migrate-layout.ps1'

# ---- the pin rule: nothing here runs setup from a dev clone or reverts plugin code --------
# The wrapper names no clone by path: every setup.ps1 it prints, and every git -C it runs, is on the
# live folder (the folder it runs from) or on the vault.
$code = @(Get-Content -LiteralPath $Wrapper | Where-Object { $_ -notmatch '^\s*#' })
$setupLines = @($code | Where-Object { $_ -match 'setup\.ps1' })
T 'every setup.ps1 the wrapper names is under $LiveFolder' ($setupLines.Count -ge 2 -and -not @($setupLines | Where-Object { $_ -notmatch '\$LiveFolder\\windows\\setup\.ps1' }).Count)
$gitC = @($code | Select-String -Pattern 'git(\.exe)?\s.*-C\s+(\S+)' -AllMatches | ForEach-Object { $_.Matches } | ForEach-Object { $_.Groups[2].Value })
T 'every git -C in the wrapper is on the live folder or the vault' ($gitC.Count -ge 1 -and -not @($gitC | Where-Object { $_ -notin '$LiveFolder', '$Vault' }).Count)
T 'the wrapper holds no user path' (-not @(Select-String -LiteralPath $Wrapper -Pattern '[A-Za-z]:\\Users\\').Count)
$reverts = @(Select-String -LiteralPath $Wrapper -Pattern "'revert'")
$plugin = @($reverts | Where-Object { $_.Line -notmatch 'Invoke-VaultGit' })
T 'every git revert in the wrapper is on the vault (Invoke-VaultGit), none on plugin code' ($reverts.Count -ge 1 -and -not $plugin.Count)
T 'the wrapper never calls setup.ps1 itself' (-not @(Select-String -LiteralPath $Wrapper -Pattern '&\s*[^#]*setup\.ps1').Count)
T 'the wrapper has no link-file step and reads no settings' (-not @(Select-String -LiteralPath $Wrapper -CaseSensitive -Pattern 'C1\b|c1=|--settings|LinkFile|link file|migrate-layout\.txt').Count)

# ---- rigs -------------------------------------------------------------------------------------------
function Write-File([string]$Root, [string]$Rel, [string]$Text) {
  $p = Join-Path $Root $Rel
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $p) | Out-Null
  [IO.File]::WriteAllText($p, $Text, $Utf8)
}
function Invoke-G([string]$Dir) { $a = $args; $o = @(& git.exe -C $Dir @a 2>&1 | ForEach-Object { "$_" }); $o }
function Note([string]$Kind, [string]$Body) { "---`ntype: $Kind`ndate: 2026-11-01`ntags: [$Kind]`nai-first: true`n---`n`n## For future agent`n`n$Body`n" }
# Eight Episodes, some in nested folders (the rollback moved only the first).
$EpisodeRels = @('2026-11-01-abcd1234.md', '2026-11-02-b2.md', '2026-11/c3.md', '2026-11/d4 with space.md',
  '2026-11/week 2/e5.md', 'deep/a/b/f6.md', 'deep/a/g7.md', 'h8.txt')
function Test-AllEpisodes([string]$VaultPath, [string]$Root, [string]$Other, [string]$Label) {
  $here = @($EpisodeRels | Where-Object { Test-Path -LiteralPath (Join-Path $VaultPath (($Root + '/' + $_) -replace '/', '\')) }).Count
  $od = Join-Path $VaultPath ($Other -replace '/', '\')
  $there = if (Test-Path -LiteralPath $od) { @(Get-ChildItem -LiteralPath $od -Recurse -File -Force).Count } else { 0 }
  T "$Label`: all $($EpisodeRels.Count) Episodes are in $Root/ ($here), none left in $Other/ ($there)" ($here -eq $EpisodeRels.Count -and $there -eq 0)
}
function New-OldVault([string]$Name) {
  $v = Join-Path $sb $Name
  New-Item -ItemType Directory -Force -Path $v | Out-Null
  $null = Invoke-G $v init -q -b main
  $null = Invoke-G $v config user.name Test; $null = Invoke-G $v config user.email test@example.invalid; $null = Invoke-G $v config core.autocrlf false
  Write-File $v '.gitignore' "/Episodes/`n.claude-runs/`n"
  Write-File $v '.feed-optin' "c:/elsewhere`n"
  Write-File $v 'Home.md' (Note 'home' 'Old home. [[Entities/Tool A]]')
  Write-File $v 'log.md' "# Log`n"
  Write-File $v 'Projects/Alpha.md' (Note 'project' 'Alpha. [[Entities/Tool A]] [[Daily/2026-11-01]] [[Logs/inbox/auto-x]]')
  Write-File $v 'Entities/Tool A.md' (Note 'entity' 'A tool.')
  Write-File $v 'Daily/2026-11-01.md' (Note 'daily' 'A day.')
  Write-File $v 'Logs/inbox/auto-x.md' "---`ntype: inbox`ndate: 2026-11-30`nsource: feedbot`n---`n`n- [[Projects/Alpha]]: a fact.`n"
  Write-File $v 'Bases/Daily.base' "filters:`n  and:`n    - file.inFolder(`"Daily`")`n"
  foreach ($e in $EpisodeRels) { Write-File $v "Episodes/$e" "verbatim $e`n" }
  $null = Invoke-G $v add -A; $null = Invoke-G $v commit -q -m seed
  $v
}
# The live folder: the wrapper, the capture library and the migrator, committed (A); commit B changes them
# so that anything run from the folder after the checkout fails loudly.
$live = Join-Path $sb 'live'
foreach ($f in 'windows\migrate-layout.ps1', 'windows\migrate-lock.ps1', 'windows\layout.ps1', 'windows\capture\brain-capture.ps1', 'scripts\migrate_layout.py', 'scripts\agent_next.py', 'scripts\meridian_env.py', 'scripts\vault_layout.py', 'scripts\note_file.py', 'scripts\program_search.py') {
  $to = Join-Path $live $f
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
  Copy-Item -LiteralPath (Join-Path $RepoRoot $f) -Destination $to
}
$null = Invoke-G $live init -q -b main
$null = Invoke-G $live config user.name Test; $null = Invoke-G $live config user.email test@example.invalid
# The install before this one: a tagged commit under A. The rollback pause names that tag, found in the
# live folder's own history, never a tag spelled out in the wrapper.
$null = Invoke-G $live commit -q --allow-empty -m Z; $null = Invoke-G $live tag live-1
$null = Invoke-G $live add -A; $null = Invoke-G $live commit -q -m A
$liveA = @(Invoke-G $live rev-parse HEAD)[0]
Write-File $live 'scripts\migrate_layout.py' "raise SystemExit(9)`n"
$null = Invoke-G $live rm -q -- windows/capture/brain-capture.ps1
$null = Invoke-G $live add -A; $null = Invoke-G $live commit -q -m B
$liveB = @(Invoke-G $live rev-parse HEAD)[0]
$null = Invoke-G $live checkout -q $liveA
$LiveWrapper = Join-Path $live 'windows\migrate-layout.ps1'
# A settings file an older build read, left in the sandbox capture home: nothing reads it now.
Write-File $env:MERIDIAN_MEM_CAPTURE_HOME 'migrate-layout.txt' "machine-source: feedbot`nlink-file: .feed-optin`ndrop-item: **Feedbot`n"
# The root file the layout does not name, as every vault here has it; no migration commit may touch it.
function Test-RootFile([string]$VaultPath, [string]$Label) {
  $same = (Test-Path -LiteralPath (Join-Path $VaultPath '.feed-optin')) -and ((Read-Shared (Join-Path $VaultPath '.feed-optin')) -ceq "c:/elsewhere`n")
  $touched = @(Invoke-G $VaultPath log --format= --name-only | Where-Object { $_ -ceq '.feed-optin' }).Count
  T "$Label`: the root file the layout does not name is untouched, in no commit but the seed" ($same -and $touched -eq 1)
}
# A pass install, as setup.ps1 lays it out: run-pass.ps1 next to brain-capture.ps1 and layout.ps1.
$bin = Join-Path $sb 'bin'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
foreach ($f in 'scheduled\run-pass.ps1', 'capture\brain-capture.ps1', 'layout.ps1') { Copy-Item -LiteralPath (Join-Path $Win $f) -Destination $bin }

function Read-Shared([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return '' }
  $fs = [IO.File]::Open($Path, 'Open', 'Read', 'ReadWrite'); try { (New-Object IO.StreamReader($fs)).ReadToEnd() } finally { $fs.Close() }
}
function Start-Wrapper([string]$Script, [string]$VaultPath, [string]$Out, [string]$More = '') {
  $psi = New-Object Diagnostics.ProcessStartInfo
  $psi.FileName = 'cmd.exe'
  $psi.Arguments = "/c powershell -NoProfile -ExecutionPolicy Bypass -File `"$Script`" -Vault `"$VaultPath`" $More > `"$Out`" 2>&1"
  $psi.UseShellExecute = $false; $psi.RedirectStandardInput = $true; $psi.CreateNoWindow = $true
  [Diagnostics.Process]::Start($psi)
}
function Send-Line($Proc, [string]$Text) {
  $b = [Text.Encoding]::ASCII.GetBytes("$Text`r`n")
  $Proc.StandardInput.BaseStream.Write($b, 0, $b.Length); $Proc.StandardInput.BaseStream.Flush()
}
function Wait-Text([string]$Path, [string]$Text, [int]$Sec = 180) {
  $end = (Get-Date).AddSeconds($Sec)
  while ((Get-Date) -lt $end) { if ((Read-Shared $Path).Contains($Text)) { return $true }; Start-Sleep -Milliseconds 300 }
  $false
}
function Wait-Exit($Proc, [int]$Sec = 300) { if (-not $Proc.WaitForExit($Sec * 1000)) { try { $Proc.Kill() } catch { }; return -1 }; $Proc.ExitCode }
function Invoke-PassProbe([string]$VaultPath) {
  # -Isolated reads no plugin registry and no settings.json: it is handed a plugin root and a protected list.
  $env:MERIDIAN_MEM_PLUGIN_ROOT = $sb; $env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $sb 'protected-stand-in'
  & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $bin 'run-pass.ps1') -Vault $VaultPath -Trigger test -Isolated | Out-Null
  Read-Shared (Join-Path $VaultPath ".claude-runs\pass-$today.log")
}
function Count-Of([string]$Text, [string]$Sub) { ([regex]::Matches($Text, [regex]::Escape($Sub))).Count }
# The wrapper's full Apply on a vault: APPLY, then DONE. Returns the exit code.
function Invoke-Apply([string]$VaultPath, [string]$Out) {
  $p = Start-Wrapper $LiveWrapper $VaultPath $Out
  if (-not (Wait-Text $Out 'Type APPLY')) { try { $p.Kill() } catch { }; return -2 }
  Send-Line $p 'APPLY'
  if (-not (Wait-Text $Out 'then type DONE')) { try { $p.Kill() } catch { }; return -3 }
  Send-Line $p 'DONE'
  Wait-Exit $p
}
function Test-Episodes([string]$VaultPath, [string]$Label) {
  $st = @(Invoke-G $VaultPath status --porcelain --untracked-files=all | Where-Object { $_ -match 'Episodes/' })
  T "$Label`: git status lists no Episode path" (-not $st.Count)
  & git -C $VaultPath check-ignore -q Episodes/x.md; $a = $LASTEXITCODE
  & git -C $VaultPath check-ignore -q Sources/Episodes/x.md; $b = $LASTEXITCODE
  T "$Label`: Episodes/ and Sources/Episodes/ are both ignored" ($a -eq 0 -and $b -eq 0)
  $add = @(Invoke-G $VaultPath add -A --dry-run | Where-Object { $_ -match 'Episodes/' })
  T "$Label`: git add -A stages no Episode path" (-not $add.Count)
  T "$Label`: no Episode file is tracked" (-not @(Invoke-G $VaultPath ls-files -- Episodes Sources/Episodes | Where-Object { $_ }).Count)
}

# ---- the lock: a held pass lock makes the wrapper do nothing -------------------------------------
$v0 = New-OldVault 'vault held'
$held = New-Object Threading.Mutex($false, (Get-PassLockName $v0))
$null = $held.WaitOne(0)
$out0 = Join-Path $sb 'held.txt'
$p0 = Start-Wrapper $LiveWrapper $v0 $out0
$c0 = Wait-Exit $p0 120
$held.ReleaseMutex(); $held.Dispose()
T 'a held pass lock: the wrapper exits 3' ($c0 -eq 3)
T 'a held pass lock: it logs LOCK held and does nothing' ((Read-Shared $out0).Contains('LOCK held by another pass') -and -not (Invoke-G $v0 tag).Count)

# ---- the migration lock (windows/migrate-lock.ps1) ------------------------------------------------
. (Join-Path $Win 'migrate-lock.ps1')
$expectName = 'Global\meridian-migrate-' + [IO.Path]::GetFullPath($v0).TrimEnd('\').ToLowerInvariant().Replace('\', '/')
T 'migration lock: the name is Global\meridian-migrate-<lowercased path, / separators>' ((Get-MigrateLockName $v0) -ceq $expectName)
T 'migration lock: spelling of the path does not change the name' ((Get-MigrateLockName ($v0.ToUpperInvariant() + '\')) -ceq $expectName)
T 'migration lock: differs from the pass lock' ((Get-MigrateLockName $v0) -ne (Get-PassLockName $v0))
# The same name as capture computes, for three vault paths, one longer than 200 characters (hashed).
$longPath = 'C:\Vaults\' + ('deep folder\' * 20) + 'vault'
$lockPaths = @($v0, 'D:\Some Vault\Brain', $longPath)
$sha = [Security.Cryptography.SHA256]::Create()
$longKey = -join ($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes([IO.Path]::GetFullPath($longPath).ToLowerInvariant().Replace('\', '/')))[0..7] | ForEach-Object { $_.ToString('x2') })
$sha.Dispose()
T 'migration lock: a path over 200 characters is hashed to 16 hex digits' ((Get-MigrateLockName $longPath) -ceq "Global\meridian-migrate-$longKey")
foreach ($lp in $lockPaths) {
  # The capture library's pass-lock key is the same rule: the two names share it.
  $passKey = (Get-PassLockName $lp) -replace '^Local\\SecondBrainPass-', ''
  T "migration lock: same key as the capture library's lock rule ($($lp.Length) chars)" ((Get-MigrateLockName $lp) -ceq "Global\meridian-migrate-$passKey")
}
# Capture's own Get-MigrationLockName must give the same name.
T "capture's library has Get-MigrationLockName" ([bool](Get-Command Get-MigrationLockName -ErrorAction SilentlyContinue))
foreach ($lp in $lockPaths) { T "migration lock: equals capture's Get-MigrationLockName ($($lp.Length) chars)" ((Get-MigrateLockName $lp) -ceq (Get-MigrationLockName $lp)) }
T 'migration lock: free when nobody holds it' (-not (Test-MigrateRunning $v0))
# The helper holds it from another process, as the wrapper does.
function Start-Holder([string]$VaultPath) {
  $h = [pscustomobject]@{ Ready = (Join-Path $sb ('ready-' + [guid]::NewGuid().ToString('N').Substring(0, 6))); Stop = (Join-Path $sb ('stop-' + [guid]::NewGuid().ToString('N').Substring(0, 6))); Proc = $null }
  $h.Proc = Start-Process -FilePath powershell.exe -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $PSScriptRoot 'hold-migrate-lock.ps1') + '"'), '-Vault', ('"' + $VaultPath + '"'), '-ReadyFile', ('"' + $h.Ready + '"'), '-StopFile', ('"' + $h.Stop + '"'), '-MaxSec', '120')
  $end = (Get-Date).AddSeconds(30)
  while (-not (Test-Path -LiteralPath $h.Ready) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 100 }
  $h
}
function Stop-Holder($h) { [IO.File]::WriteAllText($h.Stop, 'stop'); $null = $h.Proc.WaitForExit(30000) }
$h0 = Start-Holder $v0
T 'helper: writes its ready file with the lock name' ((Test-Path -LiteralPath $h0.Ready) -and ([IO.File]::ReadAllText($h0.Ready) -ceq $expectName))
T 'helper: while it runs, Test-MigrateRunning is true' (Test-MigrateRunning $v0)
$outM = Join-Path $sb 'held-migrate.txt'
$cM = Wait-Exit (Start-Wrapper $LiveWrapper $v0 $outM) 120
T 'a held migration lock: the wrapper exits 3 and logs LOCK held' ($cM -eq 3 -and (Read-Shared $outM).Contains('LOCK held by another migration'))
T 'a held migration lock: the pass lock is left free' (-not (Test-PassRunning $v0))
Stop-Holder $h0
T 'helper: exit 0 and the lock is free after the stop file' ($h0.Proc.ExitCode -eq 0 -and -not (Test-MigrateRunning $v0))

# ---- the Apply ----------------------------------------------------------------------------------
$v1 = New-OldVault 'vault one'
$out1 = Join-Path $sb 'apply1.txt'
$p1 = Start-Wrapper $LiveWrapper $v1 $out1
T 'apply: the dry run pauses for APPLY' (Wait-Text $out1 'Type APPLY')
$log1 = Read-Shared $out1
T 'apply: LOCK taken is logged' ($log1.Contains('LOCK taken (Local\SecondBrainPass-'))
T 'apply: the dry run prints its manifest path' ($log1 -match 'manifest: .*e124-manifest-')
T 'apply: the dry run names no outside writer and reads no settings' (-not ($log1 -cmatch 'machine source|SETTINGS|link file|C1\b'))
$pl = Invoke-PassProbe $v1
T 'apply: run-pass.ps1 -Isolated during the dry-run pause logs LOCK held' ((Count-Of $pl 'LOCK held by another pass') -eq 1)
Send-Line $p1 'APPLY'
T 'apply: the install pause comes after the apply' (Wait-Text $out1 'then type DONE')
$log1 = Read-Shared $out1
$pause1 = $log1.Substring($log1.IndexOf('PAUSE: install'))
T 'apply pause: names the live folder the wrapper runs from' ($pause1.Contains("git -C $live checkout --detach"))
T 'apply pause: setup runs from the live folder' ($pause1.Contains("-File $live\windows\setup.ps1 -ReinstallPlugin"))
T 'apply pause: the re-index command' ($pause1.Contains('MERIDIAN_MEM_INDEX=''1''') -and $pause1.Contains('vault_search.py'))
$pl = Invoke-PassProbe $v1
T 'apply: run-pass.ps1 -Isolated during the install pause logs LOCK held' ((Count-Of $pl 'LOCK held by another pass') -eq 2)
T 'apply: the wrapper holds the migration lock during the install pause' (Test-MigrateRunning $v1)
Send-Line $p1 'DONE'
$c1 = Wait-Exit $p1
$log1 = Read-Shared $out1
T 'apply: exit 0' ($c1 -eq 0)
T 'apply: the lock is released at the end' ($log1.Contains('LOCK released'))
Test-RootFile $v1 'apply'
$subj = @(Invoke-G $v1 log --format=%s -5)
T 'apply: commits C4, C3, C2 in order, on the seed the tag names' (($subj[0..3] -join '|') -eq 'Layout migration: links and pages|Layout migration: five rooms (renames)|Layout migration: ignore Sources/Episodes|seed' -and @(Invoke-G $v1 rev-parse 'pre-e124^{commit}')[0] -eq @(Invoke-G $v1 rev-parse HEAD~3)[0])
$mf1 = Get-ChildItem -LiteralPath (Join-Path $v1 '.claude-runs') -Filter 'e124-manifest-*.json' | Sort-Object Name | Select-Object -Last 1
$j1 = ConvertFrom-Json ([IO.File]::ReadAllText($mf1.FullName, $Utf8))
T 'apply: the manifest has no link file and no c1' (-not ($j1.PSObject.Properties.Name -contains 'link_file') -and -not ($j1.applied.commits.PSObject.Properties.Name -contains 'c1'))
T 'apply: the vault is in the five rooms' ((Test-Path -LiteralPath (Join-Path $v1 'Knowledge\Tool A.md')) -and (Test-Path -LiteralPath (Join-Path $v1 'Journal\2026-11-01.md')) -and (Test-Path -LiteralPath (Join-Path $v1 'Sources\inbox\auto-x.md')) -and -not (Test-Path -LiteralPath (Join-Path $v1 'Entities')))
T 'apply: the Episode was plain-moved' (Test-Path -LiteralPath (Join-Path $v1 'Sources\Episodes\2026-11-01-abcd1234.md'))
Test-AllEpisodes $v1 'Sources/Episodes' 'Episodes' 'apply'
Test-Episodes $v1 'apply'
$pl = Invoke-PassProbe $v1
T 'apply: after the wrapper ends, a pass takes the lock' ($pl.Contains('LOCK taken'))
T 'apply: after the wrapper ends, the migration lock is free' (-not (Test-MigrateRunning $v1))

# ---- the rollback inside the clean window, while the live folder moves ----------------------------
# Capture wrote a new inbox item after the Apply and no pass has committed it.
$NewInboxRels = @('auto-new.md', 'auto-new-2.md', 'later/auto-new-3.md')
foreach ($i in $NewInboxRels) { Write-File $v1 "Sources/inbox/$i" "---`ntype: inbox`ndate: 2026-12-07`n---`n`n- [[Projects/Alpha]]: after the Apply ($i).`n" }
$out2 = Join-Path $sb 'rollback1.txt'
$p2 = Start-Wrapper $LiveWrapper $v1 $out2 '-Rollback'
T 'rollback: pauses for the previous plugin' (Wait-Text $out2 'reinstall the previous plugin')
$log2 = Read-Shared $out2
T 'rollback: takes the clean-window route (git revert of the vault commits)' ($log2.Contains('ROUTE revert'))
$applied1 = $j1.applied.commits
T 'rollback: the revert is of C4 and C3 only' ($log2.Contains("ROUTE revert ($($applied1.c4) $($applied1.c3))"))
T 'rollback: checks green before the pause' ($log2.Contains('CHECK ok'))
$pause2 = $log2.Substring($log2.IndexOf('PAUSE: reinstall'))
T 'rollback pause: the previous tag, from the live folder''s history, is checked out there' ($pause2.Contains("git -C $live checkout --detach live-1"))
T 'rollback pause: setup runs from the live folder' ($pause2.Contains("-File $live\windows\setup.ps1 -ReinstallPlugin"))
T 'rollback pause: names no revert on home' (-not ($pause2 -match 'revert'))
$null = Invoke-G $live checkout -q $liveB
T 'rollback: the live folder now holds another commit' (-not (Test-Path -LiteralPath (Join-Path $live 'windows\capture\brain-capture.ps1')))
Send-Line $p2 'DONE'
$c2 = Wait-Exit $p2
$log2 = Read-Shared $out2
T 'rollback: exit 0 after its own folder moved' ($c2 -eq 0)
T 'rollback: the checks after the pause are green' ($log2.Contains('CHECK final ok'))
T 'apply and rollback: what the wrapper prints names no internal plan id' (($log1 + $log2) -cnotmatch '\bE\d+\b|\bGate [A-Z]\b|\b[TDMS]\d+\b')
T 'rollback: nothing failed after the pause' (-not ($log2.Substring($log2.IndexOf('ANSWER')) -match 'ERROR|FAIL|exception'))
$null = Invoke-G $live checkout -q $liveA
Test-RootFile $v1 'rollback'
T 'rollback: the log names no link file' (-not ($log2 -cmatch 'feed-optin|C1\b|c1='))
T 'rollback: the old folders are back' ((Test-Path -LiteralPath (Join-Path $v1 'Entities\Tool A.md')) -and (Test-Path -LiteralPath (Join-Path $v1 'Logs\inbox\auto-x.md')) -and -not (Test-Path -LiteralPath (Join-Path $v1 'Journal')))
T 'rollback: the Episode is back in Episodes/' ((Test-Path -LiteralPath (Join-Path $v1 'Episodes\2026-11-01-abcd1234.md')) -and -not (Test-Path -LiteralPath (Join-Path $v1 'Sources\Episodes')))
T 'rollback: the ignore commit C2 is kept' ((Read-Shared (Join-Path $v1 '.gitignore')).Contains('/Sources/Episodes/'))
T 'rollback: every untracked new inbox item went back to Logs/inbox' ((@($NewInboxRels | Where-Object { Test-Path -LiteralPath (Join-Path $v1 ("Logs/inbox/$_" -replace '/', '\')) }).Count -eq $NewInboxRels.Count) -and -not (Test-Path -LiteralPath (Join-Path $v1 'Sources')))
T 'rollback: the revert route was still taken with them (moved before the clean-window test)' ($log2.Contains("INBOX moved back: $($NewInboxRels.Count)"))
T 'rollback: the log counts every Episode moved back' ($log2.Contains("EPISODES moved back: $($EpisodeRels.Count)"))
Test-AllEpisodes $v1 'Episodes' 'Sources/Episodes' 'rollback'
Test-Episodes $v1 'rollback'

# ---- the rollback after a pass: the --reverse route --------------------------------------------
$v2 = New-OldVault 'vault two'
T 'reverse: the apply ran' ((Invoke-Apply $v2 (Join-Path $sb 'apply2.txt')) -eq 0)
Write-File $v2 'Journal/2026-12-07.md' (Note 'daily' 'A pass wrote this. [[Knowledge/Tool A]]')
$null = Invoke-G $v2 add -A; $null = Invoke-G $v2 commit -q -m 'nightly pass'
$out3 = Join-Path $sb 'rollback2.txt'
$p3 = Start-Wrapper $LiveWrapper $v2 $out3 '-Rollback'
T 'reverse: pauses for the previous plugin' (Wait-Text $out3 'reinstall the previous plugin')
$log3 = Read-Shared $out3
T 'reverse: after a pass commit in Journal/, the route is --reverse' ($log3.Contains('ROUTE reverse') -and $log3.Contains('not clean'))
$null = Invoke-G $live checkout -q $liveB
Send-Line $p3 'DONE'
$c3 = Wait-Exit $p3
$null = Invoke-G $live checkout -q $liveA
$log3 = Read-Shared $out3
T 'reverse: exit 0, checks green after the pause' ($c3 -eq 0 -and $log3.Contains('CHECK final ok'))
T 'reverse: the pass note went to the old folder, its link to the old path' ((Test-Path -LiteralPath (Join-Path $v2 'Daily\2026-12-07.md')) -and (Read-Shared (Join-Path $v2 'Daily\2026-12-07.md')).Contains('[[Entities/Tool A]]'))
T 'reverse: Home is back' ((Read-Shared (Join-Path $v2 'Home.md')).Contains('Old home.'))
Test-RootFile $v2 'reverse'
Test-Episodes $v2 'reverse'
Test-AllEpisodes $v2 'Episodes' 'Sources/Episodes' 'reverse'

# ---- a rollback that cannot move an Episode: it says which, does nothing else, the next run finishes
$vh = New-OldVault 'vault held rollback'
T 'held rollback: the apply ran' ((Invoke-Apply $vh (Join-Path $sb 'applyh.txt')) -eq 0)
$headH = (Invoke-G $vh rev-parse HEAD) -join ''
$heldRel = 'deep/a/b/f6.md'
$fh = [IO.File]::Open((Join-Path $vh ("Sources/Episodes/$heldRel" -replace '/', '\')), 'Open', 'Read', 'Read')
$outH = Join-Path $sb 'rollback-held.txt'
$ph = Start-Wrapper $LiveWrapper $vh $outH '-Rollback'
$ch = Wait-Exit $ph
$fh.Close()
$logH = Read-Shared $outH
T 'held rollback: exit 1' ($ch -eq 1)
T 'held rollback: the ERROR names the Episode it could not move' ($logH -match ('ERROR EPISODES not moved: Sources/Episodes/' + [regex]::Escape($heldRel)))
T 'held rollback: the others moved back' ($logH.Contains("EPISODES moved back: $($EpisodeRels.Count - 1)"))
T 'held rollback: nothing else ran (no snapshot, no route, HEAD unchanged)' (-not ($logH -match 'SNAPSHOT|ROUTE') -and ((Invoke-G $vh rev-parse HEAD) -join '') -eq $headH)
$outH2 = Join-Path $sb 'rollback-held-2.txt'
$ph2 = Start-Wrapper $LiveWrapper $vh $outH2 '-Rollback'
$null = Wait-Text $outH2 'reinstall the previous plugin'
Send-Line $ph2 'DONE'
$ch2 = Wait-Exit $ph2
$logH2 = Read-Shared $outH2
T 'held rollback: once the file is free, the next run finishes (exit 0, the last Episode moved)' ($ch2 -eq 0 -and $logH2.Contains('EPISODES moved back: 1') -and $logH2.Contains('CHECK final ok'))
Test-AllEpisodes $vh 'Episodes' 'Sources/Episodes' 'held rollback, second run'

# ---- no APPLY: nothing moves, nothing is committed ---------------------------------------------
$v3 = New-OldVault 'vault three'
$seed3 = @(Invoke-G $v3 rev-parse HEAD)[0]
$out4 = Join-Path $sb 'abort.txt'
$p4 = Start-Wrapper $LiveWrapper $v3 $out4
$null = Wait-Text $out4 'Type APPLY'
Send-Line $p4 'no'
$c4 = Wait-Exit $p4
T 'abort: exit 4' ($c4 -eq 4)
T 'abort: nothing moved, no commit made' ((Test-Path -LiteralPath (Join-Path $v3 'Entities\Tool A.md')) -and -not (Test-Path -LiteralPath (Join-Path $v3 'Sources')) -and @(Invoke-G $v3 rev-parse HEAD)[0] -eq $seed3)
Test-RootFile $v3 'abort'

# ---- an Apply stopped partway: it ends at pre-e124 or finished, never between -------
$Uv = (Get-Command uv).Source
function Invoke-Mig([string]$VaultPath) {
  $a = $args
  $o = @(& $Uv run --no-project --quiet --python 3.13 --with pyyaml python (Join-Path $RepoRoot 'scripts\migrate_layout.py') --path $VaultPath @a 2>&1 | ForEach-Object { "$_" })
  [pscustomobject]@{ Code = $LASTEXITCODE; Out = ($o -join "`n") }
}
function Test-AtPre([string]$VaultPath, [string]$Ref, [string]$Label) {
  T "$Label`: the tree is the $Ref tree again" (-not @(Invoke-G $VaultPath diff --name-only $Ref HEAD | Where-Object { $_ }).Count)
  T "$Label`: nothing changed or untracked" (-not @(Invoke-G $VaultPath status --porcelain | Where-Object { $_ }).Count)
  T "$Label`: the old folders and the Episode are back, no new room" ((Test-Path -LiteralPath (Join-Path $VaultPath 'Entities\Tool A.md')) -and (Test-Path -LiteralPath (Join-Path $VaultPath 'Episodes\2026-11-01-abcd1234.md')) -and (Test-Path -LiteralPath (Join-Path $VaultPath '.feed-optin')) -and -not (Test-Path -LiteralPath (Join-Path $VaultPath 'Sources')) -and -not (Test-Path -LiteralPath (Join-Path $VaultPath 'Journal')))
  T "$Label`: no marker left" (-not (Test-Path -LiteralPath (Join-Path $VaultPath '.git\meridian-e124-apply.json')))
  Test-AllEpisodes $VaultPath 'Episodes' 'Sources/Episodes' $Label
}
# A kill of the migrator inside the wrapper's Apply (at two points): the wrapper rolls it back.
foreach ($pt in 'move:2', 'edit:2') {
  $vk = New-OldVault "vault kill $($pt -replace ':', '-')"
  $env:MERIDIAN_MIGRATE_TEST_STOP = "$pt`:exit"
  $outK = Join-Path $sb "kill-$($pt -replace ':', '-').txt"
  $pk = Start-Wrapper $LiveWrapper $vk $outK
  $null = Wait-Text $outK 'Type APPLY'
  Send-Line $pk 'APPLY'
  $ck = Wait-Exit $pk
  Remove-Item Env:\MERIDIAN_MIGRATE_TEST_STOP
  $logK = Read-Shared $outK
  T "kill at $pt in the wrapper: exit 1, ROLLED BACK, never APPLIED" ($ck -eq 1 -and $logK.Contains('ROLLED BACK') -and -not $logK.Contains('APPLIED'))
  Test-AtPre $vk 'pre-e124' "kill at $pt in the wrapper"
  T "kill at $pt in the wrapper: the next run applies (exit 0, no snapshot)" ((Invoke-Apply $vk (Join-Path $sb "kill-$($pt -replace ':', '-')-2.txt")) -eq 0 -and -not (Read-Shared (Join-Path $sb "kill-$($pt -replace ':', '-')-2.txt")).Contains('SNAPSHOT'))
}
# The review's repro: a file held open (WinError 32). The pre-flight refuses before anything moves.
$vh = New-OldVault 'vault held file'
$outH = Join-Path $sb 'heldfile.txt'
$ph = Start-Wrapper $LiveWrapper $vh $outH
$null = Wait-Text $outH 'Type APPLY'
$hf = [IO.File]::Open((Join-Path $vh 'Entities\Tool A.md'), 'Open', 'Read', 'Read')
Send-Line $ph 'APPLY'
$ch = Wait-Exit $ph
$hf.Close()
$logH = Read-Shared $outH
T 'held file: exit 1, held open named, ROLLED BACK, never APPLIED' ($ch -eq 1 -and $logH.Contains('held open') -and $logH.Contains('ROLLED BACK') -and -not $logH.Contains('APPLIED'))
Test-AtPre $vh 'pre-e124' 'held file'
$outH2 = Join-Path $sb 'heldfile2.txt'
T 'held file: once it is closed, the re-run applies with no snapshot commit' ((Invoke-Apply $vh $outH2) -eq 0 -and -not (Read-Shared $outH2).Contains('SNAPSHOT'))
T 'held file: no revert was needed for the stopped Apply' (-not @(Invoke-G $vh log --format=%s | Where-Object { $_ -like 'Revert *' }).Count)
Test-RootFile $vh 'held file'
# A migrator killed outside the wrapper leaves its marker; the next wrapper run rolls it back first.
$vr = New-OldVault 'vault rerun'
$seed = @(Invoke-G $vr rev-parse HEAD)[0]
$mfR = Join-Path $sb 'rerun-manifest.json'
$null = Invoke-Mig $vr --manifest $mfR
$env:MERIDIAN_MIGRATE_TEST_STOP = 'c3:exit'
$kr = Invoke-Mig $vr --apply --manifest $mfR
Remove-Item Env:\MERIDIAN_MIGRATE_TEST_STOP
T 'killed migrator: exit 9 with its marker left' ($kr.Code -eq 9 -and (Test-Path -LiteralPath (Join-Path $vr '.git\meridian-e124-apply.json')))
$outR = Join-Path $sb 'rerun.txt'
$cr = Wait-Exit (Start-Wrapper $LiveWrapper $vr $outR)
$logR = Read-Shared $outR
T 'killed migrator, wrapper re-run: exit 5, RECOVERED, no snapshot, no dry run' ($cr -eq 5 -and $logR.Contains('RECOVERED') -and -not $logR.Contains('SNAPSHOT') -and -not $logR.Contains('DRY RUN'))
T 'killed migrator, wrapper re-run: HEAD is the seed again' (@(Invoke-G $vr rev-parse HEAD)[0] -eq $seed)
Test-AtPre $vr $seed 'killed migrator, wrapper re-run'
T 'killed migrator: the run after that applies' ((Invoke-Apply $vr (Join-Path $sb 'rerun2.txt')) -eq 0)
# The wrapper dies at the APPLY pause: it committed nothing, so the re-run starts from the seed and
# the rollback after it ends green.
$vc = New-OldVault 'vault pause crash'
$seedC = @(Invoke-G $vc rev-parse HEAD)[0]
$outC = Join-Path $sb 'pause-crash.txt'
$pc = Start-Wrapper $LiveWrapper $vc $outC
$null = Wait-Text $outC 'Type APPLY'
& taskkill.exe /T /F /PID $pc.Id | Out-Null
$null = $pc.WaitForExit(30000)
T 'crash at the APPLY pause: no commit was made' (@(Invoke-G $vc rev-parse HEAD)[0] -eq $seedC)
$outC2 = Join-Path $sb 'pause-rerun.txt'
T 'crash at the APPLY pause: the re-run applies' ((Invoke-Apply $vc $outC2) -eq 0)
$mC = Get-ChildItem -LiteralPath (Join-Path $vc '.claude-runs') -Filter 'e124-manifest-*.json' | Sort-Object Name | Select-Object -Last 1
T 'crash at the APPLY pause: the applied commits start at the seed' ((ConvertFrom-Json ([IO.File]::ReadAllText($mC.FullName, $Utf8))).applied.commits.base -eq $seedC)
$outC3 = Join-Path $sb 'pause-rollback.txt'
$pc3 = Start-Wrapper $LiveWrapper $vc $outC3 '-Rollback'
$null = Wait-Text $outC3 'reinstall the previous plugin'
Send-Line $pc3 'DONE'
$cc3 = Wait-Exit $pc3
T 'crash at the APPLY pause: the rollback ends green' ($cc3 -eq 0 -and (Read-Shared $outC3).Contains('CHECK final ok'))
T 'crash at the APPLY pause: after the rollback the tree is the seed tree but the ignore line' ((@(Invoke-G $vc diff --name-only $seedC HEAD | Where-Object { $_ }) -join '|') -eq '.gitignore')
Test-RootFile $vc 'crash at the APPLY pause'

# ---- capture while a migration holds the lock -----------------------------
# brain-capture.ps1 checks the lock (Test-MigrationLocked) before any vault write.
T "capture's library has the migration-lock guard" ([bool](Select-String -LiteralPath (Join-Path $Win 'capture\brain-capture.ps1') -SimpleMatch -Pattern 'Test-MigrationLocked' -Quiet))
if ($true) {
  $cv = $env:MERIDIAN_MEM_VAULT_PATH
  New-Item -ItemType Directory -Force -Path (Join-Path $cv 'Logs\inbox'), (Join-Path $cv 'Sources\inbox') | Out-Null
  [IO.File]::WriteAllText((Join-Path $cv '.gitignore'), "/Episodes/`n/Sources/Episodes/`n.claude-runs/`n", $Utf8)
  $null = Invoke-G $cv init -q -b main
  $env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $Win 'capture\tests\fake-claude.cmd'
  $env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
  $ans = Join-Path $sb 'answer.txt'
  [IO.File]::WriteAllText($ans, '- **[[Nightly]]**: runs at 03:30. (stated)', $Utf8)
  $env:FAKE_CLAUDE_OUT = $ans
  $tr = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj\cccccccc-1111-2222-3333-444444444444.jsonl'
  Copy-Item -LiteralPath (Join-Path $Win 'capture\tests\fixtures\session-cli.jsonl') -Destination $tr
  function Get-VaultFiles { @(Get-ChildItem -LiteralPath $cv -Recurse -File -Force | Where-Object { $_.FullName -notmatch '\\\.git\\' } | ForEach-Object { $_.FullName } | Sort-Object) }
  $beforeFiles = Get-VaultFiles
  $hc = Start-Holder $cv
  $outcome = Invoke-Capture $tr 'test'
  $runs = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
  $lastRun = if (Test-Path -LiteralPath $runs) { @([IO.File]::ReadAllLines($runs, $Utf8))[-1] } else { '' }
  $afterFiles = Get-VaultFiles
  Stop-Holder $hc
  T 'capture under the migration lock: writes nothing to the vault' ((($beforeFiles -join '|') -eq ($afterFiles -join '|')))
  T 'capture under the migration lock: logs LOCK held' ("$outcome $lastRun" -match '(?i)lock.held')
  $again = Invoke-Capture $tr 'test'
  T 'capture after the lock is released: the same session is captured (ledger kept)' ($again -eq 'written')
}

if ($fail) { "FAILED: $fail"; exit 1 } else { "all passed" }
