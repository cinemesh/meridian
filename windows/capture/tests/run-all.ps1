# Runs every test-*.ps1 in its own process; exits 1 if any suite failed.
$fails = 0
foreach ($t in Get-ChildItem $PSScriptRoot -Filter 'test-*.ps1' | Sort-Object Name) {
  "== $($t.Name)"
  & powershell -NoProfile -ExecutionPolicy Bypass -File $t.FullName
  if ($LASTEXITCODE -ne 0) { $fails++ }
}
if ($fails) { "SUITES FAILED: $fails"; exit 1 } else { "ALL SUITES PASSED" }
