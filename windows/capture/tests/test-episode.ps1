# Episodes. Capture writes the whole session, redacted, into <vault>\Sources\Episodes\ with no
# model call and no truncation. That is all capture does; the extract is test-split.ps1's.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$vault = $env:MERIDIAN_MEM_VAULT_PATH
$eps = Join-Path $vault 'Sources\Episodes'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
[IO.File]::WriteAllText($answer, "- **[[Nightly]]**: runs at 03:30. (stated)", $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
$day = Get-Date -Format 'yyyy-MM-dd'
function Read-U([string]$p) { if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p, $Utf8) } else { '' } }
function Last-Run { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1]) }
function Line([string]$type, [string]$sid, [string]$content) {
  $c = ConvertTo-Json -Compress -InputObject $content
  '{"type":"' + $type + '","entrypoint":"cli","sessionId":"' + $sid + '","message":{"role":"' + $type + '","content":' + $c + '}}'
}
function ToolLine([string]$sid, [string]$name, $inputObj) {
  $i = ConvertTo-Json -Compress -InputObject $inputObj
  '{"type":"assistant","entrypoint":"cli","sessionId":"' + $sid + '","message":{"role":"assistant","content":[{"type":"text","text":"running it"},{"type":"tool_use","id":"x","name":"' + $name + '","input":' + $i + '}]}}'
}

# ---- the span: inbox text unchanged, episode text complete --------------------------------------
$lines = [IO.File]::ReadAllLines((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)
$span = ConvertTo-Span $lines
$expect = "USER: we decided the nightly runs at 03:30`n`nASSISTANT: Noted: nightly at 03:30.`n`nUSER: part XQ-0042-ZZ costs 56.97, caf$([char]0xE9) $([char]0x77E5)$([char]0x8B58)`n`nUSER: ok ship it`n`n"
T 'inbox text is byte-identical to before (no tool lines in it)' ($span.Text -ceq $expect)
T 'episode text keeps the turns' ($span.EpisodeText.Contains('USER: we decided the nightly runs at 03:30') -and $span.EpisodeText.Contains('ASSISTANT: Noted: nightly at 03:30.'))
T 'episode text has the tool call as one line' ($span.EpisodeText.Contains('TOOL: Bash: TOOLUSE SHOULD NOT APPEAR'))
foreach ($no in 'TOOL OUTPUT SHOULD NOT APPEAR', 'THINKING SHOULD NOT APPEAR', 'META SHOULD NOT APPEAR', 'REMINDER SHOULD NOT APPEAR', 'SIDECHAIN SHOULD NOT APPEAR') {
  T "episode text leaves out: $no" (-not $span.EpisodeText.Contains($no))
}
$long = ToolLine 's1' 'Bash' @{ command = ('echo ' + ('x' * 500)) }
$ls = ConvertTo-Span @($long)
$tl = @($ls.EpisodeText -split "`n" | Where-Object { $_.StartsWith('TOOL: ') })
T 'a tool line is at most 200 characters' ($tl.Count -eq 1 -and $tl[0].Length -le 200)
$ml = ConvertTo-Span @((ToolLine 's1' 'Bash' @{ command = "git status`ngit log -1" }))
T 'a multi-line command stays on one line' ($ml.EpisodeText.Contains('TOOL: Bash: git status git log -1'))
$rd = ConvertTo-Span @((ToolLine 's1' 'Read' @{ file_path = 'C:\Studio\x.txt'; limit = 5 }))
T 'a file tool shows its path' ($rd.EpisodeText.Contains('TOOL: Read: C:\Studio\x.txt'))
$ot = ConvertTo-Span @((ToolLine 's1' 'TodoWrite' @{ todos = @(@{ content = 'a' }) }))
T 'a tool with no known field shows its input as compact JSON' ($ot.EpisodeText.Contains('TOOL: TodoWrite: {"todos":'))

# Over 120,000 characters: the inbox text is still the last 120,000; the episode keeps the start.
$sid = 'eeeeeeee-1111-2222-3333-444444444444'
$big = @((Line 'user' $sid 'START-MARKER the very first words'))
foreach ($i in 1..60) { $big += Line 'user' $sid ("turn $i " + ('y' * 4000)) }
$big += Line 'user' $sid 'END-MARKER the last words'
$bs = ConvertTo-Span $big
T 'inbox text still capped at the last 120,000 characters' ($bs.Text.Length -eq 120000 -and -not $bs.Text.Contains('START-MARKER'))
T 'episode text is not truncated (keeps the start and the end)' ($bs.EpisodeText.Contains('START-MARKER') -and $bs.EpisodeText.Contains('END-MARKER') -and $bs.EpisodeText.Length -gt 240000)

# ---- one capture writes one episode -------------------------------------------------------------
$t = Join-Path $proj "$sid.jsonl"
$secretLines = @(
  (Line 'user' $sid 'please deploy, password=Hunter2! is the db one'),
  (ToolLine $sid 'Bash' @{ command = 'curl -H "Authorization: Bearer abcdef123456789xyz" https://x' }),
  (Line 'assistant' $sid 'done with sk-ant-api03-AbCdEfGhIjKlMnOpQrStUv in env')
)
[IO.File]::WriteAllText($t, ((@($big) + $secretLines) -join "`n") + "`n", $Utf8)
T 'capture is written' ((Invoke-Capture $t 'test') -eq 'written')
$ef = Join-Path $eps "$day-eeeeeeee.md"
T 'episode file Sources\Episodes\<day>-<session8>.md' (Test-Path -LiteralPath $ef)
$et = Read-U $ef
foreach ($k in 'type: episode', 'source: brain-capture', "date: $day", "session: `"$sid`"", 'ai-first: true', '## For future agent') {
  T "episode frontmatter/preamble has $k" ($et.Contains($k))
}
$epPre = [regex]::Match($et, '(?s)## For future agent.*?(?=\r?\n## Session )').Value
T 'episode preamble names no internal plan id (it lands in every vault)' ($epPre.Length -gt 0 -and $epPre -cnotmatch '\b[A-Z]\d+\b')
T 'episode is the whole session (start, end, size)' ($et.Contains('START-MARKER') -and $et.Contains('END-MARKER') -and $et.Length -gt 240000)
T 'episode section heading carries the byte range' ($et -match '## Session \d{4}-\d{2}-\d{2} \d{2}:\d{2} \(transcript bytes 0-\d+\)')
foreach ($s in 'Hunter2', 'abcdef123456789xyz', 'AbCdEfGhIjKlMnOpQrStUv') { T "episode redacts $s" (-not $et.Contains($s)) }
T 'episode keeps the redaction marker and the command around it' ($et.Contains('[REDACTED]') -and $et.Contains('TOOL: Bash: curl -H'))
$eb = [IO.File]::ReadAllBytes($ef)
T 'no BOM, LF only' (-not ($eb[0] -eq 0xEF -and $eb[1] -eq 0xBB) -and -not $et.Contains("`r"))
T 'capture makes no model call' (-not (Test-Path -LiteralPath (Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt')))
T 'run log records the episode' ((Last-Run).episode -eq 'written')

# Resumed: only the new bytes, as a second section; nothing doubled.
[IO.File]::AppendAllText($t, ((1..3 | ForEach-Object { Line 'user' $sid "resumed $_" }) -join "`n") + "`n", $Utf8)
T 'resumed capture is written' ((Invoke-Capture $t 'test') -eq 'written')
$et2 = Read-U $ef
T 'resumed: second section appended' (([regex]::Matches($et2, '(?m)^## Session ')).Count -eq 2 -and $et2.Contains('resumed 3'))
T 'resumed: the first span is not repeated' (([regex]::Matches($et2, 'START-MARKER')).Count -eq 1)

# A failing extract: the episode is written once; the extract's retry does not write it again.
$s3 = '99999999-1111-2222-3333-444444444444'
$t3 = Join-Path $proj "$s3.jsonl"
[IO.File]::WriteAllText($t3, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', $s3), $Utf8)
T 'failed extract: capture written' ((Invoke-Capture $t3 'test') -eq 'written')
$env:FAKE_CLAUDE_EXIT = '3'
T 'failed extract: failed:exit-3' ((Invoke-Extract $t3 'test') -eq 'failed:exit-3')
# Claude Code signed out: the call fails with its sign-in message, and the outcome says so instead of exit-1.
$env:FAKE_CLAUDE_EXIT = '1'
$keepOut = $env:FAKE_CLAUDE_OUT
$env:FAKE_CLAUDE_OUT = Join-Path $sb 'signed-out.txt'; [IO.File]::WriteAllText($env:FAKE_CLAUDE_OUT, 'Not logged in - Please run /login', $Utf8)
T 'signed out: failed:not-signed-in' ((Invoke-Extract $t3 'test') -eq 'failed:not-signed-in')
$env:FAKE_CLAUDE_JSON = '1'
T 'signed out, JSON answer: failed:not-signed-in' ((Invoke-Extract $t3 'test') -eq 'failed:not-signed-in')
Remove-Item Env:\FAKE_CLAUDE_JSON
if ($keepOut) { $env:FAKE_CLAUDE_OUT = $keepOut } else { Remove-Item Env:\FAKE_CLAUDE_OUT }
Remove-Item Env:\FAKE_CLAUDE_EXIT
T 'failed extract: episode written' ((Read-U (Join-Path $eps "$day-99999999.md")).Contains('ok ship it'))
T 'retry after a failure: nothing new to capture' ((Invoke-Capture $t3 'test') -eq 'skipped:empty')
T 'retry after a failure: extracted' ((Invoke-Extract $t3 'test') -eq 'extracted')
T 'retry after a failure: episode not doubled' (([regex]::Matches((Read-U (Join-Path $eps "$day-99999999.md")), 'ok ship it')).Count -eq 1)
T 'retry: the model got the whole section again' ($Utf8.GetString([IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin'))).Contains('ok ship it'))

# Short spans (under 3 user turns): the episode is written as for any other.
$s4 = '44444444-1111-2222-3333-444444444444'
$t4 = Join-Path $proj "$s4.jsonl"
[IO.File]::WriteAllText($t4, (Line 'user' $s4 'just one short question') + "`n", $Utf8)
T 'short: written' ((Invoke-Capture $t4 'test') -eq 'written')
T 'short: episode written' ((Read-U (Join-Path $eps "$day-44444444.md")).Contains('just one short question'))

# Excluded sessions (the list lives outside git, in the capture home) get no episode.
$s5 = '55555555-1111-2222-3333-444444444444'
$t5 = Join-Path $proj "$s5.jsonl"
[IO.File]::WriteAllText($t5, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', $s5), $Utf8)
[IO.File]::WriteAllText((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'episode-exclude.txt'), "# private`n55555555`n", $Utf8)
T 'excluded: capture says skipped:excluded' ((Invoke-Capture $t5 'test') -eq 'skipped:excluded')
T 'excluded: no episode' (-not (Test-Path -LiteralPath (Join-Path $eps "$day-55555555.md")))
T 'excluded: run log says so' ((Last-Run).episode -eq 'skipped:excluded')

# Headless and Acme worker sessions: no episode, as no capture.
$t6 = Join-Path $proj 'bbbbbbbb-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-sdk.jsonl') $t6
T 'sdk-cli: skipped:entrypoint' ((Invoke-Capture $t6 'test') -eq 'skipped:entrypoint')
T 'sdk-cli: no episode' (-not (Test-Path -LiteralPath (Join-Path $eps "$day-bbbbbbbb.md")))

# A git vault whose .gitignore does not cover Episodes/: fail closed (never committed, never pushed).
# The guard asks git (check-ignore on a probe path), so it sees what git sees:
# ignore lines in any form, a parent repository, a negation, and a broken repository (fail closed).
$gv = Join-Path $sb 'git vault'
New-Item -ItemType Directory -Force -Path (Join-Path $gv 'Sources\inbox') | Out-Null
& git -C $gv init -q 2>$null
T 'guard: a git vault with no ignore line is not safe' (-not (Test-EpisodesIgnored $gv))
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "Logs/.claude-runs/`n", $Utf8)
T 'guard: an unrelated ignore line is not enough' (-not (Test-EpisodesIgnored $gv))
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "Logs/.claude-runs/`n/Sources/Episodes/`n", $Utf8)
T 'guard: the anchored /Sources/Episodes/ line makes it safe' (Test-EpisodesIgnored $gv)
# The old top-level /Episodes/ line no longer covers the episode folder.
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "/Episodes/`n", $Utf8)
T 'guard: only the legacy /Episodes/ line is not enough for Sources/Episodes' (-not (Test-EpisodesIgnored $gv))
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "# /Sources/Episodes/`n", $Utf8)
T 'guard: a commented-out line does not count' (-not (Test-EpisodesIgnored $gv))
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "/Sources/Episodes/*`n!/Sources/Episodes/*.md`n", $Utf8)
T 'guard: a negation that re-includes episode files makes it unsafe' (-not (Test-EpisodesIgnored $gv))
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "**/Sources/Episodes/**`n", $Utf8)
T 'guard: any pattern git honours counts, not only the four spellings' (Test-EpisodesIgnored $gv)
[IO.File]::WriteAllText((Join-Path $gv '.gitignore'), "Logs/`n", $Utf8)
New-Item -ItemType Directory -Force -Path (Join-Path $gv '.git\info') | Out-Null
[IO.File]::WriteAllText((Join-Path $gv '.git\info\exclude'), "/Sources/Episodes/`n", $Utf8)
T 'guard: .git/info/exclude counts too' (Test-EpisodesIgnored $gv)
Remove-Item -LiteralPath (Join-Path $gv '.git\info\exclude')
T 'guard: a vault with no .git needs no ignore line' (Test-EpisodesIgnored $vault)
# A vault folder inside a parent repository (no .git of its own): the parent's commit would take it.
$pr = Join-Path $sb 'parent repo'
$pv = Join-Path $pr 'notes\vault'
New-Item -ItemType Directory -Force -Path $pv | Out-Null
& git -C $pr init -q 2>$null
T 'guard: a vault inside a parent repo that does not ignore it is not safe' (-not (Test-EpisodesIgnored $pv))
[IO.File]::WriteAllText((Join-Path $pr '.gitignore'), "**/Sources/Episodes/`n", $Utf8)
T 'guard: the parent repo ignoring **/Sources/Episodes/ makes it safe' (Test-EpisodesIgnored $pv)
# A broken repository (an empty .git folder): git cannot answer, so fail closed.
$bv = Join-Path $sb 'broken vault'
New-Item -ItemType Directory -Force -Path (Join-Path $bv '.git') | Out-Null
[IO.File]::WriteAllText((Join-Path $bv '.gitignore'), "/Sources/Episodes/`n", $Utf8)
T 'guard: a .git that git cannot read fails closed' (-not (Test-EpisodesIgnored $bv))
Remove-Item -LiteralPath (Join-Path $gv '.gitignore')
$env:MERIDIAN_MEM_VAULT_PATH = $gv
$s7 = '77777777-1111-2222-3333-444444444444'
$t7 = Join-Path $proj "$s7.jsonl"
[IO.File]::WriteAllText($t7, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', $s7), $Utf8)
T 'unignored git vault: capture says skipped:not-ignored' ((Invoke-Capture $t7 'test') -eq 'skipped:not-ignored')
T 'unignored git vault: no Episodes folder at all' (-not (Test-Path -LiteralPath (Join-Path $gv 'Sources\Episodes')))
T 'unignored git vault: run log says why' ((Last-Run).episode -eq 'skipped:not-ignored')
$env:MERIDIAN_MEM_VAULT_PATH = $vault

# ---- Sections are dated by their turns, files found by session id ---------------------------------
function TLine([string]$type, [string]$sid, [string]$content, [string]$ts) {
  $c = ConvertTo-Json -Compress -InputObject $content
  '{"type":"' + $type + '","entrypoint":"cli","sessionId":"' + $sid + '","timestamp":"' + $ts + '","message":{"role":"' + $type + '","content":' + $c + '}}'
}
# (midday UTC: the same calendar day in any time zone from UTC-11 to UTC+11)
$e1 = 'e0e0e0e0-1111-2222-3333-444444444444'
$te1 = Join-Path $proj "$e1.jsonl"
$d1 = '2026-12-03'; $d2 = '2026-12-04'
[IO.File]::WriteAllText($te1, ((1..3 | ForEach-Object { TLine 'user' $e1 "day one turn $_" "${d1}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
$sp = ConvertTo-Span @([IO.File]::ReadAllLines($te1, $Utf8))
T 'the span reports its first turn''s time' ($sp.FirstTs -and $sp.FirstTs.ToString('yyyy-MM-dd') -eq $d1)
T 'a span with no timestamps has no first-turn time' ($null -eq (ConvertTo-Span @((Line 'user' 's9' 'x'))).FirstTs)
T 'capture, a day late, is written' ((Invoke-Capture $te1 'test') -eq 'written')
$f1 = Join-Path $eps "$d1-e0e0e0e0.md"
T 'a late capture names the file by the first turn''s day, not today''s' ((Test-Path -LiteralPath $f1) -and -not (Test-Path -LiteralPath (Join-Path $eps "$day-e0e0e0e0.md")))
$t1 = Read-U $f1
T 'a late capture dates the frontmatter by the turns' ($t1.Contains("date: $d1"))
T 'a late capture dates the section by the turns' ($t1 -match "(?m)^## Session $d1 \d{2}:\d{2} \(transcript bytes 0-\d+\)")
# the same session resumed the next day: one file, a second section dated by its own first turn
[IO.File]::AppendAllText($te1, ((1..3 | ForEach-Object { TLine 'user' $e1 "day two turn $_" "${d2}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
T 'the resumed capture is written' ((Invoke-Capture $te1 'test') -eq 'written')
T 'a two-day session is one file' (@(Get-ChildItem -LiteralPath $eps -Filter '*-e0e0e0e0.md').Count -eq 1)
$t1 = Read-U $f1
T 'a two-day session has two sections, dated d1 then d2' (([regex]::Matches($t1, '(?m)^## Session ')).Count -eq 2 -and $t1 -match "(?s)## Session $d1 .*## Session $d2 \d{2}:\d{2} " -and $t1.Contains('day two turn 3'))
T 'the frontmatter date stays the first day' (([regex]::Matches($t1, '(?m)^date: ')).Count -eq 1 -and $t1.Contains("date: $d1"))

# a file written by an older version is named by capture day: the resumed session appends to it
$e2 = 'e2e2e2e2-1111-2222-3333-444444444444'
$te2 = Join-Path $proj "$e2.jsonl"
[IO.File]::WriteAllText($te2, ((1..3 | ForEach-Object { TLine 'user' $e2 "old turn $_" "${d1}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
$old = Join-Path $eps '2026-11-30-e2e2e2e2.md'
[IO.File]::WriteAllText($old, "---`ntype: episode`ndate: 2026-11-30`nsession: `"$e2`"`n---`n`n## Session 2026-11-30 09:00 (transcript bytes 0-0)`n`nEARLIER`n", $Utf8)
T 'capture of a session with a capture-day-named file is written' ((Invoke-Capture $te2 'test') -eq 'written')
T 'it appends to that file, by id8' ((Read-U $old).Contains('old turn 3') -and (Read-U $old).Contains('EARLIER'))
T 'no second file for the session' (@(Get-ChildItem -LiteralPath $eps -Filter '*-e2e2e2e2.md').Count -eq 1)
T 'the appended section is dated by its turns' ((Read-U $old) -match "(?m)^## Session $d1 \d{2}:\d{2} ")

# two sessions sharing their first 8 characters get separate files (the id8 match must check the full id)
$e3 = 'e3e3e3e3-AAAA-2222-3333-444444444444'
$e4 = 'e3e3e3e3-BBBB-2222-3333-444444444444'
$te3 = Join-Path $proj "$e3.jsonl"
$te4 = Join-Path $proj "$e4.jsonl"
[IO.File]::WriteAllText($te3, ((1..3 | ForEach-Object { TLine 'user' $e3 "session A turn $_" "${d1}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
[IO.File]::WriteAllText($te4, ((1..3 | ForEach-Object { TLine 'user' $e4 "session B turn $_" "${d1}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
T 'session A is written' ((Invoke-Capture $te3 'test') -eq 'written')
T 'session B (same id8) is written' ((Invoke-Capture $te4 'test') -eq 'written')
$sh = @(Get-ChildItem -LiteralPath $eps -Filter '*-e3e3e3e3*.md')
T 'two sessions sharing an id8 get two files' ($sh.Count -eq 2)
T 'neither file holds the other session''s text' (@($sh | Where-Object { $c = Read-U $_.FullName; ($c.Contains('session A turn') -and $c.Contains('session B turn')) }).Count -eq 0)
T 'the second file is told apart from the first' (@($sh | Where-Object { (Read-U $_.FullName).Contains("session: `"$e4`"") }).Count -eq 1 -and @($sh | Where-Object { (Read-U $_.FullName).Contains("session: `"$e3`"") }).Count -eq 1)
[IO.File]::AppendAllText($te3, ((1..3 | ForEach-Object { TLine 'user' $e3 "session A more $_" "${d2}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
T 'A resumed is written' ((Invoke-Capture $te3 'test') -eq 'written')
$fa = @(Get-ChildItem -LiteralPath $eps -Filter '*-e3e3e3e3*.md' | ForEach-Object { Read-U $_.FullName } | Where-Object { $_.Contains("session: `"$e3`"") })
T 'a resumed session appends to its own file, not the look-alike' ($fa.Count -eq 1 -and $fa[0].Contains('session A more 3') -and -not $fa[0].Contains('session B'))

# -Day still overrides the date, for the benchmark path
$sd = Join-Path $sb 'day vault'
New-Item -ItemType Directory -Force -Path $sd | Out-Null
$sp3 = ConvertTo-Span @((TLine 'user' 'dayoverride-sid' 'late turn' "${d1}T12:00:00.000Z"))
$pf = Write-Episode $sd $sp3 'C:\x.jsonl' 0 10 $sp3.EpisodeText '2023-05-08' '2023-05-08 00:00'
T '-Day overrides the turns'' date in name, frontmatter and section' ((Split-Path -Leaf $pf) -eq '2023-05-08-dayoverr.md' -and (Read-U $pf).Contains('date: 2023-05-08') -and (Read-U $pf).Contains('## Session 2023-05-08 00:00 '))

# ---- file mode (the benchmark path) ------------------------------------------------------------
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$hv = Join-Path $sb 'bench vault'
New-Item -ItemType Directory -Force -Path $hv | Out-Null
$txt = Join-Path $sb 'conv-1.txt'
$bigText = "DATE: 8 May, 2023`nCaroline: FIRST-LINE-MARKER hello`n" + ((1..40 | ForEach-Object { "Melanie: line $_ " + ('z' * 4000) }) -join "`n") + "`nCaroline: token=abc123secret LAST-LINE-MARKER`n"
[IO.File]::WriteAllText($txt, $bigText, $Utf8)
$callsFile = Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt'
$callsBefore = if (Test-Path -LiteralPath $callsFile) { @(Get-Content $callsFile).Count } else { 0 }
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -TranscriptFile $txt -Vault $hv -Date '2023-05-08' -SessionId 'conv1s1'
$code = $LASTEXITCODE
$fe = Join-Path $hv 'Sources\Episodes\2023-05-08-conv1s1.md'
T 'file mode: exit 0, last line still the outcome' ($code -eq 0 -and (@($out)[-1] -match '^written '))
T 'file mode: an episode line is printed' ((@($out) -join "`n") -match '(?m)^episode=written ')
$fet = Read-U $fe
T 'file mode: episode with the given date' ($fet.Contains('date: 2023-05-08') -and $fet.Contains('session: "conv1s1"'))
T 'file mode: episode is the whole text (no 120k cut)' ($fet.Contains('FIRST-LINE-MARKER') -and $fet.Contains('LAST-LINE-MARKER'))
T 'file mode: episode redacted' (-not $fet.Contains('abc123secret'))
T 'file mode: no model call (the extract step is -ExtractEpisode)' (-not (Test-Path -LiteralPath (Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt')) -or $callsBefore -eq @(Get-Content (Join-Path $env:FAKE_CLAUDE_LOG 'calls.txt')).Count)
T 'file mode: capture home untouched' (-not (Test-Path -LiteralPath (Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'ledger\conv1s1.json')))

if (-not $env:KEEP_SB) { Remove-Item -Recurse -Force $sb } else { "sandbox: $sb" }
Done
