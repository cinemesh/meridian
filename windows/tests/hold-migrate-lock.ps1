# Test helper: hold the layout-migration lock (windows/migrate-lock.ps1) on a vault from a separate
# process, as migrate-layout.ps1 holds it during an Apply, so a test can run capture against it.
#   powershell -NoProfile -ExecutionPolicy Bypass -File hold-migrate-lock.ps1 -Vault <v> -ReadyFile <f> -StopFile <s> [-MaxSec 120]
# It takes the lock, then writes ReadyFile (holding the lock name); it holds the lock until StopFile exists
# or MaxSec pass, then releases it and exits 0. Exit 3: the lock was already held by someone else.
param(
  [Parameter(Mandatory = $true)][string]$Vault,
  [Parameter(Mandatory = $true)][string]$ReadyFile,
  [Parameter(Mandatory = $true)][string]$StopFile,
  [int]$MaxSec = 120
)
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'migrate-lock.ps1')
$name = Get-MigrateLockName $Vault
$mx = New-Object Threading.Mutex($false, $name)
$got = $false
try { $got = $mx.WaitOne(0) } catch [Threading.AbandonedMutexException] { $got = $true }
if (-not $got) { $mx.Dispose(); exit 3 }
try {
  [IO.File]::WriteAllText($ReadyFile, $name)
  $end = (Get-Date).AddSeconds($MaxSec)
  while (-not (Test-Path -LiteralPath $StopFile) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 100 }
} finally {
  $mx.ReleaseMutex()
  $mx.Dispose()
}
exit 0
