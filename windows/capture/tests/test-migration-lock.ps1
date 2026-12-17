# While the vault's migration lock is held (a named mutex the layout
# migrator takes), a capture writes nothing to the vault, keeps its ledger entry and says so in the run
# log. A pass lock does not block capture. (The extract step is held too; test-split.ps1.)
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$vault = $env:MERIDIAN_MEM_VAULT_PATH
$inbox = Join-Path $vault 'Sources\inbox'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[Nightly]]**: runs at 03:30. (stated)`n  answers: when?`n  atoms: 03:30", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
function Last-Run { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1]) }
function Hold([string]$Name) {
  $j = Start-Job -ScriptBlock { param($n) $m = New-Object Threading.Mutex($false, $n); $null = $m.WaitOne(0); 'held'; Start-Sleep -Seconds 120 } -ArgumentList $Name
  $t0 = Get-Date; while (-not ((Receive-Job $j -Keep) -contains 'held') -and ((Get-Date) - $t0).TotalSeconds -lt 20) { Start-Sleep -Milliseconds 200 }
  $j
}
$sid = 'aaaaaaaa-1111-2222-3333-444444444444'
$t = Join-Path $proj "$sid.jsonl"
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t

T 'migration lock name: Global\meridian-migrate-<same key as the pass lock>' ((Get-MigrationLockName $vault) -eq ('Global\meridian-migrate-' + (Get-PassLockName $vault).Substring('Local\SecondBrainPass-'.Length)))
T 'migration lock name: another spelling of the vault gives the same name' ((Get-MigrationLockName ($vault.ToUpper() + '\')) -eq (Get-MigrationLockName $vault))
T 'free: no migration lock is reported held' (-not (Test-MigrationLocked $vault))

$job = Hold (Get-PassLockName $vault)
T 'a pass lock does not block capture' ((Invoke-Capture $t 'test') -eq 'written')
Stop-Job $job; Remove-Job $job -Force
# Clear what the pass-lock capture wrote, so the held capture starts from an empty vault tree.
foreach ($d in $inbox, (Join-Path $vault 'Sources\Episodes')) { if (Test-Path -LiteralPath $d) { Get-ChildItem -LiteralPath $d -File | Remove-Item -Force } }
T 'cleared: no inbox or episode file is left' (@(Get-ChildItem -LiteralPath $vault -Recurse -Force -File).Count -eq 0)
Set-Ledger $sid 0 0

$job = Hold (Get-MigrationLockName $vault)
T 'the migration lock is reported held' (Test-MigrationLocked $vault)
Remove-Item -LiteralPath (Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin') -Force -ErrorAction SilentlyContinue
# A snapshot of every vault entry: path, size and content hash (an append to a file keeps its name).
function Get-Snapshot { @(Get-ChildItem -LiteralPath $vault -Recurse -Force | Sort-Object FullName | ForEach-Object { if ($_.PSIsContainer) { "D $($_.FullName)" } else { "F $($_.FullName) $($_.Length) $((Get-FileHash -LiteralPath $_.FullName).Hash)" } }) -join "`n" }
# A capture that is let through writes something, so the snapshot is not trivially equal.
$before = Get-Snapshot
$r = Invoke-Capture $t 'test'
T 'held: outcome skipped:migration-lock' ($r -eq 'skipped:migration-lock')
T 'held: nothing written to the vault (paths, sizes, content hashes)' ((Get-Snapshot) -eq $before)
T 'held: the ledger entry is kept (offset still 0)' ((Get-Ledger $sid).offset -eq 0)
T 'held: the run log says LOCK held' ((Last-Run).outcome -eq 'skipped:migration-lock' -and (Last-Run).note -eq 'LOCK held')
T 'held: no model call was made' (-not (Test-Path -LiteralPath (Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')))
Stop-Job $job; Remove-Job $job -Force
Start-Sleep -Milliseconds 500
T 'released: a later capture writes it' ((Invoke-Capture $t 'test') -eq 'written')
T 'released: the Episode exists, and the vault changed' (@(Get-ChildItem -LiteralPath (Join-Path $vault 'Sources\Episodes') -Filter '*.md').Count -eq 1 -and (Get-Snapshot) -ne $before)
# The extract is a step of its own; it writes the inbox file once the lock is gone.
T 'released: the extract writes the inbox file' ((Invoke-Extract $t 'test') -eq 'extracted' -and @(Get-ChildItem -LiteralPath $inbox -Filter 'extract-*').Count -eq 1)
Remove-Item -Recurse -Force $sb
Done
