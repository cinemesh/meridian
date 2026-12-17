# End to end, nothing intercepted but the capture sweep: a session start (the real hook script)
# on a throwaway vault whose nightly is stale starts run-pass.ps1 detached and hidden (Start-Hidden:
# WMI, SW_HIDE), the pass takes the named lock, runs nightly then morning through the -Isolated runner
# with the fake claude, and writes OK records. A second session start during the run starts no second
# runner. Windows are watched the whole time: any new visible console or terminal window fails it.
# The installed copy is mirrored in a sandbox bin; the pass runner copy is given the sandbox env first
# (a WMI child gets the user's environment, not this one's). The vault is a scratch folder, never a protected
# vault (the guard refuses a protected vault under -Isolated, but only if the protected set is not empty).
$ErrorActionPreference = 'Continue'
$fail = 0
function T($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }
# Fail closed: until the sandbox env is proven to be in the runner copy ($script:Safe, set below), an
# error ends the file at once. A trap that only continues would resume at the next statement, and a hook
# launches the runner through WMI with the user's REAL environment (real claude, profile, quota).
$script:Safe = $false
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; if (-not $script:Safe) { "ABORT before anything launched"; exit 1 }; continue }
$Win = Split-Path -Parent $PSScriptRoot
# Preflight before anything runs: the process env is a throwaway sandbox (never the real profile, ~\.claude or a protected vault).
. (Join-Path $Win 'capture\tests\common.ps1')
$null = New-Sandbox
$Utf8 = New-Object Text.UTF8Encoding($false)
$today = Get-Date -Format 'yyyy-MM-dd'
. (Join-Path $Win 'capture\brain-capture.ps1') -Lib
$root = Join-Path $env:TEMP ("pass e2e " + [guid]::NewGuid().ToString('N').Substring(0, 8))
$h = Join-Path $root 'home'; $bin = Join-Path $root 'bin'; $vault = Join-Path $root 'vault'; $calls = Join-Path $root 'calls.txt'
New-Item -ItemType Directory -Force -Path "$h\AppData\Local\Microsoft\Windows\PowerShell", "$h\AppData\Roaming", "$h\.claude\plugins", "$h\.claude\brain-capture", $bin, "$vault\.claude-runs", "$vault\Logs\inbox" | Out-Null
[IO.File]::WriteAllText("$vault\_CLAUDE.md", "throwaway vault for the pass e2e`n", $Utf8)
New-Item -ItemType Directory -Force -Path (Join-Path $root 'skill') | Out-Null
[IO.File]::WriteAllText("$h\.claude\plugins\installed_plugins.json", (ConvertTo-Json -Depth 6 @{ plugins = @{ 'second-brain@second-brain' = @(@{ installPath = (Join-Path $root 'skill') }) } }))
$exp = [DateTimeOffset]::UtcNow.AddDays(30).ToUnixTimeMilliseconds()
[IO.File]::WriteAllText("$h\.claude\.credentials.json", (ConvertTo-Json -Depth 4 @{ claudeAiOauth = @{ accessToken = 'x'; refreshToken = 'y'; expiresAt = $exp } }))
foreach ($f in 'layout.ps1', 'capture\brain-capture.ps1', 'capture\prompt.md', 'scheduled\run-agent.ps1', 'scheduled\run-pass.ps1', 'scheduled\plugin-root.ps1', 'tasks\tasks-tidy.ps1', 'tasks\tasks-lib.ps1') {
  Copy-Item -LiteralPath (Join-Path $Win $f) -Destination $bin
}
# The sandbox env, first thing in the pass runner copy (after its param block).
$q = { param($s) "'" + $s.Replace("'", "''") + "'" }
$envLines = @(
  "`$env:USERPROFILE = $(& $q $h)", "`$env:LOCALAPPDATA = $(& $q "$h\AppData\Local")", "`$env:APPDATA = $(& $q "$h\AppData\Roaming")",
  "`$env:MERIDIAN_MEM_CAPTURE_HOME = $(& $q "$h\.claude\brain-capture")", "`$env:MERIDIAN_MEM_CAPTURE_CLAUDE = $(& $q (Join-Path $PSScriptRoot 'fake-agent.cmd'))",
  "`$env:FAKE_ARTIFACT = $(& $q "Journal\$today.md;log.md>>## [$today] nightly | x")", "`$env:FAKE_CALLS = $(& $q $calls)", "`$env:FAKE_SLEEP = '12'",
  "`$env:MERIDIAN_MEM_PLUGIN_ROOT = $(& $q (Join-Path $root 'skill'))", "`$env:MERIDIAN_MEM_PROTECTED_VAULTS = $(& $q (Join-Path $root 'protected-stand-in'))",
  "Remove-Item Env:\ANTHROPIC_API_KEY -ErrorAction SilentlyContinue")
$rp = Join-Path $bin 'run-pass.ps1'
$t = [IO.File]::ReadAllText($rp)
$marker = '$PassStarted = Get-Date'
if (-not $t.Contains($marker)) { "FAIL the env-injection marker is not in run-pass.ps1: $marker"; "ABORT before anything launched"; exit 1 }
[IO.File]::WriteAllText($rp, $t.Replace($marker, $marker + "`r`n" + ($envLines -join "`r`n")))
# Re-read what was written: every launch below needs the sandbox env (and the fake claude) in the copy.
$patched = [IO.File]::ReadAllText($rp)
foreach ($need in '$env:MERIDIAN_MEM_CAPTURE_CLAUDE = ', '$env:USERPROFILE = ', '$env:MERIDIAN_MEM_CAPTURE_HOME = ') {
  if (-not $patched.Contains($need)) { "FAIL the runner copy lacks the sandbox env line: $need"; "ABORT before anything launched"; exit 1 }
}
$script:Safe = $true
function Rec([datetime]$At, [string]$Mode) { '{0}  {1,-7} {2,-9} exit={3}  {4}' -f $At.ToString('yyyy-MM-dd HH:mm:ss'), $Mode, 'OK', 0, 'seeded' }
$n = Get-Date
[IO.File]::WriteAllText("$vault\.claude-runs\last-run.txt", ((@((Rec $n.AddHours(-30) 'nightly'), (Rec $n.AddDays(-1) 'morning'), (Rec $n.AddDays(-1) 'weekly'), (Rec $n.AddDays(-1) 'health')) -join "`n") + "`n"), $Utf8)

# Visible top-level windows, by class and owner.
Add-Type -TypeDefinition @'
using System; using System.Collections.Generic; using System.Runtime.InteropServices; using System.Text;
public static class E2EWindows {
  delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassNameW(IntPtr h, StringBuilder b, int n);
  public static List<string> Visible() {
    var r = new List<string>();
    EnumWindows((h, l) => { if (IsWindowVisible(h)) { uint p; GetWindowThreadProcessId(h, out p); var b = new StringBuilder(256); GetClassNameW(h, b, 256); r.Add(h.ToInt64() + "|" + p + "|" + b.ToString()); } return true; }, IntPtr.Zero);
    return r;
  }
}
'@
$before = @{}; foreach ($w in [E2EWindows]::Visible()) { $before[$w] = 1 }
$newWindows = @{}
function Watch-Windows([double]$Sec) {
  $end = (Get-Date).AddSeconds($Sec)
  while ((Get-Date) -lt $end) {
    foreach ($w in [E2EWindows]::Visible()) {
      if (-not $before.ContainsKey($w) -and $w -match '\|(ConsoleWindowClass|CASCADIA_HOSTING_WINDOW_CLASS|PseudoConsoleWindow)$') { $script:newWindows[$w] = 1 }
    }
    Start-Sleep -Milliseconds 5
  }
}
# The hook as Claude Code runs it: no window of its own (here: this console), stdin from a file.
$hookEnv = @{ MERIDIAN_MEM_VAULT_PATH = $vault; MERIDIAN_MEM_PASS_ISOLATED = '1'; MERIDIAN_MEM_CAPTURE_HOME = "$h\.claude\brain-capture"
  MERIDIAN_MEM_CAPTURE_SPAWN_LOG = (Join-Path $root 'sweep-spawn.log'); MERIDIAN_MEM_PASS_SPAWN_LOG = $null; ACME_JOB_ID = $null; MERIDIAN_MEM_CAPTURE_CHILD = $null }
$stdin = Join-Path $root 'hook-in.json'
[IO.File]::WriteAllText($stdin, '{"source":"startup","hook_event_name":"SessionStart"}', $Utf8)
function Start-Hook {
  if (-not $script:Safe) { "FAIL Start-Hook before the sandbox env was proven"; exit 1 }
  $save = @{}; foreach ($k in $hookEnv.Keys) { $save[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, $hookEnv[$k]) }
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $p = Start-Process -FilePath powershell.exe -NoNewWindow -PassThru -RedirectStandardInput $stdin -RedirectStandardOutput (Join-Path $root "hook-out-$([guid]::NewGuid().ToString('N').Substring(0,4)).txt") -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $bin 'brain-capture.ps1') + '"'), '-SessionStart')
  $null = $p.Handle   # without a handle taken now, ExitCode stays empty after the process exits
  foreach ($k in $save.Keys) { [Environment]::SetEnvironmentVariable($k, $save[$k]) }
  @{ Proc = $p; Watch = $sw }
}
function PassLog { $f = Join-Path $vault ".claude-runs\pass-$today.log"; if (Test-Path -LiteralPath $f) { [IO.File]::ReadAllText($f) } else { '' } }
function Runners { @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($rp, [StringComparison]::OrdinalIgnoreCase) -ge 0 }) }

# ---- session start 1: the stale nightly starts a pass ----
$hk = Start-Hook
Watch-Windows 0.2
$null = $hk.Proc.WaitForExit(20000); $hk.Watch.Stop()
"INFO session start 1: hook wall time $($hk.Watch.ElapsedMilliseconds) ms (powershell start included)"
T 'session start 1: the hook exits 0' ($hk.Proc.ExitCode -eq 0)
Watch-Windows 4
$runners = @(Runners)
T 'one runner started' ($runners.Count -eq 1)
if ($runners.Count -ne 1) { "INFO powershell processes naming run-pass.ps1: " + ((Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -match 'run-pass' } | ForEach-Object { "$($_.ProcessId): $($_.CommandLine)" }) -join ' | ') + " (looked for $rp)" }
$runner = if ($runners.Count) { $runners[0] } else { $null }
$parent = if ($runner) { Get-CimInstance Win32_Process -Filter "ProcessId=$($runner.ParentProcessId)" -ErrorAction SilentlyContinue } else { $null }
"INFO runner pid $($runner.ProcessId), parent $($runner.ParentProcessId) $($parent.Name)"
T 'detached: the runner is not a child of the hook (WMI starts it)' ($runner -and $runner.ParentProcessId -ne $hk.Proc.Id -and $runner.ParentProcessId -ne $PID -and $parent.Name -eq 'WmiPrvSE.exe')
$tookLock = $false; $end = (Get-Date).AddSeconds(30)
while (-not $tookLock -and (Get-Date) -lt $end) { $tookLock = (PassLog) -match 'LOCK taken'; if (-not $tookLock) { Start-Sleep -Milliseconds 300 } }
T 'the runner took the named lock' ($tookLock -and (Test-PassRunning $vault))
T 'its console window is hidden (the runner checked its own: WINDOW console visible=False)' ((PassLog) -match 'WINDOW console visible=False')

# ---- session start 2 during the run: no second runner ----
$hk2 = Start-Hook
$null = $hk2.Proc.WaitForExit(20000); $hk2.Watch.Stop()
"INFO session start 2: hook wall time $($hk2.Watch.ElapsedMilliseconds) ms"
Watch-Windows 3
T 'session start 2 while the pass runs: still one runner' (@(Runners).Count -eq 1)
T 'session start 2: one pass start in the pass log' (([regex]::Matches((PassLog), '=== pass pid=')).Count -eq 1)

# ---- the pass finishes: nightly then morning, OK ----
$done = $false; $end = (Get-Date).AddSeconds(150)
while (-not $done -and (Get-Date) -lt $end) { Watch-Windows 0.5; $done = (PassLog) -match '=== pass end' }
T 'the pass ended within 150 s' $done
$recs = @(Read-RunRecords $vault | Where-Object { $_.Detail -ne 'seeded' })
T 'OK records: nightly, then morning' ((($recs | ForEach-Object { "$($_.Mode):$($_.State)" }) -join ',') -eq 'nightly:OK,morning:OK')
T 'the fake agent ran twice (no real claude)' ((Test-Path $calls) -and @(Get-Content $calls).Count -eq 2)
T 'lock released' (-not (Test-PassRunning $vault))
T 'keep-awake was on for the run and off at the end' ((PassLog) -match 'AWAKE on' -and (PassLog) -match 'AWAKE off \(was 0x80000001\)')
T 'no console or terminal window appeared at any point' ($newWindows.Count -eq 0)
if ($newWindows.Count) { "INFO new windows: $($newWindows.Keys -join '; ')" }
T 'the capture sweep spawn was intercepted (no real capture ran)' ((Test-Path (Join-Path $root 'sweep-spawn.log')) -and -not (Test-Path "$vault\Logs\inbox\auto-*") -and -not (Test-Path "$vault\Sources\inbox\auto-*"))
"INFO pass log:"; (PassLog) -split "`r?`n" | Where-Object { $_ } | ForEach-Object { "  $_" }
"INFO last-run.txt:"; [IO.File]::ReadAllLines("$vault\.claude-runs\last-run.txt") | ForEach-Object { "  $_" }

foreach ($r in Runners) { & taskkill.exe /PID $r.ProcessId /T /F 2>$null | Out-Null }
if (-not $env:E2E_KEEP) { Remove-Item -Recurse -Force $root -ErrorAction SilentlyContinue } else { "INFO kept $root" }
if ($fail) { "FAILED: $fail"; exit 1 } else { "all passed" }
