# brain-capture: automatic capture of Claude Code sessions into the vault.
# Capture writes only the session's Episode (verbatim, redacted, no model); extraction is a step of
# its own (Invoke-Extract), which cuts each Episode section into pieces and writes one inbox file per piece.
# Modes: -SessionEnd / -SessionStart (hooks; read the hook JSON on stdin), -Worker <transcript>
# (one session that ended: its Episode, then its extract), -Sweep (catch-up). -Lib only defines the functions (the tests and run-pass.ps1
# dot-source it). SessionStart and a finished -Worker also run the vault-pass due check
# (Invoke-DueTrigger) and start run-pass.ps1 detached and hidden when a stage is due.
# Backfill: -Backfill -Vault <v> -LedgerDir <folder> [-DryRun] writes Episodes, with no model, for the
# sessions and bytes live capture never wrote (see Invoke-Backfill).
# File mode (benchmark harness): -TranscriptFile <f> -Vault <v> -Date <yyyy-mm-dd> [-SessionId <id>] writes the
# file's Episode, <v>\<sources_episodes>\<date>-<id8>.md, with no model; then -ExtractEpisode <that file> -Vault <v>
# is the extract step, as Invoke-Extract runs it: one <v>\<sources_inbox>\extract-<date>-<id8>-s<n>-p<k>.md per piece.
# Both read and write no ledger, lock or run log, and refuse a protected vault however it is spelled (Get-VaultGuard).
# Design and setup: windows/README.md in the Meridian repo.
param(
  [switch]$SessionEnd, [switch]$SessionStart, [string]$Worker, [switch]$Sweep,
  [string]$Trigger = 'manual', [string]$Vault, [switch]$Lib,
  [string]$TranscriptFile, [string]$Date, [string]$SessionId, [string]$ExtractEpisode,
  [switch]$Backfill, [switch]$DryRun, [string]$LedgerDir,
  # Claude Code's profile folder for a detached child, which does not inherit the hook's CLAUDE_CONFIG_DIR.
  [string]$ClaudeConfigDir
)
if ($ClaudeConfigDir) { $env:CLAUDE_CONFIG_DIR = $ClaudeConfigDir }
$Utf8 = New-Object Text.UTF8Encoding($false)
$MaxChars = 120000
$Here = $PSScriptRoot
$Self = $PSCommandPath
# Settings by their Meridian name: the MERIDIAN_MEM_ name first, then the name it had before the rename; blank
# counts as unset. The table is the old name for each Meridian name this side reads. scripts/meridian_env.py's
# ENV_MAP is the one map; tests/test_env.py fails when a row here is not a row of it, or a lookup has no row.
$MeridianEnvBefore = @{
  MERIDIAN_MEM_CAPTURE_CHILD = 'BRAIN_CAPTURE_CHILD'
  MERIDIAN_MEM_CAPTURE_CLAUDE = 'BRAIN_CAPTURE_CLAUDE'
  MERIDIAN_MEM_CAPTURE_HOME = 'BRAIN_CAPTURE_HOME'
  MERIDIAN_MEM_CAPTURE_IDLE_HOURS = 'BRAIN_CAPTURE_IDLE_HOURS'
  MERIDIAN_MEM_CAPTURE_NOW = 'BRAIN_CAPTURE_NOW'
  MERIDIAN_MEM_CAPTURE_PROJECTS = 'BRAIN_CAPTURE_PROJECTS'
  MERIDIAN_MEM_CAPTURE_SPAWN_LOG = 'BRAIN_CAPTURE_SPAWN_LOG'
  MERIDIAN_MEM_CAPTURE_SWEEP_PIECES = 'BRAIN_CAPTURE_SWEEP_PIECES'
  MERIDIAN_MEM_CAPTURE_TEST = 'BRAIN_CAPTURE_TEST'
  MERIDIAN_MEM_PASS_ISOLATED = 'BRAIN_PASS_ISOLATED'
  MERIDIAN_MEM_PASS_SPAWN_LOG = 'BRAIN_PASS_SPAWN_LOG'
  MERIDIAN_MEM_VAULT_PATH = 'OBSIDIAN_VAULT_PATH'
}
function Get-MeridianEnv([string]$Name) {
  if (-not $MeridianEnvBefore.ContainsKey($Name)) { throw "no env table row for $Name" }
  foreach ($n in $Name, $MeridianEnvBefore[$Name]) {
    $v = [string][Environment]::GetEnvironmentVariable($n)
    if ($v.Trim()) { return $v.Trim() }
  }
  ''
}
# A setting written for a child process goes under both names: a new child reads the new one first (so a stale
# value under it must not win), an older installed copy reads only the old one.
function Set-MeridianEnv([string]$Name, [string]$Value) {
  if (-not $MeridianEnvBefore.ContainsKey($Name)) { throw "no env table row for $Name" }
  foreach ($n in $Name, $MeridianEnvBefore[$Name]) { [Environment]::SetEnvironmentVariable($n, $Value) }
}
# No program this process or a child of it starts may come from the current folder or the vault: a session or a pass
# often sits in the vault, whose files an agent or a sync can write. cmd.exe (which runs an npm claude.cmd, whose
# older form starts plain `node`) and CreateProcess look in the current folder before PATH unless the variable is set,
# and a relative PATH entry points there too. Python twin: scripts/program_search.py. Run on every load, below.
function Protect-ProgramSearch([string]$VaultDir) {
  $env:NoDefaultCurrentDirectoryInExePath = '1'
  $root = if ($VaultDir) { try { [IO.Path]::GetFullPath($VaultDir).TrimEnd('\') + '\' } catch { '' } } else { '' }
  $env:PATH = @(([string]$env:PATH) -split ';' | Where-Object {
      $d = $_.Trim().Trim('"')
      if ($d -notmatch '^([A-Za-z]:[\\/]|[\\/]{2})') { return $false }
      try { $full = [IO.Path]::GetFullPath($d).TrimEnd('\') + '\' } catch { return $false }
      -not $root -or -not $full.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)
    }) -join ';'
}
Protect-ProgramSearch $(if ($Vault) { $Vault } else { Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH' })
# The capture folder (ledger\, locks\, runs.jsonl, pending.json, the exclude and session-rules files), chosen per
# folder and keyed on ledger\: the env override (new name, then old); else the folder that holds ledger\ (new,
# then old); else the old folder if it exists; else the new one. A new folder holding only session-rules.json
# cannot take over from the ledger's folder. Its Python twin is capture_home() in scripts/meridian_env.py.
function Get-CapHome {
  $given = Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_HOME'
  if ($given) { return $given }
  $new = Join-Path $env:USERPROFILE '.claude\meridian-memory\capture'
  $old = Join-Path $env:USERPROFILE '.claude\brain-capture'
  foreach ($d in $new, $old) { if (Test-Path -LiteralPath (Join-Path $d 'ledger') -PathType Container) { return $d } }
  if (Test-Path -LiteralPath $old -PathType Container) { return $old }
  $new
}
# Vault folder names come from layout.ps1: next to this script (the installed copy), else in
# windows\ (the repo, one folder up). No folder name is spelled out below.
$LayoutFile = @((Join-Path $Here 'layout.ps1'), (Join-Path $Here '..\layout.ps1') | Where-Object { Test-Path -LiteralPath $_ })[0]
if (-not $LayoutFile) {
  # No folder names, so no vault write is safe. Say so in the run log (the one thing this script may
  # still write), and keep the hook rule: exit 0 (file mode, a harness, gets 1; a -Lib load throws).
  $why = "layout.ps1 not found next to $Here or one folder up"
  if ($Lib) { throw $why }
  try {
    $capHome = Get-CapHome
    New-Item -ItemType Directory -Force -Path $capHome | Out-Null
    $rec = [ordered]@{ ts = (Get-Date).ToString('o'); session = ''; trigger = 'config'; outcome = 'failed:no-layout'; secs = 0; exit = $null; note = $why }
    [IO.File]::AppendAllText((Join-Path $capHome 'runs.jsonl'), (ConvertTo-Json -Compress -InputObject $rec) + "`n", $Utf8)
  } catch { }
  [Console]::Error.WriteLine($why)
  if ($TranscriptFile) { exit 1 } else { exit 0 }
}
. $LayoutFile
# A vault folder from the layout constants ('Sources/Episodes' -> <vault>\Sources\Episodes). A key the
# layout lacks (or leaves empty) throws: it must never fall back to the vault root.
function Get-VaultDir([string]$Vault, [string]$Key) {
  $rel = if ($Key) { [string]$VaultLayout[$Key] } else { '' }
  if (-not $rel.Trim()) { throw "layout.ps1 has no value for '$Key'" }
  Join-Path $Vault ($rel -replace '/', '\')
}

function Read-Text([string]$Path) { [IO.File]::ReadAllText($Path, $Utf8) }
# Atomic: the text goes to a temp file beside the target, which is then swapped in by a rename,
# so a kill mid-write leaves the old file whole. The temp name ends in .tmp, which no reader of these folders
# lists.
# File.Replace with no backup can fail with ERROR_UNABLE_TO_MOVE_REPLACEMENT (1176), leaving the
# target deleted and the new text only in the temp file. The temp file is deleted only when it is incomplete or the
# target exists; when the target is gone, the complete temp file is moved in (the write then counts as done), and if
# that fails too it is kept. $script:FileSwap: the swap, replaceable by a test to simulate those failures.
function Write-Text([string]$Path, [string]$Text) {
  $d = Split-Path -Parent $Path
  if (-not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
  $tmp = Join-Path $d ('.' + [IO.Path]::GetFileName($Path) + '.' + [guid]::NewGuid().ToString('N').Substring(0, 8) + '.tmp')
  $full = $false
  try {
    [IO.File]::WriteAllText($tmp, $Text, $Utf8)
    $full = $true
    if (-not [IO.File]::Exists($Path)) { [IO.File]::Move($tmp, $Path) }
    elseif ($script:FileSwap) { & $script:FileSwap $tmp $Path }
    else { [IO.File]::Replace($tmp, $Path, [NullString]::Value) }
  } catch {
    if (-not ($full -and [IO.File]::Exists($tmp) -and -not [IO.File]::Exists($Path))) { throw }
    [IO.File]::Move($tmp, $Path)
  } finally {
    if ([IO.File]::Exists($tmp) -and (-not $full -or [IO.File]::Exists($Path))) { [IO.File]::Delete($tmp) }
  }
}
# Claude Code's profile folder: CLAUDE_CONFIG_DIR when set, as Claude Code reads it, else %USERPROFILE%\.claude.
# Meridian's own folders (the runner and capture folders) stay under %USERPROFILE%\.claude either way.
function Get-ClaudeDir { if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' } }
function Get-ProjectsRoot { $p = Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_PROJECTS'; if ($p) { $p } else { Join-Path (Get-ClaudeDir) 'projects' } }

# ---- transcript reading -------------------------------------------------------------------
# Only complete lines are returned: a transcript is appended while the session runs, and a
# half-written last line is picked up by the next capture instead. -Until: read no further than that byte
# (the backfill reads one gap at a time); -1, the default, reads to the end.
function Read-NewLines([string]$Path, [long]$Offset, [long]$Until = -1) {
  $fs = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
  try {
    $len = $fs.Length
    if ($Until -ge 0 -and $Until -lt $len) { $len = $Until }
    if ($Offset -ge $len) { return @{ Lines = @(); End = $Offset } }
    $fs.Position = $Offset
    $buf = New-Object byte[] ([int]($len - $Offset))
    $n = 0
    while ($n -lt $buf.Length) { $r = $fs.Read($buf, $n, $buf.Length - $n); if ($r -le 0) { break }; $n += $r }
    $last = $n - 1
    while ($last -ge 0 -and $buf[$last] -ne 10) { $last-- }
    if ($last -lt 0) { return @{ Lines = @(); End = $Offset } }
    $text = $Utf8.GetString($buf, 0, $last + 1)
    $lines = @($text -split "`n" | ForEach-Object { $_.TrimEnd("`r") } | Where-Object { $_ })
    return @{ Lines = $lines; End = $Offset + $last + 1 }
  } finally { $fs.Close() }
}

# User turns that are not the user typing: system reminders, command echoes, interruptions.
$SkipUserPrefixes = @('<', '[Request interrupted', 'Caveat:')

# ---- session rules --------------------------------------------------------------------
# The user's own setting, never shipped: <capture home>\session-exclude-patterns.txt, one rule a
# line, '#' comments.
#   first:<regex>, or a bare line  the session's first real user message matches: the session is
#                                  skipped whole. A later user turn that matches is dropped.
#   agent:<regex>                  the session's agent setting matches: skipped
#   keep-agent:<regex>             the agent setting matches: never skipped, and it may start a pass
#   strip:<regex>                  matching text is removed from every user turn (multiline with (?m))
#   env:<NAME>                     while NAME is set, a session starts a vault pass only once a rule
#                                  shows it is kept (Test-PassBarred)
# A regex is limited to what .NET and Python read the same way (Get-RegexProblem). A rule outside it,
# or a file that exists but cannot be read, fails closed: every session is skipped (its ledger kept,
# so it is captured once the file is fixed), every turn dropped and no pass starts. Each match times
# out after 200 ms; a timeout skips the session for now (skipped:session-rule-timeout, ledger kept, so a
# later sweep retries it; the 3rd timeout, at least 10 minutes apart, gives up: skipped:session-rule-timeout-gave-up, named in the health line) and bars the pass. The rules recall also runs (first:, agent:,
# keep-agent:) see only the first $RuleTextChars characters and may have at most $RuleCostLimit ways to
# match, since Python cannot time a match out. With no file nothing is skipped or
# stripped. Same rules as load_session_rules, session_rule and strip_session_text in
# hooks/obsidian-recall.py; tests/test_meridian_session_rules.py compares both.
$SessionRulesFile = 'session-exclude-patterns.txt'
$SessionRuleTimeout = [TimeSpan]::FromMilliseconds(200)
$RuleTextChars = 2000     # first:, agent: and keep-agent: see this much of the text (RULE_TEXT_CHARS in the hook)
$RuleCostLimit = 100000   # ways to match such a rule may have: one unbounded repeat x 50 (RULE_COST_LIMIT)
$ClassEscapes = 'dDwWsSntr'
$LiteralEscapes = '!"#$%&''()*+,-./:;<=>?@[\]^`{|}~'  # ASCII punctuation but _, which .NET refuses
# @(problem, cost). problem: why a rule's regex is outside the subset both engines read alike, or '' when it is inside it:
# literals, classes, anchors, * + ? {m,n} (lazy too), groups, (?:...), alternation, a leading (?i)
# or (?m). Refused: lookaround, named groups, atomic and possessive forms, backreferences, \p{},
# mid-pattern flags, and a repeated group that holds a quantifier or | (catastrophic backtracking). cost:
# the ways it can match: each unbounded repeat counts $RuleTextChars, ? 2, {m,n} n-m+1, a group of k
# alternatives k, all multiplied (as _regex_problem in hooks/obsidian-recall.py).
function Get-RegexProblem([string]$Rx) {
  $n = $Rx.Length; $i = 0; $cost = [double]1
  while ($true) { $m = [regex]::Match($Rx.Substring($i), '^\(\?[im]{1,2}\)'); if (-not $m.Success) { break }; $i += $m.Length }
  if ($i -ge $n) { return @('empty pattern', $cost) }
  $frames = New-Object Collections.ArrayList
  [void]$frames.Add([object[]]@($false, $false, 1))  # per open group: holds a quantifier, holds an alternation, its alternatives
  $last = $null  # what a quantifier would repeat: $null, 'atom', or the frame of the group just closed
  while ($i -lt $n) {
    $c = $Rx[$i]
    if ($c -eq '\') {
      if ($i + 1 -ge $n) { return @('trailing backslash', $cost) }
      $e = $Rx[$i + 1]
      if (-not ($ClassEscapes + 'bB').Contains([string]$e) -and -not $LiteralEscapes.Contains([string]$e)) { return @("unsupported escape \$e", $cost) }
      $last = if ('bB'.Contains([string]$e)) { $null } else { 'atom' }
      $i += 2
    } elseif ($c -eq '[') {
      $j = $i + 1
      if ($j -lt $n -and $Rx[$j] -eq '^') { $j++ }
      $start = $j
      while ($true) {
        if ($j -ge $n) { return @('unclosed [', $cost) }
        $ch = $Rx[$j]
        if ($ch -eq '\') {
          if ($j + 1 -ge $n) { return @('trailing backslash', $cost) }
          $e = [string]$Rx[$j + 1]
          if (-not $ClassEscapes.Contains($e) -and -not $LiteralEscapes.Contains($e)) { return @("unsupported escape \$e in a class", $cost) }
          $j += 2; continue
        }
        if ($ch -eq ']') { if ($j -eq $start) { return @('empty class', $cost) }; break }
        if ($ch -eq '[') { return @('[ inside a class must be escaped', $cost) }
        if ('-&~|'.Contains([string]$ch) -and $j + 1 -lt $n -and $Rx[$j + 1] -eq $ch) { return @("$ch$ch inside a class", $cost) }
        $j++
      }
      $last = 'atom'; $i = $j + 1
    } elseif ($c -eq '(') {
      if ($Rx.Substring($i).StartsWith('(?:', [StringComparison]::Ordinal)) { $i += 3 }
      elseif ($i + 1 -lt $n -and $Rx[$i + 1] -eq '?') { return @('only (?:...) groups, and (?i) or (?m) at the start', $cost) }
      else { $i++ }
      [void]$frames.Add([object[]]@($false, $false, 1)); $last = $null
    } elseif ($c -eq ')') {
      if ($frames.Count -eq 1) { return @('unbalanced )', $cost) }
      $f = $frames[$frames.Count - 1]; $frames.RemoveAt($frames.Count - 1)
      $cost *= $f[2]
      $top = $frames[$frames.Count - 1]
      $top[0] = $top[0] -or $f[0]; $top[1] = $top[1] -or $f[1]
      $last = $f; $i++
    } elseif ($c -eq '|') {
      $frames[$frames.Count - 1][1] = $true; $frames[$frames.Count - 1][2] += 1; $last = $null; $i++
    } elseif ('*+?{'.Contains([string]$c)) {
      if ($c -eq '{') {
        $m = [regex]::Match($Rx.Substring($i), '^\{(\d{1,4})(,(\d{0,4}))?\}')
        if (-not $m.Success) { return @('a literal { must be escaped', $cost) }
        $lo = [int]$m.Groups[1].Value
        $hi = if ($m.Groups[2].Success -and -not $m.Groups[3].Value) { $null } elseif ($m.Groups[3].Value) { [int]$m.Groups[3].Value } else { $lo }
        if ($null -ne $hi -and $hi -lt $lo) { return @('{m,n} with n below m', $cost) }
        $end = $i + $m.Length; $repeats = ($null -eq $hi) -or $hi -gt 1
        $cost *= $(if ($null -eq $hi) { $RuleTextChars } else { $hi - $lo + 1 })
      } else { $end = $i + 1; $repeats = $c -ne '?'; $cost *= $(if ($c -eq '?') { 2 } else { $RuleTextChars }) }
      if ($null -eq $last) { return @('nothing to repeat', $cost) }
      if ($end -lt $n -and $Rx[$end] -eq '?') { $end++ }  # lazy
      if ($end -lt $n -and '*+?{'.Contains([string]$Rx[$end])) { return @('a quantifier right after a quantifier (possessive or doubled)', $cost) }
      if ($last -is [object[]] -and $repeats -and ($last[0] -or $last[1])) { return @('a repeated group holds a quantifier or | (catastrophic backtracking)', $cost) }
      $frames[$frames.Count - 1][0] = $true; $last = $null; $i = $end
    } elseif ($c -eq '}' -or $c -eq ']') {
      return @("a literal $c must be escaped", $cost)
    } else {
      $last = if ($c -eq '^' -or $c -eq '$') { $null } else { 'atom' }
      $i++
    }
  }
  if ($frames.Count -gt 1) { return @('unclosed (', $cost) }
  @('', ($cost * $frames[0][2]))
}
# (kind, body) of one trimmed rule line; a line with no known prefix is a first: rule.
function Split-SessionRule([string]$Line) {
  $m = [regex]::Match($Line, '^(keep-agent|first|agent|strip|env):', 'IgnoreCase')
  if ($m.Success) { return @($m.Groups[1].Value.ToLowerInvariant(), $Line.Substring($m.Length).Trim()) }
  @('first', $Line)
}
function New-SessionRegex([string]$Body) { New-Object regex($Body, [Text.RegularExpressions.RegexOptions]::CultureInvariant, $SessionRuleTimeout) }
# Why one rule line cannot be used, or '' when it can.
function Get-SessionRuleProblem([string]$Line) {
  $kind, $body = Split-SessionRule $Line.Trim()
  if ($kind -eq 'env') { if ([regex]::IsMatch($body, '^[A-Za-z_][A-Za-z0-9_]*\z')) { return '' } else { return 'env: needs a variable name' } }
  $p, $cost = Get-RegexProblem $body
  if ($p) { return $p }
  if ($kind -ne 'strip' -and $cost -gt $RuleCostLimit) {
    return "too many ways to match for a ${kind}: rule (more than one unbounded repeat, or too many ? {m,n} and | together); recall cannot time it out"
  }
  try { New-SessionRegex $body | Out-Null } catch { return 'does not compile: ' + $_.Exception.InnerException.Message }
  ''
}
# No rules at all: what a missing file gives, and what file mode uses.
function New-SessionRules {
  @{ First = @(); Agent = @(); Keep = @(); Strip = @(); Env = @(); Invalid = @(); Unreadable = $false; Failed = $false; Any = $false
     Exists = $false; Path = (Join-Path (Get-CapHome) $SessionRulesFile) }
}
# The user's session rules, compiled. Failed: the file exists but cannot be read, or a rule cannot be used.
# Only a missing file or folder means no file (as Python's FileNotFoundError); any other read error fails closed.
function Get-SessionRules {
  $r = New-SessionRules
  try { $bytes = [IO.File]::ReadAllBytes($r.Path) }
  catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return $r }
  catch { $r.Exists = $true; $r.Unreadable = $true; $r.Failed = $true; return $r }
  $r.Exists = $true
  $text = ConvertFrom-RuleBytes $bytes
  foreach ($raw in ($text -split '\r?\n')) {
    $line = $raw.Trim()
    if (-not $line -or $line.StartsWith('#')) { continue }
    $p = Get-SessionRuleProblem $line
    if ($p) { $r.Invalid += "$line ($p)"; continue }
    $kind, $body = Split-SessionRule $line
    switch ($kind) {
      'env' { $r.Env += $body }
      'first' { $r.First += New-SessionRegex $body }
      'agent' { $r.Agent += New-SessionRegex $body }
      'keep-agent' { $r.Keep += New-SessionRegex $body }
      'strip' { $r.Strip += New-SessionRegex $body }
    }
  }
  $r.Failed = [bool]$r.Invalid.Count
  $r.Any = [bool]($r.First.Count + $r.Agent.Count + $r.Keep.Count + $r.Strip.Count + $r.Env.Count)
  $r
}
# 0: no rule matches, 1: one does, 2: one timed out. Sees the first $RuleTextChars characters (first:,
# agent: and keep-agent: only; strip: rules are applied by Remove-StrippedText).
function Test-RuleMatch($Rules, [string]$Text) {
  if ($Text.Length -gt $RuleTextChars) { $Text = $Text.Substring(0, $RuleTextChars) }
  foreach ($rx in @($Rules)) {
    try { if ($rx.IsMatch($Text)) { return 1 } } catch [Text.RegularExpressions.RegexMatchTimeoutException] { return 2 }
  }
  0
}
# Setup's report: what was read, a file that cannot be read, each rule that cannot be used, or that
# there are none (a deleted file or a moved capture home must show).
function Get-SessionRulesReport {
  $r = Get-SessionRules
  if (-not $r.Exists) { return "session rules: none (no $($r.Path)), so every session is captured, recalled into and may start a pass" }
  if ($r.Unreadable) { return "session rules: $($r.Path) cannot be read, so capture skips every session, recall injects nothing and no pass starts until it can" }
  foreach ($i in $r.Invalid) { "session rule not usable, so every session is skipped until it is fixed: $i" }
  if (-not $r.Failed -and $r.Any) { "session rules: $($r.First.Count + $r.Agent.Count + $r.Keep.Count + $r.Strip.Count + $r.Env.Count) read from $($r.Path)" }
  if (-not $r.Failed -and -not $r.Any) { "session rules: none in $($r.Path) (only comments or blank lines), so every session is captured, recalled into and may start a pass" }
}
# The same in the run log, each line once per process (capture only; file mode writes nothing under the capture home).
$script:SessionRulesWarned = @{}
function Write-SessionRulesWarning($Rules) {
  $msgs = if ($Rules.Unreadable) { @("warning: $($Rules.Path) cannot be read; every session is skipped until it can") } else { @($Rules.Invalid | ForEach-Object { "warning: session rule not usable, every session is skipped until it is fixed: $_" }) }
  foreach ($m in $msgs) {
    if ($script:SessionRulesWarned.ContainsKey($m)) { continue }
    $script:SessionRulesWarned[$m] = $true
    try { Write-RunLog '' 'config' $m 0 $null } catch { }
  }
}

# Returns 'excluded', 'kept', 'timeout' or $null (no rule decides). Reads the head of the transcript line
# by line, and the first line that decides wins: an agent-setting line is matched against keep-agent: then
# agent:, the first real user turn against first:, so a first: match on a turn before the agent-setting
# line excludes the session. Failed rules: 'excluded'. A match that times out: 'timeout' (the callers
# skip the session for now and bar the pass, but never record it as excluded).
function Get-SessionRule([string]$Path, $Rules = $null) {
  if (-not $Rules) { $Rules = Get-SessionRules }
  if ($Rules.Failed) { return 'excluded' }
  if (-not $Path -or -not ($Rules.First.Count + $Rules.Agent.Count + $Rules.Keep.Count)) { return $null }
  try {
    $fs = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    try {
      $n = [int][Math]::Min($fs.Length, 1MB)
      $buf = New-Object byte[] $n
      $got = 0
      while ($got -lt $n) { $r = $fs.Read($buf, $got, $n - $got); if ($r -le 0) { break }; $got += $r }
    } finally { $fs.Close() }
    $lines = $Utf8.GetString($buf, 0, $got) -split "`n"
  } catch { return $null }
  $checkedTurn = $false
  foreach ($l in $lines) {
    if ($l.Contains('"type":"agent-setting"')) {
      try { $a = [string](ConvertFrom-Json -InputObject $l).agentSetting } catch { continue }
      if (-not $a) { continue }
      $k = Test-RuleMatch $Rules.Keep $a
      if ($k -eq 1) { return 'kept' }
      if ($k -eq 0) { $k = Test-RuleMatch $Rules.Agent $a }
      if ($k -eq 2) { return 'timeout' }
      if ($k -eq 1) { return 'excluded' }
    } elseif (-not $checkedTurn -and $l.Contains('"type":"user"') -and -not $l.Contains('"type":"tool_result"')) {
      try { $e = ConvertFrom-Json -InputObject $l } catch { continue }
      if ($e.isMeta -or $e.isSidechain) { continue }
      $t = ([string](Get-BlockText $e.message.content)).Trim()
      if (-not $t -or $t.StartsWith('<') -or $t.StartsWith('Caveat:') -or $t.StartsWith('[Request interrupted')) { continue }
      $checkedTurn = $true
      $k = Test-RuleMatch $Rules.First $t
      if ($k -eq 2) { return 'timeout' }
      if ($k -eq 1) { return 'excluded' }
    }
  }
  $null
}

# A user turn with the user's strip: rules applied: '' when a first: rule matches it or the rules failed;
# $null when a first: or strip: match times out (ConvertTo-Span marks the span, and capture waits).
function Remove-StrippedText([string]$Text, $Rules = $null) {
  if (-not $Rules) { $Rules = Get-SessionRules }
  $t = $Text.Trim()
  if ($Rules.Failed) { return '' }
  $k = Test-RuleMatch $Rules.First $t
  if ($k -eq 2) { return $null }
  if ($k -eq 1) { return '' }
  foreach ($rx in @($Rules.Strip)) {
    try { $t = $rx.Replace($t, '') } catch [Text.RegularExpressions.RegexMatchTimeoutException] { return $null }
  }
  $t.Trim()
}

function Get-BlockText($Content) {
  if ($Content -is [string]) { return $Content }
  (@($Content) | Where-Object { $_.type -eq 'text' } | ForEach-Object { $_.text }) -join "`n"
}

# An episode keeps each tool call as one line, "TOOL: <name>: <what>", at most
# $EpisodeToolChars characters, and never the tool's output. <what> is the first field a person would
# search for (the command, the path, the pattern, ...), else the input as compact JSON.
$EpisodeToolChars = 200
$EpisodeToolFields = @('command', 'file_path', 'notebook_path', 'path', 'pattern', 'url', 'query', 'skill', 'description', 'prompt')
function Format-ToolLine($Block) {
  $what = $null
  $in = $Block.input
  if ($in) {
    foreach ($k in $EpisodeToolFields) {
      if ($in.PSObject.Properties[$k] -and [string]$in.$k) { $what = [string]$in.$k; break }
    }
    if ($null -eq $what) { $what = ConvertTo-Json -Compress -Depth 4 -InputObject $in }
  }
  $line = ('TOOL: ' + [string]$Block.name + ': ' + [string]$what) -replace '\s+', ' '
  $line = $line.Trim()
  if ($line.Length -gt $EpisodeToolChars) { $line = $line.Substring(0, $EpisodeToolChars) }
  $line
}

# A transcript line's `timestamp` (ISO 8601, UTC) as a local DateTime, or $null when absent or not a date.
# (Windows PowerShell leaves the string alone; PowerShell 7 hands over a DateTime already.)
function ConvertTo-LocalTime($V) {
  if ($null -eq $V -or "$V" -eq '') { return $null }
  if ($V -is [datetime]) { return $V.ToLocalTime() }
  $o = [datetimeoffset]::MinValue
  if ([datetimeoffset]::TryParse([string]$V, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AssumeUniversal, [ref]$o)) { return $o.LocalDateTime }
  $null
}

# Keeps what the user typed and what the assistant said. Tool calls, tool results, thinking,
# meta and sidechain lines are dropped. A line that does not parse is skipped, not fatal.
# Text: the last $MaxChars characters of the kept turns (no capture path sends it to a model: Invoke-Extract and Invoke-ExtractFile send Episode sections instead). EpisodeText is
# the same turns, whole, plus one line per tool call: the verbatim record for Episodes\.
# EpisodeTurns is EpisodeText cut into turns: one string per kept transcript entry (a user turn,
# or an assistant entry with its tool lines), so Write-Episode can end each with a block id.
# -Rules: the session rules to strip with (default: the user's file). RuleTimeout: a rule match timed out on
# a user turn, so the span is incomplete and must not be captured.
function ConvertTo-Span([string[]]$Lines, $Rules = $null) {
  $sb = New-Object Text.StringBuilder
  $ep = New-Object Text.StringBuilder
  $turns = New-Object Collections.Generic.List[string]
  $span = @{ Entrypoint = $null; SessionId = $null; Cwd = $null; UserCount = 0; Text = ''; EpisodeText = ''; EpisodeTurns = @(); FirstTs = $null; EpFirstTs = $null; RuleTimeout = $false }
  $rules = if ($Rules) { $Rules } else { Get-SessionRules }
  foreach ($l in $Lines) {
    if ($l.Contains('"type":"tool_result"')) { continue }
    try { $e = ConvertFrom-Json -InputObject $l } catch { continue }
    if (-not $span.Entrypoint -and $e.entrypoint) { $span.Entrypoint = [string]$e.entrypoint }
    if (-not $span.SessionId -and $e.sessionId) { $span.SessionId = [string]$e.sessionId }
    if (-not $span.Cwd -and $e.cwd) { $span.Cwd = [string]$e.cwd }
    # A compaction summary is written by Claude Code, not typed by the user.
    if ($e.isMeta -or $e.isSidechain -or $e.isCompactSummary) { continue }
    if ($e.type -eq 'user') {
      $t = [string](Get-BlockText $e.message.content)
      $trim = $t.Trim()
      if (-not $trim) { continue }
      $skip = $false
      foreach ($p in $SkipUserPrefixes) { if ($trim.StartsWith($p)) { $skip = $true } }
      if ($skip) { continue }
      $trim = Remove-StrippedText $trim $rules
      if ($null -eq $trim) { $span.RuleTimeout = $true; continue }
      if (-not $trim) { continue }
      $span.UserCount++
      [void]$sb.Append('USER: ').Append($trim).Append("`n`n")
      [void]$ep.Append('USER: ').Append($trim).Append("`n`n")
      $turns.Add('USER: ' + $trim)
      if (-not $span.FirstTs) { $span.FirstTs = ConvertTo-LocalTime $e.timestamp }
    } elseif ($e.type -eq 'assistant') {
      $t = ([string](Get-BlockText $e.message.content)).Trim()
      $turn = @()
      if ($t) {
        if (-not $span.FirstTs) { $span.FirstTs = ConvertTo-LocalTime $e.timestamp }
        [void]$sb.Append('ASSISTANT: ').Append($t).Append("`n`n")
        [void]$ep.Append('ASSISTANT: ').Append($t).Append("`n`n")
        $turn += 'ASSISTANT: ' + $t
      }
      if ($e.message.content -isnot [string]) {
        foreach ($b in @($e.message.content)) {
          if ($b -and $b.type -eq 'tool_use') {
            if (-not $span.FirstTs) { $span.FirstTs = ConvertTo-LocalTime $e.timestamp }
            $tl = Format-ToolLine $b
            [void]$ep.Append($tl).Append("`n`n")
            $turn += $tl
          }
        }
      }
      if ($turn.Count) { $turns.Add($turn -join "`n`n") }
    }
  }
  $text = $sb.ToString()
  if ($text.Length -gt $MaxChars) { $text = $text.Substring($text.Length - $MaxChars) }
  $span.Text = $text
  $span.EpisodeText = $ep.ToString()
  $span.EpisodeTurns = $turns.ToArray()
  $span
}

# ---- redaction ----------------------------------------------------------------------------
# Runs before anything leaves the script. Order matters: private blocks first, then key=value
# pairs and URL credentials (value only), then bare token shapes.
$RedactRules = @(
  @('(?s)<private>.*?</private>', '[REDACTED]'),
  # Episodes keep command lines, so the shapes commands carry are covered too.
  @('(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----(?:.*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|[A-Za-z0-9+/=\s]*)', '[REDACTED]'),
  @('(?i)\b([a-z0-9_]*?(?:api_?key|token|secret|password|passwd|passphrase|access_key|secret_key|_pass|_pwd))(\s*[:=\uff1a]\s*)("(?:[^"\\]|\\.)*"|''[^'']*''|[^\s;,"'']+)', '$1$2[REDACTED]'),
  @('(?i)("[a-z0-9_\-]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[a-z0-9_\-]*"\s*:\s*)"(?:[^"\\]|\\.)*"', '$1"[REDACTED]"'),
  # Python-dict keys, docker's "auth", Basic auth, API Management keys, command lines, SAS sig=.
  @('(?i)(''[a-z0-9_\-]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[a-z0-9_\-]*''\s*:\s*)''[^'']*''', '$1''[REDACTED]'''),
  @('(?i)("auth"\s*:\s*)"[^"]*"', '$1"[REDACTED]"'),
  @('(?i)(\bauthorization\s*:\s*basic\s+)[A-Za-z0-9+/=]+', '$1[REDACTED]'),
  @('(?i)(\b[a-z0-9\-]*subscription-?key\s*[:=]\s*)("[^"]*"|''[^'']*''|[^\s;,"'']+)', '$1[REDACTED]'),
  @('(\b(?:docker\s+login|sshpass)\b[^\r\n]*?\s-p\s*)("[^"]*"|''[^'']*''|[^\s"'']+)', '$1[REDACTED]'),
  @('(?i)(\bnet\s+use\b[^\r\n]*?/user:\S+\s+)("[^"]*"|''[^'']*''|[^\s/"'']\S*)', '$1[REDACTED]'),
  @('(?i)(\blogin\s+\S+\s+password\s+)(\S+)', '$1[REDACTED]'),
  @('(?im)^(\s*password\s+)(\S+)(?=\s*$)', '$1[REDACTED]'),
  @('(?i)(\bConvertTo-SecureString(?:\s+-(?:String|AsPlainText|Force)\b)*\s+)("[^"]*"|''[^'']*''|[^\s"''\-]\S*)', '$1[REDACTED]'),
  @('(?i)([?&]sig=)[^&\s"'']+', '$1[REDACTED]'),
  @('(?i)(--(?:password|passwd|pass|token|auth-token|api-?key|secret|client-secret)(?:=|\s+))("[^"]*"|''[^'']*''|[^\s"'']+)', '$1[REDACTED]'),
  # PowerShell -Password, JSON "pass", PHP =>, .NET <add key value>, XML <password>,
  # Authorization: token, query ?pass=, a token as URL user, az login -p, redis-cli -a, French mot de
  # passe / MDP, Telegram bot, SendGrid and PuTTY keys.
  @('(?i)(\s-(?:Password|Passwd|PlainTextPassword|Token|AccessToken|ApiKey|Secret|ClientSecret)\s+)("[^"]*"|''[^'']*''|[^\s"''$(\-]\S*)', '$1[REDACTED]'),
  @('(?i)("(?:pass|pw|mdp)"\s*:\s*)"(?:[^"\\]|\\.)*"', '$1"[REDACTED]"'),
  @('(?i)((["''])(?:[a-z0-9_\-]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[a-z0-9_\-]*|pass|pw)\2\s*=>\s*)("(?:[^"\\]|\\.)*"|''(?:[^''\\]|\\.)*'')', '$1[REDACTED]'),
  @('(?i)(<add\s+key\s*=\s*"[^"]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[^"]*"\s+value\s*=\s*")[^"]*', '$1[REDACTED]'),
  @('(?i)(<(password|passwd|pwd|secret|token|api_?key|apikey|passphrase|private_?key|client_?secret|access_?token)>)[^<]+(</\2>)', '$1[REDACTED]$3'),
  @('(?i)(\bauthorization\s*:\s*(?:token|apikey|api-key|key|sso-key|sharedkey)\s+)[^\s"'']+', '$1[REDACTED]'),
  @('(?i)([?&](?:pass|password|passwd|pwd|pw|token|access_token|refresh_token|api_?key|apikey|secret|client_secret|key)=)[^&\s"''#]+', '$1[REDACTED]'),
  @('(?i)\b(https?://)[A-Za-z0-9_\-]{20,}@', '$1[REDACTED]@'),
  @('(\b(?:az\s+login\b[^\r\n]*?\s-p|redis-cli\b[^\r\n]*?\s-a)\s+)("[^"]*"|''[^'']*''|[^\s"'']+)', '$1[REDACTED]'),
  @('(?i)\b([a-z0-9_]*?mdp|mot\s+de\s+passe)(\s*[:=\uff1a]\s*)("(?:[^"\\]|\\.)*"|''[^'']*''|[^\s;,"'']+)', '$1$2[REDACTED]'),
  @('\b\d{8,10}:[A-Za-z0-9_\-]{35}\b', '[REDACTED]'),
  @('\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}', '[REDACTED]'),
  @('(Private-Lines:\s*\d+)(?:\r?\n[A-Za-z0-9+/=]+(?![^\r\n]))+', '$1 [REDACTED]'),
  @('(\bcurl\b[^\r\n]*?\s(?:-u|--user)\s+)([^\s:]+):(\S+)', '$1$2:[REDACTED]'),
  @('(?i)\b((?:AccountKey|SharedAccessKey)=)[^;\s]+', '$1[REDACTED]'),
  @('(?i)(https://hooks\.slack\.com/services/)[A-Za-z0-9/_\-]+', '$1[REDACTED]'),
  @('(?i)(https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/)[A-Za-z0-9/_\-]+', '$1[REDACTED]'),
  @('(\bmysql(?:dump|admin)?\b[^\r\n]*?\s-p)([^\s-][^\s]*)', '$1[REDACTED]'),
  @('(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)(\s*[:=\uff1a]\s*)("(?:[^"\\]|\\.)*"|''[^'']*''|[^\s;,"'']+)', '$1$2[REDACTED]'),
  @('\bAIza[0-9A-Za-z_\-]{30,}', '[REDACTED]'),
  @('\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}', '[REDACTED]'),
  @('\bglpat-[A-Za-z0-9_\-]{20,}', '[REDACTED]'),
  @('\bhf_[A-Za-z0-9]{30,}', '[REDACTED]'),
  @('\bnpm_[A-Za-z0-9]{30,}', '[REDACTED]'),
  @('\bgithub_pat_[A-Za-z0-9_]{20,}', '[REDACTED]'),
  @('\b(?:whsec_[A-Za-z0-9+/=]{16,}|GOCSPX-[A-Za-z0-9_\-]{16,}|ya29\.[A-Za-z0-9_\-]{16,}|xapp-[A-Za-z0-9\-]{16,}|glsa_[A-Za-z0-9_]{20,})', '[REDACTED]'),
  @('(?i)\b([a-z][a-z0-9+.\-]*://)[^\s:/@]+:[^\s@/]+@', '$1[REDACTED]@'),
  @('sk-ant-[A-Za-z0-9_\-]{10,}', '[REDACTED]'),
  @('\bsk-[A-Za-z0-9_\-]{16,}', '[REDACTED]'),
  @('\bgh[pousr]_[A-Za-z0-9]{20,}', '[REDACTED]'),
  @('\bxox[abposr]-[A-Za-z0-9\-]{10,}', '[REDACTED]'),
  @('\bAKIA[0-9A-Z]{16}\b', '[REDACTED]'),
  @('\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}', '[REDACTED]'),
  @('(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{8,}=*', 'Bearer [REDACTED]')
)
# A catch-all behind the deny-list, which always trails new shapes. A token of 20+
# characters with letters and digits and entropy >= 3.0 is redacted when a secret-ish word ends within 16 characters
# before it on its line; one of 32+ characters with upper case, lower case and digits and entropy >= 4.2 anywhere
# outside a URL. Exempt: 40-hex git SHAs, UUIDs, sha512- integrity hashes, data: URI payloads, slug and path shapes.
# Same code and numbers as meridian_redact.redact_entropy; tests/test_meridian_entropy.py compares both outputs.
$EntropyToken = [regex]'(?<![A-Za-z0-9+/_\-])[A-Za-z0-9+/_\-]{20,}={0,2}(?![A-Za-z0-9+/_\-=])'
$EntropyWord = [regex]'(?i)(?:key|keys|token|tokens|secret|secrets|pass|password|passwd|passphrase|pwd|auth|authorization|credential|credentials|bearer|sig|signature|mdp|mot\s+de\s+passe)(?![A-Za-z])(?=.{0,16}$)'
$EntropyExempt = [regex]'^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[Ss][Hh][Aa][0-9]+-.*)$'
$EntropyPiece = [regex]'^(?:[A-Za-z]+|[A-Za-z]{0,12}[0-9]{1,6}|[0-9]+[A-Za-z]{0,3}|.{1,3})$'
$EntropyDriveBefore = [regex]'(?:^|[^A-Za-z0-9])[A-Za-z]:$'
$EntropyHexPiece = [regex]'^[0-9a-f]{7,64}$'
# A path piece that reads as words: lower case, Capitalised or CamelCase with every hump 3+ letters, or 3+ capitals.
$EntropyWordy = [regex]'^(?:(?:[A-Z][a-z]{2,}|[a-z]{3,})+|[A-Z]{3,})$'
function Get-Entropy([string]$s) {
  $counts = New-Object int[] 128
  foreach ($ch in $s.ToCharArray()) { $counts[[int]$ch]++ }
  $n = $s.Length
  $e = 0.0
  foreach ($c in $counts) { if ($c) { $p = $c / $n; $e -= $p * [Math]::Log($p, 2) } }
  $e
}
function Test-SlugToken([string]$Core, [bool]$NearWord = $false) {
  $pieces = @([regex]::Split($Core, '[-_/+=]+') | Where-Object { $_ })
  # A path, random folder names and all: 2+ pieces of only letters, every one word-like, and no "+" (base64). Never a path
  # right after a secret word.
  if (-not $NearWord -and $Core.Contains('/') -and -not $Core.Contains('+')) {
    $letters = @($pieces | Where-Object { $_ -cmatch '^[A-Za-z]{3,}$' })
    if ($letters.Count -ge 2 -and @($letters | Where-Object { -not $EntropyWordy.IsMatch($_) }).Count -eq 0) { return $true }
  }
  foreach ($p in $pieces) {
    if (-not ($EntropyPiece.IsMatch($p) -or ($pieces.Count -gt 1 -and $EntropyHexPiece.IsMatch($p)))) { return $false }
  }
  $true
}
function Protect-Entropy([string]$Text) {
  $EntropyToken.Replace($Text, [Text.RegularExpressions.MatchEvaluator]{
    param($m)
    $tok = $m.Value
    $core = $tok.TrimEnd('=')
    $ls = if ($m.Index -gt 0) { $Text.LastIndexOf("`n", $m.Index - 1) + 1 } else { 0 }
    $before = $Text.Substring($ls, $m.Index - $ls)
    $nearTxt = if ($before.Length -gt 64) { $before.Substring($before.Length - 64) } else { $before }
    $nearWord = $EntropyWord.IsMatch($nearTxt)
    # "C:" then a path: a Windows path whose own words ("PASS" in a log name) are not a secret's label.
    if ($nearWord -and $core.StartsWith('/') -and $EntropyDriveBefore.IsMatch($before)) { $nearWord = $false }
    if ($EntropyExempt.IsMatch($core) -or (Test-SlugToken $core $nearWord) -or $before.EndsWith('base64,', [StringComparison]::Ordinal)) { return $tok }
    $upper = $core -cmatch '[A-Z]'; $lower = $core -cmatch '[a-z]'; $digit = $core -cmatch '[0-9]'
    $e = Get-Entropy $core
    if ($core.Length -ge 20 -and ($upper -or $lower) -and $digit -and $e -ge 3.0 -and $nearWord) { return '[REDACTED]' }
    if ($core.Length -ge 32 -and $upper -and $lower -and $digit -and $e -ge 4.2 -and -not ($before -match '://\S*$')) { return '[REDACTED]' }
    $tok
  })
}
function Protect-Text([string]$Text) {
  foreach ($r in $RedactRules) { $Text = [regex]::Replace($Text, $r[0], $r[1]) }
  Protect-Entropy $Text
}

# ---- ledger, lock, pending ----------------------------------------------------------------
# One ledger file per session, so concurrent workers never rewrite each other's state:
#   ep   bytes of the transcript already examined for the Episode (written, or skipped on purpose);
#   ex   bytes already extracted: every Episode section that ends at or before ex has been through
#        Invoke-Extract (or had nothing to extract);
#   exp  pieces of the next section (the one that starts at ex) already done, so a failed extract
#        resumes after them and never sends one twice, even when the nightly has deleted its file;
#   offset, seen  kept from older ledgers (no ex); a v 2 write sets offset = ex and seen = ep.
# A ledger with no ex is an older one. On its first read ep = ex = max(ep, offset, seen) (a missing
# field counts as 0), offset and seen are kept, and it is written back as v 2: everything examined before
# then counts as captured and digested, so only bytes a session gains later are written or extracted.
# The ledger folder is <capture home>\ledger, or the backfill's -LedgerDir while a backfill runs, so a
# scratch run never touches the real one. Session locks live in a locks folder next to it. LedgerReadOnly: an older
# ledger is not written back on read (the backfill's selection, and its dry run, only read).
$script:LedgerDirOverride = ''
$script:LedgerReadOnly = $false
function Get-LedgerDir { if ($script:LedgerDirOverride) { $script:LedgerDirOverride } else { Join-Path (Get-CapHome) 'ledger' } }
function Get-LedgerPath([string]$SessionId) { Join-Path (Get-LedgerDir) "$SessionId.json" }
function Get-LockPath([string]$SessionId) { Join-Path (Split-Path -Parent (Get-LedgerDir)) "locks\$SessionId.lock" }
# The due check's clock. MERIDIAN_MEM_CAPTURE_NOW (an ISO time) replaces it, for the trigger test's fixture only.
# Honoured only with MERIDIAN_MEM_CAPTURE_TEST=1 as well, so a stray value cannot freeze the triggers; a value that does
# not parse is ignored with a warning (stderr), never hiding the watchdog lines.
function Get-Now {
  $now = Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_NOW'
  if ($now -and (Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_TEST') -eq '1') {
    $t = [datetime]::MinValue
    if ([datetime]::TryParse($now, [ref]$t)) { return $t }
    Write-Warning "MERIDIAN_MEM_CAPTURE_NOW is not a time; using the real clock"
  }
  Get-Date
}
function Get-Ledger([string]$SessionId) {
  $f = Get-LedgerPath $SessionId
  if (Test-Path -LiteralPath $f) {
    try {
      $text = Read-Text $f
      $j = ConvertFrom-Json -InputObject $text
      $num = { param($n) if ($j.PSObject.Properties[$n] -and $null -ne $j.$n) { [long]$j.$n } else { [long]0 } }
      $l = [pscustomobject]@{ offset = (& $num 'offset'); seen = (& $num 'seen'); ep = (& $num 'ep'); ex = (& $num 'ex'); exp = [int](& $num 'exp')
                             tmo = [int](& $num 'tmo'); tmoAt = $(if ($j.PSObject.Properties['tmoAt']) { [string]$j.tmoAt } else { '' }) }
      if (-not $j.PSObject.Properties['ex']) {
        $m = [Math]::Max($l.ep, [Math]::Max($l.offset, $l.seen))
        $l.ep = $m; $l.ex = $m; $l.exp = 0
        # Written back only if no other process rewrote it meanwhile (a worker that read it first wins).
        # A failed write-back is retried at the next read; the values above hold either way.
        try { if (-not $script:LedgerReadOnly -and (Read-Text $f) -ceq $text) { Set-Ledger $SessionId $m $m 0 $l.offset $l.seen $l.tmo $l.tmoAt } } catch { }
      }
      return $l
    } catch { }
  }
  [pscustomobject]@{ offset = [long]0; seen = [long]0; ep = [long]0; ex = [long]0; exp = 0; tmo = 0; tmoAt = '' }
}
# A v 2 ledger. -Offset and -Seen default to -Ex and -Ep (only the rule for old ledgers keeps other values).
# -Tmo: how many times in a row a rule match timed out on this session. Any other write
# leaves it out, which resets it to 0.
function Set-Ledger([string]$SessionId, [long]$Ep, [long]$Ex, [int]$Exp = 0, [long]$Offset = -1, [long]$Seen = -1, [int]$Tmo = 0, [string]$TmoAt = '') {
  if ($Offset -lt 0) { $Offset = $Ex }
  if ($Seen -lt 0) { $Seen = $Ep }
  $o = [ordered]@{ v = 2; offset = $Offset; seen = $Seen; ep = $Ep; ex = $Ex }
  if ($Exp -gt 0) { $o['exp'] = $Exp }
  if ($Tmo -gt 0) { $o['tmo'] = $Tmo; if ($TmoAt) { $o['tmoAt'] = $TmoAt } }
  $o['ts'] = (Get-Date).ToString('o')
  Write-Text (Get-LedgerPath $SessionId) (ConvertTo-Json -Compress -InputObject $o)
}
# The Episode mark moves to $End without writing anything for the bytes before it. A pending extract (ex
# behind ep) is kept; with none pending, ex moves too, since those bytes have no section to extract.
# -Drop: ex moves to $End as well (the session is excluded: nothing more of it is extracted).
function Skip-LedgerTo([string]$SessionId, $Led, [long]$End, [switch]$Drop) {
  if ($Drop -or $Led.ex -ge $Led.ep) { Set-Ledger $SessionId $End $End }
  else { Set-Ledger $SessionId $End $Led.ex $Led.exp }
}
# A rule match timed out. The ledger is kept (a later sweep retries) and the count goes up;
# the 3rd counted timeout gives up: the ledger moves to the end, so Find-Pending stops returning it.
# Only a timeout at least $SessionRuleTimeoutGapMin minutes after the last counted one counts, so a
# burst of SessionStarts under load cannot use up the 3 tries. The count resets on any other ledger write (not on a
# failed:* capture that writes none), and the give-up is named by Get-CaptureHealthLine.
$SessionRuleTimeoutMax = 3
$SessionRuleTimeoutGapMin = 10
function Skip-RuleTimeout([string]$SessionId, $Led, [long]$End) {
  $now = Get-Date
  $last = [datetime]::MinValue
  if ($Led.tmo -gt 0 -and $Led.tmoAt -and [datetime]::TryParse($Led.tmoAt, [ref]$last) -and ($now - $last).TotalMinutes -lt $SessionRuleTimeoutGapMin) {
    return 'skipped:session-rule-timeout'   # too soon after the last counted one: not counted
  }
  $tmo = $Led.tmo + 1
  if ($tmo -ge $SessionRuleTimeoutMax) {
    Skip-LedgerTo $SessionId $Led $End
    return 'skipped:session-rule-timeout-gave-up'
  }
  Set-Ledger $SessionId $Led.ep $Led.ex $Led.exp $Led.offset $Led.seen $tmo $now.ToString('o')
  'skipped:session-rule-timeout'
}

# SessionEnd can race a catch-up sweep for the same session; the second worker backs off.
function Enter-Lock([string]$SessionId) {
  $f = Get-LockPath $SessionId
  $d = Split-Path -Parent $f
  if (-not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
  if (Test-Path -LiteralPath $f) {
    if (((Get-Date) - (Get-Item -LiteralPath $f).LastWriteTime).TotalMinutes -lt 15) { return $false }
    Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
  }
  try {
    $fs = [IO.File]::Open($f, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    $fs.Close()
    return $true
  } catch { return $false }
}
function Test-Locked([string]$SessionId) {
  $f = Get-LockPath $SessionId
  (Test-Path -LiteralPath $f) -and (((Get-Date) - (Get-Item -LiteralPath $f).LastWriteTime).TotalMinutes -lt 15)
}
function Exit-Lock([string]$SessionId) {
  Remove-Item -LiteralPath (Get-LockPath $SessionId) -Force -ErrorAction SilentlyContinue
}

function Get-Transcripts {
  $root = Get-ProjectsRoot
  if (-not (Test-Path -LiteralPath $root)) { return @() }
  @(Get-ChildItem -LiteralPath $root -Recurse -Filter '*.jsonl' -File -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\subagents\\' })
}

# Transcripts with work waiting, oldest first. Each comes back with two flags:
#   Episode      Length > ep, and the session has been idle $EpisodeIdleMinutes (15): its Episode is due,
#                which needs no model;
#   ExtractIdle  idle $IdleHours (2 h): an extract may run now (when ep > ex, after the Episode).
# A transcript is listed when its Episode is due, or when it is idle 2 h with ep > ex. A session that has
# ended is extracted by its SessionEnd worker at once; the sweep is the retry. MERIDIAN_MEM_CAPTURE_IDLE_HOURS
# replaces 2 h, and the Episode wait is never longer than it.
function Find-Pending([double]$IdleHours = 2, [int]$Max = 3, [double]$EpisodeIdleMinutes = 15) {
  $idle = Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_IDLE_HOURS'
  if (-not $PSBoundParameters.ContainsKey('IdleHours') -and $idle) { $IdleHours = [double]$idle }
  $epMin = [Math]::Min($EpisodeIdleMinutes, $IdleHours * 60)
  $now = Get-Date
  @(Get-Transcripts | ForEach-Object {
      $idle = ($now - $_.LastWriteTime).TotalMinutes
      if ($idle -lt $epMin) { return }
      $l = Get-Ledger $_.BaseName
      $episode = $_.Length -gt $l.ep
      $long = $idle -ge $IdleHours * 60
      if ($episode -or ($long -and $l.ep -gt $l.ex)) {
        $_ | Add-Member -NotePropertyName Episode -NotePropertyValue $episode -Force -PassThru |
          Add-Member -NotePropertyName ExtractIdle -NotePropertyValue $long -Force -PassThru
      }
    } |
    Sort-Object LastWriteTime |
    Select-Object -First $Max)
}

# Install-time: start every existing transcript at its current size, so only new work is captured.
function Initialize-Ledger {
  $n = 0
  foreach ($f in Get-Transcripts) {
    if (Test-Path -LiteralPath (Get-LedgerPath $f.BaseName)) { continue }
    Set-Ledger $f.BaseName $f.Length $f.Length
    $n++
  }
  $n
}

# ---- the model call -----------------------------------------------------------------------
# Order: explicit override, claude.exe on PATH, an npm install's claude.cmd on PATH, the native
# installer's ~\.local\bin, the npm package under %APPDATA%\npm, then the desktop app's bundled copy
# (MSIX-virtualised under LocalAppData\Packages\Claude_*, or plain under AppData\Roaming). A set
# override that does not exist is an error, never a silent fallback.
$NpmClaudeExe = 'node_modules\@anthropic-ai\claude-code\bin\claude.exe'
# An npm claude.cmd shim: the claude.exe it starts (named in the shim, relative to its folder), else
# the shim itself (an older package runs a script through node; the shim still starts it, and the node.exe
# it names is not Claude Code).
function Resolve-ClaudeShim([string]$Shim) {
  $dir = Split-Path -Parent $Shim
  $rel = @()
  try { $rel += @([regex]::Matches([IO.File]::ReadAllText($Shim), '%~?dp0%?\\?([^"%\r\n]*?\bclaude\.exe)') | ForEach-Object { $_.Groups[1].Value }) } catch { }
  foreach ($r in @($rel) + $NpmClaudeExe) {
    $p = Join-Path $dir $r
    if (Test-Path -LiteralPath $p -PathType Leaf) { return [IO.Path]::GetFullPath($p) }
  }
  $Shim
}
function Find-Claude {
  $given = Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_CLAUDE'
  if ($given) {
    # A relative override would be read from the current folder.
    if ($given -match '^([A-Za-z]:[\\/]|[\\/]{2})' -and (Test-Path -LiteralPath $given)) { return $given }
    return $null
  }
  $c = Get-Command claude.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) { return $c.Source }
  $c = Get-Command claude.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) { return Resolve-ClaudeShim $c.Source }
  $local = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
  if (Test-Path -LiteralPath $local) { return $local }
  if ($env:APPDATA) {
    $npm = Join-Path $env:APPDATA "npm\$NpmClaudeExe"
    if (Test-Path -LiteralPath $npm) { return $npm }
  }
  $roots = @(Join-Path $env:APPDATA 'Claude\claude-code')
  $roots += @(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Packages') -Directory -Filter 'Claude_*' -ErrorAction SilentlyContinue |
    ForEach-Object { Join-Path $_.FullName 'LocalCache\Roaming\Claude\claude-code' })
  $exe = @($roots | Where-Object { Test-Path -LiteralPath $_ } |
    ForEach-Object { Get-ChildItem -LiteralPath $_ -Recurse -Filter 'claude.exe' -File -ErrorAction SilentlyContinue }) |
    Sort-Object -Descending {
      # ...\claude-code\<version>\<hash>\claude.exe
      $v = New-Object Version 0, 0
      [void][Version]::TryParse((Split-Path -Leaf (Split-Path -Parent (Split-Path -Parent $_.FullName))), [ref]$v)
      $v
    } | Select-Object -First 1
  if ($exe) { return $exe.FullName }
  $null
}

# Flags from the spec plus --no-session-persistence: the child writes no transcript, so it can
# never be captured itself. The prompt goes on stdin, never on the command line.
$ChildArgs = '-p --model sonnet --tools "" --disable-slash-commands --strict-mcp-config --no-session-persistence --output-format json --settings "{\"disableAllHooks\":true}"'
# What a signed-out claude -p prints before it exits non-zero ("Not logged in", "Invalid API key ... /login").
$SignedOutPattern = '(?i)not logged in|please run /login|invalid api key|oauth token has expired|run .?claude login'
# Any of these routes billing away from the subscription; CLAUDE_CODE_USE_* is a prefix wipe.
$ScrubNames = @('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL')

# `claude -p --output-format json` prints one result object (older builds: an array of events) with
# the answer in `result` and the token counts in `usage`. Returns the answer text and the counts
# (In = input_tokens, Out = output_tokens, CacheRead = cache_read_input_tokens,
# CacheCreate = cache_creation_input_tokens). Anything that is not
# that JSON (a plain-text answer, an error message) comes back untouched with Tokens = $null.
function ConvertFrom-ClaudeJson([string]$Raw) {
  $plain = @{ Text = $Raw; Tokens = $null }
  $t = if ($null -eq $Raw) { '' } else { $Raw.Trim() }
  if (-not $t) { return $plain }
  $obj = $null
  $stray = $false
  foreach ($cand in @($t, $(if ($t.IndexOf('{') -ge 0 -and $t.LastIndexOf('}') -gt $t.IndexOf('{')) { $t.Substring($t.IndexOf('{'), $t.LastIndexOf('}') - $t.IndexOf('{') + 1) }))) {
    if (-not $cand) { continue }
    try { $obj = ConvertFrom-Json -InputObject $cand; break } catch { $obj = $null; $stray = $true }
  }
  if ($null -eq $obj) { return $plain }
  $res = $null
  # Text around the JSON (the first-{-to-last-} fallback) only counts for a real result event: a plain
  # answer that merely quotes {"result": ...} must come back untouched.
  foreach ($e in @($obj)) {
    if ($e -and $e.PSObject.Properties.Name -contains 'result' -and (-not $stray -or $e.type -eq 'result')) { $res = $e }
  }
  if ($null -eq $res) { return $plain }
  $u = $res.usage
  $n = { param($v) if ($null -eq $v) { $null } else { [long]$v } }
  @{ Text = [string]$res.result
     Tokens = @{ In = (& $n $u.input_tokens); Out = (& $n $u.output_tokens); CacheRead = (& $n $u.cache_read_input_tokens); CacheCreate = (& $n $u.cache_creation_input_tokens) } }
}

# -Arguments: another script can reuse this child launcher with its own flags.
function Invoke-Summarise([string]$Exe, [string]$Prompt, [int]$TimeoutSec = 300, [string]$Arguments = $ChildArgs) {
  $psi = New-Object Diagnostics.ProcessStartInfo
  $psi.FileName = $Exe
  $psi.Arguments = $Arguments
  $psi.UseShellExecute = $false
  $psi.CreateNoWindow = $true
  $psi.RedirectStandardInput = $true; $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
  $psi.StandardOutputEncoding = $Utf8; $psi.StandardErrorEncoding = $Utf8
  foreach ($k in @($psi.EnvironmentVariables.Keys)) {
    if ($ScrubNames -contains $k -or $k -like 'CLAUDE_CODE_USE_*') { $psi.EnvironmentVariables.Remove($k) }
  }
  foreach ($n in 'MERIDIAN_MEM_CAPTURE_CHILD', $MeridianEnvBefore['MERIDIAN_MEM_CAPTURE_CHILD']) { $psi.EnvironmentVariables[$n] = '1' }
  # Process.Start builds the stdin writer from Console.InputEncoding; a UTF-8 console encoding
  # writes a BOM ahead of the prompt. Swap in BOM-less UTF-8 for the call (no console: ignored).
  $inEnc = $null
  try { $inEnc = [Console]::InputEncoding; [Console]::InputEncoding = $Utf8 } catch { $inEnc = $null }
  try { $p = [Diagnostics.Process]::Start($psi) }
  finally { if ($inEnc) { try { [Console]::InputEncoding = $inEnc } catch { } } }
  $out = $p.StandardOutput.ReadToEndAsync()
  $err = $p.StandardError.ReadToEndAsync()
  # .NET Framework has no StandardInputEncoding: write UTF-8 bytes to the raw stream.
  try {
    $bytes = $Utf8.GetBytes($Prompt)
    $p.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $p.StandardInput.BaseStream.Flush()
    $p.StandardInput.Close()
  } catch { }
  if (-not $p.WaitForExit($TimeoutSec * 1000)) {
    & taskkill.exe /PID $p.Id /T /F 2>$null | Out-Null
    return @{ ExitCode = -1; Out = ''; Err = 'timeout'; TimedOut = $true }
  }
  $p.WaitForExit()
  # Parse only what asked for the single-result JSON: a caller with its own flags (stream-json) reads
  # the raw output itself.
  if ($Arguments -match '--output-format\s+json(\s|$)') {
    $parsed = ConvertFrom-ClaudeJson ([string]$out.Result)
    return @{ ExitCode = $p.ExitCode; Out = $parsed.Text; Err = $err.Result; TimedOut = $false; Tokens = $parsed.Tokens }
  }
  @{ ExitCode = $p.ExitCode; Out = [string]$out.Result; Err = $err.Result; TimedOut = $false; Tokens = $null }
}

# ---- capture exclusion ---------------------------------------
# The user's own setting, never shipped with rules: <capture home>\capture-exclude.txt, one rule a line, '#'
# comments. A folder or glob (* and ?): sessions there or below, or in a worktree of a repo whose main checkout
# is, are never captured. remote:<glob>: sessions in a repo (or its worktree) with a matching remote URL. A
# .nocapture file in the folder or any folder above it (or above the main checkout of its worktree) does the
# same. Such a session gets no episode and no inbox capture; its ledger moves on. The recall hook reads the same
# file and injects no episode recorded there (_capture_excluded in hooks/obsidian-recall.py, same rules;
# tests/test_meridian_capture_exclude.py compares both).
$CaptureExcludeFile = 'capture-exclude.txt'
$NoCaptureMarker = '.nocapture'
function Get-RepoRoot([string]$Dir) {
  for ($d = $Dir; $d; $d = [IO.Path]::GetDirectoryName($d)) {
    if (Test-Path -LiteralPath (Join-Path $d '.git')) { return $d }
  }
  $null
}
# The config of the repo rooted at $Root; a .git file (worktree, submodule) is followed: gitdir:, then commondir.
function Get-RepoConfig([string]$Root) {
  $dot = Join-Path $Root '.git'
  if (Test-Path -LiteralPath $dot -PathType Container) { $gitdir = $dot }
  else {
    try { $txt = Read-Text $dot } catch { return $null }
    $m = [regex]::Match($txt, '^\s*gitdir:\s*(.+?)\s*$')
    if (-not $m.Success) { return $null }
    $gitdir = $m.Groups[1].Value
    if (-not [IO.Path]::IsPathRooted($gitdir)) { $gitdir = Join-Path $Root $gitdir }
    $common = ''
    try { $common = (Read-Text (Join-Path $gitdir 'commondir')).Trim() } catch { }
    if ($common) { $gitdir = if ([IO.Path]::IsPathRooted($common)) { $common } else { Join-Path $gitdir $common } }
  }
  $cfg = Join-Path $gitdir 'config'
  if (Test-Path -LiteralPath $cfg -PathType Leaf) { $cfg } else { $null }
}
# The main checkout of the repo rooted at $Root ($Root itself unless it is a worktree); $null for a bare repo.
function Get-MainCheckout([string]$Root) {
  $cfg = Get-RepoConfig $Root
  if (-not $cfg) { return $null }
  $common = [IO.Path]::GetFullPath((Split-Path -Parent $cfg))
  if ((Split-Path -Leaf $common) -ine '.git') { return $null }
  Split-Path -Parent $common
}
# The rule file as text: a BOM decides (UTF-8, UTF-16 LE or BE; `>` and Out-File in Windows PowerShell 5.1 write UTF-16 LE),
# a NUL byte with no BOM means UTF-16 LE, anything else is UTF-8 with bad bytes replaced (the lines that can be read are
# still read). Same decoding as _decode_rules in hooks/obsidian-recall.py.
function ConvertFrom-RuleBytes([byte[]]$b) {
  if ($b.Length -ge 2 -and $b[0] -eq 0xFF -and $b[1] -eq 0xFE) { return [Text.Encoding]::Unicode.GetString($b, 2, $b.Length - 2) }
  if ($b.Length -ge 2 -and $b[0] -eq 0xFE -and $b[1] -eq 0xFF) { return [Text.Encoding]::BigEndianUnicode.GetString($b, 2, $b.Length - 2) }
  if ($b.Length -ge 3 -and $b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF) { return $Utf8.GetString($b, 3, $b.Length - 3) }
  $head = @($b | Select-Object -First 400)
  if ($head -contains 0) { return [Text.Encoding]::Unicode.GetString($b) }
  $Utf8.GetString($b)
}
# One rule as a user writes it: trimmed, Explorer's surrounding quotes dropped, %VAR% and a leading ~ expanded.
function ConvertTo-CleanRule([string]$Line) {
  $r = $Line.Trim()
  if ($r.Length -ge 2 -and $r[0] -eq $r[$r.Length - 1] -and ($r[0] -eq '"' -or $r[0] -eq "'")) { $r = $r.Substring(1, $r.Length - 2).Trim() }
  $r = [regex]::Replace($r, '%([A-Za-z0-9_]+)%', { param($m) $v = [Environment]::GetEnvironmentVariable($m.Groups[1].Value); if ($null -ne $v) { $v } else { $m.Value } })
  if ($r -eq '~' -or $r.StartsWith('~/') -or $r.StartsWith('~\')) { $r = $env:USERPROFILE + $r.Substring(1) }
  $r
}
# remote:, a rooted path (drive letter, UNC, leading slash) or a glob that starts with * - anything else matches nothing
# (a bare folder name, an unset %VAR%) and is logged once to runs.jsonl.
function Test-UsableRule([string]$r) { $r.ToLowerInvariant().StartsWith('remote:') -or ($r -match '^([A-Za-z]:|[\/*])') }
$script:WarnedRules = @{}
function Get-CaptureRules {
  $f = Join-Path (Get-CapHome) $CaptureExcludeFile
  if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { return @() }
  $rules = @()
  foreach ($ln in ((ConvertFrom-RuleBytes ([IO.File]::ReadAllBytes($f))) -split '\r?\n')) {
    $r = ConvertTo-CleanRule $ln
    if (-not $r -or $r.StartsWith('#')) { continue }
    if (-not (Test-UsableRule $r) -and -not $script:WarnedRules.ContainsKey($r)) {
      $script:WarnedRules[$r] = $true
      try { Write-RunLog '' 'config' "warning: exclude rule matches nothing (not a rooted path, glob or remote:): $r" 0 $null } catch { }
    }
    $rules += $r
  }
  $rules
}
function ConvertTo-NormPath([string]$p) { ($p -replace '\\', '/').TrimEnd('/').ToLowerInvariant() }
function Test-GlobMatch([string]$Glob, [string]$s) {
  $rx = -join @($Glob.ToCharArray() | ForEach-Object { if ($_ -eq '*') { '.*' } elseif ($_ -eq '?') { '.' } else { [regex]::Escape([string]$_) } })
  [regex]::IsMatch($s, '^(?:' + $rx + ')\z', 'Singleline')
}
function Get-RemoteUrls([string]$Root) {
  $cfg = Get-RepoConfig $Root
  if (-not $cfg) { return @() }
  try { $text = Read-Text $cfg } catch { return @() }
  $urls = @()
  foreach ($sec in [regex]::Matches($text, '(?ms)^\[remote "[^"]*"\](.*?)(?=^\[|\Z)')) {
    foreach ($m in [regex]::Matches($sec.Groups[1].Value, '(?m)^\s*url\s*=\s*(\S+)\s*$')) { $urls += $m.Groups[1].Value.ToLowerInvariant() }
  }
  $urls
}
function Test-CaptureExcluded([string]$Cwd) {
  if (-not $Cwd) { return $false }
  $root = $null; $main = $null
  if (Test-Path -LiteralPath $Cwd) { $root = Get-RepoRoot $Cwd }
  if ($root) { $main = Get-MainCheckout $root }
  $places = @($Cwd) + @($main | Where-Object { $_ })
  foreach ($p in $places) {
    for ($d = $p; $d; $d = [IO.Path]::GetDirectoryName($d)) {
      if (Test-Path -LiteralPath (Join-Path $d $NoCaptureMarker)) { return $true }
    }
  }
  $rules = @(Get-CaptureRules)
  $urls = @()
  if ($root -and @($rules | Where-Object { $_.ToLowerInvariant().StartsWith('remote:') }).Count) { $urls = @(Get-RemoteUrls $root) }
  $norm = @($places | ForEach-Object { ConvertTo-NormPath $_ })
  foreach ($rule in $rules) {
    if ($rule.ToLowerInvariant().StartsWith('remote:')) {
      $g = $rule.Substring(7).Trim().ToLowerInvariant()
      foreach ($u in $urls) { if (Test-GlobMatch $g $u) { return $true } }
    } else {
      $g = ConvertTo-NormPath $rule
      foreach ($s in $norm) { if ((Test-GlobMatch $g $s) -or (Test-GlobMatch "$g/*" $s)) { return $true } }
    }
  }
  $false
}
# The working folders a session reports: the transcript's first, and any in the given lines.
function Get-SessionCwds([string]$TranscriptPath, [string[]]$Lines) {
  $cwds = @(Get-TranscriptCwd $TranscriptPath)
  foreach ($l in $Lines) {
    $m = [regex]::Match($l, '"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
    if ($m.Success) { try { $cwds += [string](ConvertFrom-Json -InputObject ('"' + $m.Groups[1].Value + '"')) } catch { } }
  }
  @($cwds | Where-Object { $_ } | Select-Object -Unique)
}
# A session is excluded when any working folder it reports (the transcript's first, or one in the new lines) is.
function Test-SessionExcluded([string]$TranscriptPath, [string[]]$Lines) {
  foreach ($c in @(Get-SessionCwds $TranscriptPath $Lines)) { if (Test-CaptureExcluded $c) { return $true } }
  $false
}

# ---- one capture --------------------------------------------------------------------------
# -Episode: what happened to the span's episode (written, skipped:excluded, skipped:not-ignored,
# failed:...); left out of the line when the capture never got that far.
# -Step: 'extract' on Invoke-Extract's lines; a capture line (the Episode) has none.
# -Level WARN: a session that ends with nothing extracted although nothing excluded it. The
# SessionStart health line (Get-CaptureHealthLine) shows the WARN lines of the last 24 hours.
# RunLogOff: set while a backfill runs, so its dry run writes nothing; the report names instead
# what would have been logged (an unusable capture-exclude rule).
$script:RunLogOff = $false
function Write-RunLog([string]$SessionId, [string]$Trigger, [string]$Outcome, [double]$Seconds, $ExitCode, $Tokens = $null, [string]$Episode = '', [string]$Note = '', [string]$Step = '', [string]$Level = '', [string]$RunsDir = '') {
  if ($script:RunLogOff) { return }
  # -RunsDir (an isolated run's own folder) names the file outright: nothing is read from, or set in, the process env.
  $f = Join-Path $(if ($RunsDir) { $RunsDir } else { Get-CapHome }) 'runs.jsonl'
  $d = Split-Path -Parent $f
  if (-not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
  $rec = [ordered]@{
    ts = (Get-Date).ToString('o'); session = $SessionId; trigger = $Trigger; outcome = $Outcome
    secs = [Math]::Round($Seconds, 1); exit = $ExitCode }
  if ($Step) { $rec.step = $Step }
  if ($Level) { $rec.level = $Level }
  if ($Tokens) { $rec.tokens_in = $Tokens.In; $rec.tokens_out = $Tokens.Out; $rec.cache_read = $Tokens.CacheRead; $rec.cache_creation_input_tokens = $Tokens.CacheCreate }
  if ($Episode) { $rec.episode = $Episode }
  if ($Note) { $rec.note = $Note }
  $line = ConvertTo-Json -Compress -InputObject $rec
  [IO.File]::AppendAllText($f, $line + "`n", $Utf8)
}

# ---- episodes --------------------------------------------------------------------------
# The verbatim, redacted record of a session in <vault>\<sources_episodes>\<day>-<session8>.md, written by the
# script with no model call. The folder is local only. In a vault that git tracks (its own repository
# or a parent's) the episode is written only when git ignores an episode path: otherwise the pass's
# commit, and the push after it, would publish every word. Git is asked
# (check-ignore on a probe path), so any ignore pattern, .git/info/exclude, a parent repository and a
# negation count as git counts them; when git cannot answer (a broken .git, git missing in a git
# vault) the answer is no.
# Sessions named in <capture home>\episode-exclude.txt (one id or id prefix of 8+ characters a line,
# '#' comments; kept outside git) get no episode.
function Test-EpisodesIgnored([string]$Vault) {
  $own = Test-Path -LiteralPath (Join-Path $Vault '.git')
  if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return -not $own }
  $inside = & git -C $Vault rev-parse --is-inside-work-tree 2>$null
  if ($LASTEXITCODE -ne 0 -or "$inside".Trim() -ne 'true') { return -not $own }
  & git -C $Vault check-ignore -q -- "$($VaultLayout.sources_episodes)/2026-01-01-probe000.md" 2>$null
  $LASTEXITCODE -eq 0
}
function Test-EpisodeExcluded([string]$SessionId) {
  $f = Join-Path (Get-CapHome) 'episode-exclude.txt'
  if (-not $SessionId -or -not (Test-Path -LiteralPath $f)) { return $false }
  foreach ($raw in [IO.File]::ReadAllLines($f, $Utf8)) {
    $l = $raw.Trim()
    if ($l.Length -lt 8 -or $l.StartsWith('#')) { continue }
    if ($SessionId.StartsWith($l, [StringComparison]::OrdinalIgnoreCase)) { return $true }
  }
  $false
}
# True when the episode file's frontmatter names exactly this session.
function Test-EpisodeSession([string]$Path, [string]$SessionId) {
  $want = "session: `"$SessionId`""
  $r = New-Object IO.StreamReader($Path, $Utf8)
  try {
    for ($i = 0; $i -lt 15 -and $null -ne ($l = $r.ReadLine()); $i++) { if ($l.TrimEnd() -ceq $want) { return $true } }
  } finally { $r.Dispose() }
  $false
}
# One file per session, named by the session's first-turn day: a session resumed over several
# days appends a section to that file, and each section is dated by its own first turn. An existing file
# is found by the session's id8 (`*-<id8>.md`), whatever day its name carries: older files
# are named by capture day. An explicit -Day (the benchmark path) names the file and the dates itself.
# The text is redacted here, so nothing reaches the file unredacted whoever calls this.
#
# Turn anchors. -Turns is the text as turns (a span's EpisodeTurns), or one string, which is cut
# into turns at blank lines. Each turn ends with a block id on its own line, ^t1, ^t2, ..., numbered across
# the file: an append continues from the file's highest id (an older file has none, so its first
# anchored turn is ^t1). Obsidian resolves [[<file>#^tN]] to the block just above the id, which is why the id
# stands alone after a blank line: that works after a paragraph, a list, a quote and a code block alike.
# The ids are written here and nowhere else; a turn's own text that would read as one is defused.
$TurnMark = [string][char]0xE000
function Split-EpisodeTurns([string]$Text) {
  @(($Text -replace "`r`n", "`n") -split "`n\s*`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
}
function Get-NextAnchor([string]$FileText) {
  $max = 0
  # ASCII digits only ([0-9], not \d: a hand-typed non-ASCII digit must not reach [int]), and a CRLF file's \r.
  foreach ($m in [regex]::Matches($FileText, '(?m)^\^t([0-9]{1,9})[ \t]*\r?$')) { $n = [int]$m.Groups[1].Value; if ($n -gt $max) { $max = $n } }
  $max + 1
}
# A turn that opens a code fence and never closes it would swallow every later id and heading in the file,
# so the fence is closed at the turn's end. Fences as CommonMark reads them: up to 3 spaces, then 3 or more
# backticks (no backtick in the info string) or tildes; only a run of the same character, at least as long,
# closes it.
function Close-OpenFence([string]$Text) {
  $ch = $null; $len = 0
  foreach ($l in ($Text -split "`n")) {
    if ($ch) {
      if ($l -match '^ {0,3}([`~]{3,})[ \t]*$' -and $Matches[1][0] -eq $ch -and $Matches[1].Length -ge $len) { $ch = $null }
    } elseif ($l -match '^ {0,3}(`{3,}|~{3,})(.*)$' -and -not ($Matches[1][0] -eq '`' -and $Matches[2].Contains('`'))) {
      $ch = $Matches[1][0]; $len = $Matches[1].Length
    }
  }
  if ($ch) { $Text + "`n" + ([string]$ch * $len) } else { $Text }
}
# The redacted turns. They go through Protect-Text as one text, so a <private> block or a key that spans two
# turns is still caught; a mark between the turns tells them apart again afterwards.
function Get-AnchoredTurns($Turns) {
  $clean = @(@($Turns) | ForEach-Object { ([string]$_ -replace "`r`n", "`n").Replace($TurnMark, '').Trim() } | Where-Object { $_ })
  if (-not $clean) { return @() }
  $red = Protect-Text ($clean -join "`n`n$TurnMark`n`n")
  @($red -split $TurnMark | ForEach-Object {
      # a line ending in ^tN would be taken as a block id of ours: a backslash defuses it; so is a line shaped
      # like a section heading, which Invoke-Extract would take for the start of another section
      Close-OpenFence ($_.Trim() -replace '(?m)\^(t[0-9]+)[ \t]*$', '\^$1' -replace $SectionHeadRx, '\$0')
    } | Where-Object { $_ })
}
# The heading Write-Episode gives each section: its first turn's time and the transcript bytes it covers.
$SectionHeadRx = '(?m)^## Session ([0-9]{4}-[0-9]{2}-[0-9]{2}) ([0-9]{2}:[0-9]{2}) \(transcript bytes ([0-9]{1,18})-([0-9]{1,18})\)[ \t]*$'
# The session's Episode files, by name (more than one only from older captures, when files were named by capture
# day), and the one Write-Episode appends to: the first, or $null. Only a file whose frontmatter holds this
# session's full id counts: two sessions can share their first 8 characters.
function Get-EpisodeFiles([string]$Vault, [string]$SessionId) {
  $dir = Get-VaultDir $Vault 'sources_episodes'
  if (-not $SessionId -or -not (Test-Path -LiteralPath $dir)) { return @() }
  $id8 = $SessionId.Substring(0, [Math]::Min(8, $SessionId.Length))
  @(Get-ChildItem -LiteralPath $dir -File -Filter "*-${id8}*.md" |
    Where-Object { $_.Name -match "^\d{4}-\d{2}-\d{2}-$([regex]::Escape($id8))[^\/]*\.md$" -and (Test-EpisodeSession $_.FullName $SessionId) } | Sort-Object Name)
}
function Find-EpisodeFile([string]$Vault, [string]$SessionId) {
  $have = @(Get-EpisodeFiles $Vault $SessionId)
  if ($have.Count) { $have[0].FullName } else { $null }
}
function Write-Episode([string]$Vault, $Span, [string]$TranscriptPath, [long]$Start, [long]$End, $Turns,
                       [string]$Day = '', [string]$Stamp = '') {
  $sid = [string]$Span.SessionId
  $id8 = $sid.Substring(0, [Math]::Min(8, $sid.Length))
  $dayGiven = [bool]$Day   # (PowerShell names are case-insensitive: $day below overwrites $Day)
  $first = $Span.EpFirstTs; if (-not $first) { $first = $Span.FirstTs }
  # Invariant culture: ':' in a format is the culture's time separator, and the heading must
  # match $SectionHeadRx whatever the machine's culture, or every extract of the file is dropped.
  $inv = [Globalization.CultureInfo]::InvariantCulture
  $when = if ($first) { $first } else { Get-Date }
  $day = if ($Day) { $Day } else { $when.ToString('yyyy-MM-dd', $inv) }
  if (-not $Stamp) { $Stamp = $when.ToString('yyyy-MM-dd HH:mm', $inv) }
  $f = Join-Path (Get-VaultDir $Vault 'sources_episodes') "$day-${id8}.md"
  if (-not $dayGiven) {
    # A look-alike owns the computed name, so this session takes <day>-<full id>.md instead.
    $have = Find-EpisodeFile $Vault $sid
    if ($have) { $f = $have }
    elseif (Test-Path -LiteralPath $f) { $f = Join-Path (Get-VaultDir $Vault 'sources_episodes') "$day-$sid.md" }
  }
  $parts = if ($Turns -is [string]) { Split-EpisodeTurns $Turns } else { @($Turns) }
  $have = if (Test-Path -LiteralPath $f) { Read-Text $f } else { '' }
  $n = Get-NextAnchor $have
  $body = ((Get-AnchoredTurns $parts) | ForEach-Object { $_ + "`n`n^t" + $n++ }) -join "`n`n"
  $section = "## Session $Stamp (transcript bytes $Start-$End)`n`n$body`n"
  if ($have) {
    $all = $have.TrimEnd() + "`n`n" + $section
  } else {
    $fm = @(
      '---', 'type: episode', 'source: brain-capture', "date: $day", 'tags: [episode]', 'ai-first: true',
      "session: `"$sid`"",
      ('transcript: "' + ($TranscriptPath -replace '\\', '/') + '"'),
      ('cwd: "' + ([string]$Span.Cwd -replace '\\', '/') + '"'),
      '---', '',
      '## For future agent', '',
      'Verbatim record of one Claude Code session, written by Meridian''s capture: the user''s words, the replies and',
      'one line per tool call, secrets redacted, tool output left out. Evidence of what happened, not current',
      'truth: a newer note on the same subject outranks it. Local only (gitignored); regenerable from the transcript.',
      'Each turn ends with a block id on its own line (^t1, ^t2, ...), numbered across the file; cite a turn as',
      # inline code, so the example is not a link: a live one would be a wanted note in every Episode
      ('`[[' + $VaultLayout.sources_episodes + '/<file>#^tN]]`.'), ''
    ) -join "`n"
    $all = $fm + "`n" + $section
  }
  Write-Text $f $all
  $f
}
# Writes the episode for one span when it may be written; returns the state for the run log.
function Save-Episode([string]$Vault, $Span, [string]$TranscriptPath, [long]$Start, [long]$End, $Turns,
                      [string]$Day = '', [string]$Stamp = '', [switch]$NoExclude) {
  if (-not $NoExclude -and (Test-EpisodeExcluded ([string]$Span.SessionId))) { return 'skipped:excluded' }
  if (-not ((@($Turns) -join '').Trim())) { return 'skipped:empty' }
  if (-not (Test-EpisodesIgnored $Vault)) { return 'skipped:not-ignored' }
  try { Write-Episode $Vault $Span $TranscriptPath $Start $End $Turns $Day $Stamp | Out-Null; 'written' }
  catch { 'failed:' + ($_.Exception.Message -replace '\s+', ' ') }
}

# The layout migrator holds this mutex (a machine-wide name, so a shell in another logon session sees it)
# for the whole of a migration of the vault. While it is held, capture writes nothing to the vault: the
# session is skipped with its ledger entry kept, so a later sweep captures it. A pass lock does not count.
function Get-MigrationLockName([string]$Vault) { "Global\meridian-migrate-$(Get-VaultLockKey $Vault)" }
function Test-MigrationLocked([string]$Vault) {
  $m = $null
  try {
    if (-not [Threading.Mutex]::TryOpenExisting((Get-MigrationLockName $Vault), [ref]$m)) { return $false }
    $got = $false
    try { $got = $m.WaitOne(0) } catch [Threading.AbandonedMutexException] { $got = $true }
    if ($got) { $m.ReleaseMutex() }
    -not $got
  } catch [UnauthorizedAccessException] { $true }   # it exists but this process cannot open it: held by someone else
  finally { if ($m) { $m.Dispose() } }
}
# One capture: the Episode section for the bytes past ep, and nothing else. No model is called;
# the extract is Invoke-Extract's, run by the SessionEnd worker and retried by the sweep.
function Invoke-Capture([string]$TranscriptPath, [string]$Trigger) {
  $t0 = Get-Date
  $sid = [IO.Path]::GetFileNameWithoutExtension($TranscriptPath)
  $outcome = $null; $episode = ''; $level = ''; $note = ''
  $vault = Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH'
  if ($vault -and (Test-MigrationLocked $vault)) {
    Write-RunLog $sid $Trigger 'skipped:migration-lock' 0 $null -Note 'LOCK held'
    return 'skipped:migration-lock'
  }
  if (-not (Enter-Lock $sid)) { Write-RunLog $sid $Trigger 'skipped:locked' 0 $null; return 'skipped:locked' }
  try {
    $led = Get-Ledger $sid
    $r = Read-NewLines $TranscriptPath $led.ep
    if (-not $r.Lines.Count) {
      $outcome = 'skipped:empty'
    } elseif (($rules = Get-SessionRules).Failed) {
      # The session rules cannot be used: skipped, its ledger kept, so it is captured once they are fixed.
      Write-SessionRulesWarning $rules
      $outcome = 'skipped:session-rules-unusable'
    } elseif (($role = Get-SessionRule $TranscriptPath $rules) -eq 'timeout') {
      # A rule match timed out. Not a decision: skipped for now, its ledger kept, so a later
      # sweep retries it (3 times, then it gives up), and the run log says timeout, not a rule match.
      $outcome = Skip-RuleTimeout $sid $led $r.End
    } elseif ($role -eq 'excluded') {
      # The user's session rules exclude it (session-exclude-patterns.txt): none of its USER turns
      # are taken as the user's own words. A kept session falls through, its turns stripped by ConvertTo-Span.
      Skip-LedgerTo $sid $led $r.End -Drop
      $outcome = 'skipped:session-rule'
    } elseif (Test-SessionExcluded $TranscriptPath $r.Lines) {
      # An excluded project's session: no Episode, no extract, never retried.
      Skip-LedgerTo $sid $led $r.End -Drop
      $outcome = 'skipped:excluded-project'
    } elseif (($span = ConvertTo-Span $r.Lines $rules).RuleTimeout) {
      # A strip: or first: match timed out on a user turn: no Episode, ledger kept.
      $outcome = Skip-RuleTimeout $sid $led $r.End
    } elseif (@('cli', 'claude-desktop') -notcontains $span.Entrypoint) {
      # Headless runs (the passes' own included) are never captured. No -Drop: a span with no
      # entrypoint line can follow a compaction in a cli session, whose pending extract must still be made. A
      # headless session never has one, so for it ex moves to the end all the same.
      Skip-LedgerTo $sid $led $r.End
      $outcome = 'skipped:entrypoint'
    } elseif (-not $vault -or -not (Test-Path -LiteralPath $vault -PathType Container)) {
      $outcome = 'failed:no-vault'
    } else {
      # The transcript's file name is the session id the ledger and Invoke-Extract use, so the Episode takes
      # it too (a line's own sessionId can differ, as in a copied or forked transcript).
      $span.SessionId = $sid
      $span.EpFirstTs = $span.FirstTs
      $episode = Save-Episode $vault $span $TranscriptPath $led.ep $r.End $span.EpisodeTurns
      if ($episode -eq 'written') { Set-Ledger $sid $r.End $led.ex $led.exp }
      elseif ($episode -like 'skipped:*') { Skip-LedgerTo $sid $led $r.End }
      $outcome = $episode
      if ($episode -eq 'skipped:not-ignored') {
        # No Episode means no extract either, so this session leaves nothing in the vault.
        $level = 'WARN'
        $note = "WARN $($VaultLayout.sources_episodes) is not git-ignored in the vault, so this session gets no Episode and no extract: add /$($VaultLayout.sources_episodes)/ to the vault's .gitignore"
      }
    }
  } catch {
    $outcome = 'failed:exception ' + ($_.Exception.Message -replace '\s+', ' ')
  } finally {
    Exit-Lock $sid
  }
  Write-RunLog $sid $Trigger $outcome ((Get-Date) - $t0).TotalSeconds $null $null $episode -Note $note -Level $level
  $outcome
}

# ---- extraction -------------------------------------------------------------------------
# The sections of an Episode file, in order: N (1, 2, ...), Day and Stamp (its first turn's time), Start and
# End (the transcript bytes), and Body (the text under the heading, without the blank lines around it).
# At and BodyEnd: where the heading starts and the body ends, in the text with CRLF read as LF.
function Get-EpisodeSections([string]$Text) {
  $t = $Text -replace "`r`n", "`n"
  $ms = @([regex]::Matches($t, $SectionHeadRx))
  for ($i = 0; $i -lt $ms.Count; $i++) {
    $m = $ms[$i]
    $from = $m.Index + $m.Length
    $to = if ($i + 1 -lt $ms.Count) { $ms[$i + 1].Index } else { $t.Length }
    $raw = $t.Substring($from, $to - $from)
    [pscustomobject]@{ N = $i + 1; Day = $m.Groups[1].Value; Stamp = $m.Groups[1].Value + ' ' + $m.Groups[2].Value
                       Start = [long]$m.Groups[3].Value; End = [long]$m.Groups[4].Value; Body = $raw.Trim()
                       At = $m.Index; BodyEnd = $from + $raw.TrimEnd().Length }
  }
}
# What one extract run cuts: every section between ex and ep, together. Text is the
# Episode from the first of them's heading to the end of the last one's body, exactly as the file holds it
# (CRLF read as LF), so a session worked in bursts, one section a burst, is one piece, not one call a burst.
# Base: where Text starts in the file. No section: Sections is empty.
function Get-ExtractBatch([string]$Text, [long]$Ex, [long]$Ep) {
  $t = $Text -replace "`r`n", "`n"
  $secs = @(Get-EpisodeSections $t | Where-Object { $_.Start -ge $Ex -and $_.End -le $Ep -and $_.End -gt $Ex })
  if (-not $secs.Count) { return [pscustomobject]@{ Sections = @(); Text = ''; Base = 0 } }
  $a = $secs[0].At; $b = $secs[$secs.Count - 1].BodyEnd
  [pscustomobject]@{ Sections = $secs; Text = $t.Substring($a, $b - $a); Base = $a }
}
# The section a position of the batch text falls in: the last one whose heading starts at or before it.
function Get-SectionAt($Batch, [int]$Pos) {
  $hit = $Batch.Sections[0]
  foreach ($s in $Batch.Sections) { if ($s.At - $Batch.Base -le $Pos) { $hit = $s } else { break } }
  $hit
}
# A section body cut into pieces of at most $Max characters, at turn boundaries: a turn ends with its block id
# line (^tN), and a piece holds whole turns. A turn longer than $Max is cut at line ends, and a line longer
# than that at $Max (never inside a surrogate pair). Put back together, the pieces are the body exactly.
# Each piece: Text, and First and Last, the numbers of the turns it holds (part of a turn counts as it).
$ExtractMaxChars = 100000
function Split-ExtractPieces([string]$Body, [int]$Max = $ExtractMaxChars) {
  $anchors = @([regex]::Matches($Body, '(?m)^\^t([0-9]{1,9})[ \t]*$'))
  $cuts = New-Object Collections.Generic.List[int]
  $cuts.Add(0)
  foreach ($a in $anchors) { $cuts.Add($a.Index + $a.Length) }
  if ($cuts[$cuts.Count - 1] -lt $Body.Length) { $cuts.Add($Body.Length) }
  $ranges = New-Object Collections.Generic.List[int[]]
  $start = 0; $end = 0
  for ($i = 1; $i -lt $cuts.Count; $i++) {
    $b = $cuts[$i]
    if ($b -le $end) { continue }
    if ($b - $start -le $Max) { $end = $b; continue }
    if ($end -gt $start) { $ranges.Add([int[]]@($start, $end)); $start = $end }
    while ($b - $start -gt $Max) {
      $lim = $start + $Max
      $nl = $Body.LastIndexOf([char]10, $lim - 1, $lim - $start)
      $cut = if ($nl -ge $start) { $nl + 1 } else { $lim }
      if ([char]::IsHighSurrogate($Body[$cut - 1]) -and $cut - 1 -gt $start) { $cut-- }
      $ranges.Add([int[]]@($start, $cut)); $start = $cut
    }
    $end = $b
  }
  if ($end -gt $start) { $ranges.Add([int[]]@($start, $end)) }
  # The turn a position belongs to: the first block id that ends after it.
  $turnAt = { param([int]$pos) foreach ($a in $anchors) { if ($a.Index + $a.Length -gt $pos) { return [int]$a.Groups[1].Value } }; $null }
  foreach ($r in $ranges) {
    [pscustomobject]@{ Text = $Body.Substring($r[0], $r[1] - $r[0]); First = (& $turnAt $r[0]); Last = (& $turnAt ($r[1] - 1)) }
  }
}
function Get-ExtractPath([string]$Vault, [string]$EpisodeFile, [int]$Section, [int]$Piece) {
  Join-Path (Get-VaultDir $Vault 'sources_inbox') ("extract-" + [IO.Path]::GetFileNameWithoutExtension($EpisodeFile) + "-s$Section-p$Piece.md")
}
# One inbox file per piece, written by the script; the model's answer is its body. The front matter names
# the Episode, the sections the piece holds (section: the first, which names the file; sections: first-last),
# the piece, and the turns. date: the first section's day. transcript-bytes: from the first section's start to
# the last one's end.
function Get-SectionsLabel($First, $Last) { if ($First.N -eq $Last.N) { "section $($First.N)" } else { "sections $($First.N)-$($Last.N)" } }
function Write-Extract([string]$Path, [string]$EpisodeFile, [string]$SessionId, $First, $Last, [int]$Piece, [int]$Pieces, $Part, [string]$Answer) {
  $stem = [IO.Path]::GetFileNameWithoutExtension($EpisodeFile)
  $turns = if ($null -ne $Part.First) { "^t$($Part.First)-^t$($Part.Last)" } else { '' }
  $body = ($Answer -replace "`r`n", "`n").Trim()
  $range = if ($First.N -eq $Last.N) { "$($First.N)" } else { "$($First.N)-$($Last.N)" }
  $fm = @(
    '---', 'type: extract', 'source: brain-capture', "date: $($First.Day)", 'tags: [inbox, extract]', 'ai-first: true',
    "session: `"$SessionId`"",
    "episode: `"[[$($VaultLayout.sources_episodes)/$stem]]`"",
    "section: $($First.N)", "sections: `"$range`"", "piece: $Piece", "pieces: $Pieces",
    "turns: `"$turns`"",
    "transcript-bytes: `"$($First.Start)-$($Last.End)`"",
    '---', '',
    '## For future agent', '',
    'What a model drew from one piece of an Episode section, written by Meridian''s capture. Fold each item into the note',
    'it names. The Episode is the evidence: cite its turns by block id, as the episode, section and turns fields',
    'above locate them. Derived and disposable: the Episode can rebuild it.', '',
    "## Extract $($First.Stamp) ($(Get-SectionsLabel $First $Last), piece $Piece of $Pieces)", '',
    $body, ''
  ) -join "`n"
  Write-Text $Path $fm
  if (-not (Read-Text $Path).Contains($body)) { throw "extract file did not read back: $Path" }
}
function Add-Tokens($Sum, $T) {
  if (-not $T) { return $Sum }
  if (-not $Sum) { $Sum = @{ In = [long]0; Out = [long]0; CacheRead = [long]0; CacheCreate = [long]0 } }
  foreach ($k in 'In', 'Out', 'CacheRead', 'CacheCreate') { if ($null -ne $T[$k]) { $Sum[$k] += [long]$T[$k] } }
  $Sum
}
# The extract for one session: every Episode section between ex and ep is cut as one
# text (Get-ExtractBatch) into pieces of at most 100k characters, so pieces cross section lines; each piece is
# one model call and one inbox file (none when the answer is NOTHING), named by the section it starts in and
# its number in the run: extract-<episode>-s<n>-p<k>.md. After each piece the ledger counts it (exp); when all
# are done ex moves to ep. A failure is retried from the piece that failed, and a piece is never sent or written
# twice: the cut is made from the start of the same first section, so the pieces already done come out the
# same even when new sections were added meanwhile. Bytes between ex and ep with no section (an Episode that
# was skipped) have nothing to extract: ex moves past them.
# -MaxCalls: stop after that many model calls (0: no limit); the outcome is 'partial' and the
# rest waits for the next run. $script:ExtractCalls is how many calls this run made.
# No section at all for bytes between ex and ep (the Episode file is gone, or its heading no longer reads):
# the extract is dropped, ex moves to ep, and the run-log line is a WARN.
# The pieces of one batch, each sent to the model and written as an extract file: shared by Invoke-Extract (live,
# with the ledger) and Invoke-ExtractFile (file mode, none). The model gets the prompt, the session date and a header
# line that names the Episode, the sections, the piece and the turns the piece holds (a piece cut
# from inside one long turn has no ^tN line of its own, so the header is the id in view). -Skip: pieces done
# before (the ledger's exp); a piece whose file is already there was written by an attempt whose ledger write was
# lost, and counts as done. -Ledger: the session's ledger entry, whose exp counts each piece done (ex and ep kept).
# Returns Done, Written, Files, Fail (the first failure), Stopped (the -MaxCalls budget ran out), Exit and Tokens.
function Invoke-ExtractPieces([string]$Vault, [string]$EpisodeFile, [string]$SessionId, $Batch, [string]$Exe,
                              [int]$Skip = 0, [int]$MaxCalls = 0, $Ledger = $null) {
  $res = [pscustomobject]@{ Done = 0; Written = 0; Files = @(); Fail = $null; Stopped = $false; Exit = $null; Tokens = $null }
  $pieces = @(Split-ExtractPieces $Batch.Text)
  $stem = [IO.Path]::GetFileNameWithoutExtension($EpisodeFile)
  $pos = 0
  for ($k = 0; $k -lt $pieces.Count; $k++) {
    $part = $pieces[$k]
    $at = $pos; $pos += $part.Text.Length
    if ($k -lt $Skip) { continue }
    $first = Get-SectionAt $Batch ($at + $part.Text.Length - $part.Text.TrimStart().Length)
    $last = Get-SectionAt $Batch ($pos - 1)
    $f = Get-ExtractPath $Vault $EpisodeFile $first.N ($k + 1)
    if (-not (Test-Path -LiteralPath $f)) {
      if ($MaxCalls -gt 0 -and $script:ExtractCalls -ge $MaxCalls) { $res.Stopped = $true; break }
      $turns = if ($null -ne $part.First) { ", turns ^t$($part.First)-^t$($part.Last)" } else { '' }
      $prompt = (Read-Text (Join-Path $Here 'prompt.md')) +
        "`n`nSession date: $($first.Day). Resolve relative dates against it.`n" +
        "Episode $stem, $(Get-SectionsLabel $first $last), piece $($k + 1) of $($pieces.Count)$turns.`n" +
        "<transcript>`n" + (Protect-Text $part.Text) + "`n</transcript>`n"
      $call = Invoke-Summarise $Exe $prompt
      $script:ExtractCalls++
      $res.Exit = $call.ExitCode; $res.Tokens = Add-Tokens $res.Tokens $call.Tokens
      $answer = ([string]$call.Out).Trim()
      if ($call.TimedOut) { $res.Fail = 'failed:timeout' }
      elseif ($call.ExitCode -ne 0 -and "$($call.Out)`n$($call.Err)" -match $SignedOutPattern) { $res.Fail = 'failed:not-signed-in' }
      elseif ($call.ExitCode -ne 0) { $res.Fail = "failed:exit-$($call.ExitCode)" }
      elseif (-not $answer) { $res.Fail = 'failed:empty-output' }
      if ($res.Fail) { break }
      if ($answer -ne 'NOTHING') { Write-Extract $f $EpisodeFile $SessionId $first $last ($k + 1) $pieces.Count $part $answer; $res.Written++; $res.Files += $f }
    }
    $res.Done++
    if ($Ledger) { Set-Ledger $SessionId $Ledger.ep $Ledger.ex ($k + 1) }
  }
  $res
}
$script:ExtractCalls = 0
function Invoke-Extract([string]$TranscriptPath, [string]$Trigger, [int]$MaxCalls = 0) {
  $t0 = Get-Date
  $sid = [IO.Path]::GetFileNameWithoutExtension($TranscriptPath)
  $outcome = $null; $exit = $null; $tokens = $null; $note = ''; $level = ''
  $script:ExtractCalls = 0
  $vault = Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH'
  if ($vault -and (Test-MigrationLocked $vault)) {
    Write-RunLog $sid $Trigger 'skipped:migration-lock' 0 $null -Note 'LOCK held' -Step 'extract'
    return 'skipped:migration-lock'
  }
  if (-not (Enter-Lock $sid)) { Write-RunLog $sid $Trigger 'skipped:locked' 0 $null -Step 'extract'; return 'skipped:locked' }
  try {
    $led = Get-Ledger $sid
    if ($led.ep -le $led.ex) {
      $outcome = 'skipped:empty'
    } elseif (($rules = Get-SessionRules).Failed) {
      Write-SessionRulesWarning $rules
      $outcome = 'skipped:session-rules-unusable'
    } elseif (($role = Get-SessionRule $TranscriptPath $rules) -eq 'timeout') {
      $outcome = 'skipped:session-rule-timeout'
    } elseif ($role -eq 'excluded') {
      Set-Ledger $sid $led.ep $led.ep
      $outcome = 'skipped:session-rule'
    } elseif (Test-SessionExcluded $TranscriptPath @()) {
      Set-Ledger $sid $led.ep $led.ep
      $outcome = 'skipped:excluded-project'
    } elseif (-not $vault -or -not (Test-Path -LiteralPath $vault -PathType Container)) {
      $outcome = 'failed:no-vault'
    } else {
      $ef = Find-EpisodeFile $vault $sid
      $batch = if ($ef) { Get-ExtractBatch (Read-Text $ef) $led.ex $led.ep } else { $null }
      if (-not $batch -or -not @($batch.Sections).Count) {
        Set-Ledger $sid $led.ep $led.ep
        $outcome = 'skipped:no-episode'
        $level = 'WARN'
        $why = if ($ef) { "$([IO.Path]::GetFileName($ef)) has none (its section heading may no longer read)" } else { 'the Episode file is gone' }
        $note = "WARN no Episode section for transcript bytes $($led.ex)-$($led.ep): $why; the extract is dropped"
      } elseif (-not (Test-Path -LiteralPath (Get-VaultDir $vault 'sources_inbox'))) {
        $outcome = 'failed:no-vault'
      } elseif (-not ($exe = Find-Claude)) {
        $outcome = 'failed:claude-not-found'
      } else {
        $r = Invoke-ExtractPieces $vault $ef $sid $batch $exe -Skip $led.exp -MaxCalls $MaxCalls -Ledger $led
        $exit = $r.Exit; $tokens = $r.Tokens
        $done = $r.Done; $written = $r.Written; $fail = $r.Fail; $stopped = $r.Stopped
        if (-not $fail -and -not $stopped) { Set-Ledger $sid $led.ep $led.ep }
        $note = "pieces done $done, files written $written"
        if ($stopped) { $note += ", budget of $MaxCalls call(s) reached: the rest waits for the next run" }
        $outcome = if ($fail) { $fail } elseif ($stopped) { 'partial' } elseif ($written) { 'extracted' } else { 'nothing' }
      }
    }
  } catch {
    $outcome = 'failed:exception ' + ($_.Exception.Message -replace '\s+', ' ')
  } finally {
    Exit-Lock $sid
  }
  Write-RunLog $sid $Trigger $outcome ((Get-Date) - $t0).TotalSeconds $exit $tokens -Note $note -Step 'extract' -Level $level
  $outcome
}

# The catch-up sweep: up to $Limit pending sessions, oldest first. A due Episode is written first; then, when
# the session has been idle 2 h and ep > ex, it is extracted. Concurrent sweeps (several sessions starting at
# once) would all pick the same oldest ones: a session another worker holds is passed over.
# The extracts of one sweep make at most Get-SweepPieceBudget model calls in all, so one huge
# session cannot send many in one sweep; the rest waits for the next sweep. Episodes need no model and are
# not limited. (The SessionEnd worker extracts with no limit.)
# A capture that found nothing to read (skipped:empty: a last line that never ended) does not
# use up one of the $Limit sessions, so such sessions cannot starve the others.
function Get-SweepPieceBudget {
  $n = 0
  if ([int]::TryParse((Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_SWEEP_PIECES'), [ref]$n) -and $n -gt 0) { return $n }
  6
}
function Invoke-Sweep([int]$Limit = 3) {
  $done = 0
  $budget = Get-SweepPieceBudget
  foreach ($f in Find-Pending -Max 20) {
    if ($done -ge $Limit) { break }
    if (Test-Locked $f.BaseName) { continue }
    $o = $null; $worked = $false
    if ($f.Episode) {
      $o = Invoke-Capture $f.FullName 'catch-up'
      $worked = @('skipped:locked', 'skipped:empty') -notcontains $o
    }
    if ($o -ne 'skipped:locked' -and $f.ExtractIdle -and $budget -gt 0) {
      $l = Get-Ledger $f.BaseName
      if ($l.ep -gt $l.ex) {
        $x = Invoke-Extract $f.FullName 'catch-up' -MaxCalls $budget
        $budget -= $script:ExtractCalls
        if ($x -ne 'skipped:locked') { $worked = $true }
      }
    }
    if ($worked) { $done++ }
  }
  Write-Pending
}

# ---- file mode ----------------------------------------------------------------------------
# One transcript file in, one inbox file out, for a benchmark harness. Touches nothing under the
# capture home (no ledger, lock or run log) and never the user's real vault. No session rules (not even
# strip:), entrypoint or length checks: the harness chose this input. A file whose first non-blank character is '{' is Claude
# Code jsonl (same reader as the hooks); anything else is plain text, passed through as written: a
# header line with the date, then speaker lines ("Caroline: hello"). Returns @{ Outcome; Path }.
#
# Protected vaults. The real vault is never a benchmark target. The set is derived, never hard-coded, from
# three sources: the lists in the process env (MERIDIAN_MEM_PROTECTED_VAULTS, BRAIN_PROTECTED_VAULTS;
# ';'-separated), the same names in the User-scope env (HKCU, which a sandboxed USERPROFILE cannot redirect),
# the vault the User-scope env names (MERIDIAN_MEM_VAULT_PATH or OBSIDIAN_VAULT_PATH, also HKCU), and the
# vault the user's settings.json names (env.MERIDIAN_MEM_VAULT_PATH or env.OBSIDIAN_VAULT_PATH, in
# a profile's .claude folder). That file is read from every profile there is: USERPROFILE, the known-folder
# profile (Get-KnownProfile, which a redirected USERPROFILE does not move) and the folders listed in
# MERIDIAN_MEM_EXTRA_PROFILES (';'-separated; a test or a harness adds one, it can only add protection), and
# from CLAUDE_CONFIG_DIR when it is set.
# A source that is unset, empty, blank or unreadable adds nothing and is not an error; with none of them set
# no vault is protected, and the harness-only entry points (-Isolated, file mode) say so loudly
# (Write-NoProtectedSetWarning). The vault the process env names is not protected by that
# alone: Claude Code copies settings.json's env into it, and a pass or a capture runs in that vault.
# A path is judged by what it IS, not how it is spelled: the folder is opened (read attributes only, never
# written) and its volume serial and file index compared with each protected root's, for the folder and every
# parent. That sees through \\?\, \\.\, \\localhost\C$, junctions, symlinks, subst drives and 8.3 names, and a
# relative or differently cased entry or path reaches the same vault. Get-VaultGuard returns clear, root,
# inside or unresolved; callers treat unresolved (cannot be opened or walked) as protected.
function Get-UserScopeEnv([string]$Name) {
  try { [string][Environment]::GetEnvironmentVariable($Name, 'User') } catch { '' }
}
# The vault settings.json names, or nothing: a missing, empty, unparsable or oddly shaped file is not an error.
# -SettingsFile reads that file instead of the profile's .claude\settings.json.
function Get-ConfiguredVaults([string]$ProfileDir, [string]$SettingsFile) {
  if (-not $ProfileDir -and -not $SettingsFile) { return @() }
  try {
    $f = if ($SettingsFile) { $SettingsFile } else { Join-Path $ProfileDir '.claude\settings.json' }
    if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { return @() }
    $j = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($f))
    $e = if ($j -and $j -isnot [array]) { $j.env } else { $null }
    if (-not $e -or $e -is [string]) { return @() }
    @(foreach ($n in 'MERIDIAN_MEM_VAULT_PATH', 'OBSIDIAN_VAULT_PATH') {
      $v = $e.$n
      if ($v -is [string] -and $v.Trim()) { $v }
    })
  } catch { @() }
}
# The user's profile folder as the system knows it (the known folder FOLDERID_Profile). USERPROFILE can be
# pointed anywhere by a test rig, an e2e run or a sandboxed setup; this cannot. '' when it cannot be read.
function Get-KnownProfile {
  try { [string][Environment]::GetFolderPath('UserProfile') } catch { '' }
}
# Every profile folder whose settings.json is read: the one asked for (USERPROFILE), the known-folder one and
# the extra ones, each once.
function Get-ProfileDirs([string]$ProfileDir) {
  $dirs = @($ProfileDir, (Get-KnownProfile)) + @(([string][Environment]::GetEnvironmentVariable('MERIDIAN_MEM_EXTRA_PROFILES')) -split ';')
  $seen = @{}
  foreach ($d in $dirs) {
    $d = ([string]$d).Trim()
    if (-not $d) { continue }
    $key = try { [IO.Path]::GetFullPath($d).TrimEnd('').ToLowerInvariant() } catch { $d.ToLowerInvariant() }
    if (-not $seen.ContainsKey($key)) { $seen[$key] = $true; $d }
  }
}
# -NoSettings (a benchmark run that reads nothing under ~\.claude): no settings.json is read; the env lists and
# the User-scope env are the whole set.
function Get-ProtectedRoots([string]$ProfileDir = $env:USERPROFILE, [switch]$NoSettings) {
  $entries = @()
  foreach ($n in 'MERIDIAN_MEM_PROTECTED_VAULTS', 'BRAIN_PROTECTED_VAULTS') {
    $entries += ([string][Environment]::GetEnvironmentVariable($n)) -split ';'
    $entries += (Get-UserScopeEnv $n) -split ';'
  }
  foreach ($n in 'MERIDIAN_MEM_VAULT_PATH', 'OBSIDIAN_VAULT_PATH') { $entries += Get-UserScopeEnv $n }
  if (-not $NoSettings) {
    foreach ($d in @(Get-ProfileDirs $ProfileDir)) { $entries += Get-ConfiguredVaults $d }
    # Claude Code's settings.json when CLAUDE_CONFIG_DIR moves it (it only adds protection).
    if ($env:CLAUDE_CONFIG_DIR) { $entries += Get-ConfiguredVaults -SettingsFile (Join-Path $env:CLAUDE_CONFIG_DIR 'settings.json') }
  }
  $seen = @{}
  foreach ($x in $entries) {
    $e = ([string]$x).Trim()
    if ($e.Length -ge 2 -and $e.StartsWith('"') -and $e.EndsWith('"')) { $e = $e.Substring(1, $e.Length - 2).Trim() }
    if (-not $e) { continue }
    $key = try { [IO.Path]::GetFullPath($e).TrimEnd('\').ToLowerInvariant() } catch { $e.ToLowerInvariant() }
    if (-not $seen.ContainsKey($key)) { $seen[$key] = $e; $e }
  }
}
# An empty protected set is legal (a distribution user has configured no vault, and a benchmark rig uses
# none), but the harness-only entry points must not run on it silently: a vault that is protected by nothing
# is a vault that nothing refuses. The message, or '' when a protected vault is configured; callers that keep
# a log put it there too, because a hidden run has no one reading its warning stream.
function Get-NoProtectedSetMessage([string]$Who, [switch]$NoSettings) {
  if (@(Get-ProtectedRoots -NoSettings:$NoSettings).Count -gt 0) { return '' }
  if ($NoSettings) { return "${Who}: no protected vault is configured, so no vault is refused. This run reads no settings.json, so the list is the whole set: set MERIDIAN_MEM_PROTECTED_VAULTS (';'-separated; BRAIN_PROTECTED_VAULTS or the User-scope env also work)." }
  "${Who}: no protected vault is configured, so no vault is refused. Set MERIDIAN_MEM_PROTECTED_VAULTS (or BRAIN_PROTECTED_VAULTS), or name the vault in settings.json env or the User-scope env (OBSIDIAN_VAULT_PATH or MERIDIAN_MEM_VAULT_PATH)."
}
function Write-NoProtectedSetWarning([string]$Who) {
  $m = Get-NoProtectedSetMessage $Who
  if ($m) { Write-Warning $m }
}
function Get-PathIdentity([string]$Full) {
  if (-not ('MeridianPathId' -as [type])) {
    Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Text; using Microsoft.Win32.SafeHandles;
public static class MeridianPathId {
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr sa, uint disposition, uint flags, IntPtr template);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  static extern uint GetFinalPathNameByHandleW(SafeFileHandle h, StringBuilder buf, uint size, uint flags);
  [StructLayout(LayoutKind.Sequential)]
  struct Info { public uint Attr, C1, C2, A1, A2, W1, W2, Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow; }
  [DllImport("kernel32.dll", SetLastError = true)]
  static extern bool GetFileInformationByHandle(SafeFileHandle h, out Info info);
  // FILE_READ_ATTRIBUTES, share read/write/delete, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS (folders).
  public static string[] Get(string path) {
    using (SafeFileHandle h = CreateFileW(path, 0x80, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero)) {
      if (h.IsInvalid) return null;
      StringBuilder b = new StringBuilder(32768);
      Info i;
      if (GetFinalPathNameByHandleW(h, b, 32768, 0) == 0 || !GetFileInformationByHandle(h, out i)) return null;
      return new string[] { b.ToString(), i.Volume.ToString("x8") + ":" + i.IndexHigh.ToString("x8") + i.IndexLow.ToString("x8") };
    }
  }
}
'@
  }
  $r = [MeridianPathId]::Get($Full)
  if (-not $r) { return $null }
  # Final path back to a walkable form: \\?\UNC\host\share\x -> \\host\share\x, \\?\C:\x -> C:\x.
  $final = $r[0] -replace '^\\\\\?\\UNC\\', '\\' -replace '^\\\\\?\\', ''
  @{ Final = $final; Id = $r[1] }
}
# -Strict (a harness or benchmark entry point, which is handed a vault and must not be handed a bigger folder): also
# 'driveroot' for a drive or share root, and 'holds' for a folder that contains a protected vault (by spelling, then
# by the identity of each protected root's parents). Callers resolve a relative path first (run-agent does).
function Get-VaultGuard([string]$Path, [string[]]$ExtraRoots = @(), [switch]$NoSettings, [switch]$Strict) {
  try {
    if (-not $Path) { return 'unresolved' }
    $abs = [IO.Path]::GetFullPath($Path)
    if ($Strict -and $abs -ieq [IO.Path]::GetPathRoot($abs)) { return 'driveroot' }
    $full = $abs.TrimEnd('\')
    $roots = @(@(Get-ProtectedRoots -NoSettings:$NoSettings) + @($ExtraRoots | Where-Object { $_ }) | ForEach-Object { [IO.Path]::GetFullPath($_).TrimEnd('\') })
    # Layer 1, the spelling: also covers a protected root that does not exist on this machine.
    foreach ($p in $roots) {
      if ($full -ieq $p) { return 'root' }
      if ($full.StartsWith("$p\", [StringComparison]::OrdinalIgnoreCase)) { return 'inside' }
      if ($Strict -and $p.StartsWith("$full\", [StringComparison]::OrdinalIgnoreCase)) { return 'holds' }
    }
    # Layer 2, the identity of the folder and of each parent.
    $me = Get-PathIdentity $full
    if (-not $me) { return 'unresolved' }
    $ids = @{}
    foreach ($p in $roots) { $i = Get-PathIdentity $p; if ($i) { $ids[$i.Id] = $true } }
    if ($ids.ContainsKey($me.Id)) { return 'root' }
    $cur = $me.Final
    while ($cur = [IO.Path]::GetDirectoryName($cur)) {
      $i = Get-PathIdentity $cur
      if (-not $i) { return 'unresolved' }
      if ($ids.ContainsKey($i.Id)) { return 'inside' }
    }
    if ($Strict) {
      foreach ($p in $roots) {
        $r = Get-PathIdentity $p
        if (-not $r) { continue }   # a root that is not there holds nothing (layer 1 already judged its spelling)
        $cur = $r.Final
        while ($cur = [IO.Path]::GetDirectoryName($cur)) {
          $i = Get-PathIdentity $cur
          if ($i -and $i.Id -eq $me.Id) { return 'holds' }
        }
      }
    }
    'clear'
  } catch { 'unresolved' }
}
# yyyy-MM-dd and a real date, or $null.
function ConvertTo-IsoDay([string]$s) {
  $d = [datetime]::MinValue
  if ([datetime]::TryParseExact($s, 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture, 'None', [ref]$d)) { $d.ToString('yyyy-MM-dd') } else { $null }
}
function Invoke-CaptureFile([string]$File, [string]$VaultPath, [string]$Day, [string]$Sid) {
  if (-not (ConvertTo-IsoDay $Day)) { return @{ Outcome = 'failed:bad-date'; Path = $null } }
  if (-not $File -or -not (Test-Path -LiteralPath $File -PathType Leaf)) { return @{ Outcome = 'failed:no-transcript'; Path = $null } }
  if (-not $VaultPath -or -not (Test-Path -LiteralPath $VaultPath -PathType Container)) { return @{ Outcome = 'failed:no-vault'; Path = $null } }
  # File mode reads no settings.json, so the env lists are the whole set; with none it refuses (it would refuse nothing).
  $none = Get-NoProtectedSetMessage 'capture file mode' -NoSettings
  if ($none) { Write-Warning $none; return @{ Outcome = 'failed:no-protected-list'; Path = $null } }
  if ((Get-VaultGuard $VaultPath -NoSettings -Strict) -ne 'clear') { return @{ Outcome = 'failed:protected-vault'; Path = $null } }
  $raw = Read-Text $File
  if ($raw.TrimStart().StartsWith('{')) {
    $span = ConvertTo-Span @($raw -split "`r?`n" | Where-Object { $_ }) (New-SessionRules)
  } else {
    $whole = ($raw -replace "`r`n", "`n").Trim()
    $span = @{ Entrypoint = 'file'; SessionId = $null; Cwd = ''; UserCount = 0; Text = $whole + "`n"; EpisodeText = $whole + "`n"; EpisodeTurns = @($whole -split "`n" | Where-Object { $_.Trim() }) }
  }
  if ($Sid) { $span.SessionId = $Sid } elseif (-not $span.SessionId) { $span.SessionId = [IO.Path]::GetFileNameWithoutExtension($File) }
  if (-not $span.Text.Trim()) { return @{ Outcome = 'failed:empty-transcript'; Path = $null } }
  # The whole session as an Episode, dated with the given day. The capture home's exclude list is not
  # read here (file mode touches nothing under the capture home).
  $episode = Save-Episode $VaultPath $span ([IO.Path]::GetFullPath($File)) 0 ([IO.FileInfo]$File).Length $span.EpisodeTurns $Day "$Day 00:00" -NoExclude
  $epPath = Join-Path (Get-VaultDir $VaultPath 'sources_episodes') ("$Day-" + ([string]$span.SessionId).Substring(0, [Math]::Min(8, ([string]$span.SessionId).Length)) + '.md')
  @{ Outcome = $episode; Path = $(if ($episode -eq 'written') { $epPath } else { $null }); Episode = $episode; EpisodePath = $epPath }
}
# File mode's extract step: every section of one Episode in the vault, cut and sent as Invoke-Extract
# does it (Invoke-ExtractPieces), with no ledger, lock or run log. A piece whose extract file is already there is
# not sent again. Outcome: extracted, nothing, or failed:*; Files: the extract files written.
function Invoke-ExtractFile([string]$EpisodeFile, [string]$VaultPath) {
  $no = @()
  if (-not $VaultPath -or -not (Test-Path -LiteralPath $VaultPath -PathType Container)) { return @{ Outcome = 'failed:no-vault'; Files = $no } }
  $none = Get-NoProtectedSetMessage 'extract file mode' -NoSettings
  if ($none) { Write-Warning $none; return @{ Outcome = 'failed:no-protected-list'; Files = $no } }
  if ((Get-VaultGuard $VaultPath -NoSettings -Strict) -ne 'clear') { return @{ Outcome = 'failed:protected-vault'; Files = $no } }
  if (-not $EpisodeFile -or -not (Test-Path -LiteralPath $EpisodeFile -PathType Leaf)) { return @{ Outcome = 'failed:no-episode'; Files = $no } }
  $ef = [IO.Path]::GetFullPath($EpisodeFile)
  $dir = [IO.Path]::GetFullPath((Get-VaultDir $VaultPath 'sources_episodes')).TrimEnd('\')
  $text = Read-Text $ef
  $m = [regex]::Match($text, '(?m)^session: "([^"\r\n]+)"\r?$')
  if (-not [string]::Equals([IO.Path]::GetDirectoryName($ef), $dir, [StringComparison]::OrdinalIgnoreCase) -or -not $m.Success) {
    return @{ Outcome = 'failed:not-an-episode'; Files = $no }
  }
  $batch = Get-ExtractBatch $text 0 ([long]::MaxValue)
  if (-not @($batch.Sections).Count) { return @{ Outcome = 'failed:no-section'; Files = $no } }
  $exe = Find-Claude
  if (-not $exe) { return @{ Outcome = 'failed:claude-not-found'; Files = $no } }
  $script:ExtractCalls = 0
  $r = Invoke-ExtractPieces $VaultPath $ef $m.Groups[1].Value $batch $exe
  $outcome = if ($r.Fail) { $r.Fail } elseif ($r.Written) { 'extracted' } else { 'nothing' }
  @{ Outcome = $outcome; Files = $r.Files }
}

# ---- hooks --------------------------------------------------------------------------------
function Format-Arg([string]$s) { '"' + $s.TrimEnd('\') + '"' }

# The hook JSON arrives on stdin; read raw bytes as UTF-8 (the console code page would mangle it).
function Read-HookInput {
  try {
    $r = New-Object IO.StreamReader([Console]::OpenStandardInput(), $Utf8)
    $t = $r.ReadToEnd()
    if ($t.Trim()) { return ConvertFrom-Json -InputObject $t }
  } catch { }
  $null
}

# WMI starts the worker outside Claude Code's process tree, so closing the session cannot take
# it down. A WMI child does not inherit this environment: pass what it needs.
# Hidden from the first instant: ShowWindow = SW_HIDE in the startup information. With
# Windows Terminal as the default console host, -WindowStyle Hidden alone opened a terminal window
# for the whole run (measured: a CASCADIA_HOSTING_WINDOW_CLASS window per launch); with
# SW_HIDE no window is created and the child's console reports IsWindowVisible false.
function Start-Hidden([string]$CommandLine) {
  $si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $CommandLine; ProcessStartupInformation = $si }
  if ($r -and $r.ReturnValue -eq 0) { $r.ProcessId }
}
# A WMI child gets the user's registry env, not this one: a set CLAUDE_CONFIG_DIR goes on its command line
# (brain-capture.ps1 and run-pass.ps1 both take -ClaudeConfigDir).
function Get-ClaudeDirArg { if ($env:CLAUDE_CONFIG_DIR) { ' -ClaudeConfigDir ' + (Format-Arg $env:CLAUDE_CONFIG_DIR) } else { '' } }
function Start-Detached([string[]]$ScriptArgs) {
  $cmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ' + (Format-Arg $Self) + ' ' + ($ScriptArgs -join ' ') + (Get-ClaudeDirArg)
  $spawnLog = Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_SPAWN_LOG'
  if ($spawnLog) { [IO.File]::AppendAllText($spawnLog, $cmd + "`n", $Utf8); return }
  Start-Hidden $cmd | Out-Null
}

# ---- due-based passes (no scheduled task) ----------------------------------------------
# The vault passes start when they are due: the SessionStart hook (startup, resume, compaction) and a
# finished capture worker run the due check, and when a stage is due and no pass holds the lock they
# start run-pass.ps1 detached and hidden. The schedule is read from the runner's own records,
# <vault>\.claude-runs\last-run.txt ("<time>  <mode> <STATE> exit=<n>  <detail>", one per run).
$PassStages = @('nightly', 'morning', 'weekly', 'health')
# Hours after the last OK run that a stage is due again (morning: once per calendar day). 20, not 24,
# so a nightly that ran late one day is not pushed later every day after.
$PassEveryHours = @{ nightly = 20; weekly = 164; health = 164 }
$PassMaxFailsPerDay = 2
$PassBackoffMin = 60
# The whole sequence (nightly, then morning, ...) gets 2 hours; a stage is not started with less
# than $PassMinStageSec left (it gets a BUDGET record instead and runs at the next trigger).
$PassLimitSec = 7200
$PassMinStageSec = 600
# Records that are not an attempt of the stage: OK, a dry run, BUSY (another pass had the lock) and
# BUDGET (the pass ran out of time before it) and STOPPED (run-pass.ps1 -Stop; it also blocks automatic
# starts for the rest of that day, see Invoke-DueTrigger). Everything else, DIED included, is a failed attempt.
$PassNotAttempt = @('OK', 'DRYRUN', 'BUSY', 'BUDGET', 'STOPPED', 'MARKER')

# The records, oldest first. Only the last $TailBytes of the file are read: the file only grows (a
# few lines a day), and the due check needs today's attempts and the last OK of each stage, which a
# stage that ran in the last ~800 records has. A stage with no OK in that window counts as due.
function Read-RunRecords([string]$Vault, [int]$TailBytes = 65536) {
  $f = Join-Path $Vault '.claude-runs\last-run.txt'
  if (-not (Test-Path -LiteralPath $f)) { return @() }
  $fs = [IO.File]::Open($f, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
  try {
    $start = [Math]::Max([long]0, $fs.Length - $TailBytes)
    $fs.Position = $start
    $buf = New-Object byte[] ([int]($fs.Length - $start))
    $n = 0
    while ($n -lt $buf.Length) { $r = $fs.Read($buf, $n, $buf.Length - $n); if ($r -le 0) { break }; $n += $r }
  } finally { $fs.Close() }
  $lines = $Utf8.GetString($buf, 0, $n) -split "`r?`n"
  if ($start -gt 0 -and $lines.Count) { $lines = $lines[1..($lines.Count - 1)] }   # a cut first line
  $inv = [Globalization.CultureInfo]::InvariantCulture
  $rx = [regex]'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+(\S+)\s+(\S+)\s+exit=(\S+)\s*(.*)$'
  # Statement output, not New-Object List[...] or a pipeline: those cost 30-90 ms cold, in every hook.
  $out = foreach ($l in $lines) {
    $m = $rx.Match($l)
    if (-not $m.Success) { continue }
    $t = [datetime]::MinValue
    if (-not [datetime]::TryParseExact($m.Groups[1].Value, 'yyyy-MM-dd HH:mm:ss', $inv, 'None', [ref]$t)) { continue }
    [pscustomobject]@{ Time = $t; Mode = $m.Groups[2].Value; State = $m.Groups[3].Value; Exit = $m.Groups[4].Value; Detail = $m.Groups[5].Value }
  }
  @($out)
}

# One entry per stage, in run order. Action: run (start it now), wait (morning, until nightly is OK or
# has given up), backoff (failed earlier today; Until says when it may try again), gave-up (failed
# $PassMaxFailsPerDay times today), none (not due).
function Get-DueStages([string]$Vault, [datetime]$Now = (Get-Date), $Records = $null) {
  if ($null -eq $Records) { $Records = @(Read-RunRecords $Vault) }
  # One pass over the records (plain loops: this runs inside the SessionStart hook).
  $okAt = @{}; $lastRec = @{}
  foreach ($r in $Records) {
    if ($r.State -eq 'OK' -and (-not $okAt.ContainsKey($r.Mode) -or $r.Time -gt $okAt[$r.Mode])) { $okAt[$r.Mode] = $r.Time }
    if (-not $lastRec.ContainsKey($r.Mode) -or $r.Time -ge $lastRec[$r.Mode].Time) { $lastRec[$r.Mode] = $r }
  }
  $res = @()
  foreach ($st in $PassStages) {
    $okTime = if ($okAt.ContainsKey($st)) { $okAt[$st] } else { $null }
    $due = if ($st -eq 'morning') { -not $okTime -or $okTime.Date -lt $Now.Date } else { -not $okTime -or ($Now - $okTime).TotalHours -ge $PassEveryHours[$st] }
    # In file order, which is time order: the file is only appended to.
    $fails = @(foreach ($r in $Records) {
        if ($r.Mode -eq $st -and $r.Time.Date -eq $Now.Date -and $PassNotAttempt -notcontains $r.State -and (-not $okTime -or $r.Time -gt $okTime)) { $r }
      })
    $last = $lastRec[$st]
    $e = [pscustomobject]@{ Stage = $st; Due = [bool]$due; Action = 'none'; Reason = ''; Fails = $fails.Count; LastOk = $okTime; LastState = $(if ($last) { $last.State } else { '' }); Until = $null }
    if ($due) {
      $e.Reason = if ($okTime) { "last OK $($okTime.ToString('yyyy-MM-dd HH:mm'))" } else { 'no OK run on record' }
      if ($fails.Count -ge $PassMaxFailsPerDay) {
        $e.Action = 'gave-up'
        $e.Reason = "last: $($fails[-1].State) $($fails[-1].Detail)".Trim()
      } elseif ($fails.Count -ge 1 -and $fails[-1].Time.AddMinutes($PassBackoffMin) -gt $Now) {
        $e.Action = 'backoff'
        $e.Until = $fails[-1].Time.AddMinutes($PassBackoffMin)
      } else { $e.Action = 'run' }
    }
    $res += $e
  }
  # Morning comes after nightly: while nightly is due and may still run today, morning waits for it.
  $n = $res[0]; $m = $res[1]
  if ($m.Action -in 'run', 'backoff' -and $n.Action -in 'run', 'backoff') { $m.Action = 'wait'; $m.Reason += '; runs after nightly' }
  $res
}
function Test-PassDue($Stages) { foreach ($s in $Stages) { if ($s.Action -eq 'run') { return $true } }; $false }

# One named lock per vault: a mutex, which Windows releases by itself when the holder dies. Local\ is
# the logon session's namespace (sessions, hooks and the pass all run there). The name is the vault's
# full path, lower case, with '/' for '\' (a kernel object name holds no '\' after its namespace); a
# path too long for a name is hashed instead.
function Get-VaultLockKey([string]$Vault) {
  $full = [IO.Path]::GetFullPath($Vault).TrimEnd('\').ToLowerInvariant().Replace('\', '/')
  if ($full.Length -gt 200) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $full = -join ($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($full))[0..7] | ForEach-Object { $_.ToString('x2') }) } finally { $sha.Dispose() }
  }
  $full
}
function Get-PassLockName([string]$Vault) { "Local\SecondBrainPass-$(Get-VaultLockKey $Vault)" }
# True when another process holds the lock. A probe: takes it for an instant when it is free (an
# abandoned one included) and lets it go at once.
function Test-PassRunning([string]$Vault) {
  $m = $null
  if (-not [Threading.Mutex]::TryOpenExisting((Get-PassLockName $Vault), [ref]$m)) { return $false }
  try {
    $got = $false
    try { $got = $m.WaitOne(0) } catch [Threading.AbandonedMutexException] { $got = $true }
    if ($got) { $m.ReleaseMutex() }
    -not $got
  } finally { $m.Dispose() }
}
function Get-PassInfo([string]$Vault) {
  $f = Join-Path $Vault '.claude-runs\pass.json'
  try { if (Test-Path -LiteralPath $f) { return ConvertFrom-Json -InputObject (Read-Text $f) } } catch { }
  $null
}
# run-pass.ps1 next to this script (installed copy), else in the repo's scheduled folder.
function Get-PassRunner {
  $p = Join-Path $Here 'run-pass.ps1'
  if (Test-Path -LiteralPath $p) { return $p }
  [IO.Path]::GetFullPath((Join-Path $Here '..\scheduled\run-pass.ps1'))
}

# A session the user's session rules exclude never starts a pass (the same rule as capture). The hook
# input's agent_type is matched first (keep-agent:, then agent:), then the transcript. While an env:
# variable is set, a session no rule has shown to be kept does not start one: SessionStart fires before
# the first turn, so a session that will be excluded may not show it yet. Failed rules bar every pass.
function Test-PassBarred($HookInput) {
  $rules = Get-SessionRules
  if ($rules.Failed) { return $true }
  $agent = if ($HookInput -and $HookInput.PSObject.Properties['agent_type']) { [string]$HookInput.agent_type } else { '' }
  if ($agent) {
    $k = Test-RuleMatch $rules.Keep $agent
    if ($k -eq 1) { return $false }
    if ($k -eq 2 -or (Test-RuleMatch $rules.Agent $agent)) { return $true }  # a timeout bars it too
  }
  $tp = if ($HookInput -and $HookInput.PSObject.Properties['transcript_path']) { [string]$HookInput.transcript_path } else { '' }
  $role = if ($tp -and (Test-Path -LiteralPath $tp)) { Get-SessionRule $tp $rules } else { $null }
  if ($role -eq 'excluded' -or $role -eq 'timeout') { return $true }
  if ($role -eq 'kept') { return $false }
  foreach ($name in @($rules.Env)) { if ([Environment]::GetEnvironmentVariable($name)) { return $true } }
  $false
}

# The due check both triggers run. Starts run-pass.ps1 (hidden, detached) when a stage can run now and
# no pass holds the lock. Returns what it found, for the watchdog lines. Never throws into a hook.
# A session whose working directory is in the vault never starts a pass (the pass's agent writes
# to the vault under it, and its commits would sweep in the session's own edits). $Cwd empty = unknown
# (not in the vault); a cwd that cannot be resolved counts as in it (fail closed). Same compare as the
# vault guard: case-insensitive spelling, then folder identity, so a junction, subst or 8.3 name is seen.
# The working directory the session was opened in: the first entry of its transcript that carries one.
# Empty when there is none (unknown, which Test-CwdInVault treats as not in the vault).
function Get-TranscriptCwd([string]$TranscriptPath) {
  try {
    $fs = New-Object IO.FileStream($TranscriptPath, 'Open', 'Read', 'ReadWrite,Delete')
    $sr = New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8)
    try {
      while ($null -ne ($ln = $sr.ReadLine())) {
        if ($ln.IndexOf('"cwd"', [StringComparison]::Ordinal) -lt 0) { continue }
        $e = $null; try { $e = $ln | ConvertFrom-Json } catch { }
        if ($e -and $e.PSObject.Properties['cwd'] -and $e.cwd) { return [string]$e.cwd }
      }
    } finally { $sr.Dispose() }
  } catch { }
  ''
}
function Test-CwdInVault([string]$Cwd, [string]$Vault, [switch]$NoSettings) {
  if (-not $Cwd) { return $false }
  (Get-VaultGuard $Cwd @($Vault) -NoSettings:$NoSettings) -ne 'clear'
}
# $Barred is a bool, or a scriptblock that is only run once a stage can run (Test-PassBarred reads
# the transcript, which costs time on every session start that has nothing due).
function Invoke-DueTrigger([string]$Vault, [string]$Trigger, $Barred, [string]$Cwd = '') {
  $res = @{ Result = 'no-vault'; Due = @(); Since = $null; Records = $null }
  if (-not $Vault -or -not (Test-Path -LiteralPath $Vault -PathType Container)) { return $res }
  $res.Records = @(Read-RunRecords $Vault)
  $res.Due = @(Get-DueStages $Vault (Get-Now) $res.Records)
  if (Test-PassRunning $Vault) {
    $res.Result = 'running'
    $pi = Get-PassInfo $Vault
    $s = [datetimeoffset]::MinValue
    if ($pi -and [datetimeoffset]::TryParse([string]$pi.started, [ref]$s)) { $res.Since = $s.LocalDateTime }
    return $res
  }
  if (-not (Test-PassDue $res.Due)) { $res.Result = 'nothing-due'; return $res }
  if ($(if ($Barred -is [scriptblock]) { [bool](& $Barred) } else { [bool]$Barred })) { $res.Result = 'barred'; return $res }
  if (Test-CwdInVault $Cwd $Vault) { $res.Result = 'in-vault'; return $res }
  # Stopped by hand today: no automatic start until tomorrow (a manual run-pass.ps1 still works).
  $stopped = @($res.Records | Where-Object { $_.State -in 'STOPPED', 'MARKER' -and $_.Time.Date -eq (Get-Now).Date })
  if ($stopped.Count) { $res.Result = 'stopped'; $res.Since = $stopped[-1].Time; return $res }
  $cmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ' + (Format-Arg (Get-PassRunner)) + ' -Vault ' + (Format-Arg $Vault) + " -Trigger $Trigger"
  # Harness only: an Isolated pass refuses a protected vault and never pushes.
  if ((Get-MeridianEnv 'MERIDIAN_MEM_PASS_ISOLATED') -eq '1') { $cmd += ' -Isolated' }
  $cmd += Get-ClaudeDirArg
  $spawnLog = Get-MeridianEnv 'MERIDIAN_MEM_PASS_SPAWN_LOG'
  if ($spawnLog) { [IO.File]::AppendAllText($spawnLog, $cmd + "`n", $Utf8) }
  else {
    # No PID back means WMI refused the create: say so instead of 'starting a pass now'.
    if (-not (Start-Hidden $cmd)) { $res.Result = 'start-failed'; return $res }
  }
  $res.Result = 'started'
  $res
}

# Keep-awake for the pass: SetThreadExecutionState on the calling thread (ES_CONTINUOUS |
# ES_SYSTEM_REQUIRED while on, ES_CONTINUOUS alone to clear). Returns the previous state.
function Add-PowerType {
  if (-not ('MeridianPower' -as [type])) {
    Add-Type -TypeDefinition 'using System.Runtime.InteropServices; public static class MeridianPower { [DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f); [DllImport("kernel32.dll")] public static extern System.IntPtr GetConsoleWindow(); [DllImport("user32.dll")] public static extern bool IsWindowVisible(System.IntPtr h); }'
  }
}
function Set-KeepAwake([bool]$On) {
  Add-PowerType
  # 0x80000001 and 0x80000000, in decimal: PowerShell 5.1 reads 0x8... literals as negative int32.
  [MeridianPower]::SetThreadExecutionState($(if ($On) { [uint32]2147483649 } else { [uint32]2147483648 }))
}
# This process's console window as Windows sees it: 'none', 'True' or 'False'.
function Get-ConsoleVisible {
  Add-PowerType
  $cw = [MeridianPower]::GetConsoleWindow()
  if ($cw -eq [IntPtr]::Zero) { 'none' } else { [string][MeridianPower]::IsWindowVisible($cw) }
}

# The sweep counts what is still waiting; the SessionStart hook only reads the number.
function Write-Pending {
  $n = @(Find-Pending -Max 100000).Count
  Write-Text (Join-Path (Get-CapHome) 'pending.json') (ConvertTo-Json -Compress -InputObject ([ordered]@{ n = $n; ts = (Get-Date).ToString('o') }))
}

# The scheduled runner's watchdog. Reads <vault>\.claude-runs\last-run.txt (one line per run:
# "<time>  <mode> <STATE> exit=<n>  <detail>"). One line when the last OK nightly is over 30 h old, and
# one per mode whose newest line is DIED (appended by run-agent.ps1 when it finds a run with no end line).
# Silent when there is no vault, no file, or no OK nightly to measure from.
# With the due check's result ($Pass, from Invoke-DueTrigger) "stale" says why a due stage
# could not run: a stage that gave up for today, one the 2-hour pass limit cut, a pass holding the
# lock past that limit, and the reason on the nightly line (starting now, running, backoff, ...).
function Get-WatchdogLines($Pass = $null) {
  $vault = Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH'
  if (-not $vault) { return @() }
  $f = Join-Path $vault '.claude-runs\last-run.txt'
  if (-not (Test-Path -LiteralPath $f)) { return @() }
  $lastOk = $null
  $newest = @{}
  $recs = if ($Pass -and $Pass.Records) { $Pass.Records } else { @(Read-RunRecords $vault) }
  foreach ($r in $recs) {
    $newest[$r.Mode] = @{ State = $r.State; Detail = $r.Detail; Time = $r.Time }
    if ($r.Mode -eq 'nightly' -and $r.State -eq 'OK') { $lastOk = $r.Time }
  }
  $out = @()
  foreach ($m in @($newest.Keys | Sort-Object)) {
    if ($newest[$m].State -ne 'DIED') { continue }
    # lastbeat=<iso> when the run got as far as a heartbeat, else started=<iso>.
    $d = $newest[$m].Detail
    $iso = if ($d -match 'lastbeat=(\S+)' -and $Matches[1] -ne 'none') { $Matches[1] } elseif ($d -match 'started=(\S+)') { $Matches[1] } else { $null }
    $when = [datetimeoffset]::MinValue
    $at = if ($iso -and [datetimeoffset]::TryParse($iso, [ref]$when)) { $when.LocalDateTime.ToString('yyyy-MM-dd HH:mm') } else { $newest[$m].Time.ToString('yyyy-MM-dd HH:mm') }
    $out += "Meridian: previous $m died at $at - see $f"
  }
  $why = ''
  if ($Pass) {
    $due = @{}; foreach ($s in @($Pass.Due)) { $due[$s.Stage] = $s }
    foreach ($s in @($Pass.Due)) {
      if ($s.Action -eq 'gave-up') { $out += "Meridian: $($s.Stage) gave up for today after $($s.Fails) failed attempts ($($s.Reason)) - needs you; see $f" }
      elseif ($s.Due -and $s.LastState -eq 'BUDGET' -and $Pass.Result -ne 'started') { $out += "Meridian: $($s.Stage) could not run: the 2-hour pass limit ran out before it - see $f" }
    }
    $since = $Pass.Since
    if ($Pass.Result -eq 'running' -and $since -and ((Get-Date) - $since).TotalSeconds -gt $PassLimitSec + 900) {
      $out += "Meridian: a pass has held the lock since $($since.ToString('HH:mm')), past the 2-hour limit - see $(Join-Path $vault '.claude-runs')\pass-*.log"
    }
    $n = $due['nightly']
    $why = switch ($Pass.Result) {
      'started' { 'starting a pass now' }
      'running' { if ($since) { "a pass is running since $($since.ToString('HH:mm'))" } else { 'a pass is running' } }
      'barred' { 'not started from this session (your session rules in session-exclude-patterns.txt bar it)' }
      'start-failed' { 'could not start a pass from this session (the hidden launch was refused)' }
      'stopped' { "stopped by you at $($since.ToString('HH:mm')); no automatic pass again today (run-pass.ps1 -Vault <vault> by hand to run it)" }
      'in-vault' { 'not started from this session: it is open inside the vault (a pass starts from a session elsewhere, or run run-pass.ps1 by hand)' }
      default {
        if ($n -and $n.Action -eq 'gave-up') { 'nightly gave up for today' }
        elseif ($n -and $n.Action -eq 'backoff') { "a failed attempt; next try after $($n.Until.ToString('HH:mm'))" }
        elseif ($n -and $n.LastState -eq 'BUDGET') { 'the 2-hour pass limit ran out' }
        else { '' }
      }
    }
  }
  if ($lastOk -and ((Get-Now) - $lastOk).TotalHours -gt 30) {
    $tail = if ($why) { ", $why" } else { '' }
    $out += "Meridian: last OK nightly was $([int][Math]::Floor(((Get-Now) - $lastOk).TotalHours)) h ago ($($lastOk.ToString('yyyy-MM-dd HH:mm')))$tail - see $f"
  }
  $out
}

function Get-HealthLine($Pass = $null) {
  $lines = @()
  try { $lines += @(Get-WatchdogLines $Pass) } catch { }
  $cap = Get-CaptureHealthLine
  if ($cap) { $lines += $cap }
  if ($lines.Count) { return ($lines -join "`n") }
  $null
}

# A run-log line's time, or $null when its ts is missing or does not parse: such a line is passed over, so one
# bad line cannot hide the health line.
function Get-RunTime($R) {
  $t = [datetime]::MinValue
  if ($R -and $R.PSObject.Properties['ts'] -and [datetime]::TryParse([string]$R.ts, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::None, [ref]$t)) { return $t }
  $null
}
function Get-CaptureHealthLine {
  $capHome = Get-CapHome
  $runs = Join-Path $capHome 'runs.jsonl'
  $since = (Get-Date).AddHours(-24)
  $fails = @(); $gaveUp = @(); $warns = @()
  if (Test-Path -LiteralPath $runs) {
    foreach ($l in [IO.File]::ReadAllLines($runs, $Utf8)) {
      try { $r = ConvertFrom-Json -InputObject $l } catch { continue }
      $rt = Get-RunTime $r
      if ($null -eq $rt -or $rt -lt $since) { continue }
      if ([string]$r.outcome -like 'failed:*') { $fails += $r }
      elseif ([string]$r.outcome -eq 'skipped:session-rule-timeout-gave-up') { $gaveUp += $r }
      elseif ($r.PSObject.Properties['level'] -and [string]$r.level -eq 'WARN') { $warns += $r }
    }
  }
  # A session captured into nothing is never silent: one WARN line for each cause.
  $wl = @()
  $ni = @($warns | Where-Object { [string]$_.outcome -eq 'skipped:not-ignored' })
  if ($ni.Count) {
    $n = @($ni | ForEach-Object { [string]$_.session } | Select-Object -Unique).Count
    $at = (Get-RunTime $ni[0]).ToString('yyyy-MM-dd HH:mm')
    $wl += "Meridian capture: WARN $n session(s) since $at got no Episode and no extract: $($VaultLayout.sources_episodes) is not git-ignored in the vault (add /$($VaultLayout.sources_episodes)/ to its .gitignore) - see $runs"
  }
  $ne = @($warns | Where-Object { [string]$_.outcome -eq 'skipped:no-episode' })
  if ($ne.Count) {
    $at = (Get-RunTime $ne[0]).ToString('yyyy-MM-dd HH:mm')
    $wl += "Meridian capture: WARN $($ne.Count) extract(s) dropped since ${at}: no Episode section for their bytes (the Episode file is gone, or its section heading no longer reads) - see $runs"
  }
  # A session given up after 3 rule timeouts is named, never silent.
  $gu = ''
  if ($gaveUp.Count) {
    $ids = @($gaveUp | ForEach-Object { ([string]$_.session) } | Select-Object -Unique)
    $short = @($ids | Select-Object -First 5 | ForEach-Object { $_.Substring(0, [Math]::Min(8, $_.Length)) })
    $gu = "Meridian capture: $($ids.Count) session(s) given up after rule timeouts ($($short -join ', ')$(if ($ids.Count -gt 5) { ', ...' })) - see $runs"
  }
  if ($fails.Count) {
    $first = (Get-RunTime $fails[0]).ToString('yyyy-MM-dd HH:mm')
    $why = ([string]$fails[-1].outcome) -replace '^failed:', ''
    if ($why -eq 'not-signed-in') { $why = 'Claude Code is not signed in: run claude and sign in' }
    $line = "Meridian capture: $($fails.Count) failure(s) since $first ($why) - see $runs"
    if ($gu) { $line += "`n$gu" }
    return (@($line) + $wl) -join "`n"
  }
  if ($gu) { return (@($gu) + $wl) -join "`n" }
  if ($wl.Count) { return $wl -join "`n" }
  $pf = Join-Path $capHome 'pending.json'
  if (Test-Path -LiteralPath $pf) {
    try { $n = [int](ConvertFrom-Json -InputObject (Read-Text $pf)).n } catch { $n = 0 }
    if ($n -gt 10) { return "Meridian capture: $n sessions waiting for capture - see $runs" }
  }
  $null
}

# ---- backfill ----------------------------------------------------------------------------------
# -Backfill -Vault <v> -LedgerDir <folder> [-DryRun]. Episodes, with no model, for the interactive sessions under
# the projects folder that live capture never wrote, and for the transcript bytes it passed over (a span skipped
# while the vault did not ignore Episodes, bytes from before Episodes existed). Afterwards each selected session's
# ledger is ep = ex = offset = seen = its end (the end of its last complete line), so no extract follows: these
# bytes reach the vault only as Episode text. Bytes the session gains later are live capture's.
# Selection: every transcript Get-Transcripts finds, checked on the whole file as live capture checks a span. The
# reasons a session is left out:
#   session-rule, session-rule-timeout  session-exclude-patterns.txt
#   episode-exclude                     episode-exclude.txt names its id, or an 8+ character prefix of it
#   excluded-project                    capture-exclude.txt or a .nocapture file, for any cwd it reports
#   entrypoint                          not cli or claude-desktop (headless runs, the passes' own)
#   empty                               no turn to write
#   locked                              a capture worker holds it now
#   active                              written to in the last $BackfillIdleMinutes minutes: live capture's
#   extract-pending                     its ledger has an extract queued (ep > ex), which the backfill would cancel
# A selected session is new (no Episode file) or present. Bytes inside a section of its Episode files (by each
# section heading's byte range) are not written again. Every other range up to the end is cut at each new local
# day (the first turn line of a later day starts a piece), and each piece is written as a section of
# its own, through Write-Episode (so Protect-Text, as live capture), appended to the session's file so the turn
# anchors continue, and dated by its own first turn. A two-day session gets one file with two dated sections.
# Each selected session also says whether the folders it reports still exist (cwd ok, gone, or unknown when it
# reports none): for a folder that is gone, a .nocapture file or a remote: rule could not be checked.
# Refused before anything is written (and the dry run too): the vault does not git-ignore Episodes, the migration
# lock is held, the migrator's in-progress marker is in the vault's git folder, the session rules cannot be used,
# or the ledger folder or its backup would be inside the vault or a protected vault (not git-ignored, the
# pass would publish the backup's ledger copies, transcript paths and Episode copies).
# The backfill calls no model, so the sweep's piece budget (MERIDIAN_MEM_CAPTURE_SWEEP_PIECES) has nothing to bound here.
# Before writing: <ledger folder's parent>\backfill-<time>\ holds a copy of the ledger file of each session it will
# write (ledger\), a copy of each Episode file about to be appended to (episodes\), and manifest.json, rewritten
# after each session: the files written (path in the vault, new or append), each session's outcome and its ledger
# backup (none: it had no ledger). Rollback, for the manifest's sessions only, since live capture keeps moving
# the others: delete the new files, put back the appended ones, and restore each session's ledger file from the
# backup (or delete it, when it had none). Never restore the whole ledger folder. A run with nothing to write makes
# no backup and no manifest.
# Per session, the ledger is set to the end BEFORE its sections are written: a failure or Ctrl+C between the
# two leaves live capture nothing to capture or extract again, and a re-run still writes the sections, since the
# backfill finds its gaps by section coverage, not by the ledger.
# The ledger folder is the caller's (-LedgerDir), so a scratch run never touches the capture home's ledger. The
# exclusion files are still read from the capture home, and the report's header names each with its rule count.
# -DryRun writes nothing at all: no ledger is migrated or written, and nothing goes to runs.jsonl.
$BackfillIdleMinutes = 15
$MigrationMarker = 'meridian-e124-apply.json'   # scripts/migrate_layout.py MARKER_NAME, in the vault's git folder
function Test-MigrationMarker([string]$Vault) {
  if (-not (Get-Command git -ErrorAction SilentlyContinue)) { return $false }
  $gd = & git -C $Vault rev-parse --absolute-git-dir 2>$null
  if ($LASTEXITCODE -ne 0 -or -not "$gd".Trim()) { return $false }
  Test-Path -LiteralPath (Join-Path "$gd".Trim() $MigrationMarker)
}
function Get-AgentSetting([string[]]$Lines) {
  foreach ($l in $Lines) {
    if (-not $l.Contains('"type":"agent-setting"')) { continue }
    try { $a = [string](ConvertFrom-Json -InputObject $l).agentSetting } catch { continue }
    if ($a) { return $a }
  }
  ''
}
# The entrypoint of the first line that has one, in the first 256 KB of the transcript (as ConvertTo-Span takes
# it, without reading or parsing the whole file), or ''.
function Get-FirstEntrypoint([string]$Path) {
  $lines = @((Read-NewLines $Path 0 262144).Lines)
  foreach ($l in $lines) {
    if ($l.Contains('"type":"tool_result"')) { continue }
    $m = [regex]::Match($l, '"entrypoint"\s*:\s*"([^"\\]*)"')
    if ($m.Success) { return $m.Groups[1].Value }
  }
  ''
}
# The ranges of 0..End that no section of the given Episode files covers, in order: @{ A; B } (bytes A to B).
function Get-UncoveredRanges($Files, [long]$End) {
  $cov = @(foreach ($f in @($Files)) { Get-EpisodeSections (Read-Text $f.FullName) | ForEach-Object { [pscustomobject]@{ A = [long]$_.Start; B = [long]$_.End } } }) | Sort-Object A
  $pos = [long]0
  foreach ($c in $cov) {
    if ($pos -ge $End) { break }
    if ($c.A -gt $pos) { [pscustomobject]@{ A = $pos; B = [long][Math]::Min($c.A, $End) } }
    if ($c.B -gt $pos) { $pos = $c.B }
  }
  if ($pos -lt $End) { [pscustomobject]@{ A = $pos; B = $End } }
}
# True when the ledger file says ep = ex = offset = seen = End already.
function Test-LedgerAt([string]$SessionId, [long]$End) {
  $f = Get-LedgerPath $SessionId
  if (-not (Test-Path -LiteralPath $f)) { return $false }
  try { $j = ConvertFrom-Json -InputObject (Read-Text $f) } catch { return $false }
  foreach ($k in 'ep', 'ex', 'offset', 'seen') { if (-not $j.PSObject.Properties[$k] -or [long]$j.$k -ne $End) { return $false } }
  $true
}
# Bytes A to B (whole lines) as pieces @{ A; B }, cut where a turn line (user or assistant, not a tool result) of a
# later local day than the piece's starts. The cheap check is the line's last "timestamp" (the top-level one comes
# after the message); a cut is made only on the parsed line's own timestamp, the one ConvertTo-Span dates with.
function Split-ByDay([string]$Path, [long]$A, [long]$B) {
  $fs = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
  try {
    $fs.Position = $A
    $buf = New-Object byte[] ([int]($B - $A))
    $n = 0
    while ($n -lt $buf.Length) { $r = $fs.Read($buf, $n, $buf.Length - $n); if ($r -le 0) { break }; $n += $r }
  } finally { $fs.Close() }
  $cuts = @(); $day = $null; $pos = 0
  while ($pos -lt $n) {
    $nl = [Array]::IndexOf($buf, [byte]10, $pos, $n - $pos)
    if ($nl -lt 0) { $nl = $n - 1 }
    $line = $Utf8.GetString($buf, $pos, $nl - $pos + 1)
    if (($line.Contains('"type":"user"') -or $line.Contains('"type":"assistant"')) -and -not $line.Contains('"type":"tool_result"')) {
      $ms = [regex]::Matches($line, '"timestamp"\s*:\s*"([^"\\]*)"')
      $t = if ($ms.Count) { ConvertTo-LocalTime $ms[$ms.Count - 1].Groups[1].Value } else { $null }
      if ($t -and ($null -eq $day -or $t.Date -gt $day)) {
        $t2 = $null; try { $t2 = ConvertTo-LocalTime (ConvertFrom-Json -InputObject $line).timestamp } catch { }
        if ($t2) {
          if ($null -eq $day) { $day = $t2.Date }
          elseif ($t2.Date -gt $day) { $cuts += $A + $pos; $day = $t2.Date }
        }
      }
    }
    $pos = $nl + 1
  }
  $from = $A
  foreach ($c in $cuts) { [pscustomobject]@{ A = $from; B = [long]$c }; $from = [long]$c }
  [pscustomobject]@{ A = $from; B = $B }
}
# 'ok', 'gone' (a folder the session reports no longer exists) or 'unknown' (it reports none).
function Get-CwdState([string[]]$Cwds) {
  if (-not @($Cwds).Count) { return 'unknown' }
  foreach ($c in $Cwds) { $ok = $false; try { $ok = Test-Path -LiteralPath $c -PathType Container } catch { }; if (-not $ok) { return 'gone' } }
  'ok'
}
# The report's header: each exclusion file the backfill read, with its rule count, or none.
function Get-BackfillRulesReport($Rules) {
  if ($Rules.Exists) { "# rules $SessionRulesFile`: $($Rules.First.Count + $Rules.Agent.Count + $Rules.Keep.Count + $Rules.Strip.Count + $Rules.Env.Count) rules ($($Rules.Path))" }
  else { "# rules $SessionRulesFile`: none (no $($Rules.Path)): no worker session is excluded by a session rule" }
  $f = Join-Path (Get-CapHome) $CaptureExcludeFile
  if (Test-Path -LiteralPath $f -PathType Leaf) {
    $cr = @(Get-CaptureRules)
    $bad = @($cr | Where-Object { -not (Test-UsableRule $_) })
    $l = "# rules $CaptureExcludeFile`: $($cr.Count) rules"
    if ($bad.Count) { $l += ", $($bad.Count) unusable (they match nothing: not a rooted path, glob or remote:): $($bad -join '; ')" }
    "$l ($f)"
  } else { "# rules $CaptureExcludeFile`: none (no $f)" }
  $f = Join-Path (Get-CapHome) 'episode-exclude.txt'
  if (Test-Path -LiteralPath $f -PathType Leaf) {
    $n = @([IO.File]::ReadAllLines($f, $Utf8) | ForEach-Object { $_.Trim() } | Where-Object { $_.Length -ge 8 -and -not $_.StartsWith('#') }).Count
    "# rules episode-exclude.txt: $n entries ($f)"
  } else { "# rules episode-exclude.txt: none (no $f)" }
}
# One transcript's place in the backfill: Status selected or excluded (Reason), Kind (entrypoint, and agent=<its
# agent setting> when it has one), UserTurns, Bytes (the transcript's), End, Cwd (ok, gone or unknown), Present (an
# Episode file exists), Ranges (the uncovered byte ranges, before the day cut), Gaps (the pieces, each with its Span
# and Turns), GapBytes, EpisodeBytes (UTF-8 bytes of the turns to write, before redaction and anchors), Work
# (something to write or a ledger to set) and Outcome (after a run).
function New-BackfillEntry($File) {
  [pscustomobject]@{ Id = $File.BaseName; Path = $File.FullName; Status = 'excluded'; Reason = ''; Kind = ''; UserTurns = 0; Bytes = [long]$File.Length
                     End = [long]0; Cwd = ''; Present = $false; Files = @(); Ranges = ''; Gaps = @(); GapBytes = [long]0; EpisodeBytes = [long]0; Work = $false; Outcome = '' }
}
# Whatever throws while one transcript is planned (a \\?\ cwd in the exclusion check) skips that
# transcript, reason "error: <message>" (one line), instead of stopping the whole plan. Fail-closed for
# it: it gets no Episode.
function Get-BackfillEntrySafe($File, $Rules, [string]$Vault) {
  try { Get-BackfillEntry $File $Rules $Vault }
  catch { $e = New-BackfillEntry $File; $e.Reason = 'error: ' + ($_.Exception.Message -replace '\s+', ' ').Trim(); $e }
}
function Get-BackfillEntry($File, $Rules, [string]$Vault) {
  $sid = $File.BaseName
  $e = New-BackfillEntry $File
  $role = Get-SessionRule $File.FullName $Rules
  if ($role -eq 'timeout') { $e.Reason = 'session-rule-timeout'; return $e }
  if ($role -eq 'excluded') { $e.Reason = 'session-rule'; return $e }
  if (Test-EpisodeExcluded $sid) { $e.Reason = 'episode-exclude'; return $e }
  # Most transcripts are headless runs: the head of the file says so before the whole file is read and parsed.
  $first = Get-FirstEntrypoint $File.FullName
  if ($first -and @('cli', 'claude-desktop') -notcontains $first) { $e.Kind = $first; $e.Reason = 'entrypoint'; return $e }
  $r = Read-NewLines $File.FullName 0
  $e.End = $r.End
  if (-not $r.Lines.Count) { $e.Reason = 'empty'; return $e }
  $cwds = @(Get-SessionCwds $File.FullName $r.Lines)
  foreach ($c in $cwds) { if (Test-CaptureExcluded $c) { $e.Reason = 'excluded-project'; return $e } }
  $span = ConvertTo-Span $r.Lines $Rules
  if ($span.RuleTimeout) { $e.Reason = 'session-rule-timeout'; return $e }
  $e.Kind = [string]$span.Entrypoint
  $agent = Get-AgentSetting $r.Lines
  if ($agent) { $e.Kind += " agent=$agent" }
  $e.UserTurns = $span.UserCount
  if (@('cli', 'claude-desktop') -notcontains $span.Entrypoint) { $e.Reason = 'entrypoint'; return $e }
  if (-not ((@($span.EpisodeTurns) -join '').Trim())) { $e.Reason = 'empty'; return $e }
  if (Test-Locked $sid) { $e.Reason = 'locked'; return $e }
  if (((Get-Date) - $File.LastWriteTime).TotalMinutes -lt $BackfillIdleMinutes) { $e.Reason = 'active'; return $e }
  $led = Get-Ledger $sid
  if ($led.ep -gt $led.ex) { $e.Reason = 'extract-pending'; return $e }
  $e.Status = 'selected'
  $e.Cwd = Get-CwdState $cwds
  $e.Files = @(Get-EpisodeFiles $Vault $sid)
  $e.Present = [bool]$e.Files.Count
  $ranges = @(Get-UncoveredRanges $e.Files $r.End)
  $e.Ranges = @($ranges | ForEach-Object { "$($_.A)-$($_.B)" }) -join ','
  $e.Gaps = @($ranges | ForEach-Object { Split-ByDay $File.FullName $_.A $_.B } | ForEach-Object {
      $s = if ($_.A -eq 0 -and $_.B -eq $r.End) { $span } else { ConvertTo-Span (Read-NewLines $File.FullName $_.A $_.B).Lines $Rules }
      $_ | Add-Member -NotePropertyName Span -NotePropertyValue $s -PassThru |
        Add-Member -NotePropertyName Turns -NotePropertyValue @(@($s.EpisodeTurns) | Where-Object { ([string]$_).Trim() }) -PassThru
    })
  foreach ($g in $e.Gaps) {
    $e.GapBytes += $g.B - $g.A
    if ($g.Turns.Count) { $e.EpisodeBytes += $Utf8.GetByteCount(($g.Turns -join "`n`n")) }
  }
  $e.Work = [bool]@($e.Gaps | Where-Object { $_.Turns.Count }).Count -or -not (Test-LedgerAt $sid $r.End)
  $e
}
function Save-BackfillManifest($Man, [string]$Path) { Write-Text $Path (ConvertTo-Json -Depth 6 -InputObject $Man) }
function Get-VaultRelPath([string]$Vault, [string]$Path) { ($Path.Substring($Vault.TrimEnd('\').Length).TrimStart('\')) -replace '\\', '/' }
# One selected session, its lock held: its ledger set to its end, then its gaps written as Episode sections (in
# that order). Returns 'written', 'present' (nothing to add), or 'skipped:changed' when live capture wrote a
# section or queued an extract since the plan: then nothing is written, and a later run plans the session again.
# $Files gets each file written.
function Write-BackfillSession($E, [string]$Vault, $Files) {
  $now = @(Get-UncoveredRanges @(Get-EpisodeFiles $Vault $E.Id) $E.End | ForEach-Object { "$($_.A)-$($_.B)" }) -join ','
  $l = Get-Ledger $E.Id
  if ($now -cne $E.Ranges -or $l.ep -gt $l.ex) { return 'skipped:changed' }
  if (-not (Test-LedgerAt $E.Id $E.End)) { Set-Ledger $E.Id $E.End $E.End 0 $E.End $E.End }
  $had = @($E.Files | ForEach-Object { $_.FullName })
  $wrote = 0
  foreach ($g in $E.Gaps) {
    if (-not $g.Turns.Count) { continue }
    $g.Span.SessionId = $E.Id
    $g.Span.EpFirstTs = $g.Span.FirstTs
    $f = Write-Episode $Vault $g.Span $E.Path $g.A $g.B $g.Turns
    $wrote++
    $rel = Get-VaultRelPath $Vault $f
    if (-not @($Files | Where-Object { $_.path -eq $rel }).Count) { $Files.Add([ordered]@{ path = $rel; session = $E.Id; action = $(if ($had -contains $f) { 'append' } else { 'new' }) }) }
    $had += $f
  }
  if ($wrote) { 'written' } else { 'present' }
}
# The backfill. Returns Refused (why it refused, or ''), Rules (the report's header lines), Plan (every transcript's
# entry), Manifest and Backup ('' when nothing was written), and DryRun. Nothing goes to runs.jsonl meanwhile.
function Invoke-Backfill([string]$Vault, [string]$LedgerDir, [switch]$DryRun) {
  $saved = @($script:LedgerDirOverride, $script:LedgerReadOnly, $script:RunLogOff)
  try {
    $script:RunLogOff = $true
    Invoke-BackfillRun -Vault $Vault -LedgerDir $LedgerDir -DryRun:$DryRun
  } finally {
    $script:LedgerDirOverride = $saved[0]; $script:LedgerReadOnly = $saved[1]; $script:RunLogOff = $saved[2]
  }
}
# A folder, or its nearest existing parent (one that does not exist yet cannot be a junction), checked as the pass
# checks a vault: by spelling, then by folder identity. True when it is the vault or inside it, inside a protected
# vault, or cannot be resolved.
function Test-InVault([string]$Path, [string]$Vault, [switch]$NoSettings) {
  $p = [IO.Path]::GetFullPath($Path).TrimEnd('\')
  while ($p -and -not (Test-Path -LiteralPath $p)) { $p = [IO.Path]::GetDirectoryName($p) }
  if (-not $p) { return $true }
  (Get-VaultGuard $p @($Vault) -NoSettings:$NoSettings) -ne 'clear'
}
function Invoke-BackfillRun([string]$Vault, [string]$LedgerDir, [switch]$DryRun) {
  $res = [pscustomobject]@{ Refused = ''; Rules = @(); Plan = @(); Manifest = ''; Backup = ''; DryRun = [bool]$DryRun }
  if (-not $Vault -or -not (Test-Path -LiteralPath $Vault -PathType Container)) { $res.Refused = "refused: -Vault is not a folder: $Vault"; return $res }
  if (-not $LedgerDir) {
    if (-not $DryRun) { $res.Refused = "refused: a backfill writes ledger entries, so it needs -LedgerDir <folder> (the capture home's is $(Join-Path (Get-CapHome) 'ledger'))"; return $res }
    $LedgerDir = Join-Path (Get-CapHome) 'ledger'
  }
  $Vault = [IO.Path]::GetFullPath($Vault).TrimEnd('\'); $LedgerDir = [IO.Path]::GetFullPath($LedgerDir).TrimEnd('\')
  if ((Test-InVault $LedgerDir $Vault) -or (Test-InVault (Split-Path -Parent $LedgerDir) $Vault)) {
    $res.Refused = "refused: -LedgerDir $LedgerDir would put the ledger or its backup ($(Split-Path -Parent $LedgerDir)\backfill-<time>) inside the vault or a protected vault, where the pass would commit it; use a folder outside the vault"; return $res
  }
  if (Test-MigrationLocked $Vault) { $res.Refused = 'refused: the layout migration lock is held on this vault; run the backfill after the migration'; return $res }
  if (Test-MigrationMarker $Vault) { $res.Refused = "refused: the layout migration's in-progress marker ($MigrationMarker) is in the vault's git folder; finish or recover the migration first"; return $res }
  if (-not (Test-EpisodesIgnored $Vault)) { $res.Refused = "refused: $($VaultLayout.sources_episodes) is not git-ignored in the vault: add /$($VaultLayout.sources_episodes)/ to its .gitignore"; return $res }
  $rules = Get-SessionRules
  if ($rules.Failed) { $res.Refused = "refused: the session rules in $($rules.Path) cannot be used (a session rule is not usable, or the file cannot be read): $(@($rules.Invalid) -join '; ')"; return $res }
  $res.Rules = @(Get-BackfillRulesReport $rules)
  $script:LedgerDirOverride = $LedgerDir; $script:LedgerReadOnly = $true
  $res.Plan = @(Get-Transcripts | Sort-Object Name | ForEach-Object { Get-BackfillEntrySafe $_ $rules $Vault })
  $work = @($res.Plan | Where-Object { $_.Status -eq 'selected' -and $_.Work })
  if ($DryRun -or -not $work.Count) { return $res }
  # Backup and manifest, before anything is written.
  $base = Join-Path (Split-Path -Parent $LedgerDir) ('backfill-' + (Get-Date).ToString('yyyyMMdd-HHmmss'))
  $bk = $base
  for ($i = 2; Test-Path -LiteralPath $bk; $i++) { $bk = "$base-$i" }
  New-Item -ItemType Directory -Force -Path (Join-Path $bk 'ledger'), (Join-Path $bk 'episodes') | Out-Null
  # The ledger files of the sessions it will write, and no other.
  $lb = @{}
  foreach ($e in $work) {
    $lf = Get-LedgerPath $e.Id
    if (Test-Path -LiteralPath $lf -PathType Leaf) { Copy-Item -LiteralPath $lf -Destination (Join-Path $bk 'ledger'); $lb[$e.Id] = "ledger/$($e.Id).json" }
  }
  foreach ($e in $work) { if ($e.Present -and @($e.Gaps | Where-Object { $_.Turns.Count }).Count) { Copy-Item -LiteralPath $e.Files[0].FullName -Destination (Join-Path $bk 'episodes') } }
  $man = [ordered]@{ v = 1; created = (Get-Date).ToString('o'); vault = $Vault; ledger_dir = $LedgerDir; backup = $bk; status = 'running'
                     rollback = "for the manifest's sessions only: delete the files marked new, put back the ones marked append from episodes\, and restore each session's ledger file from its ledger_backup (delete it when ledger_backup is null); never restore the whole ledger folder"
                     files = @(); sessions = @($work | ForEach-Object { [ordered]@{ session = $_.Id; transcript = $_.Path; present = $_.Present; end = $_.End
                                                                                  gaps = @($_.Gaps | ForEach-Object { "$($_.A)-$($_.B)" }); ledger_backup = $lb[$_.Id]; outcome = 'planned' } }) }
  $res.Backup = $bk; $res.Manifest = Join-Path $bk 'manifest.json'
  Save-BackfillManifest $man $res.Manifest
  $script:LedgerReadOnly = $false
  $files = New-Object Collections.Generic.List[object]
  for ($i = 0; $i -lt $work.Count; $i++) {
    $e = $work[$i]
    if (Test-MigrationLocked $Vault) { $man.status = 'stopped: the layout migration lock was taken'; break }
    if (-not (Enter-Lock $e.Id)) { $e.Outcome = 'skipped:locked' }
    else {
      try { $e.Outcome = Write-BackfillSession $e $Vault $files }
      catch { $e.Outcome = 'failed:' + ($_.Exception.Message -replace '\s+', ' ') }
      finally { Exit-Lock $e.Id }
    }
    $man.sessions[$i].outcome = $e.Outcome
    $man.files = $files.ToArray()
    Save-BackfillManifest $man $res.Manifest
  }
  if ($man.status -eq 'running') { $man.status = 'done' }
  Save-BackfillManifest $man $res.Manifest
  $res
}
# The report: the exclusion files read, one tab-separated line per transcript, a summary, and the manifest.
#   selected <id> <kind> <user turns> <transcript bytes> new|present <bytes to write> <episode bytes> cwd-<ok|gone|unknown> [<outcome>]
#   excluded <id> <reason>   (reason "error: <message>" when planning that transcript threw; the summary counts them)
function Format-BackfillReport($Res) {
  if ($Res.Refused) { return $Res.Refused }
  $Res.Rules
  '# selected id kind user-turns transcript-bytes new|present gap-bytes episode-bytes cwd [outcome]; excluded id reason'
  foreach ($e in $Res.Plan) {
    if ($e.Status -eq 'selected') {
      $l = "selected`t$($e.Id)`t$($e.Kind)`t$($e.UserTurns)`t$($e.Bytes)`t$(if ($e.Present) { 'present' } else { 'new' })`t$($e.GapBytes)`t$($e.EpisodeBytes)`tcwd-$($e.Cwd)"
      if ($e.Outcome) { $l += "`t$($e.Outcome)" }
      $l
    } else { "excluded`t$($e.Id)`t$($e.Reason)" }
  }
  $sel = @($Res.Plan | Where-Object { $_.Status -eq 'selected' })
  $new = @($sel | Where-Object { -not $_.Present }).Count
  $tb = [long]0; $eb = [long]0; foreach ($e in $sel) { $tb += $e.Bytes; $eb += $e.EpisodeBytes }
  $s = "summary selected=$($sel.Count) new=$new present=$($sel.Count - $new) excluded=$(@($Res.Plan).Count - $sel.Count) transcript-bytes=$tb episode-bytes=$eb cwd-gone=$(@($sel | Where-Object { $_.Cwd -eq 'gone' }).Count) error=$(@($Res.Plan | Where-Object { $_.Status -ne 'selected' -and $_.Reason -like 'error*' }).Count)"
  if ($Res.DryRun) { $s += ' (dry run: nothing written)' }
  elseif (-not $Res.Manifest) { $s += ' (nothing to write)' }
  $s
  if ($Res.Manifest) { "manifest $($Res.Manifest)" }
}

# ---- functions added by later tasks go above this line ------------------------------------
if ($Lib) { return }

# ---- main ---------------------------------------------------------------------------------
# File mode first, and outside the fail-closed block below: a harness needs the outcome and a
# non-zero exit on failure. It never sets MERIDIAN_MEM_VAULT_PATH or reads the capture home.
if ($TranscriptFile) {
  try { $fr = Invoke-CaptureFile $TranscriptFile $Vault $Date $SessionId }
  catch { $fr = @{ Outcome = 'failed:exception ' + ($_.Exception.Message -replace '\s+', ' '); Path = $null } }
  # The episode line first: a harness reads the last line as the outcome.
  if ($fr.Episode) { "episode=$($fr.Episode) $($fr.EpisodePath)" }
  if ($fr.Path) { "$($fr.Outcome) $($fr.Path)" } else { $fr.Outcome }
  if ($fr.Outcome -eq 'failed:no-protected-list') { [Console]::Error.WriteLine((Get-NoProtectedSetMessage 'capture file mode' -NoSettings)) }
  if ($fr.Outcome -eq 'written') { exit 0 } else { exit 1 }
}
# File mode's extract step: one "extract=<file>" line per file written, then the outcome as the last line.
if ($ExtractEpisode) {
  try { $xr = Invoke-ExtractFile $ExtractEpisode $Vault }
  catch { $xr = @{ Outcome = 'failed:exception ' + ($_.Exception.Message -replace '\s+', ' '); Files = @() } }
  foreach ($f in @($xr.Files)) { "extract=$f" }
  $xr.Outcome
  if ($xr.Outcome -eq 'failed:no-protected-list') { [Console]::Error.WriteLine((Get-NoProtectedSetMessage 'extract file mode' -NoSettings)) }
  if ($xr.Outcome -in 'extracted', 'nothing') { exit 0 } else { exit 1 }
}
# Backfill: an operator's command, not a hook: it prints why it refused and exits 1, and exits 2 when
# a session failed, was held by a capture worker or changed meanwhile (run it again for those).
if ($Backfill) {
  try { $bres = Invoke-Backfill -Vault $Vault -LedgerDir $LedgerDir -DryRun:$DryRun }
  catch { 'failed: ' + ($_.Exception.Message -replace '\s+', ' '); exit 1 }
  Format-BackfillReport $bres
  if ($bres.Refused) { exit 1 }
  if (@($bres.Plan | Where-Object { $_.Outcome -like 'failed:*' -or $_.Outcome -like 'skipped:*' }).Count) { exit 2 }
  exit 0
}
# Hooks are fail-closed: whatever happens, exit 0 without delaying the session.
try {
  if ($Vault) { Set-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH' $Vault }
  $hookVault = Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH'
  $vaultArgs = @()
  if ($hookVault) { $vaultArgs = @('-Vault', (Format-Arg $hookVault)) }
  if ($SessionEnd -or $SessionStart) {
    if ((Get-MeridianEnv 'MERIDIAN_MEM_CAPTURE_CHILD') -eq '1') { exit 0 }
    $hookInput = Read-HookInput
    if ($SessionEnd) {
      $tp = if ($hookInput) { [string]$hookInput.transcript_path } else { '' }
      if ($tp -and (Test-Path -LiteralPath $tp)) {
        Start-Detached (@('-Worker', (Format-Arg $tp), '-Trigger', 'session-end') + $vaultArgs)
      }
    } else {
      Start-Detached (@('-Sweep') + $vaultArgs)
      # Start the vault pass when a stage is due (startup, resume and compaction alike).
      $pass = $null
      $cwd = if ($hookInput -and $hookInput.PSObject.Properties['cwd']) { [string]$hookInput.cwd } else { (Get-Location).ProviderPath }
      try { $pass = Invoke-DueTrigger $hookVault 'session-start' { Test-PassBarred $hookInput } $cwd } catch { }
      $line = Get-HealthLine $pass
      if ($line) { $line }
    }
    exit 0
  }
  if ($Worker) {
    # The session has ended, so its Episode is written and extracted now, not after 2 h idle.
    Invoke-Capture $Worker $Trigger | Out-Null
    # A compaction writes the Episode and stops, so it makes no model call and never
    # stalls the session. The extract stays pending (ledger ep > ex); the session's end-of-session worker or the
    # sweep makes it, once, over everything written since.
    if ($Trigger -ne 'compact') { Invoke-Extract $Worker $Trigger | Out-Null }
    # A session just ended and was captured; the same due check (not for an excluded session, nor
    # one whose rule match timed out).
    try { if (@('excluded', 'timeout') -notcontains (Get-SessionRule $Worker)) { Invoke-DueTrigger $hookVault 'capture' $false (Get-TranscriptCwd $Worker) | Out-Null } } catch { }
    exit 0
  }
  if ($Sweep) {
    Invoke-Sweep
    exit 0
  }
} catch { exit 0 }
exit 0
