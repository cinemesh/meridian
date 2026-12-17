# The protected vaults are one derived set: the process env lists, the same names from the User-scope env
# (HKCU, which a sandboxed USERPROFILE cannot redirect), and the vault settings.json names. Nothing is
# hard-coded, so the plugin works on any machine. Synthetic vault folders only: the real vault is never opened.
. (Join-Path $PSScriptRoot 'common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
$sb = New-Sandbox
$script = Join-Path $CaptureDir 'brain-capture.ps1'

# ---- the real User-scope read (before any stand-in) ----------------------------------------------------------
T 'Get-UserScopeEnv reads the real User-scope env (Path is set there)' ([bool](Get-UserScopeEnv 'Path'))
T 'Get-UserScopeEnv: a name that is not set is empty, not an error' ((Get-UserScopeEnv 'MERIDIAN_MEM_NO_SUCH_NAME_X') -eq '')

# The known-folder profile is the same whatever USERPROFILE says, so settings.json is read from there too.
$RealGetKnownProfile = ${function:Get-KnownProfile}
$kp = & $RealGetKnownProfile
T 'Get-KnownProfile reads the known-folder profile: an existing folder' ($kp -and (Test-Path -LiteralPath $kp -PathType Container))
T 'Get-KnownProfile is the same as [Environment]::GetFolderPath(UserProfile)' ($kp -eq [Environment]::GetFolderPath('UserProfile'))
T 'Get-KnownProfile is not the redirected USERPROFILE (a sandbox cannot move it)' ($kp -ne $env:USERPROFILE)

# Stand-ins: a sandbox cannot redirect HKCU or the known folder, and a test must not write to either.
$script:UserEnv = @{}
function Get-UserScopeEnv([string]$Name) { [string]$script:UserEnv[$Name] }
$script:KnownProf = ''
function Get-KnownProfile { $script:KnownProf }

$names = 'BRAIN_PROTECTED_VAULTS', 'MERIDIAN_MEM_PROTECTED_VAULTS'
$vaultNames = 'OBSIDIAN_VAULT_PATH', 'MERIDIAN_MEM_VAULT_PATH'
$settingsFile = Join-Path $env:USERPROFILE '.claude\settings.json'
function Reset-Sources {
  foreach ($n in $names) { Remove-Item "Env:\$n" -ErrorAction SilentlyContinue }
  Remove-Item Env:\MERIDIAN_MEM_EXTRA_PROFILES -ErrorAction SilentlyContinue
  $script:UserEnv = @{}
  $script:KnownProf = ''
  if (Test-Path -LiteralPath $settingsFile) { Remove-Item -LiteralPath $settingsFile -Force }
}
function Set-Settings($obj) {
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $settingsFile) | Out-Null
  [IO.File]::WriteAllText($settingsFile, (ConvertTo-Json -Depth 5 -InputObject $obj), $Utf8)
}
Reset-Sources
$env:OBSIDIAN_VAULT_PATH = Join-Path $sb 'vault'

# The synthetic protected vault, a folder inside it, a sibling that only shares its name as a prefix, an unrelated one.
$prot = Join-Path $sb 'protected vault'
New-Item -ItemType Directory -Force -Path (Join-Path $prot 'Logs') | Out-Null
$storm = "${prot}storm"; $other = Join-Path $sb 'other vault'
New-Item -ItemType Directory -Force -Path $storm, $other | Out-Null

# ---- nothing configured: nothing protected, and not an error -------------------------------------------------
T 'nothing configured: the derived set is empty' (@(Get-ProtectedRoots).Count -eq 0)
T 'nothing configured: a vault is clear' ((Get-VaultGuard $prot) -eq 'clear')
$err0 = $null; try { Get-ProtectedRoots | Out-Null } catch { $err0 = $_ }
T 'nothing configured: Get-ProtectedRoots does not throw' ($null -eq $err0)

# ---- unset, empty, blank and malformed values: ignored, never an error ---------------------------------------
foreach ($n in $names) {
  foreach ($v in @('', '   ', ';', ' ; ; ', '""', "`t")) {
    Set-Item "Env:\$n" $v
    $got = @(Get-ProtectedRoots)
    T "process env $n = '$($v -replace "`t", '\t')': ignored" ($got.Count -eq 0)
    Remove-Item "Env:\$n" -ErrorAction SilentlyContinue
    $script:UserEnv[$n] = $v
    $got = @(Get-ProtectedRoots)
    T "User-scope $n = '$($v -replace "`t", '\t')': ignored" ($got.Count -eq 0)
    $script:UserEnv = @{}
  }
}
$bad = [ordered]@{
  'no .claude folder' = $null
  'empty file' = ''
  'not json' = '{ this is not json'
  'json null' = 'null'
  'a list' = '[1,2]'
  'no env' = '{ "hooks": {} }'
  'env is null' = '{ "env": null }'
  'env is a string' = '{ "env": "x" }'
  'env without the key' = '{ "env": { "OTHER": "keep" } }'
  'the key is empty' = '{ "env": { "OBSIDIAN_VAULT_PATH": "" } }'
  'the key is blank' = '{ "env": { "OBSIDIAN_VAULT_PATH": "   " } }'
  'the key is null' = '{ "env": { "OBSIDIAN_VAULT_PATH": null } }'
  'the key is a number' = '{ "env": { "OBSIDIAN_VAULT_PATH": 5 } }'
  'the key is an object' = '{ "env": { "OBSIDIAN_VAULT_PATH": { "a": 1 } } }'
}
foreach ($k in $bad.Keys) {
  if (Test-Path -LiteralPath $settingsFile) { Remove-Item -LiteralPath $settingsFile -Force }
  if ($null -ne $bad[$k]) { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $settingsFile) | Out-Null; [IO.File]::WriteAllText($settingsFile, $bad[$k], $Utf8) }
  $err = $null; $got = @()
  try { $got = @(Get-ProtectedRoots) } catch { $err = $_ }
  T "settings.json, $k`: no protected vault and no error" ($null -eq $err -and $got.Count -eq 0 -and (Get-VaultGuard $prot) -eq 'clear')
}
Reset-Sources
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $settingsFile) | Out-Null
[IO.File]::WriteAllBytes($settingsFile, [byte[]](0xEF, 0xBB, 0xBF) + $Utf8.GetBytes('{ "env": { "OBSIDIAN_VAULT_PATH": ' + (ConvertTo-Json $prot) + ' } }'))
T 'settings.json written with a BOM is read' ((Get-VaultGuard $prot) -eq 'root')
Reset-Sources

# ---- each source alone, and the union ------------------------------------------------------------------------
foreach ($n in $names) {
  Set-Item "Env:\$n" $prot
  T "process env $n alone: the vault is root, a subfolder inside, a sibling and another vault clear" ((Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard (Join-Path $prot 'Logs')) -eq 'inside' -and (Get-VaultGuard $storm) -eq 'clear' -and (Get-VaultGuard $other) -eq 'clear')
  Reset-Sources
  $script:UserEnv[$n] = $prot
  T "User-scope $n alone: the vault is root, a subfolder inside, a sibling and another vault clear" ((Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard (Join-Path $prot 'Logs')) -eq 'inside' -and (Get-VaultGuard $storm) -eq 'clear' -and (Get-VaultGuard $other) -eq 'clear')
  Reset-Sources
}
foreach ($n in $vaultNames) {
  Set-Settings @{ env = @{ $n = $prot } }
  T "settings.json $n alone: the vault is root, a subfolder inside, a sibling and another vault clear" ((Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard (Join-Path $prot 'Logs')) -eq 'inside' -and (Get-VaultGuard $storm) -eq 'clear' -and (Get-VaultGuard $other) -eq 'clear')
  Reset-Sources
  # The vault a User-scope name points at is protected with no settings.json present.
  $script:UserEnv[$n] = $prot
  T "User-scope $n alone, no settings.json: the set holds that vault only" ((@(Get-ProtectedRoots).Count -eq 1) -and -not (Test-Path -LiteralPath $settingsFile))
  T "User-scope $n alone: the vault is root, a subfolder inside, a sibling and another vault clear" ((Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard (Join-Path $prot 'Logs')) -eq 'inside' -and (Get-VaultGuard $storm) -eq 'clear' -and (Get-VaultGuard $other) -eq 'clear')
  Reset-Sources
}
T 'the vault the process env names (OBSIDIAN_VAULT_PATH) is not protected by that alone: a pass and a capture run in it' ((Get-VaultGuard $env:OBSIDIAN_VAULT_PATH) -eq 'clear')
$a = Join-Path $sb 'va'; $b = Join-Path $sb 'vb'; $c = Join-Path $sb 'vc'; $d = Join-Path $sb 'vd'
New-Item -ItemType Directory -Force -Path $a, $b, $c, $d | Out-Null
$env:BRAIN_PROTECTED_VAULTS = " $a ;; $b "
$script:UserEnv['MERIDIAN_MEM_PROTECTED_VAULTS'] = $c
Set-Settings @{ env = @{ OBSIDIAN_VAULT_PATH = $d } }
$roots = @(Get-ProtectedRoots)
T 'all three sources together: every vault is in the set once' ($roots.Count -eq 4 -and (@($a, $b, $c, $d) | Where-Object { $roots -contains $_ }).Count -eq 4)
T 'the union: each is root and the clear vault stays clear' ((@($a, $b, $c, $d) | Where-Object { (Get-VaultGuard $_) -eq 'root' }).Count -eq 4 -and (Get-VaultGuard $other) -eq 'clear')
$env:MERIDIAN_MEM_PROTECTED_VAULTS = "$a;$b"; $script:UserEnv['BRAIN_PROTECTED_VAULTS'] = $a.ToUpperInvariant() + '\'
T 'the same vault named by several sources, in several spellings, is in the set once' (@(Get-ProtectedRoots).Count -eq 4)
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS
Reset-Sources

# ---- spellings: every entry spelling and every candidate spelling reaches the same vault ---------------------
$jn = Join-Path $sb 'jn to protected'
cmd /c mklink /J "$jn" "$prot" | Out-Null
$short = $null
try { $short = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($prot).ShortPath } catch { }
if (-not $short -or $short -ieq $prot) { 'SKIP 8.3 spellings: short names are not generated on this volume'; $short = $null }
$used = @([IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.Substring(0, 1) }) + @(Get-PSDrive -PSProvider FileSystem | ForEach-Object { $_.Name })
$letter = [char[]]'QRSTUVW' | Where-Object { $used -notcontains [string]$_ } | Select-Object -Last 1
if ($letter) { & subst "${letter}:" "$prot" | Out-Null; if (-not (Test-Path -LiteralPath "${letter}:\Logs")) { 'SKIP subst drive: subst failed'; $letter = $null } }
$cwd0 = [Environment]::CurrentDirectory
try {
  [Environment]::CurrentDirectory = $sb
  # Candidates: a path, and what the guard must say about it.
  $cands = [ordered]@{
    'plain' = @($prot, 'root'); 'subfolder' = @((Join-Path $prot 'Logs'), 'inside')
    'upper case, trailing slash' = @(($prot.ToUpperInvariant() + '\'), 'root'); 'lower case' = @($prot.ToLowerInvariant(), 'root')
    'forward slashes' = @(($prot -replace '\\', '/'), 'root'); 'doubled separators' = @(($prot -replace '\\', '\\'), 'root')
    'relative' = @('protected vault', 'root'); 'relative with .\' = @('.\protected vault\Logs', 'inside'); 'relative with ..' = @(('..\' + (Split-Path -Leaf $sb) + '\protected vault'), 'root')
    'device \\?\' = @(('\\?\' + $prot), 'root'); 'device \\.\' = @(('\\.\' + $prot), 'root')
    'junction' = @($jn, 'root'); 'junction subfolder' = @((Join-Path $jn 'Logs'), 'inside')
    'sibling sharing the prefix' = @($storm, 'clear'); 'unrelated' = @($other, 'clear')
  }
  if ($prot -match '^([A-Za-z]):\\(.*)$') { $cands['UNC admin share'] = @("\\localhost\$($Matches[1])`$\$($Matches[2])", 'root') }
  if ($short) { $cands['8.3 short name'] = @($short, 'root'); $cands['8.3 short name, subfolder'] = @((Join-Path $short 'Logs'), 'inside') }
  if ($letter) { $cands['subst drive'] = @("${letter}:\", 'root'); $cands['subst drive, subfolder'] = @("${letter}:\Logs", 'inside') }
  # Entries: how the vault may be written in a list or in settings.
  $entries = [ordered]@{
    'plain' = $prot; 'trailing backslash' = ($prot + '\'); 'trailing slashes' = ($prot + '\\'); 'upper case' = $prot.ToUpperInvariant()
    'forward slashes' = ($prot -replace '\\', '/'); 'relative' = 'protected vault'; 'device \\?\' = ('\\?\' + $prot)
    'junction' = $jn; 'padded with spaces' = "  $prot  "; 'in double quotes' = ('"' + $prot + '"')
  }
  if ($short) { $entries['8.3 short name'] = $short }
  if ($letter) { $entries['subst drive'] = "${letter}:\" }
  $sources = [ordered]@{
    'process env BRAIN_PROTECTED_VAULTS' = { param($v) $env:BRAIN_PROTECTED_VAULTS = $v }
    'process env MERIDIAN_MEM_PROTECTED_VAULTS' = { param($v) $env:MERIDIAN_MEM_PROTECTED_VAULTS = $v }
    'User-scope BRAIN_PROTECTED_VAULTS' = { param($v) $script:UserEnv['BRAIN_PROTECTED_VAULTS'] = $v }
    'User-scope MERIDIAN_MEM_PROTECTED_VAULTS' = { param($v) $script:UserEnv['MERIDIAN_MEM_PROTECTED_VAULTS'] = $v }
    'settings.json OBSIDIAN_VAULT_PATH' = { param($v) Set-Settings @{ env = @{ OBSIDIAN_VAULT_PATH = $v } } }
    'settings.json MERIDIAN_MEM_VAULT_PATH' = { param($v) Set-Settings @{ env = @{ MERIDIAN_MEM_VAULT_PATH = $v } } }
  }
  foreach ($s in $sources.Keys) {
    foreach ($e in $entries.Keys) {
      Reset-Sources
      & $sources[$s] $entries[$e]
      $wrong = @($cands.Keys | Where-Object { (Get-VaultGuard $cands[$_][0]) -ne $cands[$_][1] })
      T "$s, written as $e`: every candidate spelling is judged as the same vault" ($wrong.Count -eq 0)
      if ($wrong) { "  wrong: $($wrong -join ', ')" }
    }
  }
  Reset-Sources
} finally {
  [Environment]::CurrentDirectory = $cwd0
  if ($letter) { & subst "${letter}:" /D | Out-Null }
  cmd /c rmdir "$jn" | Out-Null
}

# ---- the callers use the same set ----------------------------------------------------------------------------
Reset-Sources
$script:UserEnv['MERIDIAN_MEM_PROTECTED_VAULTS'] = $prot
$txt = Join-Path $sb 'conv.txt'
[IO.File]::WriteAllText($txt, "2023-05-08`nCaroline: hello`nMelanie: hi`n", $Utf8)
$r = Invoke-CaptureFile $txt $prot '2023-05-08' 'pv-a'
T 'file mode refuses the User-scope vault' ($r.Outcome -eq 'failed:protected-vault')
$r = Invoke-CaptureFile $txt (Join-Path $prot 'Logs') '2023-05-08' 'pv-b'
T 'file mode refuses a folder inside the User-scope vault' ($r.Outcome -eq 'failed:protected-vault')
T 'file mode wrote nothing in the protected vault' (-not (Test-Path -LiteralPath (Join-Path $prot 'Sources\inbox')))
T 'Test-CwdInVault: a cwd in the User-scope vault counts although the pass vault is elsewhere' ((Test-CwdInVault (Join-Path $prot 'Logs') $other) -and -not (Test-CwdInVault $storm $other) -and -not (Test-CwdInVault '' $other))
# A -LedgerDir in a protected vault is refused, whichever source names the vault.
$bv = Join-Path $sb 'backfill vault'
New-Item -ItemType Directory -Force -Path (Join-Path $bv 'Sources\inbox') | Out-Null
foreach ($src in 'User-scope', 'process env', 'settings.json') {
  Reset-Sources
  switch ($src) {
    'User-scope' { $script:UserEnv['BRAIN_PROTECTED_VAULTS'] = $prot }
    'process env' { $env:MERIDIAN_MEM_PROTECTED_VAULTS = $prot }
    'settings.json' { Set-Settings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } } }
  }
  foreach ($ld in @((Join-Path $prot 'ledger'), (Join-Path $prot 'sub\deeper\ledger'), ($prot.ToUpperInvariant() + '\x\ledger'), ('\\?\' + $prot + '\ledger'))) {
    foreach ($dry in $false, $true) {
      $r = Invoke-Backfill -Vault $bv -LedgerDir $ld -DryRun:$dry
      T "$src`: -LedgerDir $($ld.Substring($sb.Length)) $(if ($dry) { 'dry run ' })is refused as inside a protected vault" ($r.Refused -like '*protected vault*' -and -not $r.Manifest)
    }
  }
  $r = Invoke-Backfill -Vault $bv -LedgerDir (Join-Path $sb 'ledger outside') -DryRun
  T "$src`: a -LedgerDir outside every protected vault is not refused for that reason" ($r.Refused -notlike '*protected vault*' -and $r.Refused -notlike '*inside the vault*')
}
Reset-Sources
T 'nothing was written in the protected vault' (-not (Test-Path -LiteralPath (Join-Path $prot 'ledger')) -and -not (Test-Path -LiteralPath (Join-Path $prot 'sub')))

# ---- a redirected USERPROFILE must not unprotect the real vault -----------------------------------------
# The sandbox profile ($env:USERPROFILE) has no settings.json. The "real" profile is a synthetic folder that the
# known-folder stand-in returns: its settings.json names the vault, as the real user's does.
Reset-Sources
$kpDir = Join-Path $sb 'known profile'
New-Item -ItemType Directory -Force -Path (Join-Path $kpDir '.claude') | Out-Null
function Set-KnownSettings($obj, [string]$Dir = $kpDir) { [IO.File]::WriteAllText((Join-Path $Dir '.claude\settings.json'), (ConvertTo-Json -Depth 5 -InputObject $obj), $Utf8) }
Set-KnownSettings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } }
T 'setup: the sandboxed USERPROFILE has no settings.json' (-not (Test-Path -LiteralPath $settingsFile))
$script:KnownProf = ''
T 'no known-folder profile and a sandboxed USERPROFILE: nothing is protected (the hole)' ((Get-VaultGuard $prot) -eq 'clear')
$script:KnownProf = $kpDir
T 'the vault the known-folder settings.json names is in the set' (@(Get-ProtectedRoots) -contains $prot)
T 'Get-VaultGuard on it is root, a subfolder inside, a sibling and another vault clear' ((Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard (Join-Path $prot 'Logs')) -eq 'inside' -and (Get-VaultGuard $storm) -eq 'clear' -and (Get-VaultGuard $other) -eq 'clear')
foreach ($n in 'MERIDIAN_MEM_VAULT_PATH', 'OBSIDIAN_VAULT_PATH') {
  Set-KnownSettings @{ env = @{ $n = $prot } }
  T "known-folder settings.json $n names the vault: root" ((Get-VaultGuard $prot) -eq 'root')
}
# A bad settings.json in the sandboxed profile cannot hide it.
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $settingsFile) | Out-Null
[IO.File]::WriteAllText($settingsFile, '{ not json', $Utf8)
T 'a malformed settings.json under USERPROFILE does not unprotect the known-folder vault' ((Get-VaultGuard $prot) -eq 'root')
Remove-Item -LiteralPath $settingsFile -Force
# The union: each profile names its own vault, a vault both name counts once, a profile may be USERPROFILE itself.
Set-Settings @{ env = @{ OBSIDIAN_VAULT_PATH = $a } }
Set-KnownSettings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot; MERIDIAN_MEM_VAULT_PATH = $a.ToUpperInvariant() } }
$roots = @(Get-ProtectedRoots)
T 'USERPROFILE and the known-folder profile are a union, and a vault both name counts once' ($roots.Count -eq 2 -and (Get-VaultGuard $a) -eq 'root' -and (Get-VaultGuard $prot) -eq 'root' -and (Get-VaultGuard $other) -eq 'clear')
Reset-Sources
$script:KnownProf = $env:USERPROFILE
Set-Settings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } }
T 'the known-folder profile equal to USERPROFILE reads one settings.json and lists the vault once' (@(Get-ProtectedRoots).Count -eq 1)
Reset-Sources
# Nothing at the known-folder profile is not an error.
foreach ($k in '', (Join-Path $sb 'no such profile'), $kpDir) {
  $script:KnownProf = $k
  if ($k -eq $kpDir) { [IO.File]::WriteAllText((Join-Path $kpDir '.claude\settings.json'), '{ nope', $Utf8) }
  $e1 = $null; $g1 = @(); try { $g1 = @(Get-ProtectedRoots) } catch { $e1 = $_ }
  T "known-folder profile '$($k -replace [regex]::Escape($sb), '<sb>')' with nothing usable: no vault and no error" ($null -eq $e1 -and $g1.Count -eq 0)
}
Reset-Sources
# Extra profiles (MERIDIAN_MEM_EXTRA_PROFILES, ';'-separated): more folders whose settings.json is read. Test rigs
# and a child process use it where a stand-in function cannot reach. It only ever adds to the set.
Set-KnownSettings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } }
$env:MERIDIAN_MEM_EXTRA_PROFILES = " ; $kpDir ; ; $(Join-Path $sb 'missing profile') "
T 'MERIDIAN_MEM_EXTRA_PROFILES names a profile whose settings.json is read (blank and missing entries ignored)' ((Get-VaultGuard $prot) -eq 'root' -and @(Get-ProtectedRoots).Count -eq 1)
Reset-Sources
$env:MERIDIAN_MEM_EXTRA_PROFILES = ' ; '
T 'MERIDIAN_MEM_EXTRA_PROFILES blank: nothing' (@(Get-ProtectedRoots).Count -eq 0)
Reset-Sources
# The callers.
$script:KnownProf = $kpDir
Set-KnownSettings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } }
$txt = Join-Path $sb 'conv-kf.txt'
[IO.File]::WriteAllText($txt, "2023-05-08`nCaroline: hello`nMelanie: hi`n", $Utf8)
# File mode reads no settings.json, so a vault only a settings.json names is not refused by it.
$env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $sb 'listed elsewhere'
$env:BRAIN_CAPTURE_CLAUDE = Join-Path $sb 'no-such-claude.exe'
$r = Invoke-CaptureFile $txt $prot '2023-05-08' 'kf-a'
T 'file mode does not read the known-folder settings.json: its vault is not refused by it' ($r.Outcome -notlike 'failed:*')
$r = Invoke-CaptureFile $txt (Join-Path $prot 'Logs') '2023-05-08' 'kf-b'
T 'nor a folder inside it' ($r.Outcome -notlike 'failed:*')
Remove-Item Env:\BRAIN_CAPTURE_CLAUDE
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS
T 'Test-CwdInVault counts a cwd in the known-folder vault' (Test-CwdInVault (Join-Path $prot 'Logs') $other)
$r = Invoke-Backfill -Vault $bv -LedgerDir (Join-Path $prot 'ledger') -DryRun
T 'backfill refuses a -LedgerDir in the known-folder vault' ($r.Refused -like '*protected vault*')
Reset-Sources

# ---- an empty protected set is said out loud, never silent ----------------------------------------------
$w = @(Write-NoProtectedSetWarning 'test-who' 3>&1 | ForEach-Object { "$_" })
T 'Get-NoProtectedSetMessage gives the same text' ((Get-NoProtectedSetMessage 'test-who') -eq $w[0])
T 'nothing configured: the warning is given, naming the caller and how to configure a vault' ($w.Count -eq 1 -and $w[0] -match 'test-who' -and $w[0] -match 'no protected vault is configured' -and $w[0] -match 'MERIDIAN_MEM_PROTECTED_VAULTS')
$script:UserEnv['BRAIN_PROTECTED_VAULTS'] = $prot
T 'a protected vault is configured: no warning' (@(Write-NoProtectedSetWarning 'test-who' 3>&1).Count -eq 0)
T 'a protected vault is configured: the message is empty' ((Get-NoProtectedSetMessage 'test-who') -eq '')
Reset-Sources
$env:BRAIN_CAPTURE_CLAUDE = Join-Path $sb 'no-such-claude.exe'   # stop file mode after the guard: it must not start a real claude
$w = @(Invoke-CaptureFile $txt $other '2023-05-08' 's1a' 3>&1 | ForEach-Object { if ($_ -is [hashtable]) { $_.Outcome } else { "$_" } })
T 'file mode with nothing configured is refused, saying why, instead of warning and running' (($w -join "`n") -match 'no protected vault is configured' -and ($w -join "`n") -match 'failed:no-protected-list')
$wx = @(Invoke-ExtractFile $txt $other 3>&1 | ForEach-Object { if ($_ -is [hashtable]) { $_.Outcome } else { "$_" } })
T 'extract file mode with nothing configured is refused too' (($wx -join "`n") -match 'failed:no-protected-list')
$script:UserEnv['BRAIN_PROTECTED_VAULTS'] = $prot
$w = @(Invoke-CaptureFile $txt $other '2023-05-08' 's1b' 3>&1 | ForEach-Object { "$_" })
T 'file mode with a protected vault configured does not warn' (($w -join "`n") -notmatch 'no protected vault is configured')
Remove-Item Env:\BRAIN_CAPTURE_CLAUDE
Reset-Sources
$WinDir0 = Split-Path -Parent $CaptureDir
$src = [IO.File]::ReadAllText((Join-Path $WinDir0 'scheduled\run-pass.ps1'))
T "scheduled\run-pass.ps1 asks for the empty-set message only when Isolated, warns and logs it" ($src -match 'Get-NoProtectedSetMessage' -and $src -match 'Write-Warning \$' -and $src -match 'WARNING \$')
# run-agent.ps1 -Isolated reads no settings.json, so an empty set is a refusal (exit 2, logged), not a warning.
$src = [IO.File]::ReadAllText((Join-Path $WinDir0 'scheduled\run-agent.ps1'))
T "scheduled\run-agent.ps1 asks for the empty-set message (no settings.json) only when Isolated and refuses on it" ($src -match 'Get-NoProtectedSetMessage .*-NoSettings' -and $src -match 'REFUSED isolated run' -and $src -match 'exit 2')

# ---- -Strict and -NoSettings ----------------------------------------------------------------------------------------------
# -Strict, for the entry points that are handed a vault (run-agent, run-pass, file mode): a folder that holds a
# protected vault, and a drive or share root. (A relative path is resolved by the caller: test-runner.ps1.)
Reset-Sources
$holder = Join-Path $sb 'holder folder'
$held = Join-Path $holder 'inner vault'
New-Item -ItemType Directory -Force -Path $held | Out-Null
$env:MERIDIAN_MEM_PROTECTED_VAULTS = $held
T '-Strict: a folder that holds a protected vault is "holds"' ((Get-VaultGuard $holder -Strict) -eq 'holds')
T 'without -Strict the answer is as before (clear): existing callers are unchanged' ((Get-VaultGuard $holder) -eq 'clear')
T '-Strict leaves the protected vault itself a "root" and a folder in it "inside"' ((Get-VaultGuard $held -Strict) -eq 'root' -and (Get-VaultGuard (Join-Path $held 'Logs') -Strict) -eq 'inside')
T '-Strict: a folder beside it is clear' ((Get-VaultGuard $other -Strict) -eq 'clear')
$link = Join-Path $sb 'holder link'
New-Item -ItemType Junction -Path $link -Target $holder | Out-Null
T '-Strict: a junction to the holding folder is "holds" (by identity, not spelling)' ((Get-VaultGuard $link -Strict) -eq 'holds')
(& cmd /c rmdir "`"$link`"") | Out-Null
$env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $holder 'not there yet'
T '-Strict: a protected vault that does not exist yet still counts as held (by spelling)' ((Get-VaultGuard $holder -Strict) -eq 'holds')
$sysRoot = [IO.Path]::GetPathRoot($sb)
T '-Strict: a drive root is "driveroot", whatever the protected set holds' ((Get-VaultGuard $sysRoot -Strict) -eq 'driveroot' -and (Get-VaultGuard ($sysRoot.TrimEnd('\') + '\.') -Strict) -eq 'driveroot')
T 'without -Strict a drive root is not "driveroot"' ((Get-VaultGuard $sysRoot) -ne 'driveroot')
T '-Strict: a UNC share root is "driveroot"' ((Get-VaultGuard '\\no-such-host\share' -Strict) -eq 'driveroot')
# File mode refuses what it would otherwise write into.
$env:MERIDIAN_MEM_PROTECTED_VAULTS = $held
$txt2 = Join-Path $sb 'conv-r1.txt'
[IO.File]::WriteAllText($txt2, "2023-05-08`nCaroline: hello`nMelanie: hi`n", $Utf8)
$r = Invoke-CaptureFile $txt2 $holder '2023-05-08' 'r1a'
T 'file mode refuses a folder that holds the protected vault' ($r.Outcome -eq 'failed:protected-vault' -and -not (Test-Path -LiteralPath (Join-Path $holder 'Sources')))
# A drive root, through a subst drive whose folder is inside the sandbox: a file mode that fails to refuse it writes
# <drive>:\Sources\Episodes\..., which lands in that sandbox folder and never on the real drive root. The real root is
# never passed to a command that can write. With no free drive letter the case is skipped, not run on the real root.
$used = @([IO.DriveInfo]::GetDrives() | ForEach-Object { $_.Name.Substring(0, 1) }) + @(Get-PSDrive -PSProvider FileSystem | ForEach-Object { $_.Name })
$dl = [char[]]'QRSTUVWXYZ' | Where-Object { $used -notcontains [string]$_ } | Select-Object -Last 1
if ($dl) {
  $dd = Join-Path $sb 'subst drive root'
  New-Item -ItemType Directory -Force -Path $dd | Out-Null
  & subst "${dl}:" $dd | Out-Null
  try {
    if (Test-Path -LiteralPath "${dl}:\") {
      $r = Invoke-CaptureFile $txt2 "${dl}:\" '2023-05-08' 'r1b'
      T 'file mode refuses a drive root' ($r.Outcome -eq 'failed:protected-vault')
      T 'file mode wrote nothing at the drive root' (-not (Test-Path -LiteralPath (Join-Path $dd 'Sources')))
    } else { 'SKIP file mode drive root: subst failed' }
  } finally { & subst "${dl}:" /D | Out-Null }
} else { 'SKIP file mode drive root: no free drive letter for a subst drive' }
Reset-Sources

# File mode, Test-CwdInVault and Test-InVault under -NoSettings read no settings.json: a vault only a settings.json
# names is not in their set.
$script:KnownProf = $kpDir
Set-KnownSettings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } }
Set-Settings @{ env = @{ OBSIDIAN_VAULT_PATH = $prot } }
T 'Test-CwdInVault counts a cwd in the settings.json vault (as before)' (Test-CwdInVault (Join-Path $prot 'Logs') $other)
T 'Test-CwdInVault -NoSettings does not read settings.json' (-not (Test-CwdInVault (Join-Path $prot 'Logs') $other -NoSettings))
T 'Test-CwdInVault -NoSettings still counts the given vault' (Test-CwdInVault (Join-Path $other 'x') $other -NoSettings)
T 'Test-InVault counts a path in the settings.json vault (as before)' (Test-InVault (Join-Path $prot 'Logs') $other)
T 'Test-InVault -NoSettings does not read settings.json' (-not (Test-InVault (Join-Path $prot 'Logs') $other -NoSettings))
$env:MERIDIAN_MEM_PROTECTED_VAULTS = Join-Path $sb 'listed elsewhere'
$r = Invoke-CaptureFile $txt2 $prot '2023-05-08' 'r1c'
T 'Invoke-CaptureFile with a poisoned settings.json (naming the vault) is not refused by it' ($r.Outcome -eq 'written')
$ep = [string]$r.Path
Remove-Item Env:\MERIDIAN_MEM_PROTECTED_VAULTS
$r = Invoke-CaptureFile $txt2 $prot '2023-05-08' 'r1d'
T 'with no list at all file mode refuses and names the env list (not "failed:protected-vault")' ($r.Outcome -eq 'failed:no-protected-list')
$r = Invoke-ExtractFile ($(if ($ep) { $ep } else { $txt2 })) $prot
T 'extract file mode with no list refuses the same way' ($r.Outcome -eq 'failed:no-protected-list')
Reset-Sources
# The process: exit 1 and the reason on stderr.
$env:MERIDIAN_MEM_PROTECTED_VAULTS = ''
$env:BRAIN_PROTECTED_VAULTS = ''
$errf = Join-Path $sb 'nolist-err.txt'
# The child reads the User-scope env itself (HKCU), which a test must not write and which a machine that runs
# Meridian sets on purpose. So it runs from a sandbox copy whose User-scope read returns nothing, with layout.ps1
# beside it (all this path loads); the rest of the script is byte for byte the one under test.
$userRead = "try { [string][Environment]::GetEnvironmentVariable(`$Name, 'User') } catch { '' }"
$src = [IO.File]::ReadAllText($script, $Utf8)
T 'the child copy stubs exactly one User-scope read' (([regex]::Matches($src, [regex]::Escape($userRead))).Count -eq 1)
$childDir = Join-Path $sb 'child capture'
New-Item -ItemType Directory -Force -Path $childDir | Out-Null
$childScript = Join-Path $childDir 'brain-capture.ps1'
[IO.File]::WriteAllText($childScript, $src.Replace($userRead, "''"), $Utf8)
Copy-Item -LiteralPath (Join-Path (Split-Path -Parent $CaptureDir) 'layout.ps1') -Destination $childDir
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $childScript -TranscriptFile $txt2 -Vault $other -Date '2023-05-08' -SessionId 'r1e' 2> $errf
T 'the process exits 1 with the outcome failed:no-protected-list on stdout' ($LASTEXITCODE -eq 1 -and ($out -join "`n") -match 'failed:no-protected-list')
T 'the reason (no protected vault configured, no settings.json read) is on stderr' (([IO.File]::ReadAllText($errf) -replace '\s+', ' ') -match 'no protected vault is configured' -and ([IO.File]::ReadAllText($errf) -replace '\s+', ' ') -match 'reads no settings\.json')
Remove-Item Env:\BRAIN_PROTECTED_VAULTS -ErrorAction SilentlyContinue
Reset-Sources

# ---- the test preflight (common.ps1) guards the same set -----------------------------------------------------
# A child process stands in for a test file: MERIDIAN_MEM_TEST_REAL_PROFILE names a synthetic "real profile", and the
# child tries to point a path variable into it. The preflight must stop it, and say there is no protected
# vault when nothing is configured.
$realP = Join-Path $sb 'real profile'
$realV = Join-Path $sb 'real vault'
New-Item -ItemType Directory -Force -Path (Join-Path $realP '.claude'), $realV | Out-Null
$child = Join-Path $sb 'preflight-child.ps1'
[IO.File]::WriteAllText($child, @'
param([string]$RealProfile, [string]$ChildMode, [string]$ChildVault, [string]$Violation)
# The library's own parameters (-Vault, ...) land in this scope when it is dot-sourced: keep ours under other names.
$preMode = $ChildMode; $preVault = if ($ChildVault -eq '(none)') { '' } else { $ChildVault }; $preBad = $Violation
$env:MERIDIAN_MEM_TEST_REAL_PROFILE = $RealProfile
foreach ($n in 'BRAIN_PROTECTED_VAULTS', 'MERIDIAN_MEM_PROTECTED_VAULTS') { Remove-Item "Env:\$n" -ErrorAction SilentlyContinue }
. (Join-Path $env:PREFLIGHT_TESTS 'common.ps1')
function Get-UserScopeEnv([string]$Name) { if ($preMode -eq 'user' -and $Name -eq 'MERIDIAN_MEM_PROTECTED_VAULTS') { $preVault } else { '' } }
function Get-KnownProfile { if ($preMode -eq 'known') { $preVault } else { '' } }
if ($preMode -eq 'env') { $env:BRAIN_PROTECTED_VAULTS = $preVault }
$d = New-Sandbox
$env:MERIDIAN_MEM_CAPTURE_HOME = $preBad
Assert-Sandboxed $d
'reached'
'@, $Utf8)
function Run-Preflight([string]$Mode, [string]$Vault, [string]$Violation) {
  $env:PREFLIGHT_TESTS = $PSScriptRoot
  $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $child -RealProfile $realP -ChildMode $Mode -ChildVault $(if ($Vault) { $Vault } else { '(none)' }) -Violation $Violation 2>&1 | ForEach-Object { "$_" }
  Remove-Item Env:\PREFLIGHT_TESTS
  @{ Code = $LASTEXITCODE; Out = ($out -join "`n") }
}
$r = Run-Preflight 'none' '' (Join-Path $realP '.claude\brain-capture')
T 'preflight, nothing configured: the real profile .claude is refused' ($r.Code -eq 1 -and $r.Out -match 'under the real')
T 'preflight, nothing configured: it says it has no protected vault' ($r.Out -match 'no protected vault')
$r = Run-Preflight 'none' '' (Join-Path $sb 'elsewhere')
T 'preflight, nothing configured: a path outside the sandbox is still refused' ($r.Code -eq 1 -and $r.Out -match 'outside the sandbox')
$atRoot = Join-Path ([IO.Path]::GetPathRoot($sb)) ('vault ' + [guid]::NewGuid().ToString('N').Substring(0, 8) + '\x')
T 'preflight, nothing configured: a folder at a drive root is not a real vault to it (nothing hard-coded)' ((Run-Preflight 'none' '' $atRoot).Out -notmatch 'under the real')
$sources = [ordered]@{
  'process env' = { Run-Preflight 'env' $realV (Join-Path $realV 'x') }
  'User-scope env' = { Run-Preflight 'user' $realV (Join-Path $realV 'x') }
  'settings.json' = { Set-Content -LiteralPath (Join-Path $realP '.claude\settings.json') -Value (ConvertTo-Json @{ env = @{ OBSIDIAN_VAULT_PATH = $realV } }) -Encoding UTF8; Run-Preflight 'none' '' (Join-Path $realV 'x') }
}
$kpDir2 = Join-Path $sb 'known profile 2'
New-Item -ItemType Directory -Force -Path (Join-Path $kpDir2 '.claude') | Out-Null
Set-Content -LiteralPath (Join-Path $kpDir2 '.claude\settings.json') -Value (ConvertTo-Json @{ env = @{ OBSIDIAN_VAULT_PATH = $realV } }) -Encoding UTF8
$sources['known-folder settings.json'] = { Run-Preflight 'known' $kpDir2 (Join-Path $realV 'x') }
foreach ($k in $sources.Keys) {
  $r = & $sources[$k]
  T "preflight, vault from the $k`: a path under it is refused, naming it" ($r.Code -eq 1 -and $r.Out -match [regex]::Escape("under the real $realV"))
  T "preflight, vault from the $k`: no 'no protected vault' remark" ($r.Out -notmatch 'no protected vault')
}
Remove-Item -LiteralPath (Join-Path $realP '.claude\settings.json') -ErrorAction SilentlyContinue

# ---- no vault is hard-coded anywhere the guard is used -------------------------------------------------------
$WinDir = Split-Path -Parent $CaptureDir
$hard = @(Get-ChildItem -LiteralPath $WinDir -Recurse -Include *.ps1, *.py, *.json -File | Where-Object { $_.FullName -notmatch '\\tests\\' } |
  Select-String -Pattern '[''"][A-Za-z]:[\\/]' | ForEach-Object { "$($_.Path):$($_.LineNumber)" })
T 'no script under windows\ (tests excluded) holds a string that opens with a drive path' ($hard.Count -eq 0)
if ($hard) { "  found: $($hard -join '; ')" }

Remove-Item -Recurse -Force $sb
Done
