. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$fx = Join-Path $Fixtures 'session-cli.jsonl'
$len = (Get-Item $fx).Length

$r = Read-NewLines $fx 0
T 'reads all 10 complete lines' ($r.Lines.Count -eq 10)
T 'end offset is the file length' ($r.End -eq $len)
T 'reading from the end returns nothing' ((Read-NewLines $fx $len).Lines.Count -eq 0)

# A line still being written (no trailing newline) is left for next time.
$partial = Join-Path $sb 'partial.jsonl'
[IO.File]::WriteAllBytes($partial, [IO.File]::ReadAllBytes($fx) + [Text.Encoding]::ASCII.GetBytes('{"type":"user","mess'))
$p = Read-NewLines $partial 0
T 'partial last line is not returned' ($p.Lines.Count -eq 10 -and $p.End -eq $len)

$s = ConvertTo-Span $r.Lines
T 'entrypoint read from the transcript' ($s.Entrypoint -eq 'cli')
T 'session id read from the transcript' ($s.SessionId -eq 'aaaaaaaa-1111-2222-3333-444444444444')
T 'cwd read from the transcript' ($s.Cwd -eq 'C:\Studio\Proj')
T 'three real user messages counted' ($s.UserCount -eq 3)
T 'user text kept' ($s.Text.Contains('we decided the nightly runs at 03:30') -and $s.Text.Contains('ok ship it'))
T 'assistant text kept' ($s.Text.Contains('Noted: nightly at 03:30.'))
$nonAscii = "caf$([char]0xE9) $([char]0x77E5)$([char]0x8B58)"
T 'non-ASCII text survives' ($s.Text.Contains($nonAscii))
foreach ($bad in 'THINKING', 'TOOLUSE', 'TOOL OUTPUT', 'META', 'REMINDER', 'SIDECHAIN') {
  T "drops $bad" (-not $s.Text.Contains("$bad SHOULD NOT APPEAR"))
}

# A line too big to parse is skipped, the rest still counts.
$huge = Join-Path $sb 'huge.jsonl'
$big = '{"type":"user","entrypoint":"cli","sessionId":"s","message":{"role":"user","content":"' + ('x' * 3000000) + '"}}'
[IO.File]::WriteAllText($huge, ([IO.File]::ReadAllText($fx, $Utf8) + $big + "`n"), $Utf8)
$h = $null; $threw = $false
try { $h = ConvertTo-Span (Read-NewLines $huge 0).Lines } catch { $threw = $true }
T 'a 3 MB line does not crash extraction' (-not $threw -and $h.UserCount -ge 3)

# The span is capped at MaxChars, keeping the tail.
$lines = 1..40 | ForEach-Object { '{"type":"user","entrypoint":"cli","sessionId":"s","message":{"role":"user","content":"' + ('m' * 5000) + " msg$_" + '"}}' }
$c = ConvertTo-Span $lines
T 'span capped at MaxChars' ($c.Text.Length -eq $MaxChars)
T 'cap keeps the tail' ($c.Text.Contains(" msg40`n") -and -not $c.Text.Contains(" msg1`n"))

Remove-Item -Recurse -Force $sb
Done
