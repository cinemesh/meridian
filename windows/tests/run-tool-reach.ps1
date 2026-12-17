# The tools the scheduled agent really has. Reads the launch flags from run-agent.ps1 itself,
# runs the real claude once with them (haiku, a one-word reply) from an empty folder under TEMP, and checks
# the session's init event: exactly Read, Write, Edit, Glob and Grep, so no Bash and no PowerShell.
# --allowedTools only pre-approves tools; --tools is what limits them. Not part of run-all: it calls a model.
#   powershell -NoProfile -ExecutionPolicy Bypass -File windows\tests\run-tool-reach.ps1
param([string]$Claude = 'claude')
$ErrorActionPreference = 'Continue'
$Win = Split-Path -Parent $PSScriptRoot
$want = 'Edit,Glob,Grep,Read,Write'
$src = [IO.File]::ReadAllText((Join-Path $Win 'scheduled\run-agent.ps1'))
$m = [regex]::Match($src, '& \$exe -p (.+?) --output-format json @extra')
if (-not $m.Success) { 'FAIL (setup) the agent launch line was not found in run-agent.ps1'; exit 1 }
$flags = @([regex]::Matches($m.Groups[1].Value, '"[^"]*"|\S+') | ForEach-Object { $_.Value.Trim('"') })
"launch flags: $($flags -join ' ')"
$dir = Join-Path $env:TEMP ('tool reach ' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $dir | Out-Null
Push-Location -LiteralPath $dir
try { $out = @('Reply with the single word ok.' | & $Claude -p @flags --output-format stream-json --verbose --model haiku 2>$null) }
finally { Pop-Location; Remove-Item -Recurse -Force -LiteralPath $dir -ErrorAction SilentlyContinue }
$init = $null
foreach ($line in $out) {
  try { $o = $line | ConvertFrom-Json } catch { continue }
  if ($o.type -eq 'system' -and $o.subtype -eq 'init') { $init = $o; break }
}
if (-not $init) { 'FAIL no init event in the output'; exit 1 }
$tools = @($init.tools | Sort-Object)
"init tools ($($tools.Count)): $($tools -join ', ')"
if (($tools -join ',') -eq $want) { 'PASS the agent has exactly Read, Write, Edit, Glob and Grep'; exit 0 }
"FAIL the agent has $(($tools | Where-Object { $want.Split(',') -notcontains $_ }) -join ', ') besides the five"
exit 1
