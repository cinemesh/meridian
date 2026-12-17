# Replay a pinned fetch. A fresh fetch of one video into a throwaway vault must give the
# content hash the test fixtures pin. Local only, never CI: it calls YouTube, and the captions cannot be committed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\ingest\run-fetch-replay.ps1
param(
  [string]$Url = 'https://www.youtube.com/watch?v=kdTMRQP_V7E',
  [string]$Want = 'sha256:e3c2f204c20d2bdf7d04e1ca885ba35bb71c035d4d86a6550892edebda3ba51d',
  [int]$WantPassages = 21
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("fetch-replay-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
  Push-Location $repo
  $out = & uv run --python 3.13 python -m scripts.ingest.fetch --vault $tmp --domain color-grading --url $Url
  $rc = $LASTEXITCODE
  Pop-Location
  if ($rc -ne 0) { Write-Host "FAIL: fetch exit $rc"; exit 1 }
  $res = ($out -join "`n") | ConvertFrom-Json
  Write-Host "source:     $($res.source)"
  Write-Host "transcript: $($res.transcript) $($res.language), $($res.cues) cues, $($res.passages) passages"
  Write-Host "hash:       $($res.'content-hash')"
  if ($res.'content-hash' -ne $Want) { Write-Host "FAIL: want $Want"; exit 1 }
  if ($res.passages -ne $WantPassages) { Write-Host "FAIL: want $WantPassages passages"; exit 1 }
  Write-Host 'PASS: the fetch reproduces the pinned hash'
  exit 0
} finally {
  Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
