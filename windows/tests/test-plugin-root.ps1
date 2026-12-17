# Resolve-PluginRoot (windows/scheduled/plugin-root.ps1): the scheduled runner uses the folder
# Claude Code loads the plugin from (a folder-source marketplace), then installPath. The cache
# named by installPath can be stale: a pass once ran health against an old copy.
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'capture\tests\common.ps1')
trap { "FAIL (error) $($_.Exception.Message)"; $script:fail++; continue }
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'scheduled\plugin-root.ps1')
# Each check builds its own profile; an outer CLAUDE_CONFIG_DIR would point the resolver elsewhere.
Remove-Item Env:\CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue

$Utf8 = New-Object Text.UTF8Encoding($false)
$NewKey = 'meridian-memory@meridian-memory'; $OldKey = 'second-brain@second-brain'
# A profile whose two JSON files hold the given rows: @{ <id> = @(<installPath or $null>, <marketplace or $null>) }.
function New-Profile([hashtable]$Rows) {
  $h = Join-Path $env:TEMP ("plugroot " + [guid]::NewGuid().ToString('N').Substring(0, 8))
  $p = Join-Path $h '.claude\plugins'
  New-Item -ItemType Directory -Force -Path $p | Out-Null
  $plugins = @{}; $known = @{}
  foreach ($k in $Rows.Keys) {
    if ($null -ne $Rows[$k][0]) { $plugins[$k] = @(@{ scope = 'user'; installPath = $Rows[$k][0] }) }
    if ($null -ne $Rows[$k][1]) { $known[$k.Split('@')[1]] = $Rows[$k][1] }
  }
  [IO.File]::WriteAllText((Join-Path $p 'installed_plugins.json'), (@{ version = 2; plugins = $plugins } | ConvertTo-Json -Depth 6), $Utf8)
  if ($known.Count) { [IO.File]::WriteAllText((Join-Path $p 'known_marketplaces.json'), ($known | ConvertTo-Json -Depth 6), $Utf8) }
  $h
}
function New-Home([string]$InstallPath, $Marketplace) { New-Profile @{ $NewKey = @($InstallPath, $Marketplace) } }
function New-PluginDir([string]$Name) {
  $d = Join-Path $env:TEMP ("plugdir $Name " + [guid]::NewGuid().ToString('N').Substring(0, 8))
  New-Item -ItemType Directory -Force -Path (Join-Path $d 'scripts') | Out-Null
  Set-Content -LiteralPath (Join-Path $d 'scripts\vault_health.py') -Value ''
  $d
}
function DirMarket([string]$Folder) { @{ source = @{ source = 'directory'; path = $Folder }; installLocation = $Folder } }

$folder = New-PluginDir 'folder'
$cache = New-PluginDir 'cache'

$h = New-Home $cache (DirMarket $folder)
T 'prefers the loaded folder over installPath' ((Resolve-PluginRoot $h) -eq ($folder.Replace('\', '/')))

$h = New-Home $cache (DirMarket (Join-Path $env:TEMP 'plugroot-does-not-exist'))
T 'a missing folder falls back to installPath' ((Resolve-PluginRoot $h) -eq ($cache.Replace('\', '/')))

$empty = Join-Path $env:TEMP ("plugdir empty " + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $empty | Out-Null
$h = New-Home $cache (DirMarket $empty)
T 'a folder that is not the plugin falls back to installPath' ((Resolve-PluginRoot $h) -eq ($cache.Replace('\', '/')))

$h = New-Home $cache @{ source = @{ source = 'github'; repo = 'x/y' }; installLocation = $folder }
T 'a non-directory marketplace uses installPath' ((Resolve-PluginRoot $h) -eq ($cache.Replace('\', '/')))

$h = New-Home $cache $null
T 'no known_marketplaces.json uses installPath' ((Resolve-PluginRoot $h) -eq ($cache.Replace('\', '/')))

$h = Join-Path $env:TEMP ("plugroot none " + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $h | Out-Null
T 'nothing resolvable returns nothing' ($null -eq (Resolve-PluginRoot $h))

$h = New-Home $cache (DirMarket '')
T 'an empty marketplace path uses installPath' ((Resolve-PluginRoot $h) -eq ($cache.Replace('\', '/')))

# A relative path must not resolve against the cwd: run from a folder that holds the plugin.
$cwdPlugin = New-PluginDir 'cwd'
$h = New-Home $cache (DirMarket 'scripts\..')
Push-Location $cwdPlugin
try { $got = Resolve-PluginRoot $h } finally { Pop-Location }
T 'a relative marketplace path uses installPath, not the cwd' ($got -eq ($cache.Replace('\', '/')))

# Both resolvers take the marketplace folder as the plugin root; that holds while the plugin
# entry's source in marketplace.json is "./".
$market = Get-Content -LiteralPath (Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) '.claude-plugin\marketplace.json') -Raw | ConvertFrom-Json
T 'marketplace.json lists meridian-memory at the marketplace root' (@($market.plugins | Where-Object { $_.name -eq 'meridian-memory' })[0].source -eq './')

# The id: the plugin's own first, then the one it had before the rename.
$oldCache = New-PluginDir 'old cache'; $newCache = New-PluginDir 'new cache'
$oldFolder = New-PluginDir 'old folder'; $newFolder = New-PluginDir 'new folder'
$h = New-Profile @{ $OldKey = @($oldCache, $null) }
T 'id: the old id alone resolves the old install' ((Resolve-PluginRoot $h) -eq ($oldCache.Replace('\', '/')))
$h = New-Profile @{ $NewKey = @($newCache, $null) }
T 'id: the new id alone resolves the new install' ((Resolve-PluginRoot $h) -eq ($newCache.Replace('\', '/')))
$h = New-Profile @{ $NewKey = @($newCache, $null); $OldKey = @($oldCache, $null) }
T 'id: both ids resolve the new install' ((Resolve-PluginRoot $h) -eq ($newCache.Replace('\', '/')))
$h = New-Profile @{ $NewKey = @($newCache, (DirMarket $newFolder)); $OldKey = @($oldCache, (DirMarket $oldFolder)) }
T 'id: both ids with folder marketplaces resolve the new folder' ((Resolve-PluginRoot $h) -eq ($newFolder.Replace('\', '/')))
$h = New-Profile @{ $NewKey = @($null, (DirMarket (Join-Path $env:TEMP 'plugroot-does-not-exist'))); $OldKey = @($null, (DirMarket $oldFolder)) }
T 'id: the old folder is used while the new id has nothing usable' ((Resolve-PluginRoot $h) -eq ($oldFolder.Replace('\', '/')))

# CLAUDE_CONFIG_DIR, when set, is Claude Code's profile folder (claude plugin install writes there): the
# registry is read from it, not from the home's .claude.
$moved = New-Home $newCache $null
$h = New-Home $oldCache $null
$env:CLAUDE_CONFIG_DIR = Join-Path $moved '.claude'
T 'CLAUDE_CONFIG_DIR: the registry is read from that folder' ((Resolve-PluginRoot $h) -eq ($newCache.Replace('\', '/')))
Remove-Item Env:\CLAUDE_CONFIG_DIR
T 'CLAUDE_CONFIG_DIR unset: the registry is read from the home''s .claude' ((Resolve-PluginRoot $h) -eq ($oldCache.Replace('\', '/')))

Done
