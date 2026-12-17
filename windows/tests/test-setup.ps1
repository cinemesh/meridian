. (Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\tests\common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$setup = Join-Path (Split-Path -Parent $PSScriptRoot) 'setup.ps1'
$settings = Join-Path $sb 'settings.json'; [IO.File]::WriteAllText($settings, '{"env":{"OTHER":"keep"},"hooks":{}}', $Utf8)
$vault = Join-Path $sb 'My Brain'; $target = Join-Path $sb 'second-brain'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\tests\fake-claude.cmd'
function Setup([string[]]$Extra) {
  # This file runs setup with the real Task Scheduler cmdlets in scope; -NoScheduledTasks is what keeps
  # them out. Never let an argument list reach them (test-setup-rerun covers them, with stand-ins).
  if (@($Extra | Where-Object { $_ -match 'ScheduledTasks|RegisterTasks' }).Count) { 'FAIL (preflight) test-setup must not run setup with scheduled-task switches'; exit 1 }
  & powershell -NoProfile -ExecutionPolicy Bypass -File $setup -SettingsPath $settings -VaultPath $vault -Target $target -Name 'Test User' -SkipPlugin -NoScheduledTasks @Extra | Out-Null; $LASTEXITCODE
}
# A switch setup does not know stops it before it changes anything (it used to be ignored, so a
# -DryRun given to a setup without one made every change).
$h0 = (Get-FileHash -LiteralPath $settings).Hash
T 'an unknown switch stops setup' ((Setup @('-NoSuchSwitch')) -ne 0)
T '...and nothing was changed' ((Get-FileHash -LiteralPath $settings).Hash -eq $h0 -and -not (Test-Path -LiteralPath $vault) -and -not (Test-Path -LiteralPath $target))
T 'setup exits 0' ((Setup @()) -eq 0)
$s = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))
T 'vault created from the work preset' ((Test-Path -LiteralPath (Join-Path $vault 'Tasks\Human')) -and (Test-Path -LiteralPath (Join-Path $vault '_CLAUDE.md')))
T 'env set under the Meridian names' ($s.env.MERIDIAN_MEM_VAULT_PATH -eq $vault -and $s.env.MERIDIAN_MEM_RECALL_ENABLED -eq '1' -and -not $s.env.PSObject.Properties['UV_PYTHON'] -and $s.env.MERIDIAN_MEM_SEARCH_WHOLEWORD -eq '1' -and $s.env.OTHER -eq 'keep')
T 'a fresh install writes no old env name' (-not @($s.env.PSObject.Properties | Where-Object { $_.Name -like 'OBSIDIAN_*' }).Count)
$cmds = @('UserPromptSubmit', 'SessionStart', 'SessionEnd' | ForEach-Object { @($s.hooks.$_) | ForEach-Object { $_.hooks } | ForEach-Object { $_.command } })
T 'recall hook calls a fixed python 3.13 and the shim' (@($cmds | Where-Object { $_ -like '"*python*.exe" "*recall-shim.py"' }).Count -eq 1)
T 'capture hooks installed' (@($cmds | Where-Object { $_ -like '*brain-capture.ps1*' }).Count -eq 2)
T 'scripts copied to the target' ((Test-Path (Join-Path $target 'brain-capture.ps1')) -and (Test-Path (Join-Path $target 'recall-shim.py')) -and (Test-Path (Join-Path $target 'tasks-tidy.ps1')) -and (Test-Path (Join-Path $target 'run-agent.ps1')) -and (Test-Path (Join-Path $target 'plugin-root.ps1')))
# layout.ps1 ships with the runner, and the copy in the target loads.
T 'layout.ps1 copied to the target and loads' ((Test-Path (Join-Path $target 'layout.ps1')) -and ((& powershell -NoProfile -ExecutionPolicy Bypass -Command ". '$(Join-Path $target 'layout.ps1')'; `$VaultLayout.log_file + '|' + `$VaultLayout.knowledge") -eq 'log.md|Knowledge'))
# The pass runner ships with the rest, and no Task Scheduler template does any more.
T 'run-pass.ps1 copied to the target' (Test-Path (Join-Path $target 'run-pass.ps1'))
T 'no scheduled task templates in the repo' (-not (Test-Path (Join-Path (Split-Path -Parent $PSScriptRoot) 'scheduled\tasks')))
[IO.File]::WriteAllText((Join-Path $vault '_CLAUDE.md'), "mine`n", $Utf8)
T 'second run exits 0' ((Setup @()) -eq 0)
$s2 = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))
$cmds2 = @('UserPromptSubmit', 'SessionStart', 'SessionEnd' | ForEach-Object { @($s2.hooks.$_) | ForEach-Object { $_.hooks } | ForEach-Object { $_.command } })
T 'second run is idempotent' ($cmds2.Count -eq $cmds.Count)
T 'existing vault is never touched' (([IO.File]::ReadAllText((Join-Path $vault '_CLAUDE.md'), $Utf8)) -eq "mine`n")
# In a git vault, setup makes git ignore .claude-runs/ (run logs and run state) and the
# Episodes folders, keeping the file's own lines and line endings, once. A vault without git gets no .gitignore.
T 'a vault without git gets no .gitignore' (-not (Test-Path -LiteralPath (Join-Path $vault '.gitignore')))
& git -C $vault init -q 2>$null
$gi = Join-Path $vault '.gitignore'
[IO.File]::WriteAllText($gi, "x`r`n.claude-runs/`r`n.trash/", $Utf8)
T 'git vault: setup exits 0' ((Setup @()) -eq 0)
T 'git vault: /Episodes/ and /Sources/Episodes/ appended once, the other lines and CRLF kept' ([IO.File]::ReadAllText($gi, $Utf8) -ceq "x`r`n.claude-runs/`r`n.trash/`r`n/Episodes/`r`n/Sources/Episodes/`r`n")
$ign = @('.claude-runs/last-run.txt' | Where-Object { & git -C $vault check-ignore -q -- $_; $LASTEXITCODE -eq 0 })
T 'git vault: .claude-runs files are ignored' ($ign.Count -eq 1)
# Episodes (verbatim session text) are local only, so setup makes git ignore them.
& git -C $vault check-ignore -q -- 'Sources/Episodes/2026-12-04-abcd1234.md'
T 'git vault: an episode file under Sources/Episodes is ignored' ($LASTEXITCODE -eq 0)
& git -C $vault check-ignore -q -- 'Episodes/2026-12-04-abcd1234.md'
T 'git vault: the old top-level /Episodes/ stays ignored until the Apply moves it' ($LASTEXITCODE -eq 0)
$before = [IO.File]::ReadAllBytes($gi)
Setup @() | Out-Null
T 'git vault: a re-run leaves .gitignore as it is' ([Convert]::ToBase64String([IO.File]::ReadAllBytes($gi)) -ceq [Convert]::ToBase64String($before))
Remove-Item -LiteralPath $gi
Setup @() | Out-Null
T 'git vault with no .gitignore: all three lines written, LF' ([IO.File]::ReadAllText($gi, $Utf8) -ceq ".claude-runs/`n/Episodes/`n/Sources/Episodes/`n")
# -DryRun on a fresh settings.json: setup writes the vault key in a real run, so the capture installer must not
# warn that it is missing. The capture installer alone, with no setup to write it, still warns.
$fresh = Join-Path $sb 'fresh-settings.json'; [IO.File]::WriteAllText($fresh, '{"hooks":{}}', $Utf8)
$dryOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $setup -SettingsPath $fresh -VaultPath (Join-Path $sb 'Dry Vault') -Target $target -Name 'Test User' -SkipPlugin -NoScheduledTasks -DryRun *>&1 | ForEach-Object { [string]$_ })
T '-DryRun on a fresh settings.json: no warning that the vault key is missing' ($LASTEXITCODE -eq 0 -and -not ($dryOut -match 'is not set in settings.json') -and ($dryOut -match 'MERIDIAN_MEM_VAULT_PATH'))
$capOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\install.ps1') -SettingsPath $fresh -Target $target -DryRun *>&1 | ForEach-Object { [string]$_ })
T 'the capture installer alone still warns when the vault key is missing' ($capOut -match 'is not set in settings.json')

# An npm install of Claude Code: only a claude.cmd shim on PATH (stand-ins; -DryRun, so nothing runs it).
$keepEnv = @{ PATH = $env:PATH; AD = $env:APPDATA; LA = $env:LOCALAPPDATA; UP = $env:USERPROFILE; CC = $env:MERIDIAN_MEM_CAPTURE_CLAUDE }
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_CLAUDE
$env:PATH = (@($env:PATH -split ';' | Where-Object { $_ -and -not (Test-Path -LiteralPath (Join-Path $_ 'claude.exe')) -and -not (Test-Path -LiteralPath (Join-Path $_ 'claude.cmd')) }) -join ';')
$env:USERPROFILE = Join-Path $sb 'npm profile'; $env:APPDATA = Join-Path $sb 'npm roaming'; $env:LOCALAPPDATA = Join-Path $sb 'npm local'
$npmDir = Join-Path $sb 'npm prefix'
New-Item -ItemType Directory -Force -Path (Join-Path $npmDir 'node_modules\@anthropic-ai\claude-code\bin') | Out-Null
[IO.File]::WriteAllText((Join-Path $npmDir 'claude.cmd'), "@ECHO off`r`n`"%~dp0\node_modules\@anthropic-ai\claude-code\bin\claude.exe`"   %*`r`n", $Utf8)
[IO.File]::WriteAllBytes((Join-Path $npmDir 'node_modules\@anthropic-ai\claude-code\bin\claude.exe'), [byte[]]@())
$env:PATH = $npmDir + ';' + $env:PATH
$npmOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $setup -SettingsPath $settings -VaultPath $vault -Target $target -Name 'Test User' -SkipPlugin -NoScheduledTasks -DryRun 2>&1 | ForEach-Object { [string]$_ })
$npmExit = $LASTEXITCODE
$env:PATH = $keepEnv.PATH; $env:APPDATA = $keepEnv.AD; $env:LOCALAPPDATA = $keepEnv.LA; $env:USERPROFILE = $keepEnv.UP; $env:MERIDIAN_MEM_CAPTURE_CLAUDE = $keepEnv.CC
T 'npm install: setup finds Claude Code through claude.cmd' ($npmExit -eq 0 -and -not ($npmOut -match 'Claude Code not found') -and ($npmOut -match '^claude: .*\\bin\\claude\.exe$'))

# CLAUDE_CONFIG_DIR: with no -SettingsPath, setup edits the settings.json Claude Code reads, the one under that
# folder (where claude plugin install also writes). Unset, it is %USERPROFILE%\.claude\settings.json.
$cfg = Join-Path $sb 'moved profile'
New-Item -ItemType Directory -Force -Path $cfg | Out-Null
[IO.File]::WriteAllText((Join-Path $cfg 'settings.json'), '{"hooks":{}}', $Utf8)
$env:CLAUDE_CONFIG_DIR = $cfg
$cfgOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $setup -VaultPath $vault -Target $target -Name 'Test User' -SkipPlugin -NoScheduledTasks 2>&1 | ForEach-Object { [string]$_ })
$cfgExit = $LASTEXITCODE
Remove-Item Env:\CLAUDE_CONFIG_DIR
$sc = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $cfg 'settings.json'), $Utf8))
$cmdsC = @('UserPromptSubmit', 'SessionStart', 'SessionEnd' | ForEach-Object { @($sc.hooks.$_) | ForEach-Object { $_.hooks } | ForEach-Object { $_.command } })
T 'CLAUDE_CONFIG_DIR: setup writes the hooks and env into the settings.json under it' ($cfgExit -eq 0 -and $sc.env.MERIDIAN_MEM_VAULT_PATH -eq $vault -and @($cmdsC | Where-Object { $_ -like '*recall-shim.py*' }).Count -eq 1 -and @($cmdsC | Where-Object { $_ -like '*brain-capture.ps1*' }).Count -eq 2)
T 'CLAUDE_CONFIG_DIR: setup says which settings.json it edits' (@($cfgOut | Where-Object { $_ -eq "settings: $(Join-Path $cfg 'settings.json')" }).Count -eq 1)
T 'CLAUDE_CONFIG_DIR: %USERPROFILE%\.claude\settings.json is not created' (-not (Test-Path -LiteralPath (Join-Path $env:USERPROFILE '.claude\settings.json')))
$defOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $setup -VaultPath $vault -Target $target -Name 'Test User' -SkipPlugin -NoScheduledTasks -DryRun 2>&1 | ForEach-Object { [string]$_ })
T 'CLAUDE_CONFIG_DIR unset: the default is %USERPROFILE%\.claude\settings.json' (@($defOut | Where-Object { $_ -eq "STOP: no settings file at $(Join-Path $env:USERPROFILE '.claude\settings.json')" }).Count -eq 1)

# Every prerequisite is checked before anything is installed: with no settings.json, or no Python 3.13, setup stops
# with nothing made - no plugin call, no vault, no runner folder.
$early = Join-Path $sb 'early'; New-Item -ItemType Directory -Force -Path $early | Out-Null
$env:FAKE_CLAUDE_LOG = Join-Path $early 'claude-log'
function Early-Setup([string]$SettingsFile) {
  $o = @('' | & powershell -NoProfile -ExecutionPolicy Bypass -File $setup -SettingsPath $SettingsFile -VaultPath (Join-Path $early 'Vault') -Target (Join-Path $early 'runner') -Name 'Test User' -NoScheduledTasks 2>&1 | ForEach-Object { [string]$_ })
  $code = $LASTEXITCODE
  $calls = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'
  @{ Exit = $code; Out = $o -join "`n"; Clean = -not (Test-Path -LiteralPath $calls) -and -not (Test-Path -LiteralPath (Join-Path $early 'Vault')) -and -not (Test-Path -LiteralPath (Join-Path $early 'runner')) }
}
$r = Early-Setup (Join-Path $early 'no-settings.json')
T 'no settings.json: setup stops and says so' ($r.Exit -eq 1 -and $r.Out -match 'STOP: no settings file at')
T 'no settings.json: nothing was installed or made first' $r.Clean
Get-ChildItem -LiteralPath $early | Remove-Item -Recurse -Force
# uv that finds no Python 3.13 (a stand-in: exit 2, as uv python find does).
$noPy = Join-Path $early 'bin'; New-Item -ItemType Directory -Force -Path $noPy | Out-Null
[IO.File]::WriteAllText((Join-Path $noPy 'uv.cmd'), "@exit /b 2`r`n", $Utf8)
$keepPath = $env:PATH
$env:PATH = $noPy + ';' + (@($env:PATH -split ';' | Where-Object { $_ -and -not (Test-Path -LiteralPath (Join-Path $_ 'uv.exe')) }) -join ';')
$r = Early-Setup $fresh
$env:PATH = $keepPath; Remove-Item Env:\FAKE_CLAUDE_LOG
T 'no Python 3.13: setup stops and says so' ($r.Exit -eq 1 -and $r.Out -match 'STOP: no Python 3.13 found')
T 'no Python 3.13: nothing was installed or made first' $r.Clean

T 'uninstall exits 0' ((Setup @('-Uninstall')) -eq 0)
$s3 = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8))
$cmds3 = @('UserPromptSubmit', 'SessionStart', 'SessionEnd' | ForEach-Object { @($s3.hooks.$_) | ForEach-Object { $_.hooks } | ForEach-Object { $_.command } })
T 'uninstall removes every Meridian hook' (-not ($cmds3 | Where-Object { $_ -like '*recall-shim.py*' -or $_ -like '*brain-capture.ps1*' }))
T 'uninstall removes the whole-word env key (a rollback must not leave it behind)' (-not $s3.env.PSObject.Properties['MERIDIAN_MEM_SEARCH_WHOLEWORD'] -and -not $s3.env.PSObject.Properties['OBSIDIAN_SEARCH_WHOLEWORD'])
T 'uninstall keeps the other env keys' ($s3.env.MERIDIAN_MEM_VAULT_PATH -eq $vault)
T 'uninstall keeps the vault' (Test-Path -LiteralPath (Join-Path $vault '_CLAUDE.md'))
Remove-Item -Recurse -Force $sb
Done
