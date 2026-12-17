. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$fake = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'

$env:MERIDIAN_MEM_CAPTURE_CLAUDE = $fake
T 'override path is used' ((Find-Claude) -eq $fake)
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $sb 'missing.exe'
T 'a missing override means not found (no silent fallback)' ($null -eq (Find-Claude))
Remove-Item Env:\MERIDIAN_MEM_CAPTURE_CLAUDE
$found = Find-Claude
# Needs Claude Code installed. A CI runner has none, so there it is skipped; on a developer's machine a
# missing claude.exe still fails. The sandboxed checks below cover the search itself everywhere.
if (-not $found -and $env:CI -eq 'true') { 'SKIP finds a real claude.exe on this machine: CI is set and Claude Code is not installed here' }
else { T 'finds a real claude.exe on this machine' ($found -and (Test-Path $found)) }

# The search, in order: claude.exe on PATH, ~\.local\bin, then the newest desktop app copy. Stand-in
# files in the sandbox, with PATH stripped of any folder holding a real claude.exe.
$keep = @{ PATH = $env:PATH; AD = $env:APPDATA; LA = $env:LOCALAPPDATA; UP = $env:USERPROFILE }
$env:PATH = (@($env:PATH -split ';' | Where-Object { $_ -and -not (Test-Path -LiteralPath (Join-Path $_ 'claude.exe')) }) -join ';')
# The stand-ins go under a profile, APPDATA and LOCALAPPDATA of this test's own, all in the sandbox, so
# no stand-in claude.exe can land in a real ~\.local\bin whatever New-Sandbox does first.
$env:USERPROFILE = Join-Path $sb 'search profile'
$env:APPDATA = Join-Path $sb 'AppData\Roaming'; $env:LOCALAPPDATA = Join-Path $sb 'AppData\Local'
function New-Stub([string]$Path) { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Path) | Out-Null; [IO.File]::WriteAllBytes($Path, [byte[]]@()); $Path }
T 'search: nothing installed means not found' ($null -eq (Find-Claude))
$cc = Join-Path $env:APPDATA 'Claude\claude-code'
$null = New-Stub (Join-Path $cc '1.9.0\a1\claude.exe')
$newest = New-Stub (Join-Path $cc '1.10.0\b2\claude.exe')
T 'search: the desktop app copy of the newest version' ((Find-Claude) -eq $newest)
$pkg = New-Stub (Join-Path $env:LOCALAPPDATA 'Packages\Claude_x1\LocalCache\Roaming\Claude\claude-code\1.11.0\c3\claude.exe')
T 'search: the packaged desktop app copy, when it is newer' ((Find-Claude) -eq $pkg)
$local = New-Stub (Join-Path $env:USERPROFILE '.local\bin\claude.exe')
T 'search: ~\.local\bin before any desktop app copy' ((Find-Claude) -eq $local)
$onPath = New-Stub (Join-Path $sb 'on path\claude.exe')
$env:PATH = (Split-Path -Parent $onPath) + ';' + $env:PATH
T 'search: claude.exe on PATH first' ((Find-Claude) -eq $onPath)
$env:PATH = $keep.PATH; $env:APPDATA = $keep.AD; $env:LOCALAPPDATA = $keep.LA; $env:USERPROFILE = $keep.UP

# An npm install of Claude Code puts a claude.cmd shim on PATH (npm's own folder, %APPDATA%\npm by default) and
# the program at node_modules\@anthropic-ai\claude-code\bin\claude.exe beside it. Stand-ins, as above, and PATH
# without any folder that holds a real claude.exe or claude.cmd.
$env:PATH = (@($env:PATH -split ';' | Where-Object { $_ -and -not (Test-Path -LiteralPath (Join-Path $_ 'claude.exe')) -and -not (Test-Path -LiteralPath (Join-Path $_ 'claude.cmd')) }) -join ';')
$env:USERPROFILE = Join-Path $sb 'npm profile'
$env:APPDATA = Join-Path $sb 'npm AppData\Roaming'; $env:LOCALAPPDATA = Join-Path $sb 'npm AppData\Local'
$npmDir = Join-Path $sb 'npm prefix'
$npmShim = Join-Path $npmDir 'claude.cmd'
function New-NpmShim([string]$Path, [string]$Target) {
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Path) | Out-Null
  # The shape npm's cmd-shim writes.
  [IO.File]::WriteAllText($Path, "@ECHO off`r`nGOTO start`r`n:find_dp0`r`nSET dp0=%~dp0`r`nEXIT /b`r`n:start`r`nSETLOCAL`r`nCALL :find_dp0`r`n`"%dp0%\$Target`"   %*`r`n", $Utf8)
  $Path
}
$null = New-NpmShim $npmShim 'node_modules\@anthropic-ai\claude-code\bin\claude.exe'
$env:PATH = $npmDir + ';' + $env:PATH
T 'npm: a claude.cmd whose program is missing is still found (the shim runs it)' ((Find-Claude) -eq $npmShim)
$npmExe = New-Stub (Join-Path $npmDir 'node_modules\@anthropic-ai\claude-code\bin\claude.exe')
T 'npm: claude.cmd on PATH resolves to the package''s claude.exe' ((Find-Claude) -eq $npmExe)
$local = New-Stub (Join-Path $env:USERPROFILE '.local\bin\claude.exe')
T 'npm: claude.cmd on PATH comes before ~\.local\bin' ((Find-Claude) -eq $npmExe)
Remove-Item -LiteralPath $local
# An older package's shim starts a script with the node.exe beside it (nvm-windows keeps both in one folder): that
# node.exe is not Claude Code, so the shim itself is used, and a call through it keeps its arguments.
$oldDir = Join-Path $sb 'old prefix'
New-Item -ItemType Directory -Force -Path $oldDir | Out-Null
$null = New-Stub (Join-Path $oldDir 'node.exe')
$oldShim = Join-Path $oldDir 'claude.cmd'
[IO.File]::WriteAllText($oldShim, "@ECHO off`r`nSETLOCAL`r`nIF EXIST `"%~dp0\node.exe`" ( SET `"_prog=%~dp0\node.exe`" ) ELSE ( SET `"_prog=node`" )`r`ncall `"$($PSScriptRoot)\fake-claude.cmd`" %*`r`n", $Utf8)
$env:PATH = $oldDir + ';' + $env:PATH
T 'npm: an older shim that starts node.exe is used itself, never node.exe' ((Find-Claude) -eq $oldShim)
$keepFake = @($env:FAKE_CLAUDE_LOG, $env:FAKE_CLAUDE_OUT)
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'shim-log'; $env:FAKE_CLAUDE_OUT = Join-Path $sb 'shim-answer.txt'
[IO.File]::WriteAllText($env:FAKE_CLAUDE_OUT, 'ANSWER', $Utf8)
$r = Invoke-Summarise (Find-Claude) 'prompt text'
T 'npm: a model call through the shim passes the prompt and returns the answer' ($r.ExitCode -eq 0 -and $r.Out -eq 'ANSWER' -and (Read-Text (Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')) -eq 'prompt text')
$env:FAKE_CLAUDE_LOG = $keepFake[0]; $env:FAKE_CLAUDE_OUT = $keepFake[1]
$env:PATH = (@($env:PATH -split ';' | Where-Object { $_ -ne $oldDir }) -join ';')
$env:PATH = (@($env:PATH -split ';' | Where-Object { $_ -ne $npmDir }) -join ';')
$appNpm = New-Stub (Join-Path $env:APPDATA 'npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe')
T 'npm: the package in %APPDATA%\npm is found with npm off PATH (a hook or pass started without it)' ((Find-Claude) -eq $appNpm)
$null = New-Stub (Join-Path $env:APPDATA 'Claude\claude-code\9.9.0\z9\claude.exe')
T 'npm: the npm package comes before a desktop app copy' ((Find-Claude) -eq $appNpm)
$env:PATH = $keep.PATH; $env:APPDATA = $keep.AD; $env:LOCALAPPDATA = $keep.LA; $env:USERPROFILE = $keep.UP

# A shim of an older package starts plain `node`, and cmd.exe looks in the current folder before PATH. A vault (or
# any project folder a session sits in) can hold a file of that name: it must never run. Each check is a fresh process
# in the planted folder without NoDefaultCurrentDirectoryInExePath, which Claude Code's own children inherit.
$plant = Join-Path $sb 'planted vault'
$progs = Join-Path $sb 'real programs'
New-Item -ItemType Directory -Force -Path $plant, $progs | Out-Null
foreach ($n in 'node', 'claude', 'git', 'uv') { [IO.File]::WriteAllText((Join-Path $plant "$n.cmd"), "@echo PLANTED`r`n", $Utf8); [IO.File]::WriteAllText((Join-Path $progs "$n.cmd"), "@echo REAL`r`n", $Utf8) }
[IO.File]::WriteAllText((Join-Path $progs 'claude.cmd'), "@ECHO off`r`nnode `"%~dp0\cli.js`" %*`r`n", $Utf8)
$sys = (Join-Path $env:SystemRoot 'System32') + ';' + (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0')
function Invoke-Planted([string]$Path, [string]$Code) {
  $k = @{ P = $env:PATH; N = $env:NoDefaultCurrentDirectoryInExePath; V = $env:MERIDIAN_MEM_VAULT_PATH }
  $env:PATH = $Path; $env:NoDefaultCurrentDirectoryInExePath = $null; $env:MERIDIAN_MEM_VAULT_PATH = $plant
  Push-Location -LiteralPath $plant
  $o = @(& powershell -NoProfile -ExecutionPolicy Bypass -Command ". '$(Join-Path $CaptureDir 'brain-capture.ps1')' -Lib; $Code")
  Pop-Location
  $env:PATH = $k.P; $env:NoDefaultCurrentDirectoryInExePath = $k.N; $env:MERIDIAN_MEM_VAULT_PATH = $k.V
  ($o -join "`n").Trim()
}
T 'planted: a model call through an older shim runs the node on PATH, not node.cmd in the current folder' ((Invoke-Planted "$progs;$sys" '(Invoke-Summarise (Find-Claude) ''x'' 60).Out') -eq 'REAL')
$names = '(Find-Claude); foreach ($n in ''git'', ''uv'', ''node'') { (Get-Command $n -CommandType Application)[0].Source }'
$want = (@('claude', 'git', 'uv', 'node' | ForEach-Object { Join-Path $progs "$_.cmd" }) -join "`n")
T 'planted: a relative PATH entry finds nothing in the current folder' ((Invoke-Planted ".;;$progs;$sys" $names) -eq $want)
T 'planted: a PATH entry inside the vault finds nothing there' ((Invoke-Planted "$plant;`"$plant\.`";$progs;$sys" $names) -eq $want)
T 'planted: a relative override is not taken from the current folder' ((Invoke-Planted "$progs;$sys" '$env:MERIDIAN_MEM_CAPTURE_CLAUDE = ''claude.cmd''; ''['' + (Find-Claude) + '']''') -eq '[]')
T 'PATH keeps its other folders, in order' ((Invoke-Planted ".;$progs;$sys" '$env:PATH') -eq "$progs;$sys")

# CLAUDE_CONFIG_DIR: Claude Code keeps its transcripts under it when it is set, so capture reads them there.
$keepProj = $env:MERIDIAN_MEM_CAPTURE_PROJECTS; Remove-Item Env:\MERIDIAN_MEM_CAPTURE_PROJECTS
$env:CLAUDE_CONFIG_DIR = Join-Path $sb 'moved profile'
T 'CLAUDE_CONFIG_DIR: transcripts are read from its projects folder' ((Get-ProjectsRoot) -eq (Join-Path $env:CLAUDE_CONFIG_DIR 'projects'))
T 'CLAUDE_CONFIG_DIR: Get-ClaudeDir is that folder' ((Get-ClaudeDir) -eq $env:CLAUDE_CONFIG_DIR)
Remove-Item Env:\CLAUDE_CONFIG_DIR
T 'CLAUDE_CONFIG_DIR unset: transcripts are read from %USERPROFILE%\.claude\projects' ((Get-ProjectsRoot) -eq (Join-Path $env:USERPROFILE '.claude\projects'))
$env:MERIDIAN_MEM_CAPTURE_PROJECTS = $keepProj
# A WMI child does not inherit this env: -ClaudeConfigDir carries the folder, and the script sets it first.
$cfgChild = Join-Path $sb 'child profile'
$got = & powershell -NoProfile -ExecutionPolicy Bypass -Command "Remove-Item Env:\CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue; . '$(Join-Path $CaptureDir 'brain-capture.ps1')' -Lib -ClaudeConfigDir '$cfgChild'; `$env:CLAUDE_CONFIG_DIR"
T '-ClaudeConfigDir sets CLAUDE_CONFIG_DIR for the script and what it starts' ($got -eq $cfgChild)
foreach ($f in (Join-Path $CaptureDir 'brain-capture.ps1'), (Join-Path (Split-Path -Parent $CaptureDir) 'scheduled\run-pass.ps1')) {
  $ast = [Management.Automation.Language.Parser]::ParseFile($f, [ref]$null, [ref]$null)
  T "$(Split-Path -Leaf $f) takes -ClaudeConfigDir" (@($ast.ParamBlock.Parameters | Where-Object { $_.Name.VariablePath.UserPath -eq 'ClaudeConfigDir' }).Count -eq 1)
}

# Billing variables in the parent must not reach the child.
$env:ANTHROPIC_API_KEY = 'sk-ant-should-not-pass'; $env:ANTHROPIC_AUTH_TOKEN = 'x'; $env:ANTHROPIC_BASE_URL = 'http://x'
$env:CLAUDE_CODE_USE_BEDROCK = '1'; $env:CLAUDE_CODE_USE_VERTEX = '1'
$outFile = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($outFile, "- **[[Test]]**: answer`n", $Utf8)
$env:FAKE_CLAUDE_OUT = $outFile
$prompt = "hello caf$([char]0xE9) $([char]0x77E5)$([char]0x8B58)"
$r = Invoke-Summarise $fake $prompt 60
$envNames = [IO.File]::ReadAllText((Join-Path $env:FAKE_CLAUDE_LOG 'env.txt')) -split "`n"
foreach ($v in 'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX') {
  T "scrubs $v" ($envNames -notcontains $v)
}
T 'marks the child MERIDIAN_MEM_CAPTURE_CHILD' ($envNames -contains 'MERIDIAN_MEM_CAPTURE_CHILD')
$args0 = [IO.File]::ReadAllText((Join-Path $env:FAKE_CLAUDE_LOG 'args.txt'))
foreach ($flag in '-p', '--model sonnet', '--tools', '--disable-slash-commands', '--strict-mcp-config', '--no-session-persistence', 'disableAllHooks', '--output-format json') {
  T "passes $flag" ($args0.Contains($flag))
}
T 'prompt is not on the command line' (-not $args0.Contains('hello'))
$stdin = [IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin'))
T 'stdin is the prompt as UTF-8 bytes' ([Convert]::ToBase64String($stdin) -eq [Convert]::ToBase64String($Utf8.GetBytes($prompt)))
T 'returns the child output' ($r.Out.Contains('**[[Test]]**') -and $r.ExitCode -eq 0 -and -not $r.TimedOut)

# The child asks for JSON; the parsed text is what callers see, the usage rides along.
T 'plain-text output (no JSON) still comes back as the text, no tokens' ($r.Out.Contains('**[[Test]]**') -and $null -eq $r.Tokens)
$env:FAKE_CLAUDE_JSON = '1'
$r = Invoke-Summarise $fake $prompt 60
T 'JSON output: Out is the result text only' ($r.Out -eq "- **[[Test]]**: answer`n")
T 'JSON output: tokens in/out/cache_read parsed' ($r.Tokens.In -eq 1234 -and $r.Tokens.Out -eq 56 -and $r.Tokens.CacheRead -eq 7890)
T 'JSON output: cache_creation_input_tokens parsed' ($r.Tokens.CacheCreate -eq 11)
$p = ConvertFrom-ClaudeJson ('[{"type":"system"},' + (ConvertTo-Json -Compress -InputObject @{ type = 'result'; result = 'arr'; usage = @{ input_tokens = 1; output_tokens = 2; cache_read_input_tokens = 3 } }) + ']')
T 'JSON array of events: the result event is used' ($p.Text -eq 'arr' -and $p.Tokens.In -eq 1)
$p = ConvertFrom-ClaudeJson "warning on stderr`n{`"type`":`"result`",`"result`":`"x`",`"usage`":{`"input_tokens`":5,`"output_tokens`":6,`"cache_read_input_tokens`":7}}"
T 'JSON with stray text around it: still parsed' ($p.Text -eq 'x' -and $p.Tokens.Out -eq 6)
T 'garbage is passed through untouched' ((ConvertFrom-ClaudeJson 'NOTHING').Text -eq 'NOTHING' -and $null -eq (ConvertFrom-ClaudeJson 'NOTHING').Tokens)
# The mail scripts share Invoke-Summarise with their own flags. Their output must pass untouched.
$embedded = 'Here is a summary. Config was {"result": "x", "usage": {"input_tokens": 1}} end.'
$p = ConvertFrom-ClaudeJson $embedded
T 'plain text holding a result-like object (no type=result) is not replaced by it' ($p.Text -eq $embedded -and $null -eq $p.Tokens)
$r = Invoke-Summarise $fake $prompt 60 '-p --output-format stream-json'
T 'other output format (stream-json): Out is the raw output, not parsed' ($r.Out.Contains('"type"') -and $r.Out.Contains('input_tokens') -and $null -eq $r.Tokens)
$r = Invoke-Summarise $fake $prompt 60 '-p'
T 'no --output-format flag: Out is the raw output, not parsed' ($r.Out.Contains('"type"') -and $null -eq $r.Tokens)
Remove-Item Env:\FAKE_CLAUDE_JSON

$env:FAKE_CLAUDE_EXIT = '3'
T 'propagates a non-zero exit' ((Invoke-Summarise $fake 'x' 60).ExitCode -eq 3)
Remove-Item Env:\FAKE_CLAUDE_EXIT

$env:FAKE_CLAUDE_SLEEP = '20'
$t0 = Get-Date
$r = Invoke-Summarise $fake 'x' 3
T 'times out and kills the child' ($r.TimedOut -and ((Get-Date) - $t0).TotalSeconds -lt 15)
Remove-Item Env:\FAKE_CLAUDE_SLEEP

Remove-Item Env:\ANTHROPIC_API_KEY, Env:\ANTHROPIC_AUTH_TOKEN, Env:\ANTHROPIC_BASE_URL, Env:\CLAUDE_CODE_USE_BEDROCK, Env:\CLAUDE_CODE_USE_VERTEX
Remove-Item -Recurse -Force $sb
Done
