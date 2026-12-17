# Every Windows-layer suite: capture (its own runner) and windows/tests/test-*.ps1.
$fails = 0
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\tests\run-all.ps1')
if ($LASTEXITCODE -ne 0) { $fails++ }
foreach ($t in Get-ChildItem $PSScriptRoot -Filter 'test-*.ps1' | Sort-Object Name) {
  "== $($t.Name)"
  & powershell -NoProfile -ExecutionPolicy Bypass -File $t.FullName
  if ($LASTEXITCODE -ne 0) { $fails++ }
}
if ($fails) { "SUITES FAILED: $fails"; exit 1 } else { "ALL WINDOWS SUITES PASSED" }
