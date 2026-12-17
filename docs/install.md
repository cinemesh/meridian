# Installing Meridian

Meridian 0.2 runs on Windows 10 or 11, for one user, with no administrator rights. Setup is one
PowerShell script, `windows\setup.ps1`, run from a clone of this repository. Running it again is safe:
a second run changes only what differs.

## Before you start

| You need | Check | Get it |
|---|---|---|
| Claude Code's command line, signed in with a Claude subscription | `claude --version` | `winget install Anthropic.ClaudeCode`, or `npm install -g @anthropic-ai/claude-code` |
| Git for Windows | `git --version` | `winget install --id Git.Git -e --scope user` |
| uv | `uv --version` | `winget install --id=astral-sh.uv -e` |
| Python 3.13, through uv | `uv python find --system 3.13` | `uv python install 3.13` |

After installing Claude Code, Git or uv, open a new terminal: one that was already open does not have the
new `PATH`.

The Claude desktop app alone is not enough. Setup can find the copy of Claude Code inside it, but the app
does not put `claude` on `PATH`, which the check above and the removal steps below use, and the vault passes
need the sign-in the command line keeps on disk. Install the command line beside the app and sign in there once.

Optional, for ingesting YouTube videos only: `yt-dlp` 2026.10.26 or later on `PATH` (`yt-dlp
--version`; get it with `winget install yt-dlp.yt-dlp`).

Start `claude` once before setup and get past the theme screen, so that
`%USERPROFILE%\.claude\settings.json` exists. `claude --version`, `claude plugin list` and `claude -p` do
not create it. Setup checks for it, and for each tool in the table (not for the sign-in), before it changes
anything. Meridian's
model calls are billed the way Claude Code is signed in: sign in with your subscription, and keep API
keys, an `apiKeyHelper` and cloud-provider switches out of Claude Code's settings. Meridian removes
only three API variables from the sessions it starts; see
[model calls and your subscription](capture-and-privacy.md#model-calls-and-your-subscription) for what
that covers and how to check.

## Install

```powershell
git clone --branch v0.2.0 -c advice.detachedHead=false https://github.com/cinemesh/meridian.git $env:USERPROFILE\meridian
powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -VaultPath $env:USERPROFILE\Notes
```

`--branch` checks out the release tag, and the `-c` setting keeps git from printing its long note about a
detached HEAD, here and when you update.

Keep the clone where it is. The clone is the plugin's marketplace and Claude Code loads the plugin from
it, so moving or deleting the folder breaks the install. Setup prints a line per step, and stops with a
`STOP:` line and a `fix:` line when something is missing.

To see what setup would do first, add `-DryRun`: each change is printed as a `would ...` line and
nothing is changed.

### If you set CLAUDE_CONFIG_DIR

With `CLAUDE_CONFIG_DIR` set, Claude Code keeps its `settings.json`, plugins, transcripts and sign-in in
that folder instead of `%USERPROFILE%\.claude`, and Meridian reads and writes them there too. Run setup in
a terminal where the variable has the value your Claude Code uses: the `claude plugin install` it runs
follows the same variable, and setup prints the `settings:` file it edits. The capture and passes that the
hooks start in the background get the folder on their command line. Meridian's own runner and capture
folders stay under `%USERPROFILE%\.claude\meridian-memory\`.

## Setup switches

These are all the switches `setup.ps1` declares. A switch it does not know stops it.

| Switch | Default | What it does |
|---|---|---|
| `-VaultPath <folder>` | the vault `settings.json` already names, else `%USERPROFILE%\Brain` | The vault folder. A missing folder is created with the standard layout; an existing one is left as it is. |
| `-NewVault` | off | Needed to create a vault at a new path while `settings.json` names another one. Without it, setup stops rather than move you to a second, empty vault. |
| `-Name <text>` | your Windows user name | The owner name a new vault's root files are written with. |
| `-SettingsPath <file>` | `settings.json` in `CLAUDE_CONFIG_DIR` when it is set, else `%USERPROFILE%\.claude\settings.json` | The Claude Code settings file to edit. |
| `-Target <folder>` | `%USERPROFILE%\.claude\meridian-memory` | The runner folder that gets copies of the hook and pass scripts. |
| `-SkipPlugin` | off | Leave the plugin alone; set up only the hooks, the runner folder and the vault. |
| `-ReinstallPlugin` | off | Install the plugin again even when the installed version equals the clone's. |
| `-DryRun` | off | Print each change setup would make, and change nothing. |
| `-RemoveOldPlugin` | off | Once `meridian-memory@meridian-memory` is installed, uninstall the plugin under its id [from before the rename](#from-an-install-before-the-rename) and remove that marketplace. |
| `-Uninstall` | off | Remove the hooks (see [Removing Meridian](#removing-meridian)). |
| `-RemoveScheduledTasks` | off | Remove the four Windows scheduled tasks an [older install](#from-an-install-before-the-rename) registered, once the session-start hook that replaces them is in place, and only those that run the runner from `-Target` or the older runner folder beside it. |
| `-NoScheduledTasks` | off | Skip the check for those old scheduled tasks. |
| `-RegisterTasks` | off | Accepted for old scripts; does nothing. Meridian registers no scheduled task. |

## What setup changes

On your machine, and nowhere else:

1. **The plugin.** Your clone is added as a plugin marketplace and `meridian-memory@meridian-memory` is
   installed from it, unless that version is already installed.
2. **The vault.** A missing folder is created with the rooms (the top folders, see
   [architecture.md](architecture.md#the-vault)), Bases views, templates, note schemas and
   root files (`Home.md`, `_CLAUDE.md`, `index.md`, `log.md`). An existing vault's notes are not
   touched.
3. **The vault's `.gitignore`**, only when the vault is a git repository: a line for `.claude-runs/`
   (run logs) and for `/Sources/Episodes/` (Episodes stay local), and the older `/Episodes/`, for each
   that git does not ignore yet. A vault setup creates is not a git repository. If you make the vault
   one later, run setup again so the lines are added: until then capture writes no Episodes.
4. **The runner folder** (`-Target`): copies of the recall shim, the folder-name file, the to-do tidy
   scripts and the pass scripts. The capture installer adds the capture script and its prompt.
5. **`settings.json`**, after saving a copy beside it named `settings.json.bak-<tag>-<time>`:
   - a `UserPromptSubmit` hook that runs the recall shim with Python 3.13;
   - `SessionStart` and `SessionEnd` hooks that run the capture script;
   - `env` entries for the vault path, recall switched on and whole-word search. An entry that already
     exists under the name it had before the rename is updated under that name;
   - `cleanupPeriodDays` set to 365 when you have not set it, because capture reads Claude Code's
     transcripts and Claude Code deletes them after 30 days by default;
   - an old background-agent entry removed, since it would duplicate capture.
6. **The capture ledger.** On the first install every existing transcript is marked as read up to its
   current size, so capture starts with new work only.

The plugin itself adds, while a session is open: a `SessionStart` hook that tells Claude where the
plugin lives and, inside the vault, loads the vault's rules; a `PostToolUse` hook that checks notes
written in the vault; and the MCP server `vault`.

## Updating

Updates follow release tags. Close your open Claude Code sessions first, then:

```powershell
git -C $env:USERPROFILE\meridian fetch --tags
$tag = git -C $env:USERPROFILE\meridian tag --list 'v*' --sort=-version:refname | Select-Object -First 1
git -C $env:USERPROFILE\meridian checkout $tag
powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1
```

Setup reinstalls the plugin when the clone's version differs from the installed one; add
`-ReinstallPlugin` to reinstall the same version. It also refreshes the copies in the runner folder.
Your vault, your settings and the capture state are kept.

If you use the local search index, open a new session and run `/meridian-memory:reindex` once, so the
index matches the new version. If you turned on embeddings, the checkout stops on your edit to the
server command: undo it first and make it again after, as
[configuration.md](configuration.md#turning-on-embeddings) describes. The first search after that
embeds what changed.

### From an install before the rename

An install from before the project was called Meridian used other names. Run the new setup over it, then:

- **The plugin.** Add `-RemoveOldPlugin` to uninstall the old `second-brain@second-brain` plugin and its
  marketplace. Without the switch, setup leaves them in place.
- **Scheduled tasks.** The old install registered four Windows tasks (`SecondBrain-Morning`,
  `SecondBrain-Nightly`, `SecondBrain-Weekly`, `SecondBrain-Health`). Setup names the ones still there; add
  `-RemoveScheduledTasks` to remove them. Setup does not change them: until they are
  removed they keep running the old runner from its old folder, beside the passes that now start with a session.
- **Commands** start with `/meridian-memory:`. The old command names do not run, and `init` is now `vault-init`.
- **Settings** keep working under their old names. [configuration.md](configuration.md#every-setting) lists
  both; the new name wins.
- **Folders** are not moved. Setup points the hooks at the new runner folder and leaves the old one. If that one
  holds a `config.json` with the push setting, copy it to the new folder before you delete the old. The old
  capture and index folders are still used while there are no new ones. The old config folder is not read: if you
  keep settings in its `.env`, put that file in `~/.config/meridian-memory`.

## Removing Meridian

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File $env:USERPROFILE\meridian\windows\setup.ps1 -Uninstall
claude plugin uninstall meridian-memory@meridian-memory
claude plugin marketplace remove meridian-memory
```

`-Uninstall` removes the recall hook, both capture hooks and the whole-word search entry from
`settings.json`, after a backup. On purpose, it leaves:

- your vault, Episodes included;
- the runner folder `%USERPROFILE%\.claude\meridian-memory\` and the capture folder, with the ledger,
  the run log and your exclusion files;
- the search index and embedding model under `%LOCALAPPDATA%\meridian-memory\`, if you made them;
- the `env` entries for the vault path and the recall switch, and `cleanupPeriodDays`;
- the `settings.json.bak-*` copies;
- the plugin, until you run the two `claude plugin` lines above.

Delete those by hand if you want them gone.

## Beside other plugins

Other projects, plugins among them, are also called Meridian. This one uses its own identifier
everywhere, so it can be installed next to them:

| Where | Name |
|---|---|
| Plugin and marketplace | `meridian-memory@meridian-memory` |
| Slash commands | `/meridian-memory:<name>`, for example `/meridian-memory:find` |
| MCP tools | `mcp__plugin_meridian-memory_vault__<tool>`, for example `mcp__plugin_meridian-memory_vault__obsidian_search` |
| Settings | names that start with `MERIDIAN_MEM_` |
| Folders | `meridian-memory` under `%USERPROFILE%\.claude\`, `%LOCALAPPDATA%\` and `~/.config/` |

Another memory plugin that also adds recall or capture hooks would write to Claude's context on each
prompt as well; run one at a time.

## Troubleshooting

- **`STOP: Claude Code not found`, `uv not found` or `Git for Windows not found`:** install the tool from
  the table above, open a new terminal and run setup again.
- **`STOP: no Python 3.13 found`:** run `uv python install 3.13`, then setup again.
- **`STOP: settings.json points at the vault ...`:** you named another vault than the one in use. Leave
  out `-VaultPath` to keep the current one, or add `-NewVault` to switch.
- **`STOP: no settings file at ...`:** start `claude` once, get past the theme screen, close it, and run setup
  again.
- **Nothing is recalled:** recall stays silent on short prompts, slash commands and weak matches (see
  [how-recall-works.md](how-recall-works.md)). Its log is `<vault>\.claude-runs\recall-<date>.jsonl`.
- **A capture failed:** the next session start shows a `Meridian capture:` line about it, and the capture
  run log is in the capture folder ([where](capture-and-privacy.md#the-capture-folder)). When the line says
  Claude Code is not signed in, run `claude` and sign in; the next capture retries.
