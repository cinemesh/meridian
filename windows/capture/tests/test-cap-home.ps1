# The capture folder resolver (Get-CapHome) and the env twin (Get-MeridianEnv). The capture folder is
# chosen per folder, keyed on ledger\: the env override (new name, then old), else the folder that holds
# ledger\ (new, then old), else the old folder if it exists, else the new one. Every capture file lives there.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$override = $env:MERIDIAN_MEM_CAPTURE_HOME
$old = Join-Path $env:USERPROFILE '.claude\brain-capture'
$new = Join-Path $env:USERPROFILE '.claude\meridian-memory\capture'
function Clear-Override { Remove-Item Env:\MERIDIAN_MEM_CAPTURE_HOME, Env:\BRAIN_CAPTURE_HOME -ErrorAction SilentlyContinue }
function Same([string]$a, [string]$b) { [IO.Path]::GetFullPath($a).TrimEnd('\') -eq [IO.Path]::GetFullPath($b).TrimEnd('\') }

# ---- Get-MeridianEnv: the new name first, then the old one; blank counts as unset ----
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_IDLE_HOURS, Env:\BRAIN_CAPTURE_IDLE_HOURS -ErrorAction SilentlyContinue
T 'env: neither name set gives an empty string' ((Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_IDLE_HOURS') -eq '')
$env:BRAIN_CAPTURE_IDLE_HOURS = '5'
T 'env: the old name alone is read' ((Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_IDLE_HOURS') -eq '5')
$env:MERIDIAN_MEM_CAPTURE_IDLE_HOURS = '7'
T 'env: the new name beats the old one' ((Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_IDLE_HOURS') -eq '7')
$env:MERIDIAN_MEM_CAPTURE_IDLE_HOURS = '   '
T 'env: a blank new name falls back to the old one' ((Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_IDLE_HOURS') -eq '5')
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_IDLE_HOURS, Env:\BRAIN_CAPTURE_IDLE_HOURS -ErrorAction SilentlyContinue
$threw = $false; try { Get-MeridianEnv 'MERIDIAN_MEM_NOT_A_SETTING' | Out-Null } catch { $threw = $true }
T 'env: a name with no row in the table throws' $threw

# ---- the resolver ----
Clear-Override
T 'neither folder exists: the new folder' (Same (Get-CapHome) $new)
T 'resolving creates no folder' (-not (Test-Path -LiteralPath $old) -and -not (Test-Path -LiteralPath $new))
New-Item -ItemType Directory -Force -Path $old | Out-Null
T 'only the old folder exists (no ledger yet): the old folder' (Same (Get-CapHome) $old)

# The new folder holds only session-rules.json, the old one holds ledger\: the old one wins,
# and a capture run writes its ledger entry and run record there.
New-Item -ItemType Directory -Force -Path (Join-Path $old 'ledger'), $new | Out-Null
[IO.File]::WriteAllText((Join-Path $new 'session-rules.json'), '{}', $Utf8)
T 'rules-only new folder, ledger in the old one: the old folder' (Same (Get-CapHome) $old)
$t = Join-Path $proj 'cafe0001-0000-0000-0000-000000000001.jsonl'
$lines = @(
  '{"type":"user","entrypoint":"cli","sessionId":"cafe0001","message":{"role":"user","content":"where does the pump log go"}}',
  '{"type":"assistant","entrypoint":"cli","sessionId":"cafe0001","message":{"role":"assistant","content":"it goes to the run log"}}'
)
[IO.File]::WriteAllText($t, ($lines -join "`n") + "`n", $Utf8)
$outcome = Invoke-Capture $t 'test'
T 'rules-only new folder: the capture run writes its Episode' ($outcome -eq 'written')
$sid = [IO.Path]::GetFileNameWithoutExtension($t)
T 'rules-only new folder: the ledger entry is in the old folder' (Test-Path -LiteralPath (Join-Path $old "ledger\$sid.json"))
T 'rules-only new folder: the run record is in the old folder' (Test-Path -LiteralPath (Join-Path $old 'runs.jsonl'))
T 'rules-only new folder: nothing but the rules file in the new folder' (@(Get-ChildItem -LiteralPath $new -Force | ForEach-Object Name) -join ',' -eq 'session-rules.json')

New-Item -ItemType Directory -Force -Path (Join-Path $new 'ledger') | Out-Null
T 'both folders hold ledger\: the new folder' (Same (Get-CapHome) $new)
Remove-Item -Recurse -Force -LiteralPath (Join-Path $old 'ledger')
T 'only the new folder holds ledger\: the new folder' (Same (Get-CapHome) $new)

# ---- the env override, new name and old name ----
$byOld = Join-Path $sb 'by-old-name'; $byNew = Join-Path $sb 'by-new-name'
$env:BRAIN_CAPTURE_HOME = $byOld
T 'override: the old name alone is used, over any folder' (Same (Get-CapHome) $byOld)
$env:MERIDIAN_MEM_CAPTURE_HOME = $byNew
T 'override: the new name beats the old one' (Same (Get-CapHome) $byNew)
Remove-Item Env:\BRAIN_CAPTURE_HOME
T 'override: the new name alone is used' (Same (Get-CapHome) $byNew)

$env:MERIDIAN_MEM_CAPTURE_HOME = $override
Remove-Item -Recurse -Force -LiteralPath $sb
Done
