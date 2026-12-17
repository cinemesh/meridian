# Stands in for claude.exe in tests: records what it was given, answers from a file.
$log = $env:FAKE_CLAUDE_LOG
New-Item -ItemType Directory -Force -Path $log | Out-Null
$in = [Console]::OpenStandardInput(); $ms = New-Object IO.MemoryStream; $in.CopyTo($ms)
[IO.File]::WriteAllBytes((Join-Path $log 'stdin.bin'), $ms.ToArray())
[IO.File]::WriteAllText((Join-Path $log 'args.txt'), [Environment]::CommandLine)
[IO.File]::AppendAllText((Join-Path $log 'calls.txt'), "call`n") # one line per start: the no-retry tests count them
# Every call's stdin is also kept as stdin-<n>.bin (n = the call's number), and FAKE_CLAUDE_FAIL_CALL
# (comma-separated numbers) makes those calls exit 1 with no output, so a test can fail one piece of many.
$n = @([IO.File]::ReadAllLines((Join-Path $log 'calls.txt'))).Count
[IO.File]::WriteAllBytes((Join-Path $log "stdin-$n.bin"), $ms.ToArray())
if ($env:FAKE_CLAUDE_FAIL_CALL -and (@($env:FAKE_CLAUDE_FAIL_CALL -split ',' | ForEach-Object { $_.Trim() }) -contains [string]$n)) { exit 1 }
[IO.File]::WriteAllText((Join-Path $log 'cwd.txt'), (Get-Location).Path)
[IO.File]::WriteAllText((Join-Path $log 'env.txt'), ((Get-ChildItem env: | ForEach-Object { $_.Name }) -join "`n"))
if ($env:FAKE_CLAUDE_SLEEP) { Start-Sleep -Seconds ([int]$env:FAKE_CLAUDE_SLEEP) }
$out = if ($env:FAKE_CLAUDE_OUT) { [IO.File]::ReadAllText($env:FAKE_CLAUDE_OUT) } else { 'NOTHING' }
# FAKE_CLAUDE_JSON: answer as `claude -p --output-format json` does (one result object with usage).
if ($env:FAKE_CLAUDE_JSON) {
  $out = ConvertTo-Json -Compress -Depth 5 -InputObject ([ordered]@{ type = 'result'; subtype = 'success'; is_error = $false; result = $out
    usage = [ordered]@{ input_tokens = 1234; output_tokens = 56; cache_read_input_tokens = 7890; cache_creation_input_tokens = 11 } })
}
$bytes = (New-Object Text.UTF8Encoding($false)).GetBytes($out)
$so = [Console]::OpenStandardOutput(); $so.Write($bytes, 0, $bytes.Length); $so.Flush()
exit ([int]('0' + $env:FAKE_CLAUDE_EXIT))
