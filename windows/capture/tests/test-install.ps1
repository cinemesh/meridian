. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
. (Join-Path $CaptureDir 'settings-json.ps1')
$installer = Join-Path $CaptureDir 'install.ps1'
$settings = Join-Path $sb 'settings.json'
$target = Join-Path $sb 'installed'
$orig = @'
{
  "env": { "OBSIDIAN_VAULT_PATH": "C:\\Example\\Vault", "OBSIDIAN_BG_AGENT_ENABLED": "1", "OTHER": "keep" },
  "permissions": { "allow": ["Bash(git status)"] },
  "hooks": {
    "SessionStart": [ { "hooks": [ { "type": "command", "command": "echo existing-start" } ] } ],
    "UserPromptSubmit": [ { "hooks": [ { "type": "command", "command": "echo recall" } ] } ]
  }
}
'@
[IO.File]::WriteAllText($settings, $orig, $Utf8)
$t = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj\old.jsonl'
[IO.File]::WriteAllText($t, "{}`n", $Utf8)
function Install([string[]]$Extra) { & powershell -NoProfile -ExecutionPolicy Bypass -File $installer -SettingsPath $settings -Target $target @Extra | Out-Null; $LASTEXITCODE }
function Hooks($ev) { @((ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))).hooks.$ev | ForEach-Object { $_.hooks } | ForEach-Object { $_.command }) }

T 'install exits 0' ((Install @()) -eq 0)
T 'a backup of settings.json is kept' (@(Get-ChildItem $sb -Filter 'settings.json.bak-meridian-capture-*').Count -eq 1)
$s = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))
T 'SessionEnd hook added once' (@(Hooks 'SessionEnd' | Where-Object { $_ -like '*brain-capture.ps1*-SessionEnd' }).Count -eq 1)
T 'SessionStart hook added once, existing one kept' (@(Hooks 'SessionStart' | Where-Object { $_ -like '*brain-capture.ps1*-SessionStart' }).Count -eq 1 -and (Hooks 'SessionStart') -contains 'echo existing-start')
T 'other hook events untouched' ((Hooks 'UserPromptSubmit') -contains 'echo recall')
T 'hook command uses forward slashes' (((Hooks 'SessionEnd') -join '') -notmatch '\\')
T 'background agent env removed (old name)' (-not $s.env.PSObject.Properties['OBSIDIAN_BG_AGENT_ENABLED'])
T 'other env kept' ($s.env.OTHER -eq 'keep' -and $s.env.OBSIDIAN_VAULT_PATH -eq 'C:\Example\Vault')
T 'permissions kept' (@($s.permissions.allow) -contains 'Bash(git status)')
T 'cleanupPeriodDays set to 365 when unset' ($s.cleanupPeriodDays -eq 365)
$raw = [IO.File]::ReadAllBytes($settings)
T 'settings.json written without BOM' (-not ($raw[0] -eq 0xEF -and $raw[1] -eq 0xBB))
T 'no PowerShell array wrapper in the JSON' (-not ([IO.File]::ReadAllText($settings, $Utf8)).Contains('"Count":'))
T 'script and prompt copied' ((Test-Path (Join-Path $target 'brain-capture.ps1')) -and (Test-Path (Join-Path $target 'prompt.md')))
T 'ledger seeded where the hooks read it, not in the install target' ((Test-Path (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'ledger\old.json')) -and -not (Test-Path (Join-Path $target 'ledger')))

[IO.File]::AppendAllText($t, "{}`n", $Utf8)
$live = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj\live.jsonl'
[IO.File]::WriteAllText($live, "{}`n{}`n", $Utf8)
# As Claude Code itself writes the file (2-space JSON, LF), so a needless rewrite shows.
[IO.File]::WriteAllText($settings, (ConvertTo-SettingsJson (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8)))) + "`n", $Utf8)
$h = (Get-FileHash -LiteralPath $settings).Hash
$baks = @(Get-ChildItem $sb -Filter 'settings.json.bak-meridian-capture-*').Count
T 'second install exits 0' ((Install @()) -eq 0)
T 'second install is idempotent' (@(Hooks 'SessionEnd' | Where-Object { $_ -like '*brain-capture*' }).Count -eq 1 -and @(Hooks 'SessionStart' | Where-Object { $_ -like '*brain-capture*' }).Count -eq 1)
T 'second install leaves an existing ledger alone' ((ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'ledger\old.json'), $Utf8))).offset -eq 3)
T 'second install never seeds a transcript the ledger has not reached' (-not (Test-Path (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'ledger\live.json')))
T '...so it is still captured' ((@(Find-Pending -IdleHours 0 -Max 10) | ForEach-Object BaseName) -contains 'live')
T 'second install with nothing to change leaves settings.json as it was' ((Get-FileHash -LiteralPath $settings).Hash -eq $h -and @(Get-ChildItem $sb -Filter 'settings.json.bak-meridian-capture-*').Count -eq $baks)

# A capture group with other hooks after it stays where it is, and a needed write keeps LF.
$s2 = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))
$s2.hooks.SessionStart = @(@($s2.hooks.SessionStart) + [pscustomobject]@{ hooks = @([pscustomobject]@{ type = 'command'; command = 'echo later' }) })
$s2.env | Add-Member -NotePropertyName MERIDIAN_MEM_BG_AGENT_ENABLED -NotePropertyValue '1'
[IO.File]::WriteAllText($settings, (ConvertTo-SettingsJson $s2) + "`n", $Utf8)
Install @() | Out-Null
T 'capture group keeps its place among the other hooks' (((Hooks 'SessionStart') -join '|') -like 'echo existing-start|*brain-capture.ps1*-SessionStart|echo later')
T 'background agent env removed (new name)' (-not (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))).env.PSObject.Properties['MERIDIAN_MEM_BG_AGENT_ENABLED'])
T 'a needed write keeps LF line endings' (-not ([IO.File]::ReadAllText($settings, $Utf8)).Contains("`r"))

$s2 = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8)); $s2.cleanupPeriodDays = 90
[IO.File]::WriteAllText($settings, (ConvertTo-Json -Depth 32 -InputObject $s2), $Utf8)
Install @() | Out-Null
T 'a cleanupPeriodDays the user chose is never changed' ((ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))).cleanupPeriodDays -eq 90)

T 'uninstall exits 0' ((Install @('-Uninstall')) -eq 0)
T 'uninstall removes both hooks' (-not ((Hooks 'SessionEnd') + (Hooks 'SessionStart') | Where-Object { $_ -like '*brain-capture*' }))
T 'uninstall keeps the other hooks' ((Hooks 'SessionStart') -contains 'echo existing-start' -and (Hooks 'UserPromptSubmit') -contains 'echo recall')

Remove-Item -Recurse -Force $sb
Done
