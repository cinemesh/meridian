# Write-Text writes a temp file beside the target and then renames it over the target, so a kill
# in the middle of a write leaves the old file whole (an Episode, the ledger, the backfill manifest), never half
# of the new one.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$dir = Join-Path $sb 'atomic'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$f = Join-Path $dir 'note.md'
function Others { @(Get-ChildItem -LiteralPath $dir -Force -File | Where-Object { $_.Name -ne 'note.md' }) }

Write-Text $f 'first version'
T 'a new file is written' ([IO.File]::ReadAllText($f, $Utf8) -ceq 'first version')
T 'a new file: no temp file is left beside it' ((Others).Count -eq 0)

# The new text reaches the target by a rename: a watcher sees a file renamed to note.md, and never sees note.md
# itself opened and rewritten in place.
$w = New-Object IO.FileSystemWatcher($dir)
$w.IncludeSubdirectories = $false
foreach ($k in 'Created', 'Changed', 'Deleted', 'Renamed') { $null = Register-ObjectEvent -InputObject $w -EventName $k -SourceIdentifier "aw-$k" }
$w.EnableRaisingEvents = $true
$big = 'x' * 300000
Write-Text $f $big
Start-Sleep -Milliseconds 800
$seen = @(Get-Event | Where-Object { $_.SourceIdentifier -like 'aw-*' } | ForEach-Object {
    $a = $_.SourceEventArgs; "$($a.ChangeType):$($a.Name):$(if ($a.PSObject.Properties['OldName']) { $a.OldName })" })
foreach ($k in 'Created', 'Changed', 'Deleted', 'Renamed') { Unregister-Event -SourceIdentifier "aw-$k" }
Get-Event | Remove-Event
$w.Dispose()
T 'an existing file is replaced with the whole new text' ([IO.File]::ReadAllText($f, $Utf8) -ceq $big)
T 'an existing file: no temp file is left beside it' ((Others).Count -eq 0)
T 'the new text arrives by a rename onto the target' (@($seen | Where-Object { $_ -like 'Renamed:note.md:*' }).Count -ge 1 -or @($seen | Where-Object { $_ -like 'Deleted:note.md:*' }).Count -ge 1)
"  (watcher saw: $($seen -join ', '))"

# When the swap cannot be made (the target held open without delete sharing), the old text stays whole, the
# caller hears about it, and the temp file is cleaned up.
$hold = [IO.File]::Open($f, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
$threw = $false
try { Write-Text $f 'third version' } catch { $threw = $true } finally { $hold.Dispose() }
T 'a failed swap throws' $threw
T 'a failed swap leaves the old text whole' ([IO.File]::ReadAllText($f, $Utf8) -ceq $big)
T 'a failed swap leaves no temp file' ((Others).Count -eq 0)

# File.Replace with no backup can fail with ERROR_UNABLE_TO_MOVE_REPLACEMENT (1176), which leaves the
# target deleted and the new text only in the temp file. Simulated through the swap seam: the temp file is then the
# only copy, so it must become the target, never be deleted.
Write-Text $f 'before 1176'
$script:FileSwap = { param($src, $dst) [IO.File]::Delete($dst); throw (New-Object IO.IOException('simulated 1176: unable to move the replacement')) }
$threw = $false
try { Write-Text $f 'after 1176' } catch { $threw = $true }
T 'after a 1176 failure the target exists' (Test-Path -LiteralPath $f)
T 'and holds the whole new text (the temp file was moved in, not deleted)' ([IO.File]::ReadAllText($f, $Utf8) -ceq 'after 1176')
T 'no temp file is left' ((Others).Count -eq 0)
T 'the rescued write is not an error' (-not $threw)
# A swap that fails with the target intact (1175: unable to remove the replaced file): the old text stays, the call
# throws, and the surplus temp file goes.
$script:FileSwap = { param($src, $dst) throw (New-Object IO.IOException('simulated 1175: unable to remove the replaced file')) }
$threw = $false
try { Write-Text $f 'never written' } catch { $threw = $true }
T 'a swap that fails with the target intact throws' $threw
T 'and leaves the old text' ([IO.File]::ReadAllText($f, $Utf8) -ceq 'after 1176')
T 'and no temp file' ((Others).Count -eq 0)
# The worst case: the target is gone and the temp file cannot be moved in either. The temp file is kept.
$script:FileSwap = { param($src, $dst) [IO.File]::Delete($dst); $script:HoldTmp = [IO.File]::Open($src, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read); throw (New-Object IO.IOException('simulated 1176')) }
$threw = $false
try { Write-Text $f 'kept in temp' } catch { $threw = $true } finally { if ($script:HoldTmp) { $script:HoldTmp.Dispose() } }
$kept = @(Others)
T 'when the temp file cannot be moved in, the call throws and the temp file is kept' ($threw -and $kept.Count -eq 1 -and [IO.File]::ReadAllText($kept[0].FullName, $Utf8) -ceq 'kept in temp')
$kept | Remove-Item -Force
Remove-Variable -Scope Script -Name FileSwap
Write-Text $f 'normal again'
T 'with the default swap the write works again' ([IO.File]::ReadAllText($f, $Utf8) -ceq 'normal again' -and (Others).Count -eq 0)

# A folder that does not exist yet is made, as before.
$deep = Join-Path $sb 'new\folder\x.json'
Write-Text $deep '{}'
T 'a missing folder is made' ([IO.File]::ReadAllText($deep, $Utf8) -ceq '{}')

if ($sb -and $sb.StartsWith($env:TEMP)) { Remove-Item -LiteralPath $sb -Recurse -Force }
Done
