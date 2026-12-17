# The layout-migration lock. Dot-source it: . "$PSScriptRoot\migrate-lock.ps1"
#
# A named mutex that only windows/migrate-layout.ps1 takes, for the whole Apply or rollback, next to the
# vault's pass lock. Normal passes never take it, so a nightly pass does not hold capture back. Capture
# (brain-capture.ps1) checks it before it writes anything to the vault, and while it is held writes
# nothing and logs 'LOCK held'.
#
# Name: Global\meridian-migrate-<key>. The key is the pass lock's rule: the vault's full path, lower case,
# '\' turned into '/', no trailing slash; a key longer than 200 characters becomes the first 16 hex digits
# of its SHA-256 (UTF-8 bytes). brain-capture.ps1 computes the same name (Get-MigrationLockName); this file
# keeps its own copy so the wrapper does not depend on the capture library for it, and
# windows/tests/test-migrate-layout.ps1 pins the two equal. Windows releases the mutex when its holder dies.
function Get-MigrateLockKey([string]$Vault) {
  $full = [IO.Path]::GetFullPath($Vault).TrimEnd('\').ToLowerInvariant().Replace('\', '/')
  if ($full.Length -gt 200) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $full = -join ($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($full))[0..7] | ForEach-Object { $_.ToString('x2') }) } finally { $sha.Dispose() }
  }
  $full
}
function Get-MigrateLockName([string]$Vault) { "Global\meridian-migrate-$(Get-MigrateLockKey $Vault)" }
# True when another process holds the migration lock on this vault. A probe: takes it for an instant when
# it is free (an abandoned one included) and lets it go at once. A lock this account may not open counts
# as held. The holder's own thread re-enters it, so call this from another process.
function Test-MigrateRunning([string]$Vault) {
  $m = $null
  if (-not [Threading.Mutex]::TryOpenExisting((Get-MigrateLockName $Vault), [ref]$m)) { return $false }
  try {
    $got = $false
    try { $got = $m.WaitOne(0) } catch [Threading.AbandonedMutexException] { $got = $true }
    if ($got) { $m.ReleaseMutex() }
    -not $got
  } catch [UnauthorizedAccessException] { $true } finally { $m.Dispose() }
}
