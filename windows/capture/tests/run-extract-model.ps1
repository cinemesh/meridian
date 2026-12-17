# Model run: Invoke-Extract on the three synthetic fixtures in fixtures\extract\ with the real claude
# (about 3 x 15k Sonnet tokens on the subscription). Not part of run-all: it calls a model. Run it by hand
# after a change to prompt.md or to what Invoke-Extract sends:
#   powershell -NoProfile -ExecutionPolicy Bypass -File windows\capture\tests\run-extract-model.ps1
# -Fixture 1|2|3  runs one fixture.
# -Claude <exe>   uses that program instead of the real claude (test-extract-prompt.ps1 passes the stand-in).
#
# What it asks of each answer (extract-checks.ps1): every bullet has exactly one from: ^t<first>-^t<last> inside
# the section it came from, answers: and atoms:, and no task: other than agent; every waiting: and done: line
# parses with the waiting parser (agent_next.py). Fixture 2 must give a waiting: with a requested: and one with
# reason: blocked; fixture 3 must give a done:.
# It works in a scratch vault and capture home under $env:TEMP and never reads or writes the real ones; the
# profile is left alone, because the real claude needs its sign-in.
param([string]$Fixture = '', [string]$Claude = '')
$ErrorActionPreference = 'Continue'
$CaptureDir = Split-Path -Parent $PSScriptRoot
$Fixtures = Join-Path $PSScriptRoot 'fixtures\extract'
$script:fail = 0
function T($name, $cond) { if ($cond) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }

$sb = Join-Path $env:TEMP ('extract model ' + [guid]::NewGuid().ToString('N').Substring(0, 8))
$env:MERIDIAN_MEM_CAPTURE_HOME = Join-Path $sb 'home'
$env:MERIDIAN_MEM_CAPTURE_PROJECTS = Join-Path $sb 'projects'
$env:MERIDIAN_MEM_VAULT_PATH = Join-Path $sb 'vault'
$env:MERIDIAN_MEM_CAPTURE_SPAWN_LOG = Join-Path $sb 'spawn.log'
$env:MERIDIAN_MEM_PASS_SPAWN_LOG = Join-Path $sb 'pass-spawn.log'
Remove-Item Env:\ACME_JOB_ID -ErrorAction SilentlyContinue
foreach ($n in 'MERIDIAN_MEM_CAPTURE_HOME', 'MERIDIAN_MEM_CAPTURE_PROJECTS', 'MERIDIAN_MEM_VAULT_PATH') {
  $v = [IO.Path]::GetFullPath([Environment]::GetEnvironmentVariable($n))
  if (-not $v.StartsWith([IO.Path]::GetFullPath($env:TEMP), [StringComparison]::OrdinalIgnoreCase)) { "FAIL (preflight) $n is outside TEMP"; exit 1 }
}
if ($Claude) { $env:MERIDIAN_MEM_CAPTURE_CLAUDE = $Claude } else { Remove-Item Env:\MERIDIAN_MEM_CAPTURE_CLAUDE -ErrorAction SilentlyContinue }
$real = -not $Claude
New-Item -ItemType Directory -Force -Path (Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\inbox'), (Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj') | Out-Null

. (Join-Path $CaptureDir 'brain-capture.ps1') -Lib
. (Join-Path $PSScriptRoot 'extract-checks.ps1')
if ($real -and -not (Find-Claude)) { 'FAIL claude was not found'; exit 1 }

# file, what the answer must hold beyond the common checks
$cases = @(
  @{ N = '1'; File = '1-decisions.md'; Needs = @() },
  @{ N = '2'; File = '2-waiting.md'; Needs = @('waiting-requested', 'waiting-blocked') },
  @{ N = '3'; File = '3-done-two-sections.md'; Needs = @('done') }
)
$tokens = 0
foreach ($c in $cases) {
  if ($Fixture -and $Fixture -ne $c.N) { continue }
  "== fixture $($c.N): $($c.File)"
  $text = [IO.File]::ReadAllText((Join-Path $Fixtures $c.File), $Utf8)
  $sid = [regex]::Match($text, '(?m)^session: "([^"]+)"').Groups[1].Value
  $day = [regex]::Match($text, '(?m)^date: (\S+)').Groups[1].Value
  $secs = @(Get-EpisodeSections $text)
  $last = $secs[$secs.Count - 1]
  $ep = Join-Path $env:MERIDIAN_MEM_VAULT_PATH "Sources\Episodes\$day-$($sid.Substring(0, 8)).md"
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $ep) | Out-Null
  Write-Text $ep $text
  $tp = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS "C--proj\$sid.jsonl"
  Write-Text $tp ('{"type":"user","entrypoint":"cli","sessionId":"' + $sid + '","timestamp":"' + $day + 'T12:00:00.000Z","message":{"role":"user","content":"x"}}' + "`n")
  # The ledger as capture leaves it: the Episode written to its end, the sections before the last one extracted.
  Set-Ledger $sid $last.End $last.Start
  $out = Invoke-Extract $tp 'model-run'
  T "fixture $($c.N): Invoke-Extract returns extracted" ($out -eq 'extracted')
  $xf = Join-Path $env:MERIDIAN_MEM_VAULT_PATH "Sources\inbox\extract-$day-$($sid.Substring(0, 8))-s$($last.N)-p1.md"
  if (-not (Test-Path -LiteralPath $xf)) { T "fixture $($c.N): the extract file extract-<ep>-s$($last.N)-p1.md exists" $false; continue }
  $body = Get-ExtractBody ([IO.File]::ReadAllText($xf, $Utf8))
  $ids = @(Get-AnchorIds $last.Body)
  $problems = @(Test-ExtractBody $body $ids[0] $ids[$ids.Count - 1])
  foreach ($p in $problems) { "FAIL fixture $($c.N): $p"; $script:fail++ }
  T "fixture $($c.N): every bullet has an in-section from: range, answers: and atoms:" (-not $problems.Count)
  $wp = @(Test-WaitingParse $xf)
  foreach ($p in $wp) { "FAIL fixture $($c.N): $p"; $script:fail++ }
  T "fixture $($c.N): every waiting: and done: line parses with the waiting parser" (-not $wp.Count)
  $e = @(Get-WaitingEntries $xf)
  foreach ($w in @($e | Where-Object { $_.kind -eq 'waiting' })) {
    T "fixture $($c.N): waiting '$($w.text)' carries requested: or reason: blocked" ([bool]($w.requested -or $w.reason))
  }
  if ($c.Needs -contains 'waiting-requested') { T "fixture $($c.N): a waiting: with requested: (the user said park it)" (@($e | Where-Object { $_.kind -eq 'waiting' -and $_.requested }).Count -ge 1) }
  if ($c.Needs -contains 'waiting-blocked') { T "fixture $($c.N): a waiting: with reason: blocked (the certificate purchase)" (@($e | Where-Object { $_.kind -eq 'waiting' -and $_.reason -eq 'blocked' }).Count -ge 1) }
  if ($c.Needs -contains 'done') { T "fixture $($c.N): a done: line (the cover template arrived)" (@($e | Where-Object { $_.kind -eq 'done' }).Count -ge 1) }
  if ($c.N -eq '1') { T "fixture $($c.N): no waiting: (nothing there waits on the user)" (@($e | Where-Object { $_.kind -eq 'waiting' }).Count -eq 0) }
  "bullets: $(@(Get-ExtractBullets $body).Count); waiting: $(@($e | Where-Object kind -eq 'waiting').Count); done: $(@($e | Where-Object kind -eq 'done').Count)"
}
# Tokens of the whole run, from the run log (the real claude reports them; the stand-in does not).
$rl = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
if (Test-Path -LiteralPath $rl) {
  foreach ($l in [IO.File]::ReadAllLines($rl, $Utf8)) {
    $r = ConvertFrom-Json -InputObject $l
    if ($r.step -eq 'extract' -and $null -ne $r.tokens_in) { $tokens += [long]$r.tokens_in + [long]$r.tokens_out + [long]$r.cache_read + [long]$r.cache_creation_input_tokens }
  }
  if ($tokens) { "tokens (in + out + cache): $tokens" }
}
if ($script:fail) { "FAILED: $script:fail (scratch kept: $sb)"; exit 1 }
Remove-Item -Recurse -Force $sb -ErrorAction SilentlyContinue
'PASS all fixtures'
exit 0
