# Turn anchors. Every turn of an Episode ends with a block id on its own line, ^t1, ^t2, ...,
# numbered across the file and continued on append (next-day appends and files written by an older
# capture included). The per-section byte range stays in the section heading.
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
function Read-U([string]$p) { if (Test-Path -LiteralPath $p) { [IO.File]::ReadAllText($p, $Utf8) } else { '' } }
function TLine([string]$type, [string]$sid, [string]$content, [string]$ts) {
  $c = ConvertTo-Json -Compress -InputObject $content
  '{"type":"' + $type + '","entrypoint":"cli","sessionId":"' + $sid + '","timestamp":"' + $ts + '","message":{"role":"' + $type + '","content":' + $c + '}}'
}
function ToolOnly([string]$sid, [string]$name, $inputObj, [string]$ts) {
  $i = ConvertTo-Json -Compress -InputObject $inputObj
  '{"type":"assistant","entrypoint":"cli","sessionId":"' + $sid + '","timestamp":"' + $ts + '","message":{"role":"assistant","content":[{"type":"tool_use","id":"x","name":"' + $name + '","input":' + $i + '}]}}'
}
# The anchor lines of an Episode, in file order: the numbers.
function Last-Run { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1]) }
# The Episode state of one capture (a session with under 3 user turns writes its Episode but not an inbox file).
function Cap([string]$Path) { Invoke-Capture $Path 'test' | Out-Null; (Last-Run).episode }
function Get-Anchors([string]$Text) { @([regex]::Matches($Text, '(?m)^\^t([0-9]+)[ \t]*\r?$') | ForEach-Object { [int]$_.Groups[1].Value }) }
# What Obsidian does with [[<file>#^tN]]: finds a line holding only ^tN, preceded by a blank line and a block.
# Returns the text of the block the id is attached to, or $null when the link would not resolve.
function Resolve-Anchor([string]$Text, [int]$N) {
  $ls = $Text -split "`n"
  $hits = @(0..($ls.Count - 1) | Where-Object { $ls[$_] -ceq "^t$N" })
  if ($hits.Count -ne 1) { return $null }
  $i = $hits[0]
  if ($i -lt 2 -or $ls[$i - 1] -ne '' -or $ls[$i - 2] -eq '') { return $null }
  $j = $i - 2; $blk = @()
  while ($j -ge 0 -and $ls[$j] -ne '') { $blk = @($ls[$j]) + $blk; $j-- }
  $blk -join "`n"
}
$d1 = '2026-12-03'; $d2 = '2026-12-04'

# ---- the span names its turns -----------------------------------------------------------------------
$sidA = 'a1a1a1a1-1111-2222-3333-444444444444'
$asst = ('{"type":"assistant","entrypoint":"cli","sessionId":"' + $sidA + '","timestamp":"' + $d1 + 'T12:02:00.000Z","message":{"role":"assistant","content":[{"type":"text","text":"an answer"},{"type":"tool_use","id":"x","name":"Bash","input":{"command":"ls -la"}},{"type":"tool_use","id":"y","name":"Read","input":{"file_path":"C:\\x.txt"}}]}}')
$lines = @(
  (TLine 'user' $sidA 'first question' "${d1}T12:01:00.000Z"),
  $asst,
  (ToolOnly $sidA 'Grep' @{ pattern = 'needle' } "${d1}T12:03:00.000Z"),
  (TLine 'assistant' $sidA '' "${d1}T12:03:30.000Z"),
  (TLine 'user' $sidA 'second question' "${d1}T12:04:00.000Z")
)
$sp = ConvertTo-Span $lines
$turns = @($sp.EpisodeTurns)
T 'span: one turn per kept entry (an empty entry is none)' ($turns.Count -eq 4)
T 'span: a user turn' ($turns[0] -ceq 'USER: first question')
T 'span: an assistant turn keeps its text and its tool lines together' ($turns[1] -ceq "ASSISTANT: an answer`n`nTOOL: Bash: ls -la`n`nTOOL: Read: C:\x.txt")
T 'span: a tool-only entry is a turn' ($turns[2] -ceq 'TOOL: Grep: needle')
T 'span: EpisodeText is the same turns, unchanged' ($sp.EpisodeText -ceq (($turns -join "`n`n") + "`n`n"))

# ---- one capture: ^t1... on their own lines -----------------------------------------------------------
$t1 = Join-Path $proj "$sidA.jsonl"
[IO.File]::WriteAllText($t1, ($lines -join "`n") + "`n", $Utf8)
T 'capture is written' ((Cap $t1) -eq 'written')
$f1 = Join-Path $eps "$d1-a1a1a1a1.md"
$e = Read-U $f1
T 'first capture numbers its turns ^t1..^t4' ((Get-Anchors $e) -join ',' -ceq '1,2,3,4')
T 'anchor resolves to the turn it ends (^t1)' ((Resolve-Anchor $e 1) -ceq 'USER: first question')
T 'anchor resolves to the turn it ends (^t4)' ((Resolve-Anchor $e 4) -ceq 'USER: second question')
T 'a turn with tool lines: the id follows its last block' ((Resolve-Anchor $e 2) -ceq 'TOOL: Read: C:\x.txt')
T 'the section heading keeps the byte range' ($e -match "(?m)^## Session $d1 \d{2}:\d{2} \(transcript bytes 0-\d+\)$")
T 'the preamble says how to cite a turn' ($e -match '(?s)## For future agent.*\^tN')
T 'no BOM, LF only' (-not $e.Contains("`r") -and [IO.File]::ReadAllBytes($f1)[0] -ne 0xEF)

# ---- append the same day: continues, no gap or repeat -------------------------------------------------
[IO.File]::AppendAllText($t1, ((TLine 'user' $sidA 'third question' "${d1}T13:01:00.000Z"), (TLine 'assistant' $sidA 'third answer' "${d1}T13:02:00.000Z") -join "`n") + "`n", $Utf8)
T 'second capture is written' ((Cap $t1) -eq 'written')
$e = Read-U $f1
T 'an append continues at ^t5, no gap or repeat' ((Get-Anchors $e) -join ',' -ceq '1,2,3,4,5,6')
T 'an append: ^t5 is the new first turn' ((Resolve-Anchor $e 5) -ceq 'USER: third question')
T 'an append: two sections, each with its byte range' (([regex]::Matches($e, '(?m)^## Session .* \(transcript bytes \d+-\d+\)$')).Count -eq 2)
T 'an append leaves the earlier turns as they were' ((Resolve-Anchor $e 1) -ceq 'USER: first question' -and (Resolve-Anchor $e 2) -ceq 'TOOL: Read: C:\x.txt')

# ---- append the next day: one file, still continuous ----------------------------------------------
[IO.File]::AppendAllText($t1, ((TLine 'user' $sidA 'next day question' "${d2}T12:01:00.000Z"), (TLine 'assistant' $sidA 'next day answer' "${d2}T12:02:00.000Z") -join "`n") + "`n", $Utf8)
T 'next-day capture is written' ((Cap $t1) -eq 'written')
$e = Read-U $f1
T 'a next-day append is the same file' (@(Get-ChildItem -LiteralPath $eps -Filter '*-a1a1a1a1*.md').Count -eq 1)
T 'a next-day append has a section dated by its turns' ($e -match "(?m)^## Session $d2 \d{2}:\d{2} \(transcript bytes")
T 'anchors continue across the next day: ^t1..^t8' ((Get-Anchors $e) -join ',' -ceq '1,2,3,4,5,6,7,8')
T 'the next-day turn is ^t7' ((Resolve-Anchor $e 7) -ceq 'USER: next day question')

# ---- a file written before there were anchors has none: the append starts at ^t1 and stays unique ----------------
$sidO = 'b2b2b2b2-1111-2222-3333-444444444444'
$old = Join-Path $eps '2026-11-30-b2b2b2b2.md'
[IO.File]::WriteAllText($old, "---`ntype: episode`ndate: 2026-11-30`nsession: `"$sidO`"`n---`n`n## Session 2026-11-30 09:00 (transcript bytes 0-0)`n`nEARLIER`n", $Utf8)
$tO = Join-Path $proj "$sidO.jsonl"
[IO.File]::WriteAllText($tO, ((1..2 | ForEach-Object { TLine 'user' $sidO "old session turn $_" "${d1}T12:0$_`:00.000Z" }) -join "`n") + "`n", $Utf8)
T 'a file without anchors: capture is written' ((Cap $tO) -eq 'written')
$eo = Read-U $old
T 'a file without anchors keeps its old section and numbers new turns from ^t1' ($eo.Contains('EARLIER') -and (Get-Anchors $eo) -join ',' -ceq '1,2')

# ---- text that looks like an anchor cannot make a second one --------------------------------------------
$sidX = 'c3c3c3c3-1111-2222-3333-444444444444'
$tX = Join-Path $proj "$sidX.jsonl"
$xl = @(
  (TLine 'user' $sidX "see the note ^t9" "${d1}T12:01:00.000Z"),
  (TLine 'assistant' $sidX "reply`n^t99" "${d1}T12:02:00.000Z"),
  (TLine 'user' $sidX "^t5" "${d1}T12:03:00.000Z")
)
[IO.File]::WriteAllText($tX, ($xl -join "`n") + "`n", $Utf8)
T 'look-alike anchors: capture is written' ((Cap $tX) -eq 'written')
$ex = Read-U (Join-Path $eps "$d1-c3c3c3c3.md")
T 'a turn that ends with ^tN does not add an anchor' ((Get-Anchors $ex) -join ',' -ceq '1,2,3')
T 'the look-alike text is still there, defused' ($ex.Contains('see the note') -and $ex.Contains('t99') -and -not [regex]::IsMatch($ex, '(?m)(^|\s)\^t(9|99|5)\s*$'))
[IO.File]::AppendAllText($tX, (TLine 'user' $sidX 'after' "${d1}T12:04:00.000Z") + "`n", $Utf8)
T 'look-alike anchors: the append is written' ((Cap $tX) -eq 'written')
$ex = Read-U (Join-Path $eps "$d1-c3c3c3c3.md")
T 'the next number ignores look-alikes: ^t4' ((Get-Anchors $ex) -join ',' -ceq '1,2,3,4')

# ---- a multi-paragraph turn, a code block and a private block spanning turns --------------------------------
$sidM = 'd4d4d4d4-1111-2222-3333-444444444444'
$tM = Join-Path $proj "$sidM.jsonl"
$ml = @(
  (TLine 'user' $sidM "para one`n`npara two`n`n``````powershell`nGet-ChildItem`n``````" "${d1}T12:01:00.000Z"),
  (TLine 'assistant' $sidM "- item a`n- item b" "${d1}T12:02:00.000Z"),
  (TLine 'user' $sidM "before <private>SECRETWORD-ONE" "${d1}T12:03:00.000Z"),
  (TLine 'assistant' $sidM "SECRETWORD-TWO</private> after" "${d1}T12:04:00.000Z"),
  (TLine 'user' $sidM "last$([char]0xE000)turn" "${d1}T12:05:00.000Z")
)
[IO.File]::WriteAllText($tM, ($ml -join "`n") + "`n", $Utf8)
T 'multi-paragraph: capture is written' ((Cap $tM) -eq 'written')
$em = Read-U (Join-Path $eps "$d1-d4d4d4d4.md")
T 'a turn ending in a code block: its id resolves' ((Resolve-Anchor $em 1) -ceq "``````powershell`nGet-ChildItem`n``````")
T 'a turn ending in a list: its id follows the list' ((Resolve-Anchor $em 2) -ceq "ASSISTANT: - item a`n- item b")
T 'redaction still spans turns' (-not $em.Contains('SECRETWORD'))
T 'a private marker char in a turn is not a turn break' ($em.Contains('lastturn') -or $em.Contains('last turn'))
T 'every anchor of that file is unique and in order' ((Get-Anchors $em).Count -ge 3 -and ((Get-Anchors $em) -join ',') -ceq ((1..(Get-Anchors $em).Count) -join ','))

# ---- Write-Episode directly: the -Day override and the text-only call ----------------------------------------
$sd = Join-Path $sb 'day vault'
New-Item -ItemType Directory -Force -Path $sd | Out-Null
$sp3 = ConvertTo-Span @((TLine 'user' 'dayoverride-sid' 'late turn' "${d1}T12:00:00.000Z"), (TLine 'assistant' 'dayoverride-sid' 'late reply' "${d1}T12:01:00.000Z"))
$pf = Write-Episode $sd $sp3 'C:\x.jsonl' 0 10 $sp3.EpisodeTurns '2023-05-08' '2023-05-08 00:00'
T '-Day still overrides, and the turns are anchored' ((Split-Path -Leaf $pf) -eq '2023-05-08-dayoverr.md' -and (Read-U $pf).Contains('## Session 2023-05-08 00:00 ') -and (Get-Anchors (Read-U $pf)) -join ',' -ceq '1,2')
$pf2 = Write-Episode $sd $sp3 'C:\x.jsonl' 10 20 $sp3.EpisodeTurns '2023-05-08' '2023-05-09 00:00'
T '-Day append continues the numbers' ((Get-Anchors (Read-U $pf2)) -join ',' -ceq '1,2,3,4')
$sp4 = @{ SessionId = 'textonly-sid'; Cwd = ''; FirstTs = $null; EpFirstTs = $null }
$pf3 = Write-Episode $sd $sp4 'C:\y.txt' 0 10 "one paragraph`n`nsecond paragraph" '2023-05-08' '2023-05-08 00:00'
T 'a plain string is split into paragraph turns' ((Get-Anchors (Read-U $pf3)) -join ',' -ceq '1,2')

# ---- The preamble holds no live link -------------------------------------------------------------
$pre = [regex]::Match($e, '(?s)## For future agent.*?(?=\r?\n## Session )').Value
T 'the preamble shows the citation form' ($pre.Contains('[[Sources/Episodes/') -and $pre.Contains('#^tN]]'))
T 'the preamble holds no bare [[ (the example is inline code)' (-not ([regex]::Replace($pre, '`[^`]*`', '')).Contains('[['))
# uv's Python 3.13, the one CONTRIBUTING asks for: a bare python need not be on PATH.
$vh = & uv run --no-project --python 3.13 python -I (Join-Path (Split-Path -Parent (Split-Path -Parent $CaptureDir)) 'scripts\vault_health.py') --path $vault --json 2>$null
$vhj = $null; try { $vhj = ConvertFrom-Json -InputObject ($vh -join "`n") } catch { }
T 'vault_health ran and answered in JSON' ($null -ne $vhj)
T 'vault_health reports no Wanted Note for the new Episodes' ($null -ne $vhj -and -not (($vh -join "`n") -match '(?i)wanted_note[^}]*Episodes|Episodes[^}]*wanted_note|<this file>'))

# ---- A hand-edited file saved with CRLF does not repeat ids -----------------------------------------
$cv = Join-Path $sb 'crlf vault'
New-Item -ItemType Directory -Force -Path $cv | Out-Null
$spc = ConvertTo-Span @((TLine 'user' 'crlf-sid-1' 'one' "${d1}T12:00:00.000Z"), (TLine 'assistant' 'crlf-sid-1' 'two' "${d1}T12:01:00.000Z"))
$cf = Write-Episode $cv $spc 'C:\x.jsonl' 0 10 $spc.EpisodeTurns '2023-05-08' '2023-05-08 00:00'
[IO.File]::WriteAllText($cf, ((Read-U $cf) -replace "`n", "`r`n"), $Utf8)
T 'the CRLF file has ids 1,2' ((Get-Anchors (Read-U $cf)) -join ',' -ceq '1,2')
Write-Episode $cv $spc 'C:\x.jsonl' 10 20 $spc.EpisodeTurns '2023-05-08' '2023-05-09 00:00' | Out-Null
T 'an append to a CRLF file continues at ^t3 (ids 1,2,3,4, no repeat)' ((Get-Anchors (Read-U $cf)) -join ',' -ceq '1,2,3,4')

# ---- A non-ASCII digit cannot make the write throw -----------------------------------------------------
$sidU = 'f6f6f6f6-1111-2222-3333-444444444444'
$tU = Join-Path $proj "$sidU.jsonl"
$arabic = [string][char]0x0663
[IO.File]::WriteAllText($tU, ((TLine 'user' $sidU 'unicode one' "${d1}T12:01:00.000Z"), (TLine 'assistant' $sidU 'unicode two' "${d1}T12:02:00.000Z") -join "`n") + "`n", $Utf8)
T 'first capture is written' ((Cap $tU) -eq 'written')
$fu = Join-Path $eps "$d1-f6f6f6f6.md"
[IO.File]::AppendAllText($fu, "`n`n^t$arabic`n`n^t$arabic$arabic`n", $Utf8)
[IO.File]::AppendAllText($tU, ((TLine 'user' $sidU "late $([char]0x0664) ^t$arabic" "${d1}T13:01:00.000Z"), (TLine 'assistant' $sidU 'unicode three' "${d1}T13:02:00.000Z") -join "`n") + "`n", $Utf8)
T 'a hand-typed ^t + non-ASCII digit does not make the append fail' ((Cap $tU) -eq 'written')
T 'the ids continue from the ASCII ones' ((Get-Anchors (Read-U $fu)) -join ',' -ceq '1,2,3,4')

# ---- An unclosed fence in a turn does not hide later ids ------------------------------------------------
# Walks the file as Markdown does: a fence line opens a code block that only a matching fence line closes.
function Get-FenceHidden([string]$Text) {
  $open = $null; $hidden = @()
  foreach ($l in ($Text -split "`n")) {
    if ($open) {
      if ($l -match ('^ {0,3}' + [regex]::Escape($open.Substring(0, 1)) + '{' + $open.Length + ',}[ \t]*$')) { $open = $null }
      elseif ($l -match '^\^t[0-9]+$' -or $l -match '^## Session ') { $hidden += $l }
    } elseif ($l -match '^ {0,3}(`{3,}|~{3,})(.*)$' -and -not ($Matches[1][0] -eq '`' -and $Matches[2].Contains('`'))) { $open = $Matches[1] }
  }
  $hidden
}
$sidF = 'f7f7f7f7-1111-2222-3333-444444444444'
$tF = Join-Path $proj "$sidF.jsonl"
$fl = @(
  (TLine 'user' $sidF "start`n``````powershell`nx = 1" "${d1}T12:01:00.000Z"),
  (TLine 'assistant' $sidF "tilde`n~~~~`ny = 2" "${d1}T12:02:00.000Z"),
  (TLine 'user' $sidF 'a closed one' "${d1}T12:03:00.000Z"),
  (TLine 'assistant' $sidF "intro`n``````ps`nclosed`n``````" "${d1}T12:04:00.000Z"),
  (TLine 'user' $sidF 'last' "${d1}T12:05:00.000Z")
)
[IO.File]::WriteAllText($tF, ($fl -join "`n") + "`n", $Utf8)
T 'capture with unclosed fences is written' ((Cap $tF) -eq 'written')
$ef = Read-U (Join-Path $eps "$d1-f7f7f7f7.md")
T 'ids 1..5 are all there' ((Get-Anchors $ef) -join ',' -ceq '1,2,3,4,5')
T 'no id and no section heading sits inside a code block' ((Get-FenceHidden $ef).Count -eq 0)
T 'the unclosed turn keeps its text' ($ef.Contains('x = 1') -and $ef.Contains('y = 2'))
T 'a properly closed fence is left alone' ((Resolve-Anchor $ef 4) -ceq "ASSISTANT: intro`n``````ps`nclosed`n``````")
[IO.File]::AppendAllText($tF, (TLine 'user' $sidF 'after' "${d1}T12:06:00.000Z") + "`n", $Utf8)
T 'an append after unclosed fences is written, id 6 visible' ((Cap $tF) -eq 'written' -and (Get-Anchors (Read-U (Join-Path $eps "$d1-f7f7f7f7.md"))) -join ',' -ceq '1,2,3,4,5,6' -and (Get-FenceHidden (Read-U (Join-Path $eps "$d1-f7f7f7f7.md"))).Count -eq 0)

# ---- The hand-check page ----------------------------------------------------------------------------
$page = Read-U (Join-Path (Split-Path -Parent (Split-Path -Parent $CaptureDir)) 'tests\manual\anchors-check.md')
T 'the page keeps the check from calling the real claude (fake-claude)' ($page.Contains('MERIDIAN_MEM_CAPTURE_CLAUDE') -and $page.Contains('fake-claude'))
T 'the page checks the Episode adds no unresolved link' ($page.Contains('vault_health.py') -and $page -match '(?i)unresolved')
T 'the page states that ids are reused when the last turns are deleted' ($page -match '(?i)highest id')

# ---- file mode (the benchmark path) --------------------------------------------------------------------------
$script = Join-Path $CaptureDir 'brain-capture.ps1'
$hv = Join-Path $sb 'bench vault'
New-Item -ItemType Directory -Force -Path $hv | Out-Null
$txt = Join-Path $sb 'conv-1.txt'
[IO.File]::WriteAllText($txt, "DATE: 8 May, 2023`nCaroline: hello`nMelanie: hi there`nCaroline: bye`n", $Utf8)
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -TranscriptFile $txt -Vault $hv -Date '2023-05-08' -SessionId 'conv1s1'
$fe = Read-U (Join-Path $hv 'Sources\Episodes\2023-05-08-conv1s1.md')
T 'file mode: written' ((@($out)[-1] -match '^written '))
T 'file mode: one anchor per line of the plain text' ((Get-Anchors $fe) -join ',' -ceq '1,2,3,4')
T 'file mode: a speaker line is its own anchored block' ((Resolve-Anchor $fe 3) -ceq 'Melanie: hi there')

if (-not $env:KEEP_SB) { Remove-Item -Recurse -Force $sb } else { "sandbox: $sb" }
Done
