# Stands in for claude.exe in the runner tests. Runs in the vault (the runner sets the location).
# FAKE_ARTIFACT: vault-relative file(s) to write, ';'-separated, as the real agent would ('file>>line' appends a line). FAKE_CALLS: one line per start.
# FAKE_REC: a folder; the last call's args (one per line), stdin, MERIDIAN_MEM_CAPTURE_CHILD and PATH go there.
# FAKE_OUTPUT: extra text printed after 'agent said ok' (a RESULT block, for the inbox archive).
# FAKE_SLEEP: seconds to stay running. FAKE_JSON: answer as `claude -p --output-format json` does (FAKE_OUTPUT goes inside result).
$in = [Console]::In.ReadToEnd()
if ($env:FAKE_REC) {
  New-Item -ItemType Directory -Force -Path $env:FAKE_REC | Out-Null
  [IO.File]::WriteAllText((Join-Path $env:FAKE_REC 'args.txt'), ($args -join "`n"))
  [IO.File]::WriteAllText((Join-Path $env:FAKE_REC 'stdin.txt'), $in)
  [IO.File]::WriteAllText((Join-Path $env:FAKE_REC 'env.txt'), "MERIDIAN_MEM_CAPTURE_CHILD=$env:MERIDIAN_MEM_CAPTURE_CHILD")
  [IO.File]::WriteAllText((Join-Path $env:FAKE_REC 'path.txt'), [string]$env:PATH)
}
if ($env:FAKE_CALLS) { [IO.File]::AppendAllText($env:FAKE_CALLS, "call`n") }
foreach ($a in @(([string]$env:FAKE_ARTIFACT) -split ';' | Where-Object { $_ })) {
  # 'file>>line' appends one line to the file (the nightly's log.md line); a plain name writes the file.
  $line = $null
  if ($a -match '^(.+?)>>(.*)$') { $a = $Matches[1]; $line = $Matches[2] }
  $d = Split-Path -Parent $a
  if ($d) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
  $f = Join-Path (Get-Location).Path $a
  if ($null -ne $line) { [IO.File]::AppendAllText($f, "$line`n") } else { [IO.File]::WriteAllText($f, "fake agent output`n") }
}
# FAKE_EDIT: '<file>::<old>::<new>' items, ';;'-separated: replaces <old> with <new> in that vault file (UTF-8).
foreach ($e in @(([string]$env:FAKE_EDIT) -split ';;' | Where-Object { $_ })) {
  $p = $e -split '::', 3
  $f = Join-Path (Get-Location).Path $p[0]
  $enc = New-Object Text.UTF8Encoding($false)
  [IO.File]::WriteAllText($f, ([IO.File]::ReadAllText($f, $enc)).Replace($p[1], $p[2]), $enc)
}
if ($env:FAKE_SLEEP) { Start-Sleep -Seconds ([int]$env:FAKE_SLEEP) }
$text = 'agent said ok'
if ($env:FAKE_OUTPUT) { $text += "`n" + $env:FAKE_OUTPUT }
if ($env:FAKE_JSON -or $env:FAKE_JSON_ALWAYS) {
  ConvertTo-Json -Compress -Depth 5 -InputObject ([ordered]@{ type = 'result'; subtype = 'success'; is_error = $false; result = $text
    usage = [ordered]@{ input_tokens = 1234; output_tokens = 56; cache_read_input_tokens = 7890; cache_creation_input_tokens = 11 } })
} else {
  'agent said ok'
  if ($env:FAKE_OUTPUT) { $env:FAKE_OUTPUT }
}
exit 0
