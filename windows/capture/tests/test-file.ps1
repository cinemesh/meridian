# File mode: -TranscriptFile -Vault -Date [-SessionId]. The harness path: the real redaction, prompt and
# claude child call, an inbox file with the given date, and no ledger, lock or run log anywhere.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
$item = "- **[[Melanie]]**: signed up for pottery. (stated)`n  answers: what did Melanie sign up for?`n  atoms: pottery"
[IO.File]::WriteAllText($answer, $item, $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
# The harness vault is NOT the sandbox vault from env: it must be the one named on the command line.
$hv = Join-Path $sb 'bench vault'
New-Item -ItemType Directory -Force -Path $hv | Out-Null
$envVault = $env:MERIDIAN_MEM_VAULT_PATH
function Run-File([string[]]$a) {
  $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script @a
  @{ Code = $LASTEXITCODE; Out = ($out -join "`n") }
}
function Tree([string]$p) { if (Test-Path -LiteralPath $p) { @(Get-ChildItem -LiteralPath $p -Recurse -Force).Count } else { -1 } }

# Plain text: a header line with the date, then speaker lines.
$txt = Join-Path $sb 'conv-26-session_3.txt'
[IO.File]::WriteAllText($txt, "DATE: 8 May, 2023`nCaroline: Hi Mel! I met a friend, her token=abc123secret is odd.`nMelanie: I signed up for pottery last week.`nCaroline: Nice, nightly runs are at 03:30.`n", $Utf8)
function Read-U([string]$p) { if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p, $Utf8) } else { '' } }
function Last([string]$out) { @($out -split "`n")[-1].Trim() }
function Stdin([int]$n) { $Utf8.GetString([IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG "stdin-$n.bin"))) }
function Calls { $f = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'; if (Test-Path -LiteralPath $f) { @([IO.File]::ReadAllLines($f)).Count } else { 0 } }

# (1) Capture: file mode writes only the Episode, as live capture does. No model call.
$r = Run-File @('-TranscriptFile', $txt, '-Vault', $hv, '-Date', '2023-05-08', '-SessionId', 'conv26s3')
$ep = Join-Path $hv 'Sources\Episodes\2023-05-08-conv26s3.md'
T 'capture: exit 0, the Episode is written' ($r.Code -eq 0 -and (Test-Path -LiteralPath $ep))
T 'capture: an episode line, then the outcome with the Episode path as the last line' ($r.Out -match '(?m)^episode=written ' -and (Last $r.Out) -ceq "written $ep")
T 'capture: no model call' ((Calls) -eq 0)
T 'capture: no inbox file' ((Tree (Join-Path $hv 'Sources\inbox')) -le 0)
$et = Read-U $ep
T 'capture: the Episode has the given date and session' ($et.Contains('date: 2023-05-08') -and $et.Contains('session: "conv26s3"'))
T 'capture: the Episode is redacted and anchored' (-not $et.Contains('abc123secret') -and $et -match '(?m)^\^t1$')
T 'capture: no ledger, lock or run log: capture home was never created' (-not (Test-Path -LiteralPath $env:MERIDIAN_MEM_CAPTURE_HOME))
T 'capture: sandbox vault (MERIDIAN_MEM_VAULT_PATH) untouched' ((Tree (Join-Path $envVault 'Sources\inbox')) -eq 0)

# (2) The extract step: -ExtractEpisode <Episode> -Vault <v>, as Invoke-Extract cuts and sends it.
$r = Run-File @('-ExtractEpisode', $ep, '-Vault', $hv)
$x = Join-Path $hv 'Sources\inbox\extract-2023-05-08-conv26s3-s1-p1.md'
T 'extract: exit 0, outcome extracted as the last line' ($r.Code -eq 0 -and (Last $r.Out) -ceq 'extracted')
T 'extract: one extract file, named as Invoke-Extract names it, and printed' ((Test-Path -LiteralPath $x) -and $r.Out -match ('(?m)^extract=' + [regex]::Escape($x) + '$'))
$xb = Read-U $x
T 'extract: frontmatter names the Episode, section, piece and turns' ($xb.Contains('type: extract') -and $xb.Contains('episode: "[[Sources/Episodes/2023-05-08-conv26s3]]"') -and $xb.Contains('section: 1') -and $xb.Contains('piece: 1') -and $xb.Contains('turns: "^t1-^t4"') -and $xb.Contains('date: 2023-05-08'))
T 'extract: model output written verbatim' ($xb.Contains($item))
$stdin = Stdin 1
T 'extract: the child got the real prompt and the anchored Episode text' ($stdin.Contains('durable knowledge') -and $stdin.Contains('<transcript>') -and $stdin.Contains("Melanie: I signed up for pottery last week.`n`n^t3"))
T 'extract: the session date reaches the model just before the header line' ($stdin.Contains("Session date: 2023-05-08. Resolve relative dates against it.`nEpisode 2023-05-08-conv26s3, section 1, piece 1 of 1, turns ^t1-^t4.`n<transcript>"))
T 'extract: redaction ran before the child' (-not $stdin.Contains('abc123secret'))
T 'extract: same child flags as the hook path' ((Get-Content (Join-Path $env:FAKE_CLAUDE_LOG 'args.txt') -Raw) -match '--no-session-persistence')
T 'extract: capture home still untouched' (-not (Test-Path -LiteralPath $env:MERIDIAN_MEM_CAPTURE_HOME))
T 'extract: a second run sends nothing again (the piece''s file is there)' ((Run-File @('-ExtractEpisode', $ep, '-Vault', $hv)).Code -eq 0 -and (Calls) -eq 1)

# (3) One turn over 100k characters is cut into pieces with no ^tN line in the first; each piece's
# header line still names its turns, so the model is never left to count.
Remove-Item -Recurse -Force $env:FAKE_CLAUDE_LOG
$long = Join-Path $sb 'long.txt'
[IO.File]::WriteAllText($long, ('word ' * 50000).Trim() + "`nCaroline: short after`n", $Utf8)
$r = Run-File @('-TranscriptFile', $long, '-Vault', $hv, '-Date', '2023-05-09', '-SessionId', 'longturn')
$epL = Join-Path $hv 'Sources\Episodes\2023-05-09-longturn.md'
$r = Run-File @('-ExtractEpisode', $epL, '-Vault', $hv)
# Pieces: the section heading (cut at its line end), two 100k cuts of turn 1, then its rest with both ids.
T 'long turn: exit 0, four pieces sent' ($r.Code -eq 0 -and (Calls) -eq 4)
foreach ($k in 2, 3) {
  $pk = Stdin $k
  T "long turn: piece $k holds no block id of its own" ($pk.Substring($pk.IndexOf('<transcript>')) -notmatch '(?m)^\^t[0-9]+')
  T "long turn: piece $k's header names its turn" ($pk.Contains("Episode 2023-05-09-longturn, section 1, piece $k of 4, turns ^t1-^t1."))
}
T 'long turn: the last piece''s header names both turns' ((Stdin 4).Contains('piece 4 of 4, turns ^t1-^t2.'))
T 'long turn: the prompt says to use the header''s turns when no id is in view' ((Stdin 2) -match 'line just above the transcript')
T 'long turn: four extract files' (@(Get-ChildItem -LiteralPath (Join-Path $hv 'Sources\inbox') -Filter 'extract-2023-05-09-longturn-s1-p*.md').Count -eq 4)

# (4) Claude Code jsonl, no -SessionId: the id comes from the file; each kept entry is one anchored turn.
Remove-Item -Recurse -Force $env:FAKE_CLAUDE_LOG
$jl = Join-Path $sb 'zzzzzzzz-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $jl
$r = Run-File @('-TranscriptFile', $jl, '-Vault', $hv, '-Date', '2024-01-02')
$epJ = @(Get-ChildItem -LiteralPath (Join-Path $hv 'Sources\Episodes') -Filter '2024-01-02-*.md')
T 'jsonl: the Episode is named by the session id from the file' ($r.Code -eq 0 -and $epJ.Count -eq 1)
$r = Run-File @('-ExtractEpisode', $epJ[0].FullName, '-Vault', $hv)
$stdin = Stdin 1
T 'jsonl: user and assistant turns kept, tool output and thinking dropped' ($stdin.Contains('USER: we decided the nightly runs at 03:30') -and $stdin.Contains('ASSISTANT: Noted') -and -not $stdin.Contains('TOOL OUTPUT SHOULD NOT APPEAR') -and -not $stdin.Contains('THINKING SHOULD NOT APPEAR'))
T 'jsonl: capture home still untouched' (-not (Test-Path -LiteralPath $env:MERIDIAN_MEM_CAPTURE_HOME))

# (5) NOTHING: no file, exit 0.
Remove-Item -Recurse -Force $env:FAKE_CLAUDE_LOG
Remove-Item Env:\FAKE_CLAUDE_OUT
$null = Run-File @('-TranscriptFile', $txt, '-Vault', $hv, '-Date', '2025-05-05', '-SessionId', 'nothing1')
$r = Run-File @('-ExtractEpisode', (Join-Path $hv 'Sources\Episodes\2025-05-05-nothing1.md'), '-Vault', $hv)
T 'NOTHING: exit 0, no file, outcome nothing' ($r.Code -eq 0 -and -not (Test-Path -LiteralPath (Join-Path $hv 'Sources\inbox\extract-2025-05-05-nothing1-s1-p1.md')) -and (Last $r.Out) -ceq 'nothing')
$env:FAKE_CLAUDE_OUT = $answer

# Failures are loud (non-zero), unlike the hook path.
$null = Run-File @('-TranscriptFile', $txt, '-Vault', $hv, '-Date', '2025-06-06', '-SessionId', 'fail1')
$env:FAKE_CLAUDE_EXIT = '3'
$r = Run-File @('-ExtractEpisode', (Join-Path $hv 'Sources\Episodes\2025-06-06-fail1.md'), '-Vault', $hv)
T 'child failure: non-zero exit and no file' ($r.Code -ne 0 -and (Last $r.Out) -like 'failed:exit-3*' -and -not (Test-Path -LiteralPath (Join-Path $hv 'Sources\inbox\extract-2025-06-06-fail1-s1-p1.md')))
Remove-Item Env:\FAKE_CLAUDE_EXIT
T 'extract: a missing Episode is refused' ((Run-File @('-ExtractEpisode', (Join-Path $hv 'Sources\Episodes\nope.md'), '-Vault', $hv)).Code -ne 0)
$stray = Join-Path $sb 'stray.md'
Copy-Item -LiteralPath $ep -Destination $stray
T 'extract: an Episode outside the vault''s Episodes folder is refused' ((Run-File @('-ExtractEpisode', $stray, '-Vault', $hv)).Out -match 'not-an-episode')
T 'bad date: refused' ((Run-File @('-TranscriptFile', $txt, '-Vault', $hv, '-Date', 'May 8')).Code -ne 0)
T 'impossible date 2023-13-45: refused' ((Run-File @('-TranscriptFile', $txt, '-Vault', $hv, '-Date', '2023-13-45')).Out -match 'bad-date')
T 'missing transcript: refused' ((Run-File @('-TranscriptFile', (Join-Path $sb 'nope.txt'), '-Vault', $hv, '-Date', '2023-05-08')).Code -ne 0)
T 'missing vault: refused, not created' ((Run-File @('-TranscriptFile', $txt, '-Vault', (Join-Path $sb 'novault'), '-Date', '2023-05-08')).Code -ne 0 -and -not (Test-Path (Join-Path $sb 'novault')))

# Protected vaults. The tests never name the real vault: MERIDIAN_MEM_PROTECTED_VAULTS names a scratch one (the set is
# derived from the env, the User-scope env and settings.json: test-protected-vaults.ps1), and every spelling of
# it must be refused.
$prot = Join-Path $sb 'protected vault'
New-Item -ItemType Directory -Force -Path (Join-Path $prot 'Logs') | Out-Null
$env:MERIDIAN_MEM_PROTECTED_VAULTS = $prot
# (This process only: the real known-folder profile, which names the real vault, is left out of these checks.)
function Get-KnownProfile { '' }
T 'MERIDIAN_MEM_PROTECTED_VAULTS names the scratch vault (string check, no I/O)' (@(Get-ProtectedRoots) -contains $prot)
T 'guard: the scratch root is root, a subfolder is inside' ((Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard (Join-Path $prot 'Logs')) -eq 'inside')
T 'guard: a provider path cannot be resolved (fails closed)' ((Get-VaultGuard "Microsoft.PowerShell.Core\FileSystem::$prot") -eq 'unresolved')
T 'guard: an unrelated vault is clear' ((Get-VaultGuard $hv) -eq 'clear')
$jn = Join-Path $sb 'jn to protected'
cmd /c mklink /J "$jn" "$prot" | Out-Null
$spell = [ordered]@{
  'root' = $prot; 'subfolder' = (Join-Path $prot 'Logs'); 'trailing slash, other case' = ($prot.ToUpper() + '/')
  'device \\?\' = ('\\?\' + $prot); 'device \\.\' = ('\\.\' + $prot)
  'junction' = $jn; 'junction subfolder' = (Join-Path $jn 'Logs')
  'provider path' = "Microsoft.PowerShell.Core\FileSystem::$prot"
}
if ($prot -match '^([A-Za-z]):\\(.*)$') { $spell['UNC admin share'] = "\\localhost\$($Matches[1])`$\$($Matches[2])" }
# A letter no drive uses (a disconnected mapped drive fails Test-Path but still holds its letter).
$used = @([IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.Substring(0, 1) }) + @(Get-PSDrive -PSProvider FileSystem | ForEach-Object { $_.Name })
$letter = [char[]]'QRSTUVW' | Where-Object { $used -notcontains [string]$_ } | Select-Object -Last 1
if ($letter) { & subst "${letter}:" "$prot" | Out-Null; if (Test-Path -LiteralPath "${letter}:\Logs") { $spell['subst drive'] = "${letter}:\" } else { 'SKIP subst drive: subst failed'; $letter = $null } }
try {
  $before = Tree $prot
  foreach ($k in $spell.Keys) {
    $r = Run-File @('-TranscriptFile', $txt, '-Vault', $spell[$k], '-Date', '2023-05-08', '-SessionId', 'prot1')
    T "protected vault, $k`: refused" ($r.Code -ne 0 -and $r.Out -match 'protected-vault')
  }
  $r = Run-File @('-ExtractEpisode', $ep, '-Vault', $prot)
  T 'protected vault: the extract step is refused too' ($r.Code -ne 0 -and $r.Out -match 'protected-vault')
  T 'protected vault: nothing written in it by any spelling' ((Tree $prot) -eq $before -and -not (Test-Path -LiteralPath (Join-Path $prot 'Sources\inbox')))
} finally {
  if ($letter) { & subst "${letter}:" /D | Out-Null }
  cmd /c rmdir "$jn" | Out-Null
}
$storm = "${prot}storm"
New-Item -ItemType Directory -Force -Path $storm | Out-Null
T 'a sibling whose name starts with the protected name is not refused' ((Run-File @('-TranscriptFile', $txt, '-Vault', $storm, '-Date', '2023-05-08', '-SessionId', 'storm1')).Out -match '(?m)^written ')
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS
# File mode reads no settings.json at all, so a stand-in profile (MERIDIAN_MEM_EXTRA_PROFILES) whose
# settings.json names a vault does not protect it here: the env list (the stand-in common.ps1 sets) is the whole set.
$kn = Join-Path $sb 'known profile'
$knv = Join-Path $sb 'known vault'
New-Item -ItemType Directory -Force -Path (Join-Path $kn '.claude'), (Join-Path $knv 'Logs') | Out-Null
[IO.File]::WriteAllText((Join-Path $kn '.claude\settings.json'), (ConvertTo-Json @{ env = @{ MERIDIAN_MEM_VAULT_PATH = $knv } }), $Utf8)
$env:MERIDIAN_MEM_EXTRA_PROFILES = $kn
$env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $sb 'listed elsewhere'
foreach ($k in 'root', 'subfolder') {
  $r = Run-File @('-TranscriptFile', $txt, '-Vault', $(if ($k -eq 'root') { $knv } else { Join-Path $knv 'Logs' }), '-Date', '2023-05-08', '-SessionId', 'known1')
  T "vault named only by the known-folder settings.json, $k`: not read, so not refused by it" ($r.Out -notmatch 'protected-vault' -and $r.Out -notmatch 'no-protected-list')
}
Remove-Item Env:\MERIDIAN_MEM_EXTRA_PROFILES
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS
T 'capture home still untouched after all of it' (-not (Test-Path -LiteralPath $env:MERIDIAN_MEM_CAPTURE_HOME))

Remove-Item -Recurse -Force $sb
Done
