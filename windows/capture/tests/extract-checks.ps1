# What the extract model run asks of an answer. Dot-sourced by run-extract-model.ps1 and by
# test-extract-prompt.ps1 (which checks these functions on canned answers, with no model). Needs
# brain-capture.ps1's functions (Get-EpisodeSections) loaded first.

# Every ^tN block id line of a text, as numbers, in order.
function Get-AnchorIds([string]$Text) {
  @([regex]::Matches(($Text -replace "`r`n", "`n"), '(?m)^\^t([0-9]{1,9})[ \t]*$') | ForEach-Object { [int]$_.Groups[1].Value })
}

# The answer inside an extract file: what follows its "## Extract" heading, trimmed.
function Get-ExtractBody([string]$FileText) {
  $t = $FileText -replace "`r`n", "`n"
  $m = [regex]::Match($t, '(?m)^## Extract [^\n]*\n')
  if (-not $m.Success) { return $t.Trim() }
  $t.Substring($m.Index + $m.Length).Trim()
}

# The bullets of an answer: a line that starts with "- " at column 0, and the indented lines under it.
# From: the value of its from: line(s). Answers, Atoms: the value of that line. Tasks: its task: lines.
function Get-ExtractBullets([string]$Body) {
  $cur = $null
  foreach ($ln in (($Body -replace "`r`n", "`n") -split "`n")) {
    if ($ln -match '^- ') {
      if ($cur) { [pscustomobject]$cur }
      $cur = [ordered]@{ Head = $ln; From = $null; FromLines = 0; Answers = $null; Atoms = $null; Tasks = @(); Lines = @() }
    } elseif ($cur -and $ln -match '^\s+\S') {
      $v = $ln.Trim()
      $cur.Lines += $v
      if ($v -match '^from:\s*(.*)$') { $cur.FromLines++; if ($null -eq $cur.From) { $cur.From = $Matches[1].Trim() } }
      elseif ($v -match '^answers:\s*(.*)$') { $cur.Answers = $Matches[1].Trim() }
      elseif ($v -match '^atoms:\s*(.*)$') { $cur.Atoms = $Matches[1].Trim() }
      elseif ($v -match '^task:\s*(.*)$') { $cur.Tasks += $Matches[1].Trim() }
    }
  }
  if ($cur) { [pscustomobject]$cur }
}

# The problems in an answer, as strings; none means it passes. Min and Max: the lowest and highest block id of
# the section the answer was made from. Every bullet must carry exactly one from: ^t<first>-^t<last> inside it.
function Test-ExtractBody([string]$Body, [int]$Min, [int]$Max) {
  $bullets = @(Get-ExtractBullets $Body)
  if (-not $bullets.Count) { 'no bullets in the answer'; return }
  $n = 0
  foreach ($b in $bullets) {
    $n++
    if ($b.FromLines -gt 1) { "bullet ${n}: two from: lines" }
    if ($null -eq $b.From) { "bullet ${n}: no from: line" }
    elseif ($b.From -notmatch '^\^t([0-9]{1,9})-\^t([0-9]{1,9})$') { "bullet ${n}: from: '$($b.From)' is not ^t<first>-^t<last>" }
    else {
      $a = [int]$Matches[1]; $z = [int]$Matches[2]
      if ($a -gt $z) { "bullet ${n}: from: first ^t$a is after last ^t$z" }
      elseif ($a -lt $Min -or $z -gt $Max) { "bullet ${n}: from: ^t$a-^t$z is outside the section (^t$Min-^t$Max)" }
    }
    if (-not $b.Answers) { "bullet ${n}: no answers: line" }
    if (-not $b.Atoms) { "bullet ${n}: no atoms: line" }
    foreach ($t in $b.Tasks) { if ($t -ne 'agent') { "bullet ${n}: task: '$t' is not task: agent" } }
  }
}

# The waiting parser (scripts/agent_next.py parse_waiting_lines) run over an extract file: the waiting and done entries.
function Get-WaitingEntries([string]$Path) {
  $repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\..'))
  $uv = (Get-Command uv -ErrorAction Stop).Source
  $o = @(& $uv run --no-project --quiet --python 3.13 --with pyyaml python (Join-Path $PSScriptRoot 'parse_waiting.py') (Join-Path $repo 'scripts') $Path 2>&1 | ForEach-Object { "$_" })
  if ($LASTEXITCODE -ne 0) { throw "parse_waiting.py failed: $($o -join ' ')" }
  # (ConvertFrom-Json -InputObject hands the whole array over as one value in Windows PowerShell 5.1)
  $parsed = ConvertFrom-Json -InputObject ($o -join "`n")
  foreach ($x in $parsed) { $x }
}

# Problems when the parser reads a different number of waiting: / done: lines than the file holds.
function Test-WaitingParse([string]$Path) {
  $text = [IO.File]::ReadAllText($Path, (New-Object Text.UTF8Encoding($false)))
  $e = @(Get-WaitingEntries $Path)
  foreach ($k in 'waiting', 'done') {
    $lines = @([regex]::Matches($text, "(?m)^\s*(?:[-*+]\s+)?${k}:\s*\S").Count)[0]
    $got = @($e | Where-Object { $_.kind -eq $k }).Count
    if ($lines -ne $got) { "the waiting parser read $got $k entries from $lines ${k}: lines" }
  }
}
