# Shared by tasks-tidy.ps1 and migrate.ps1: frontmatter read/write and link-safe moves.
$Utf8 = New-Object Text.UTF8Encoding($false)

function Read-Note([string]$Path) {
  $raw = [IO.File]::ReadAllText($Path, $Utf8)
  $nl = if ($raw.Contains("`r`n")) { "`r`n" } else { "`n" }
  $t = $raw -replace "`r`n", "`n"
  if (-not $t.StartsWith("---`n")) { return $null }
  $end = $t.IndexOf("`n---`n", 3)
  if ($end -lt 0) { return $null }
  @{ Front = $t.Substring(4, $end - 4); Body = $t.Substring($end + 5); NL = $nl }
}
function Write-Note([string]$Path, $Note) {
  $t = "---`n" + $Note.Front + "`n---`n" + $Note.Body
  if ($Note.NL -eq "`r`n") { $t = $t -replace "`n", "`r`n" }
  [IO.File]::WriteAllText($Path, $t, $Utf8)
}
function Get-Field([string]$Front, [string]$Key) {
  $m = [regex]::Match($Front, '(?m)^' + [regex]::Escape($Key) + ':[ \t]*(.*?)[ \t]*$')
  if (-not $m.Success) { return $null }
  $m.Groups[1].Value.Trim('"', "'")
}
function Set-Field([string]$Front, [string]$Key, [string]$Value) {
  $re = '(?m)^' + [regex]::Escape($Key) + ':.*$'
  if ([regex]::IsMatch($Front, $re)) { return [regex]::Replace($Front, $re, ($Key + ': ' + $Value).Replace('$', '$$')) }
  $Front.TrimEnd("`n") + "`n" + $Key + ': ' + $Value
}
function Get-LastActive($Note, [IO.FileInfo]$File) {
  foreach ($k in 'updated', 'date') {
    $s = Get-Field $Note.Front $k
    $d = [datetime]::MinValue
    if ($s -and [datetime]::TryParse($s, [ref]$d)) { return $d.Date }
  }
  $File.LastWriteTime.Date
}
# Moves a task note and rewrites every [[old-path link in the vault, so nothing breaks.
function Move-Task([string]$Vault, [string]$Rel, [string]$DestDir) {
  $name = [IO.Path]::GetFileNameWithoutExtension($Rel)
  $destRel = "$DestDir/$name.md"; $i = 2
  while (Test-Path -LiteralPath (Join-Path $Vault $destRel)) { $destRel = "$DestDir/$name ($i).md"; $i++ }
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent (Join-Path $Vault $destRel)) | Out-Null
  Move-Item -LiteralPath (Join-Path $Vault $Rel) -Destination (Join-Path $Vault $destRel)
  $old = $Rel.Substring(0, $Rel.Length - 3); $new = $destRel.Substring(0, $destRel.Length - 3)
  $re = '\[\[' + [regex]::Escape($old) + '(?=[\]|#])'
  foreach ($f in Get-ChildItem -LiteralPath $Vault -Recurse -Filter '*.md' -File | Where-Object { $_.FullName -notmatch '\\\.(git|trash)\\' }) {
    $t = [IO.File]::ReadAllText($f.FullName, $Utf8)
    if (-not $t.Contains('[[' + $old)) { continue }
    $u = [regex]::Replace($t, $re, ('[[' + $new).Replace('$', '$$'))
    if ($u -ne $t) { [IO.File]::WriteAllText($f.FullName, $u, $Utf8) }
  }
  $destRel
}
