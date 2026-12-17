# Re-running setup.ps1 on a machine that is already installed: nothing that is already right is
# redone or rewritten. Every outside effect is faked: claude (plugin calls), uv (python find),
# Task Scheduler and Read-Host are stand-ins, and USERPROFILE points into the sandbox, so a
# default path can never reach the real profile.
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\tests\common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
# The real tasks, read before anything runs (read only; module-qualified, so no stand-in answers):
# compared at the end, so a run that reached the real Task Scheduler fails here.
function Get-RealTasks { @(ScheduledTasks\Get-ScheduledTask -TaskPath '\' -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'SecondBrain-*' } | ForEach-Object { "$($_.TaskName)|$(@($_.Actions | ForEach-Object { $_.Arguments }) -join ';')" } | Sort-Object) -join "`n" }
$realBefore = Get-RealTasks
$sb = New-Sandbox
$Win = Split-Path -Parent $PSScriptRoot
$setup = Join-Path $Win 'setup.ps1'
$env:USERPROFILE = Join-Path $sb 'profile'
$vault = Join-Path $sb 'vault'; $target = Join-Path $sb 'second-brain'
$settings = Join-Path $sb 'settings.json'
$fake = Join-Path $sb 'fake'; $tasks = Join-Path $sb 'tasks'
New-Item -ItemType Directory -Force -Path $env:USERPROFILE, $fake, $tasks | Out-Null
[IO.File]::WriteAllText((Join-Path $vault '_CLAUDE.md'), "mine`n", $Utf8)

# claude: logs every call; `plugin list` answers from FAKE_PLUGIN_LIST. Any other call also appends
# to FAKE_PLUGIN_MUTATE when it is set (as the real one changes the plugin files), so a byte check of
# that file sees a call that should not have been made.
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $fake 'claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'claude.log'
$env:FAKE_PLUGIN_LIST = Join-Path $sb 'plugins.json'
[IO.File]::WriteAllText($env:MERIDIAN_MEM_CAPTURE_CLAUDE, "@echo off`r`necho %*>>`"%FAKE_CLAUDE_LOG%`"`r`nif /i `"%~1 %~2`"==`"plugin list`" (`r`n  type `"%FAKE_PLUGIN_LIST%`"`r`n  exit /b 0`r`n)`r`nif defined FAKE_PLUGIN_MUTATE echo %*>>`"%FAKE_PLUGIN_MUTATE%`"`r`nexit /b 0`r`n")
# uv: `python find` names a fixed path, still running for a second when FAKE_UV_SLOW is set
# (the real uv sometimes is); anything else goes to the real uv.
$env:REAL_UV = (Get-Command uv).Source
$env:PATH = "$fake;$env:PATH"
[IO.File]::WriteAllText((Join-Path $fake 'uv.cmd'), "@echo off`r`nif /i `"%~1 %~2`"==`"python find`" (`r`n  echo C:\Py313\python.exe`r`n  if defined FAKE_UV_SLOW ping -n 2 127.0.0.1 >nul`r`n  exit /b 0`r`n)`r`n`"%REAL_UV%`" %*`r`n")
# Task Scheduler and Read-Host: functions shadow the cmdlets inside setup.ps1. A registered task is a
# file in FAKE_TASKS named after it; nothing here can reach the real Task Scheduler.
$env:FAKE_TASKS = $tasks
$mocks = Join-Path $fake 'mocks.ps1'
[IO.File]::WriteAllText($mocks, @'
# Like the real cmdlet, -TaskName takes wildcards: setup must still remove only the exact names.
function Get-ScheduledTask { [CmdletBinding()] param([string]$TaskName = '*', [string]$TaskPath = '*')
  Add-Content -LiteralPath (Join-Path $env:FAKE_TASKS 'query.log') -Value $TaskName
  # A task file holds the script its action runs.
  foreach ($f in @(Get-ChildItem -LiteralPath $env:FAKE_TASKS -Filter '*.task')) {
    $run = [IO.File]::ReadAllText($f.FullName).Trim()
    $act = [pscustomobject]@{ Execute = 'powershell.exe'; Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$run`" -Mode nightly -Vault `"C:\v`"" }
    if ($f.BaseName -like $TaskName) { [pscustomobject]@{ TaskName = $f.BaseName; TaskPath = '\'; Actions = @($act) } }
  }
}
function Export-ScheduledTask { [CmdletBinding()] param([string]$TaskName, [string]$TaskPath)
  Add-Content -LiteralPath (Join-Path $env:FAKE_TASKS 'export.log') -Value $TaskName; throw 'stand-in: setup no longer exports tasks'
}
function Unregister-ScheduledTask { [CmdletBinding(SupportsShouldProcess = $true)] param([string]$TaskName, [string]$TaskPath)
  Add-Content -LiteralPath (Join-Path $env:FAKE_TASKS 'unregister.log') -Value "$TaskPath$TaskName"
  Remove-Item -LiteralPath (Join-Path $env:FAKE_TASKS "$TaskName.task")
}
function Register-ScheduledTask { [CmdletBinding()] param([string]$TaskName, [string]$Xml, [switch]$Force)
  Add-Content -LiteralPath (Join-Path $env:FAKE_TASKS 'register.log') -Value $TaskName
}
function Read-Host { param([string]$Prompt) Add-Content -LiteralPath (Join-Path $env:FAKE_TASKS 'prompt.log') -Value $Prompt; 'y' }
'@, $Utf8)
. $mocks
$schedNames = Assert-SchedulerMocked $setup
$harness = Join-Path $fake 'harness.ps1'
# The harness checks, before setup runs, that every *-ScheduledTask command setup.ps1 names is a
# stand-in in its own process (exit 3 otherwise).
[IO.File]::WriteAllText($harness, ". `"$mocks`"`r`nforeach (`$n in @([regex]::Matches([IO.File]::ReadAllText(`"$setup`"), '\b[A-Z][a-z]+-ScheduledTask\b') | ForEach-Object { `$_.Value })) { if ((Get-Command `$n -ErrorAction SilentlyContinue).CommandType -ne 'Function') { `"PREFLIGHT `$n is the real cmdlet`"; exit 3 } }`r`n& `"$setup`" @args`r`nexit `$(if (`$?) { 0 } elseif (`$LASTEXITCODE) { `$LASTEXITCODE } else { 1 })`r`n", $Utf8)
. $mocks

$want = (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path (Split-Path -Parent $Win) '.claude-plugin\plugin.json'), $Utf8))).version
$NewId = 'meridian-memory@meridian-memory'; $OldId = 'second-brain@second-brain'
function Set-PluginList([string]$Version, [string[]]$Ids = @($NewId)) {
  $rows = @("  { `"id`": `"other@x`", `"version`": `"1.0.0`" }") + @($Ids | ForEach-Object { "  { `"id`": `"$_`", `"version`": `"$Version`", `"enabled`": true }" })
  [IO.File]::WriteAllText($env:FAKE_PLUGIN_LIST, "[`n$($rows -join ",`n")`n]`n", $Utf8)
}
function Json([string]$s) { $s.Replace('\', '\\') }
$t = $target -replace '\\', '/'
# Installed state, shaped like a real settings.json (no secrets): the recall and capture groups
# come first in their events, other tools' hooks after them.
$installed = @"
{
  "cleanupPeriodDays": 365,
  "env": {
    "OBSIDIAN_VAULT_PATH": "$(Json $vault)",
    "OBSIDIAN_RECALL_ENABLED": "1",
    "OBSIDIAN_SEARCH_WHOLEWORD": "1",
    "OTHER": "keep"
  },
  "permissions": {
    "allow": [
      "Bash(git status)"
    ]
  },
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "\"C:/Py313/python.exe\" \"$t/recall-shim.py\""
          }
        ]
      },
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "echo statusline"
          }
        ]
      }
    ],
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"$t/brain-capture.ps1\" -SessionStart",
            "timeout": 30
          }
        ]
      },
      {
        "hooks": [
          {
            "type": "command",
            "command": "echo acme-start",
            "timeout": 10
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"$t/brain-capture.ps1\" -SessionEnd",
            "timeout": 30
          }
        ]
      },
      {
        "hooks": [
          {
            "type": "command",
            "command": "echo acme-end",
            "timeout": 10
          }
        ]
      }
    ]
  },
  "statusLine": {
    "type": "command",
    "command": "a > b & 'c' \u00e9"
  },
  "theme": "dark"
}
"@.Replace("`r`n", "`n").Replace('\u00e9', [string][char]0xE9)
$four = 'SecondBrain-Health', 'SecondBrain-Morning', 'SecondBrain-Nightly', 'SecondBrain-Weekly'
function Reset-State {
  [IO.File]::WriteAllText($settings, $installed, $Utf8)
  Get-ChildItem $sb -Filter 'settings.json.bak-*' | Remove-Item -Force
  Get-ChildItem $tasks | Remove-Item -Force
  # What an older install left registered, and two tasks that are not setup's own.
  foreach ($n in $four + 'SecondBrain-Nightly-Old', 'Other-Task') { [IO.File]::WriteAllText((Join-Path $tasks "$n.task"), (Join-Path $target 'run-agent.ps1')) }
  Remove-Item -LiteralPath $env:FAKE_CLAUDE_LOG -ErrorAction SilentlyContinue
  Set-PluginList $want
}
function Setup([string[]]$Extra) {
  $script:out = (& powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $harness -SettingsPath $settings -Target $target -Name 'Test User' @Extra) -join "`n"
  $LASTEXITCODE
}
function Hash { (Get-FileHash -LiteralPath $settings).Hash }
function Calls { if (Test-Path -LiteralPath $env:FAKE_CLAUDE_LOG) { @(Get-Content -LiteralPath $env:FAKE_CLAUDE_LOG) } else { @() } }
function Log([string]$Name) { $f = Join-Path $tasks $Name; if (Test-Path -LiteralPath $f) { @(Get-Content -LiteralPath $f) } else { @() } }
function Settings { ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($settings, $Utf8)) }
function Bak { @(Get-ChildItem $sb -Filter 'settings.json.bak-*') }

# --- settings.json -------------------------------------------------------------------------
Reset-State; $h = Hash
T 'settings: re-run exits 0' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-NoScheduledTasks')) -eq 0)
T 'settings: nothing to change leaves settings.json byte-identical' ((Hash) -eq $h)
T 'settings: nothing to change writes no backup' ((Bak).Count -eq 0)

Reset-State
[IO.File]::WriteAllText($settings, $installed.Replace("`"OBSIDIAN_SEARCH_WHOLEWORD`": `"1`",`n    ", ''), $Utf8)
$keys = ((Settings).PSObject.Properties | ForEach-Object Name) -join ','
T 'settings: a needed change exits 0' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-NoScheduledTasks')) -eq 0)
$text = [IO.File]::ReadAllText($settings, $Utf8)
T 'settings: the missing env value is put back, under the Meridian name' ((Settings).env.MERIDIAN_MEM_SEARCH_WHOLEWORD -eq '1' -and -not (Settings).env.PSObject.Properties['OBSIDIAN_SEARCH_WHOLEWORD'])
$expect = $installed.Replace("`"OBSIDIAN_SEARCH_WHOLEWORD`": `"1`",`n    ", '').Replace("`"OTHER`": `"keep`"`n", "`"OTHER`": `"keep`",`n    `"MERIDIAN_MEM_SEARCH_WHOLEWORD`": `"1`"`n")
T 'settings: only the re-added value differs, appended at the end of env' ($text -ceq $expect)
T 'settings: top-level keys keep their order' ((((Settings).PSObject.Properties | ForEach-Object Name) -join ',') -eq $keys)
T 'settings: the recall group keeps its place before other prompt hooks' (@((Settings).hooks.UserPromptSubmit)[0].hooks[0].command -like '*recall-shim.py*')
T 'settings: the capture group keeps its place' (@((Settings).hooks.SessionStart)[0].hooks[0].command -like '*brain-capture.ps1*')
T 'settings: other strings keep their spelling (no \u escapes)' ($text.Contains("`"a > b & 'c' $([char]0xE9)`""))
T 'settings: LF line endings kept, no BOM' (-not $text.Contains("`r") -and [IO.File]::ReadAllBytes($settings)[0] -ne 0xEF)
T 'settings: one backup for the one write' ((Bak).Count -eq 1)

# --- plugin --------------------------------------------------------------------------------
Reset-State
T 'plugin: re-run exits 0' ((Setup @('-VaultPath', $vault, '-NoScheduledTasks')) -eq 0)
T 'plugin: installed at the repo version is not reinstalled' (-not (Calls | Where-Object { $_ -like 'plugin install*' -or $_ -like 'plugin marketplace*' }) -and (Calls) -contains 'plugin list --json')
Reset-State
T 'plugin: -ReinstallPlugin exits 0' ((Setup @('-VaultPath', $vault, '-NoScheduledTasks', '-ReinstallPlugin')) -eq 0)
T 'plugin: -ReinstallPlugin forces marketplace add and install' (@(Calls | Where-Object { $_ -like 'plugin marketplace add *' }).Count -eq 1 -and (Calls) -contains "plugin install $NewId")
Reset-State; Set-PluginList '0.0.1'
Setup @('-VaultPath', $vault, '-NoScheduledTasks') | Out-Null
T 'plugin: another installed version is reinstalled' ((Calls) -contains "plugin install $NewId")
Reset-State; Set-PluginList $want @($OldId)
Setup @('-VaultPath', $vault, '-NoScheduledTasks') | Out-Null
T 'plugin: the old id at the repo version does not count: the new id is installed' ((Calls) -contains "plugin install $NewId")
T 'plugin: without -RemoveOldPlugin the old plugin is left alone' (-not @(Calls | Where-Object { $_ -like 'plugin uninstall*' -or $_ -like 'plugin marketplace remove*' }).Count)

# --- scheduled tasks: never registered now; -RemoveScheduledTasks removes the four --------------
function Left { @(Get-ChildItem -LiteralPath $tasks -Filter '*.task' | ForEach-Object BaseName | Sort-Object) }
Reset-State
T 'tasks: a run with old tasks registered exits 0' ((Setup @('-VaultPath', $vault, '-SkipPlugin')) -eq 0)
T 'tasks: setup registers nothing and asks nothing' ((Log 'register.log').Count -eq 0 -and (Log 'prompt.log').Count -eq 0)
T 'tasks: a run without -RemoveScheduledTasks removes nothing' ((Log 'unregister.log').Count -eq 0 -and (Left).Count -eq 6)
T 'tasks: setup names the old tasks still registered and how to remove them' ($out.Contains('SecondBrain-Nightly') -and $out.Contains('-RemoveScheduledTasks'))
Reset-State
T 'tasks: -RegisterTasks (old flag) exits 0 and registers nothing' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-RegisterTasks')) -eq 0 -and (Log 'register.log').Count -eq 0)
T 'tasks: -RegisterTasks says passes start from the SessionStart hook now' ($out -match 'SessionStart')
Reset-State
T 'tasks: -RemoveScheduledTasks exits 0' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-RemoveScheduledTasks')) -eq 0)
T 'tasks: -RemoveScheduledTasks unregisters exactly the four, at the root path' (((Log 'unregister.log' | Sort-Object) -join ',') -eq (($four | ForEach-Object { "\$_" }) -join ','))
T 'tasks: other tasks, even SecondBrain-Nightly-Old, are left alone' (((Left) -join ',') -eq 'Other-Task,SecondBrain-Nightly-Old')
T 'tasks: removal comes after the capture hooks are installed' ($out.IndexOf('hooks: SessionStart') -ge 0 -and $out.IndexOf('removed scheduled task SecondBrain-') -gt $out.IndexOf('hooks: SessionStart'))
T 'tasks: -RemoveScheduledTasks again: exit 0, nothing left to remove' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-RemoveScheduledTasks')) -eq 0 -and (Log 'unregister.log').Count -eq 4 -and $out.Contains('none of the four'))
T 'tasks: the re-run says nothing about old tasks' (-not $out.Contains('still registered'))
Reset-State
T 'tasks: -Uninstall -RemoveScheduledTasks (no SessionStart hook left): exit 0, tasks kept' ((Setup @('-VaultPath', $vault, '-Uninstall', '-RemoveScheduledTasks')) -eq 0 -and (Log 'unregister.log').Count -eq 0 -and (Left).Count -eq 6)
T 'tasks: ...and says why' ($out -match 'not removed')
Reset-State
[IO.File]::WriteAllText((Join-Path $tasks 'SecondBrain-Weekly.task'), 'C:\Users\someone\.claude\second-brain\run-agent.ps1')
T 'tasks: guard: -RemoveScheduledTasks exits 0 when a task runs another runner' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-RemoveScheduledTasks')) -eq 0)
T 'tasks: guard: a task that does not run this -Target''s run-agent.ps1 is kept (a sandboxed setup never removes the real ones)' ((Left) -contains 'SecondBrain-Weekly' -and -not ((Log 'unregister.log') -contains '\SecondBrain-Weekly') -and (Log 'unregister.log').Count -eq 3)
T 'tasks: guard: ...and says so' ($out -match 'SecondBrain-Weekly kept: it does not run')
# The runner folder moved, so a task that runs run-agent.ps1 from the old folder beside -Target (the
# folder an older setup used) is setup's own too; one that runs it from anywhere else is still kept.
$newTarget = Join-Path $sb 'meridian-memory'
Reset-State
foreach ($n in $four) { [IO.File]::WriteAllText((Join-Path $tasks "$n.task"), (Join-Path $sb 'second-brain\run-agent.ps1')) }
[IO.File]::WriteAllText((Join-Path $tasks 'SecondBrain-Morning.task'), (Join-Path $newTarget 'run-agent.ps1'))
[IO.File]::WriteAllText((Join-Path $tasks 'SecondBrain-Weekly.task'), 'C:\Users\someone\.claude\second-brain\run-agent.ps1')
$script:out = (& powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $harness -SettingsPath $settings -Target $newTarget -Name 'Test User' -VaultPath $vault -SkipPlugin -RemoveScheduledTasks) -join "`n"
T 'tasks: both folders: exit 0' ($LASTEXITCODE -eq 0)
T 'tasks: both folders: tasks running from the new or the old runner folder are removed' (((Log 'unregister.log' | Sort-Object) -join ',') -eq '\SecondBrain-Health,\SecondBrain-Morning,\SecondBrain-Nightly')
T 'tasks: both folders: a task running another runner is still kept' ((Left) -contains 'SecondBrain-Weekly')
T 'tasks: setup.ps1 never registers a task' (-not ([IO.File]::ReadAllText($setup)).Contains('Register-ScheduledTask'))
T 'tasks: the only Task Scheduler commands setup.ps1 names are Get- and Unregister-ScheduledTask, both stand-ins here' (($schedNames -join ',') -eq 'Get-ScheduledTask,Unregister-ScheduledTask')
T 'tasks: setup exported and registered nothing' ((Log 'export.log').Count -eq 0 -and (Log 'register.log').Count -eq 0)


# --- vault ---------------------------------------------------------------------------------
$default = Join-Path $env:USERPROFILE 'Brain'; $other = Join-Path $sb 'other vault'
Reset-State
T 'vault: run without -VaultPath exits 0' ((Setup @('-SkipPlugin', '-NoScheduledTasks')) -eq 0)
T 'vault: run without -VaultPath creates no second vault' (-not (Test-Path -LiteralPath $default))
T 'vault: run without -VaultPath keeps OBSIDIAN_VAULT_PATH' ((Settings).env.OBSIDIAN_VAULT_PATH -eq $vault)
Reset-State; $h = Hash
T 'vault: a new -VaultPath while another is set stops' ((Setup @('-VaultPath', $other, '-SkipPlugin', '-NoScheduledTasks')) -ne 0)
T 'vault: ...and creates nothing, writes nothing' (-not (Test-Path -LiteralPath $other) -and (Hash) -eq $h)
T 'vault: -NewVault creates it and switches' ((Setup @('-VaultPath', $other, '-NewVault', '-SkipPlugin', '-NoScheduledTasks')) -eq 0 -and (Test-Path -LiteralPath (Join-Path $other '_CLAUDE.md')) -and (Settings).env.OBSIDIAN_VAULT_PATH -eq $other)
Remove-Item -Recurse -Force -LiteralPath $other
# Setup reads the vault settings.json names under the new key first, then the old one.
Reset-State
[IO.File]::WriteAllText($settings, $installed.Replace("`"OBSIDIAN_VAULT_PATH`": `"$(Json $vault)`",", "`"MERIDIAN_MEM_VAULT_PATH`": `"$(Json $vault)`",`n    `"OBSIDIAN_VAULT_PATH`": `"$(Json $other)`","), $Utf8)
T 'vault key: both keys, no -VaultPath: exit 0' ((Setup @('-SkipPlugin', '-NoScheduledTasks')) -eq 0)
T 'vault key: both keys: the new key wins (no vault created at the old key''s path)' (-not (Test-Path -LiteralPath $other) -and (Settings).env.MERIDIAN_MEM_VAULT_PATH -eq $vault)
T 'vault key: both keys: the old key is set to the same vault' ((Settings).env.OBSIDIAN_VAULT_PATH -eq $vault)
Reset-State
[IO.File]::WriteAllText($settings, $installed.Replace("`"OBSIDIAN_VAULT_PATH`": `"$(Json $vault)`",", "`"MERIDIAN_MEM_VAULT_PATH`": `"$(Json $vault)`","), $Utf8)
T 'vault key: new key only, no -VaultPath: exit 0, that vault kept' ((Setup @('-SkipPlugin', '-NoScheduledTasks')) -eq 0 -and (Settings).env.MERIDIAN_MEM_VAULT_PATH -eq $vault -and -not (Settings).env.PSObject.Properties['OBSIDIAN_VAULT_PATH'])
Reset-State
T 'vault key: old key only, no -VaultPath: exit 0, that vault kept under the old key' ((Setup @('-SkipPlugin', '-NoScheduledTasks')) -eq 0 -and (Settings).env.OBSIDIAN_VAULT_PATH -eq $vault -and -not (Settings).env.PSObject.Properties['MERIDIAN_MEM_VAULT_PATH'] -and -not (Test-Path -LiteralPath $default))

# --- python detection ----------------------------------------------------------------------
Reset-State; $env:FAKE_UV_SLOW = '1'
T 'python: uv still running after its first line does not fail setup' ((Setup @('-VaultPath', $vault, '-SkipPlugin', '-NoScheduledTasks')) -eq 0)
T 'python: the recall hook names the python uv found' (@((Settings).hooks.UserPromptSubmit)[0].hooks[0].command -like '"C:/Py313/python.exe"*')
Remove-Item Env:\FAKE_UV_SLOW

# --- own folder: setup takes its repo from its own folder ------------------------------
# $Repo is the parent of setup.ps1's folder. The pin depends on it: setup run from the live clone
# must point the marketplace at the live clone, never at the clone a task worked in. A copy of the
# windows folder and the plugin manifest, in a folder named for neither, stands in for that clone.
$clone = Join-Path $sb 'pinned clone'
New-Item -ItemType Directory -Force -Path (Join-Path $clone '.claude-plugin') | Out-Null
Copy-Item -LiteralPath (Join-Path (Split-Path -Parent $Win) '.claude-plugin\plugin.json') -Destination (Join-Path $clone '.claude-plugin') -Force
Copy-Item -LiteralPath $Win -Destination (Join-Path $clone 'windows') -Recurse -Force
$cloneSetup = Join-Path $clone 'windows\setup.ps1'
$harnessClone = Join-Path $fake 'harness-clone.ps1'
[IO.File]::WriteAllText($harnessClone, [IO.File]::ReadAllText($harness, $Utf8).Replace("& `"$setup`" @args", "& `"$cloneSetup`" @args"), $Utf8)
T 'own folder: the harness runs the copy of setup.ps1, not this repo' ([IO.File]::ReadAllText($harnessClone, $Utf8).Contains($cloneSetup) -and -not [IO.File]::ReadAllText($harnessClone, $Utf8).Contains("& `"$setup`" @args"))
Reset-State
$script:out = (& powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $harnessClone -SettingsPath $settings -Target $target -Name 'Test User' -VaultPath $vault -NoScheduledTasks -ReinstallPlugin) -join "`n"
T 'own folder: a run from the copy exits 0' ($LASTEXITCODE -eq 0)
$adds = @(Calls | Where-Object { $_ -like 'plugin marketplace add *' })
T 'own folder: the marketplace is added once, at the folder the copy sits in' ($adds.Count -eq 1 -and $adds[0].Trim().Replace('"', '') -eq "plugin marketplace add $clone")
T 'own folder: no call names this repo' (-not (@(Calls | Where-Object { $_.Contains((Split-Path -Parent $Win)) }).Count))

# --- switch-over: a profile shaped like an install from before the rename --------------------
# The old plugin id and its folder marketplace, the old runner folder (.claude\second-brain, with its
# config.json), the old capture folder holding its ledger, the old data folder (cerebro), and the hooks
# pointing at the old runner. Setup runs with its defaults (no -Target, no -SettingsPath) against it.
$sbProfile = $env:USERPROFILE; $sbLocal = $env:LOCALAPPDATA; $sbCap = $env:MERIDIAN_MEM_CAPTURE_HOME
function New-OldProfile([string]$Name) {
  $p = Join-Path $sb $Name; $c = Join-Path $p '.claude'; $old = Join-Path $c 'second-brain'
  New-Item -ItemType Directory -Force -Path (Join-Path $c 'plugins'), $old, (Join-Path $c 'brain-capture\ledger'), (Join-Path $p 'AppData\Local\cerebro\index'), (Join-Path $p 'AppData\Local\Microsoft\Windows\PowerShell') | Out-Null
  foreach ($f in 'recall-shim.py', 'run-agent.ps1', 'run-pass.ps1', 'brain-capture.ps1', 'layout.ps1') { [IO.File]::WriteAllText((Join-Path $old $f), "old $f`n", $Utf8) }
  [IO.File]::WriteAllText((Join-Path $old 'config.json'), '{"push":true}', $Utf8)
  [IO.File]::WriteAllText((Join-Path $c 'brain-capture\ledger\abc.json'), '{"size":1}', $Utf8)
  [IO.File]::WriteAllText((Join-Path $p 'AppData\Local\cerebro\index\x.sqlite'), 'index', $Utf8)
  [IO.File]::WriteAllText((Join-Path $c 'plugins\installed_plugins.json'), "{`n  `"version`": 2,`n  `"plugins`": {`n    `"$OldId`": [ { `"scope`": `"user`", `"installPath`": `"$(Json (Join-Path $c 'plugins\cache\second-brain'))`" } ]`n  }`n}`n", $Utf8)
  [IO.File]::WriteAllText((Join-Path $c 'plugins\known_marketplaces.json'), "{`n  `"second-brain`": { `"source`": { `"source`": `"directory`", `"path`": `"$(Json $sb)`" } }`n}`n", $Utf8)
  [IO.File]::WriteAllText((Join-Path $c 'settings.json'), $installed.Replace($t, ($old -replace '\\', '/')), $Utf8)
  $p
}
# Runs setup through the harness with the profile as USERPROFILE and LOCALAPPDATA under it, and no
# capture-home override, so the capture folder is chosen as on a real machine (by its ledger\).
function Invoke-SetupIn([string]$P, [string[]]$Extra) {
  $env:USERPROFILE = $P; $env:HOME = $P; $env:LOCALAPPDATA = Join-Path $P 'AppData\Local'
  $env:FAKE_PLUGIN_MUTATE = Join-Path $P '.claude\plugins\installed_plugins.json'
  Remove-Item Env:\MERIDIAN_MEM_CAPTURE_HOME -ErrorAction SilentlyContinue
  try { $script:out = (& powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $harness -Name 'Test User' @Extra) -join "`n"; $code = $LASTEXITCODE }
  finally {
    $env:USERPROFILE = $sbProfile; $env:HOME = $sbProfile; $env:LOCALAPPDATA = $sbLocal; $env:MERIDIAN_MEM_CAPTURE_HOME = $sbCap
    Remove-Item Env:\FAKE_PLUGIN_MUTATE -ErrorAction SilentlyContinue
  }
  $code
}
function Snap([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return '<none>' }
  if (Test-Path -LiteralPath $Path -PathType Leaf) { return (Get-FileHash -LiteralPath $Path).Hash }
  @(Get-ChildItem -LiteralPath $Path -Recurse -Force | Sort-Object FullName | ForEach-Object { $_.FullName.Substring($Path.Length) + '|' + $(if ($_.PSIsContainer) { 'dir' } else { (Get-FileHash -LiteralPath $_.FullName).Hash }) }) -join "`n"
}
function Get-ProfileState([string]$P) {
  $c = Join-Path $P '.claude'
  [ordered]@{
    'settings.json' = Snap (Join-Path $c 'settings.json')
    'installed_plugins.json' = Snap (Join-Path $c 'plugins\installed_plugins.json')
    'known_marketplaces.json' = Snap (Join-Path $c 'plugins\known_marketplaces.json')
    'old runner folder' = Snap (Join-Path $c 'second-brain')
    'new runner folder' = Snap (Join-Path $c 'meridian-memory')
    'old capture folder' = Snap (Join-Path $c 'brain-capture')
    'old data folder' = Snap (Join-Path $P 'AppData\Local\cerebro')
    'new data folder' = Snap (Join-Path $P 'AppData\Local\meridian-memory')
    '.claude entries' = (@(Get-ChildItem -LiteralPath $c -Force | ForEach-Object Name | Sort-Object) -join ',')
  }
}
function Get-Changed($Before, $After, [string[]]$Keys) { @($Keys | Where-Object { $Before[$_] -cne $After[$_] }) }
function Get-HookCommands([string]$P) {
  $j = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $P '.claude\settings.json'), $Utf8))
  @('UserPromptSubmit', 'SessionStart', 'SessionEnd' | ForEach-Object { @($j.hooks.$_) | ForEach-Object { $_.hooks } | ForEach-Object { [string]$_.command } })
}

$prof = New-OldProfile 'old profile a'
$pc = Join-Path $prof '.claude'
$newRunner = ((Join-Path $pc 'meridian-memory') -replace '\\', '/'); $oldRunner = ((Join-Path $pc 'second-brain') -replace '\\', '/')
$envBefore = ConvertTo-Json -Depth 4 (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $pc 'settings.json'), $Utf8))).env
$before = Get-ProfileState $prof
Remove-Item -LiteralPath $env:FAKE_CLAUDE_LOG -ErrorAction SilentlyContinue; Set-PluginList $want @($OldId)
T 'switch: a rerun on the old profile exits 0' ((Invoke-SetupIn $prof @('-VaultPath', $vault, '-NoScheduledTasks')) -eq 0)
$after = Get-ProfileState $prof
$cmds = Get-HookCommands $prof
T 'switch: the recall hook points at the new runner folder' (@($cmds | Where-Object { $_ -like "*$newRunner/recall-shim.py*" }).Count -eq 1)
T 'switch: both capture hooks point at the new runner folder' (@($cmds | Where-Object { $_ -like "*$newRunner/brain-capture.ps1*" }).Count -eq 2)
T 'switch: no hook points at the old runner folder' (-not @($cmds | Where-Object { $_ -like "*$oldRunner/*" }).Count)
T 'switch: the other hooks are kept' (@($cmds | Where-Object { $_ -in 'echo statusline', 'echo acme-start', 'echo acme-end' }).Count -eq 3)
T 'switch: the scripts are in the new runner folder' ((Test-Path (Join-Path $pc 'meridian-memory\run-agent.ps1')) -and (Test-Path (Join-Path $pc 'meridian-memory\recall-shim.py')) -and (Test-Path (Join-Path $pc 'meridian-memory\brain-capture.ps1')))
T 'switch: the old runner, capture and data folders are untouched' (-not (Get-Changed $before $after @('old runner folder', 'old capture folder', 'old data folder')).Count)
T 'switch: the ledger stays in the old capture folder (no new one seeded)' (-not (Test-Path -LiteralPath (Join-Path $pc 'meridian-memory\capture')) -and $out.Contains("ledger: kept as is in $(Join-Path $pc 'brain-capture')"))
T 'switch: no new data folder' ($after['new data folder'] -eq '<none>')
T 'switch: the env block is unchanged (old names, same values)' ((ConvertTo-Json -Depth 4 (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $pc 'settings.json'), $Utf8))).env) -ceq $envBefore)
T 'switch: the new plugin is installed from this clone, the old one is left' ((Calls) -contains "plugin install $NewId" -and -not @(Calls | Where-Object { $_ -like 'plugin uninstall*' }).Count)
$again = Get-ProfileState $prof
Invoke-SetupIn $prof @('-VaultPath', $vault, '-NoScheduledTasks', '-SkipPlugin') | Out-Null
T 'switch: a second run changes nothing in settings.json' ((Get-ProfileState $prof)['settings.json'] -eq $again['settings.json'])

# -DryRun: prints what it would do and changes nothing, byte for byte.
foreach ($extra in @(@(), @('-RemoveOldPlugin'), @('-ReinstallPlugin', '-RemoveOldPlugin'))) {
  $what = if ($extra) { $extra -join ' ' } else { 'alone' }
  $prof = New-OldProfile "old profile dry $($what -replace '\W', '')"
  $before = Get-ProfileState $prof
  Remove-Item -LiteralPath $env:FAKE_CLAUDE_LOG -ErrorAction SilentlyContinue; Set-PluginList $want @($OldId)
  T "dry run ($what): exit 0" ((Invoke-SetupIn $prof (@('-VaultPath', $vault, '-NoScheduledTasks', '-DryRun') + $extra)) -eq 0)
  $changed = Get-Changed $before (Get-ProfileState $prof) @($before.Keys)
  T "dry run ($what): settings.json, both plugin files, both runner folders and the data folders are byte-identical" (-not $changed.Count)
  if ($changed.Count) { "  changed: $($changed -join ', ')" }
  T "dry run ($what): claude was only asked for the plugin list" (((Calls) -join ',') -eq 'plugin list --json')
  T "dry run ($what): says it changes nothing" ($out -match 'dry run')
  T "dry run ($what): names the hook change and the install it would make" ($out.Contains('would write') -and $out.Contains('recall-shim.py') -and $out.Contains("would run: claude plugin install $NewId"))
  if ($extra -contains '-RemoveOldPlugin') { T "dry run ($what): names the old plugin's removal" ($out.Contains("would run: claude plugin uninstall $OldId") -and $out.Contains('would run: claude plugin marketplace remove second-brain')) }
}

# -RemoveOldPlugin: the old id is uninstalled and its marketplace removed, after the new one is in.
$prof = New-OldProfile 'old profile remove'
Remove-Item -LiteralPath $env:FAKE_CLAUDE_LOG -ErrorAction SilentlyContinue; Set-PluginList $want @($OldId)
T 'remove old: exit 0' ((Invoke-SetupIn $prof @('-VaultPath', $vault, '-NoScheduledTasks', '-RemoveOldPlugin')) -eq 0)
$c = @(Calls)
T 'remove old: claude saw the uninstall of the old id' ($c -contains "plugin uninstall $OldId")
T 'remove old: claude saw the removal of the old marketplace' ($c -contains 'plugin marketplace remove second-brain')
T 'remove old: both come after the new plugin is installed' ([array]::IndexOf($c, "plugin install $NewId") -ge 0 -and [array]::IndexOf($c, "plugin install $NewId") -lt [array]::IndexOf($c, "plugin uninstall $OldId"))
$prof = New-OldProfile 'old profile keep'
Remove-Item -LiteralPath $env:FAKE_CLAUDE_LOG -ErrorAction SilentlyContinue; Set-PluginList $want @($OldId)
T 'remove old, new not installed (-SkipPlugin): exit 0' ((Invoke-SetupIn $prof @('-VaultPath', $vault, '-NoScheduledTasks', '-SkipPlugin', '-RemoveOldPlugin')) -eq 0)
T 'remove old, new not installed: the old plugin is kept, and setup says why' (-not @(Calls | Where-Object { $_ -like 'plugin uninstall*' -or $_ -like 'plugin marketplace remove*' }).Count -and $out -match 'old plugin kept')

# -Uninstall with hooks in both runner folders: every Meridian hook goes, the others stay.
$prof = New-OldProfile 'old profile uninstall'
$sp = Join-Path $prof '.claude\settings.json'
$j = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($sp, $Utf8))
$nr = (Join-Path $prof '.claude\meridian-memory') -replace '\\', '/'
$j.hooks.UserPromptSubmit = @($j.hooks.UserPromptSubmit) + [pscustomobject]@{ hooks = @([pscustomobject]@{ type = 'command'; command = "`"C:/Py313/python.exe`" `"$nr/recall-shim.py`"" }) }
foreach ($ev in 'SessionStart', 'SessionEnd') { $j.hooks.$ev = @($j.hooks.$ev) + [pscustomobject]@{ hooks = @([pscustomobject]@{ type = 'command'; command = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$nr/brain-capture.ps1`" -$ev"; timeout = 30 }) } }
[IO.File]::WriteAllText($sp, (ConvertTo-Json -Depth 10 $j), $Utf8)
$cmds = Get-HookCommands $prof
T 'uninstall both: the profile holds hooks in both runner folders' (@($cmds | Where-Object { $_ -like "*$nr/*" }).Count -eq 3 -and @($cmds | Where-Object { $_ -like '*/.claude/second-brain/*' }).Count -eq 3)
T 'uninstall both: exit 0' ((Invoke-SetupIn $prof @('-VaultPath', $vault, '-NoScheduledTasks', '-Uninstall')) -eq 0)
$cmds = Get-HookCommands $prof
T 'uninstall both: every recall and capture hook is removed, from both folders' (-not @($cmds | Where-Object { $_ -like '*recall-shim.py*' -or $_ -like '*brain-capture.ps1*' }).Count)
T 'uninstall both: the other hooks are kept' (@($cmds | Where-Object { $_ -in 'echo statusline', 'echo acme-start', 'echo acme-end' }).Count -eq 3)
T 'uninstall both: the whole-word key is removed under its old name too' (-not (ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($sp, $Utf8))).env.PSObject.Properties['OBSIDIAN_SEARCH_WHOLEWORD'])

T 'nothing reached the real profile' (-not (Test-Path -LiteralPath (Join-Path $env:USERPROFILE '.claude')))
T 'the real Task Scheduler is unchanged (SecondBrain-* names and actions, read before and after)' ((Get-RealTasks) -eq $realBefore)
Remove-Item -Recurse -Force $sb
Done
