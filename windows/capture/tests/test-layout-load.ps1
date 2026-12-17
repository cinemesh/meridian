# Capture's use of layout.ps1 fails safe. A key the layout lacks never turns into the
# vault root; a missing layout.ps1 is logged and a hook still exits 0; the inbox preamble names the
# layout's archive folder.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$vault = $env:MERIDIAN_MEM_VAULT_PATH

# Get-VaultDir: a missing or empty key throws, a known key maps under the vault.
$threw = { param($key) try { $null = Get-VaultDir $vault $key; $false } catch { $true } }
T 'Get-VaultDir: an unknown key throws' (& $threw 'no_such_key')
T 'Get-VaultDir: an empty key throws' (& $threw '')
$saved = $VaultLayout['sources_inbox']; $VaultLayout['sources_inbox'] = ''
T 'Get-VaultDir: a key whose value is empty throws' (& $threw 'sources_inbox')
$VaultLayout['sources_inbox'] = $saved
T 'Get-VaultDir: a known key is under the vault' ((Get-VaultDir $vault 'sources_inbox') -eq (Join-Path $vault 'Sources\inbox'))

# A layout without sources_inbox: the extract writes nothing, and says why (capture writes
# only the Episode, which needs sources_episodes, so the inbox key is the extract's).
$VaultLayout.Remove('sources_inbox')
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'; [IO.File]::WriteAllText($answer, "- **[[Nightly]]**: x. (stated)`n  answers: x`n  atoms: x", $Utf8); $env:FAKE_CLAUDE_OUT = $answer
$t = Join-Path $proj 'aaaaaaaa-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t
$null = Invoke-Capture $t 'test'
$r = Invoke-Extract $t 'test'
T 'layout lacks sources_inbox: no inbox file written anywhere in the vault (not at its root either)' (@(Get-ChildItem -LiteralPath $vault -Recurse -Force -File -Filter 'extract-*.md').Count -eq 0)
T 'layout lacks sources_inbox: the outcome is a failure, not written' ($r -like 'failed:*')
$VaultLayout['sources_inbox'] = $saved

$cnt0 = @(Get-ChildItem -LiteralPath $vault -Recurse -Force -File).Count
# No layout.ps1 beside the script or one folder up: a hook exits 0 and logs failed:no-layout.
$bare = Join-Path $sb 'bare\capture'
New-Item -ItemType Directory -Force -Path $bare | Out-Null
Copy-Item (Join-Path $CaptureDir 'brain-capture.ps1') $bare
$out = '{"session_id":"x","transcript_path":"' + ($t -replace '\\', '/') + '"}' | & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $bare 'brain-capture.ps1') -SessionEnd 2>&1
T 'no layout.ps1: the SessionEnd hook exits 0' ($LASTEXITCODE -eq 0)
$log = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
T 'no layout.ps1: runs.jsonl says failed:no-layout' ((Test-Path -LiteralPath $log) -and ([IO.File]::ReadAllText($log, $Utf8) -match 'failed:no-layout'))
$cnt = @(Get-ChildItem -LiteralPath $vault -Recurse -Force -File).Count
T 'no layout.ps1: the SessionEnd hook wrote nothing to the vault' ($cnt -eq $cnt0)
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $bare 'brain-capture.ps1') -TranscriptFile $t -Vault $vault -Date 2023-05-08 2>&1 | Out-Null
T 'no layout.ps1: file mode (a harness) still exits 1' ($LASTEXITCODE -eq 1)
Remove-Item -Recurse -Force $sb
Done
