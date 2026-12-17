. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$proj = Join-Path $env:MERIDIAN_MEM_CAPTURE_PROJECTS 'C--proj'
$inbox = Join-Path $env:MERIDIAN_MEM_VAULT_PATH 'Sources\inbox'
$env:MERIDIAN_MEM_CAPTURE_CLAUDE = Join-Path $PSScriptRoot 'fake-claude.cmd'
$env:FAKE_CLAUDE_LOG = Join-Path $sb 'fakelog'
$answer = Join-Path $sb 'answer.txt'
$item = "- **[[Nightly]]**: runs at 03:30 caf$([char]0xE9). (stated)`n  answers: when does the nightly run?`n  atoms: 03:30"
[IO.File]::WriteAllText($answer, $item, $Utf8)
$env:FAKE_CLAUDE_OUT = $answer
$day = Get-Date -Format 'yyyy-MM-dd'
function Last-Run { ConvertFrom-Json -InputObject ([IO.File]::ReadAllLines((Join-Path $env:MERIDIAN_MEM_CAPTURE_HOME 'runs.jsonl'), $Utf8)[-1]) }
# A session that ended is its Episode (Invoke-Capture, no model), then its extract (Invoke-Extract).
# Returns the extract's outcome; $script:capOut holds the capture's.
function Cap([string]$p) { $script:capOut = Invoke-Capture $p 'test'; Invoke-Extract $p 'test' }
# The fixture's turns carry no timestamp, so the Episode, and its extracts, are named by today.
function XFile([string]$id8, [int]$sec = 1, [int]$piece = 1) { Join-Path $inbox "extract-$day-$id8-s$sec-p$piece.md" }

$t = Join-Path $proj 'aaaaaaaa-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t
T 'first extract is written' ((Cap $t) -eq 'extracted' -and $script:capOut -eq 'written')
$f = XFile 'aaaaaaaa'
T 'inbox file named extract-<day>-<session8>-s1-p1.md' (Test-Path -LiteralPath $f)
$txt = [IO.File]::ReadAllText($f, $Utf8)
$raw = [IO.File]::ReadAllBytes($f)
T 'no BOM' (-not ($raw[0] -eq 0xEF -and $raw[1] -eq 0xBB))
T 'LF only' (-not $txt.Contains("`r"))
foreach ($k in 'type: extract', 'source: brain-capture', 'session: "aaaaaaaa-1111-2222-3333-444444444444"', "episode: `"[[$($VaultLayout.sources_episodes)/$day-aaaaaaaa]]`"", 'section: 1', 'piece: 1', '## For future agent') {
  T "frontmatter has $k" ($txt.Contains($k))
}
T 'model output written verbatim incl. non-ASCII' ($txt.Contains($item))
T 'section heading names the section and the piece' ($txt -match '## Extract \d{4}-\d{2}-\d{2} \d{2}:\d{2} \(section 1, piece 1 of 1\)')
$led = Get-Ledger 'aaaaaaaa-1111-2222-3333-444444444444'
T 'ledger advanced to end of file (ep and ex)' ($led.ep -eq (Get-Item $t).Length -and $led.ex -eq $led.ep)
T 'run log says extracted' ((Last-Run).outcome -eq 'extracted' -and (Last-Run).trigger -eq 'test' -and (Last-Run).step -eq 'extract')
$stdin = $Utf8.GetString([IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')))
T 'child got the prompt and the Episode section' ($stdin.Contains('durable knowledge') -and $stdin.Contains('<transcript>') -and $stdin.Contains('nightly runs at 03:30') -and $stdin.Contains('^t1'))

T 'run log (plain output): no token fields' ($null -eq (Last-Run).tokens_in)

T 'nothing new: skipped, file unchanged' ((Invoke-Capture $t 'test') -eq 'skipped:empty' -and (Invoke-Extract $t 'test') -eq 'skipped:empty' -and ([IO.File]::ReadAllText($f, $Utf8) -eq $txt))

# A resumed session: only the new lines go to the model, as the Episode's second section.
$more = 1..3 | ForEach-Object { '{"type":"user","entrypoint":"cli","sessionId":"aaaaaaaa-1111-2222-3333-444444444444","message":{"role":"user","content":"resumed message ' + $_ + ' password=Hunter2!"}}' }
[IO.File]::AppendAllText($t, (($more -join "`n") + "`n"), $Utf8)
T 'resumed extract is written' ((Cap $t) -eq 'extracted')
$stdin = $Utf8.GetString([IO.File]::ReadAllBytes((Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')))
T 'second span holds only the new lines' ($stdin.Contains('resumed message 1') -and -not $stdin.Contains('nightly runs at 03:30'))
T 'secrets are redacted before the model sees them' (-not $stdin.Contains('Hunter2'))
T 'same session: a second file, for section 2' ((Test-Path -LiteralPath (XFile 'aaaaaaaa' 2)) -and [IO.File]::ReadAllText($f, $Utf8) -eq $txt)

# JSON output -> tokens_in / tokens_out / cache_read in runs.jsonl, the text still lands in the inbox.
$tj = Join-Path $proj 'jjjjjjjj-1111-2222-3333-444444444444.jsonl'
[IO.File]::WriteAllText($tj, ([IO.File]::ReadAllText((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)).Replace('aaaaaaaa-1111-2222-3333-444444444444', 'jjjjjjjj-1111-2222-3333-444444444444'), $Utf8)
$env:FAKE_CLAUDE_JSON = '1'
T 'JSON child: written' ((Cap $tj) -eq 'extracted')
T 'JSON child: inbox holds the result text, not the JSON' ([IO.File]::ReadAllText((XFile 'jjjjjjjj'), $Utf8).Contains($item) -and -not [IO.File]::ReadAllText((XFile 'jjjjjjjj'), $Utf8).Contains('input_tokens'))
$lr = Last-Run
T 'JSON child: runs.jsonl has tokens_in/out/cache_read' ($lr.tokens_in -eq 1234 -and $lr.tokens_out -eq 56 -and $lr.cache_read -eq 7890 -and $lr.outcome -eq 'extracted')
T 'JSON child: runs.jsonl has cache_creation_input_tokens' ($lr.cache_creation_input_tokens -eq 11)
Remove-Item Env:\FAKE_CLAUDE_JSON

# NOTHING: no file, ledger still advances.
$t2 = Join-Path $proj 'cccccccc-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t2
Remove-Item Env:\FAKE_CLAUDE_OUT
T 'NOTHING answer is logged as nothing' ((Cap $t2) -eq 'nothing' -and (Last-Run).outcome -eq 'nothing')
T 'NOTHING writes no file' (-not (Test-Path -LiteralPath (XFile 'cccccccc')))
T 'NOTHING still advances the ledger' ((Get-Ledger 'cccccccc-1111-2222-3333-444444444444').ex -eq (Get-Item $t2).Length)
$env:FAKE_CLAUDE_OUT = $answer

# A failing child: logged, ledger untouched, so the next attempt retries.
$t3 = Join-Path $proj 'dddddddd-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t3
$env:FAKE_CLAUDE_EXIT = '3'
T 'child exit 3 is failed:exit-3' ((Cap $t3) -eq 'failed:exit-3')
T 'failure leaves ex at zero (the Episode is written)' ((Get-Ledger 'dddddddd-1111-2222-3333-444444444444').ex -eq 0 -and (Get-Ledger 'dddddddd-1111-2222-3333-444444444444').ep -eq (Get-Item $t3).Length)
Remove-Item Env:\FAKE_CLAUDE_EXIT

# Headless sessions are never captured and never sent to the model.
Remove-Item -Recurse -Force $env:FAKE_CLAUDE_LOG -ErrorAction SilentlyContinue
$t4 = Join-Path $proj 'bbbbbbbb-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-sdk.jsonl') $t4
T 'sdk-cli session is skipped:entrypoint' ((Invoke-Capture $t4 'test') -eq 'skipped:entrypoint')
T 'sdk-cli: nothing to extract' ((Invoke-Extract $t4 'test') -eq 'skipped:empty')
T 'model not called for sdk-cli' (-not (Test-Path (Join-Path $env:FAKE_CLAUDE_LOG 'stdin.bin')))
$l4 = Get-Ledger 'bbbbbbbb-1111-2222-3333-444444444444'
T 'sdk-cli ledger moves to the end' ($l4.ep -eq (Get-Item $t4).Length -and $l4.ex -eq $l4.ep)

# Fewer than 3 user messages is no longer a reason to wait: a short session is extracted like any.
$t5 = Join-Path $proj 'eeeeeeee-1111-2222-3333-444444444444.jsonl'
[IO.File]::WriteAllText($t5, (([IO.File]::ReadAllLines((Join-Path $Fixtures 'session-cli.jsonl'), $Utf8)[0..2]) -join "`n") + "`n", $Utf8)
T 'short span is extracted' ((Cap $t5) -eq 'extracted' -and (Test-Path -LiteralPath (XFile 'eeeeeeee')))

# A held lock means another worker owns this session.
$t6 = Join-Path $proj 'ffffffff-1111-2222-3333-444444444444.jsonl'
Copy-Item (Join-Path $Fixtures 'session-cli.jsonl') $t6
[void](Enter-Lock 'ffffffff-1111-2222-3333-444444444444')
T 'locked session is skipped:locked' ((Invoke-Capture $t6 'test') -eq 'skipped:locked' -and (Invoke-Extract $t6 'test') -eq 'skipped:locked')
Exit-Lock 'ffffffff-1111-2222-3333-444444444444'

# No vault: a loud failure, not a silent skip.
$v = $env:MERIDIAN_MEM_VAULT_PATH; $env:MERIDIAN_MEM_VAULT_PATH = Join-Path $sb 'no-such-vault'
T 'missing vault is failed:no-vault' ((Invoke-Capture $t6 'test') -eq 'failed:no-vault')
Set-Ledger 'ffffffff-1111-2222-3333-444444444444' 100 0
T 'missing vault: the extract is failed:no-vault too' ((Invoke-Extract $t6 'test') -eq 'failed:no-vault')
$env:MERIDIAN_MEM_VAULT_PATH = $v

Remove-Item -Recurse -Force $sb
Done
