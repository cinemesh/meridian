# Keeps the to-do lists honest. Agents record work as the project
# note's next: field, so Tasks/Agent/ only holds legacy files (scripts/agent_next.py migrate empties it). Agent tasks: archived when done or
# cancelled, after IdleDays without activity, and beyond a cap of Cap open (least recently active
# first). Human tasks: archived only once marked done or cancelled; never edited otherwise.
# A Human task carrying source: (agent-made) with neither requested: nor reason: is reported, not moved
# (agent_next.py waiting makes them, with requested: when the owner asked, reason: blocked otherwise).
# -Task archives one Tasks/Agent/<name>.md card on request and touches nothing else - no sweep, no cap,
# no Human tasks.
param([string]$Vault, [int]$IdleDays = 14, [int]$Cap = 15, [switch]$DryRun, [string]$Today, [string]$Task)
# -Vault defaults to MERIDIAN_MEM_VAULT_PATH, else the old OBSIDIAN_VAULT_PATH, read by Get-MeridianEnv from
# brain-capture.ps1 (installed beside this script; in the repo, in ..\capture).
if (-not $Vault) {
  $capLib = @((Join-Path $PSScriptRoot 'brain-capture.ps1'), (Join-Path $PSScriptRoot '..\capture\brain-capture.ps1') | Where-Object { Test-Path -LiteralPath $_ })[0]
  if ($capLib) { $Vault = & { param($CapLib) . $CapLib -Lib; Get-MeridianEnv 'MERIDIAN_MEM_VAULT_PATH' } $capLib }
}
. (Join-Path $PSScriptRoot 'tasks-lib.ps1')
$now = if ($Today) { [datetime]::Parse($Today).Date } else { (Get-Date).Date }
$stamp = $now.ToString('yyyy-MM-dd')

if ($Task) {
  $m = [regex]::Match($Task, '^Tasks/Agent/([^/\\]+)\.md$')
  if (-not $m.Success -or $Task.Contains('..')) {
    "refused $Task`: -Task must be Tasks/Agent/<name>.md"
    exit 1
  }
  $name = $m.Groups[1].Value
  $full = Join-Path $Vault $Task
  if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
    "refused $name`: not found"
    exit 1
  }
  $n = Read-Note $full
  if (-not $n) {
    "refused $name`: no frontmatter"
    exit 1
  }
  $status = [string](Get-Field $n.Front 'status')
  if (@('done', 'cancelled') -notcontains $status) {
    "refused $name`: status is '$status', not done or cancelled"
    exit 2
  }
  "archived agent $name ($status)"
  if (-not $DryRun) {
    $n.Front = Set-Field (Set-Field $n.Front 'archived' $stamp) 'archived-reason' $status
    Write-Note $full $n
    Move-Task $Vault $Task 'Tasks/Archive' | Out-Null
  }
  exit 0
}

$counts = @{ agent = 0; human = 0; warn = 0 }

function Get-Tasks([string]$Dir) {
  $p = Join-Path $Vault $Dir
  if (-not (Test-Path -LiteralPath $p)) { return @() }
  @(Get-ChildItem -LiteralPath $p -Filter '*.md' -File | ForEach-Object {
    $n = Read-Note $_.FullName
    if ($n) { [pscustomobject]@{ File = $_; Note = $n; Rel = "$Dir/$($_.Name)"; Status = [string](Get-Field $n.Front 'status'); Last = (Get-LastActive $n $_) } }
  })
}
function Archive($t, [string]$Owner, [string]$Reason) {
  "archive $Owner $($t.File.BaseName) ($Reason, last active $($t.Last.ToString('yyyy-MM-dd')))"
  $counts[$Owner]++
  if ($DryRun) { return }
  $t.Note.Front = Set-Field (Set-Field $t.Note.Front 'archived' $stamp) 'archived-reason' $Reason
  Write-Note $t.File.FullName $t.Note
  Move-Task $Vault $t.Rel 'Tasks/Archive' | Out-Null
}

$open = @()
foreach ($t in Get-Tasks 'Tasks/Agent') {
  if (@('done', 'cancelled') -contains $t.Status) { Archive $t 'agent' $t.Status }
  elseif (($now - $t.Last).TotalDays -ge $IdleDays) { Archive $t 'agent' "idle-$($IdleDays)d" }
  else { $open += $t }
}
$open = @($open | Sort-Object Last -Descending)
if ($open.Count -gt $Cap) { foreach ($t in $open[$Cap..($open.Count - 1)]) { Archive $t 'agent' 'cap' } }
foreach ($t in Get-Tasks 'Tasks/Human') {
  if (@('done', 'cancelled') -contains $t.Status) { Archive $t 'human' $t.Status }
  elseif ((Get-Field $t.Note.Front 'source') -and -not (Get-Field $t.Note.Front 'requested') -and -not (Get-Field $t.Note.Front 'reason')) {
    "WARN human task made by an agent without requested: or reason: $($t.File.BaseName)"
    $counts.warn++
  }
}
"tasks-tidy: archived $($counts.agent) agent, $($counts.human) human; $([Math]::Min($open.Count, $Cap)) agent open; $($counts.warn) warning(s)$(if ($DryRun) { ' (dry run)' })"
exit 0
