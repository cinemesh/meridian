# settings.json writer shared by setup.ps1 and capture\install.ps1. ConvertTo-Json re-indented
# the whole file and rewrote it on every run. Claude Code writes the file as
# JSON.stringify(s, null, 2); this emits the same shape, so keys keep their order and spelling,
# and a run that changes nothing writes nothing.
function ConvertTo-JsonString([string]$Text) {
  $e = [regex]::Replace($Text, '[\\"\x00-\x1f]', {
      param($m)
      switch -CaseSensitive ($m.Value) {
        '\' { '\\' } '"' { '\"' } "`b" { '\b' } "`f" { '\f' } "`n" { '\n' } "`r" { '\r' } "`t" { '\t' }
        default { '\u{0:x4}' -f [int][char]$m.Value }
      }
    })
  '"' + $e + '"'
}
function ConvertTo-SettingsJson($Value, [string]$Indent = '') {
  $in = $Indent + '  '
  if ($null -eq $Value) { return 'null' }
  if ($Value -is [bool]) { return $(if ($Value) { 'true' } else { 'false' }) }
  if ($Value -is [string]) { return ConvertTo-JsonString $Value }
  if ($Value -is [Collections.IList]) {
    if ($Value.Count -eq 0) { return '[]' }
    return "[`n" + (@(foreach ($v in $Value) { $in + (ConvertTo-SettingsJson $v $in) }) -join ",`n") + "`n$Indent]"
  }
  if ($Value -is [Management.Automation.PSCustomObject]) {
    $props = @($Value.PSObject.Properties)
    if ($props.Count -eq 0) { return '{}' }
    return "{`n" + (@(foreach ($p in $props) { $in + (ConvertTo-JsonString $p.Name) + ': ' + (ConvertTo-SettingsJson $p.Value $in) }) -join ",`n") + "`n$Indent}"
  }
  if ($Value -is [double] -or $Value -is [single]) { return $Value.ToString('R', [Globalization.CultureInfo]::InvariantCulture) }
  [Convert]::ToString($Value, [Globalization.CultureInfo]::InvariantCulture)
}
# Whether $Settings would be written: it differs from $Raw (the text read at the start).
function Test-SettingsChanged([string]$Raw, $Settings) {
  (ConvertTo-SettingsJson $Settings) -cne (ConvertTo-SettingsJson (ConvertFrom-Json -InputObject $Raw))
}
# What a write would change, for a dry run: the lines only the old text has ("- ") and those only the
# new one has ("+ "), in the shape the file is written in.
function Write-SettingsDiff([string]$Raw, $Settings) {
  $old = @((ConvertTo-SettingsJson (ConvertFrom-Json -InputObject $Raw)) -split "`n")
  $new = @((ConvertTo-SettingsJson $Settings) -split "`n")
  foreach ($l in $old) { if ($new -cnotcontains $l) { "  - $($l.Trim())" } }
  foreach ($l in $new) { if ($old -cnotcontains $l) { "  + $($l.Trim())" } }
}
# Writes $Settings to $Path only when it differs from $Raw (the text read at the start), keeping
# a backup and the file's line endings. Returns the backup path, or $null when nothing changed.
function Save-Settings([string]$Path, [string]$Raw, $Settings, [string]$Tag) {
  $now = ConvertTo-SettingsJson $Settings
  if ($now -ceq (ConvertTo-SettingsJson (ConvertFrom-Json -InputObject $Raw))) { return $null }
  $utf8 = New-Object Text.UTF8Encoding($false)
  $backup = "$Path.bak-$Tag-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
  [IO.File]::WriteAllText($backup, $Raw, $utf8)
  $eol = if ($Raw.Contains("`r`n")) { "`r`n" } else { "`n" }
  if ($Raw -match '\n\s*$') { $now += "`n" }
  [IO.File]::WriteAllText($Path, $now.Replace("`n", $eol), $utf8)
  $backup
}
