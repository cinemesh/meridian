# Sessions in an excluded project are never captured. The setting is the user's:
# <capture home>\capture-exclude.txt (folders, globs, remote:<glob>), or a .nocapture file above the folder. It ships
# absent. Every path here is a sandbox path. tests/test_meridian_capture_exclude.py checks the rules on git layouts
# (worktrees, remotes) and that the recall hook gives the same answers.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$eps = Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\Episodes'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[Heron]]**: canary ring first. (stated)", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
$day = Get-Date -Format 'yyyy-MM-dd'
function Line([string]$type, [string]$sid, [string]$cwd, [string]$content) {
  $o = [ordered]@{ type = $type; entrypoint = 'cli'; sessionId = $sid; cwd = $cwd; message = [ordered]@{ role = $type; content = $content } }
  ConvertTo-Json -Compress -Depth 5 -InputObject $o
}
function New-Session([string]$sid, [string[]]$cwds) {
  $t = Join-Path $proj "$sid.jsonl"
  $ls = @()
  $i = 0
  foreach ($c in $cwds) { $i++; $ls += Line 'user' $sid $c "turn $i about the heron rollout"; $ls += Line 'assistant' $sid $c "noted $i" }
  [IO.File]::WriteAllText($t, ($ls -join "`n") + "`n", $Utf8)
  $t
}
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path -LiteralPath $f) { @([IO.File]::ReadAllLines($f)).Count } else { 0 } }

$work = Join-Path $sb 'work'
$priv = Join-Path $work 'privproj'
$open = Join-Path $work 'openproj'
$marked = Join-Path $sb 'marked\client'
New-Item -ItemType Directory -Force -Path (Join-Path $priv 'src'), $open, (Join-Path $marked 'deep'), (Join-Path $sb 'clients\acme-private') | Out-Null

# ---- the setting ------------------------------------------------------------------------------------------
T 'no setting: nothing is excluded' (-not (Test-CaptureExcluded $priv))
T 'no setting: no rules' (@(Get-CaptureRules).Count -eq 0)
New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null
[IO.File]::WriteAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'capture-exclude.txt'),
  "# never capture these`r`n$priv`r`n`r`n   $(($sb -replace '\\', '/'))/clients/*-private  `r`nremote:*/acme/private-*`r`n", $Utf8)
T 'rules: comments and blank lines skipped, lines trimmed' (@(Get-CaptureRules).Count -eq 3)
T 'a listed folder is excluded' (Test-CaptureExcluded $priv)
T 'a folder inside it is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
T 'case and slashes do not matter' (Test-CaptureExcluded (($priv -replace '\\', '/').ToUpperInvariant() + '/'))
T 'a glob matches' (Test-CaptureExcluded (Join-Path $sb 'clients\acme-private'))
T 'a sibling is not excluded' (-not (Test-CaptureExcluded $open))
T 'the parent is not excluded' (-not (Test-CaptureExcluded $work))
T 'a name that only starts the same is not excluded' (-not (Test-CaptureExcluded ($priv + '-old')))
[IO.File]::WriteAllText((Join-Path $sb 'marked\.nocapture'), '', $Utf8)
T 'a .nocapture file above the folder excludes it' (Test-CaptureExcluded (Join-Path $marked 'deep'))
T 'an empty cwd is not excluded' (-not (Test-CaptureExcluded ''))

# ---- the capture ------------------------------------------------------------------------------------------
$before = Calls
$sx = 'aaaa0000-1111-2222-3333-444444444444'
$tx = New-Session $sx @((Join-Path $priv 'src'), (Join-Path $priv 'src'), (Join-Path $priv 'src'))
T 'an excluded session is skipped' ((Invoke-Capture $tx 'test') -eq 'skipped:excluded-project')
T 'no episode for it' (-not (Test-Path -LiteralPath (Join-Path $eps "$day-aaaa0000.md")))
T 'no inbox capture for it' (-not @(Get-ChildItem -LiteralPath (Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\inbox') -Filter '*aaaa0000*' -ErrorAction SilentlyContinue).Count)
T 'the model is not called' ((Calls) -eq $before)
$led = Get-Ledger $sx
T 'its ledger moves past it (never retried)' ($led.offset -eq ([IO.FileInfo]$tx).Length -and $led.ep -eq $led.offset)
T 'the run log says why' ((ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1])).outcome -eq 'skipped:excluded-project')

$sm = 'bbbb0000-1111-2222-3333-444444444444'
$tm = New-Session $sm @((Join-Path $marked 'deep'), (Join-Path $marked 'deep'), (Join-Path $marked 'deep'))
T 'a session under a .nocapture folder is skipped' ((Invoke-Capture $tm 'test') -eq 'skipped:excluded-project')

$sc = 'cccc0000-1111-2222-3333-444444444444'
$tc = New-Session $sc @($open, $open, $priv)
T 'a session that moves into an excluded folder is skipped' ((Invoke-Capture $tc 'test') -eq 'skipped:excluded-project')

$so = 'dddd0000-1111-2222-3333-444444444444'
$to = New-Session $so @($open, $open, $open)
T 'an ordinary session is still captured' ((Invoke-Capture $to 'test') -eq 'written')
T 'and gets its episode' (Test-Path -LiteralPath (Join-Path $eps "$day-dddd0000.md"))

Remove-Item -Recurse -Force -LiteralPath $sb -ErrorAction SilentlyContinue
Done

# ---- Spellings people really produce ---------------------------------------------------
function Set-Rules([byte[]]$Bytes) { New-Item -ItemType Directory -Force -Path $env:MERIDIAN_MEM_CAPTURE_HOME | Out-Null; [IO.File]::WriteAllBytes((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'capture-exclude.txt'), $Bytes) }
$pp = $priv
$env:MERIDIAN_MEM_TEST_ROOT = $sb
$bom16 = [byte[]](0xFF, 0xFE)
Set-Rules ([Text.Encoding]::UTF8.GetBytes("`"$pp`"`r`n"))
T 'a double-quoted path (Copy as path) is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
Set-Rules ([Text.Encoding]::UTF8.GetBytes("'$pp'`n"))
T 'a single-quoted path is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
Set-Rules ($bom16 + [Text.Encoding]::Unicode.GetBytes("$pp`r`n"))
T 'a UTF-16 LE file (Out-File in PowerShell 5.1) is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
Set-Rules ([byte[]](0xFE, 0xFF) + [Text.Encoding]::BigEndianUnicode.GetBytes("$pp`r`n"))
T 'a UTF-16 BE file is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
Set-Rules ([Text.Encoding]::Unicode.GetBytes("$pp`r`n"))
T 'UTF-16 LE without a BOM is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
Set-Rules ([byte[]](0xEF, 0xBB, 0xBF) + [Text.Encoding]::UTF8.GetBytes("$pp`n"))
T 'a UTF-8 BOM file is excluded' (Test-CaptureExcluded (Join-Path $priv 'src'))
Set-Rules ([Text.Encoding]::UTF8.GetBytes("%MERIDIAN_MEM_TEST_ROOT%\work\privproj`n"))
T 'a %VAR% rule is expanded' (Test-CaptureExcluded (Join-Path $priv 'src'))
$env:USERPROFILE = $sb
Set-Rules ([Text.Encoding]::UTF8.GetBytes("~/work/privproj`n"))
T 'a ~ rule is expanded' (Test-CaptureExcluded (Join-Path $priv 'src'))
T 'the quoted spelling does not widen the match' (-not (Test-CaptureExcluded $work))

# an unusable rule is logged once to runs.jsonl; the lines that work still work
$runs = Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'
if (Test-Path -LiteralPath $runs) { Remove-Item -LiteralPath $runs -Force }
$script:WarnedRules = @{}
Set-Rules ([Text.Encoding]::UTF8.GetBytes("secret proj`n$pp`nremote:*/x/*`n*/acme-*`n"))
T 'a good rule still works beside a bad one' (Test-CaptureExcluded (Join-Path $priv 'src'))
[void](Test-CaptureExcluded (Join-Path $priv 'src'))
$log = if (Test-Path -LiteralPath $runs) { [IO.File]::ReadAllText($runs, $Utf8) } else { '' }
T 'a rule that is neither a rooted path nor remote: is logged' ($log -match 'exclude rule' -and $log -match 'secret proj')
T 'it is logged once' (([regex]::Matches($log, 'secret proj')).Count -eq 1)
T 'a glob and a remote rule are not warned about' ($log -notmatch 'acme-' -and $log -notmatch '/x/')
