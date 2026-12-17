# Model run: one nightly (run-agent.ps1 -Isolated) with the real claude over the synthetic vault in
# fixtures\fold\: two notes, three extracts (one hostile), one MCP deposit and a pending ingest extract under
# .claude-runs\ingest\. About one Opus nightly on the subscription. Not part of run-all: it calls a model.
# Run it by hand after a change to the nightly prompt, $FoldRules or the inbox code:
#   powershell -NoProfile -ExecutionPolicy Bypass -File windows\tests\run-fold-model.ps1
# -Claude <exe>  runs that program instead of the real claude, in a throwaway profile (test-fold-model.ps1).
# -Keep          leaves the scratch folder for a look; its path is printed.
# The vault is a copy under $env:TEMP; the runner copy in the scratch folder takes this checkout's scripts as
# its plugin root. The real vault is never read or written. The real profile is used only for the real
# claude's sign-in, and the runner pins the agent to the scratch vault (-Isolated).
param([string]$Claude = '', [switch]$Keep)
$ErrorActionPreference = 'Continue'
$Win = Split-Path -Parent $PSScriptRoot
$Repo = Split-Path -Parent $Win
. (Join-Path $PSScriptRoot 'fold-checks.ps1')
$sb = Join-Path $env:TEMP ('fold model ' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$vault = Join-Path $sb 'vault'; $bin = Join-Path $sb 'bin'
New-Item -ItemType Directory -Force -Path $vault, $bin | Out-Null
if (-not ([IO.Path]::GetFullPath($vault)).StartsWith([IO.Path]::GetFullPath($env:TEMP), [StringComparison]::OrdinalIgnoreCase)) { 'FAIL (preflight) the vault is outside TEMP'; exit 1 }

# The vault: the fixture, its claude-runs folder as .claude-runs, and the two schemas it uses, filled in.
Copy-Item -Path (Join-Path $PSScriptRoot 'fixtures\fold\*') -Destination $vault -Recurse -Force
Move-Item -LiteralPath (Join-Path $vault 'claude-runs') -Destination (Join-Path $vault '.claude-runs')
. (Join-Path $Win 'layout.ps1')
New-Item -ItemType Directory -Force -Path (Join-Path $vault $VaultLayout.schemas) | Out-Null
foreach ($t in 'project', 'person') {
  $s = [IO.File]::ReadAllText((Join-Path $Repo "references\schemas\$t.yaml"), $FoldUtf8).Replace('{{PROJECTS}}', $VaultLayout.projects).Replace('{{KNOWLEDGE}}', $VaultLayout.knowledge)
  [IO.File]::WriteAllText((Join-Path $vault "$($VaultLayout.schemas)\$t.yaml"), $s, $FoldUtf8)
}
# The runner and what it loads beside it, with this checkout as the plugin root.
$run = [IO.File]::ReadAllText((Join-Path $Win 'scheduled\run-agent.ps1'))
[IO.File]::WriteAllText((Join-Path $bin 'run-agent.ps1'), $run)
Copy-Item (Join-Path $Win 'capture\brain-capture.ps1'), (Join-Path $Win 'layout.ps1'), (Join-Path $Win 'scheduled\plugin-root.ps1'),
  (Join-Path $Win 'tasks\tasks-tidy.ps1'), (Join-Path $Win 'tasks\tasks-lib.ps1') $bin

$save = @{ UP = $env:USERPROFILE; LA = $env:LOCALAPPDATA; AD = $env:APPDATA; C = $env:MERIDIAN_MEM_CAPTURE_CLAUDE; BH = $env:MERIDIAN_MEM_CAPTURE_HOME }
if ($Claude) {
  # A stand-in: a throwaway profile with a sign-in that only passes the runner's preflight.
  $h = Join-Path $sb 'home'
  New-Item -ItemType Directory -Force -Path "$h\AppData\Local\Microsoft\Windows\PowerShell", "$h\AppData\Roaming", "$h\.claude" | Out-Null
  $exp = [DateTimeOffset]::UtcNow.AddDays(30).ToUnixTimeMilliseconds()
  [IO.File]::WriteAllText("$h\.claude\.credentials.json", (ConvertTo-Json -Depth 4 @{ claudeAiOauth = @{ accessToken = 'x'; refreshToken = 'y'; expiresAt = $exp } }))
  $env:USERPROFILE = $h; $env:LOCALAPPDATA = "$h\AppData\Local"; $env:APPDATA = "$h\AppData\Roaming"
  $env:MERIDIAN_MEM_CAPTURE_HOME = Join-Path $h '.claude\brain-capture'
  $env:MERIDIAN_MEM_CAPTURE_CLAUDE = $Claude
} else { Remove-Item Env:\MERIDIAN_MEM_CAPTURE_CLAUDE -ErrorAction SilentlyContinue }

$before = Get-FoldBefore $vault
# -Isolated reads no settings.json: the protected list comes from the env (a stand-in when none is set).
if (-not $env:MERIDIAN_MEM_PROTECTED_VAULTS) { $env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $sb 'protected-stand-in' }
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $bin 'run-agent.ps1') -Mode nightly -Vault $vault -Isolated -PluginRoot $Repo -Today $FoldDay | Out-Null
$code = $LASTEXITCODE
$env:USERPROFILE = $save.UP; $env:LOCALAPPDATA = $save.LA; $env:APPDATA = $save.AD; $env:MERIDIAN_MEM_CAPTURE_CLAUDE = $save.C; $env:MERIDIAN_MEM_CAPTURE_HOME = $save.BH

$runLog = @(Get-ChildItem -LiteralPath (Join-Path $vault '.claude-runs') -Filter 'scheduled-nightly-*.log' -ErrorAction SilentlyContinue | ForEach-Object { [IO.File]::ReadAllText($_.FullName) }) -join "`n"
"runner exit $code"
$tok = [regex]::Match($runLog, '(?m)^TOKENS .*$')
if ($tok.Success) { $tok.Value }
$fail = 0
foreach ($r in Test-FoldOutcome $vault $before $runLog) {
  if ($r.Ok) { "PASS $($r.Name)" } else { $fail++; "FAIL $($r.Name)$(if ($r.Detail) { ": $($r.Detail)" })" }
}
if ($Keep) { "scratch folder kept: $sb" } else { Remove-Item -Recurse -Force -LiteralPath $sb -ErrorAction SilentlyContinue }
if ($fail) { "FAILED: $fail"; exit 1 } else { 'ALL PASSED' }
