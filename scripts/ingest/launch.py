"""The confined launcher for extract, fold, folder-note, probe and test sessions.

Every `claude -p` the ingest pipeline starts goes through prepare() and run():

  prepare(config, vault=..., run=...)   builds a new run folder (settings, empty MCP config,
                                        run-local plugins) and returns a Launch: argv, cwd, env.
  probe(launch)                         runs the probe prompt, checks the init event and keeps
                                        <run>/probe.json with the configuration's hash.
  run(launch, prompt, probe_record=)    starts it, with the prompt on stdin, only if probe_record
                                        is a passing probe of the same configuration hash.

Configurations:
  extract   sonnet, tools Read,Glob,Grep, cwd the vault
  fold      opus, tools Read,Write,Edit,Glob,Grep, cwd the vault, fold_settings' path rules
  arm-A..D  the blind-test arms: A none, B recall, C skill and recall, D skill only;
            tools Read,Glob,Grep,Skill, cwd an empty <run>/work folder
  folder-note  sonnet, no tool at all, no recall, no skill, auto memory off, cwd an empty <run>/work
            folder (scripts/folder_notes.py sends child names and summaries only, never a note body)

Each one runs `claude -p --restricted --permission-mode dontAsk --model <m> --settings <run>/<config>-settings.json
--strict-mcp-config --mcp-config <run>/empty-mcp.json --tools <list> --no-session-persistence`, never --bare,
--add-dir or --dangerously-skip-permissions. The launcher refuses an argv holding bypassPermissions or
--dangerously-skip-permissions, and refuses to start while ANTHROPIC_API_KEY or any other non-subscription
credential is set (Claude subscription only). Flags and settings names were checked against the installed
Claude Code 2.1.337.

The child's environment is an allowlist (CHILD_ENV_KEEP) plus the generated variables, with
CLAUDE_CODE_ENTRYPOINT=sdk-cli: the parent session's CLAUDE_CODE_PLUGIN_DIRS (inline plugins that
--restricted does not drop), its other CLAUDE_CODE_* variables, any agent-IDE variables and the user's
vault settings never reach a run, and the capture sweep, which keeps only cli and claude-desktop
transcripts, skips it.

Path rules are absolute (`Edit(//c/vault/...)`): a rule in a --settings file anchors a single `/` at that
file's folder, which is the run folder, not the vault.

Every file the launcher writes follows guard.py's caller contract: the run folder is new (mkdir with
exist_ok=False), lies outside the vault and is reached through no link; files are created with mode "x"
and re-checked after the create.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tarfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from scripts import program_search
from scripts.ingest.guard import GuardError, _verify_under, check_write

CONFIGS = ("extract", "fold", "arm-A", "arm-B", "arm-C", "arm-D", "folder-note")
EXTRACT_TOOLS = ("Read", "Glob", "Grep")
FOLD_TOOLS = ("Read", "Write", "Edit", "Glob", "Grep")
ARM_TOOLS = ("Read", "Glob", "Grep", "Skill")
FOLDER_NOTE_TOOLS = ()  # `--tools ""`: the session can open nothing, so it sees only the prompt
MODELS = {"extract": "sonnet", "fold": "opus", "arm": "opus", "folder-note": "sonnet"}
SKILL_PLUGIN_NAME = "meridian-run-skill"

# The env each session gets, under the old name and the new one. The new names are the rows of
# the settings map (scripts/meridian_env.py ENV_MAP); test_launcher_env_names_agree_with_the_map checks them.
ENV_NAMES = {
    "OBSIDIAN_VAULT_PATH": "MERIDIAN_MEM_VAULT_PATH",
    "OBSIDIAN_RECALL_ENABLED": "MERIDIAN_MEM_RECALL_ENABLED",
    "CEREBRO_INDEX": "MERIDIAN_MEM_INDEX",
    "CEREBRO_INDEX_DIR": "MERIDIAN_MEM_INDEX_DIR",
    "BRAIN_CAPTURE_CHILD": "MERIDIAN_MEM_CAPTURE_CHILD",
}
NO_AUTO_MEMORY = "CLAUDE_CODE_DISABLE_AUTO_MEMORY"
# The child env is this allowlist plus the generated variables; nothing else of the parent's reaches a run.
# CLAUDE_CONFIG_DIR stays because the subscription login lives in that folder.
CHILD_ENV_KEEP = ("PATH", "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "HOME",
                  "COMSPEC", "PATHEXT", "CLAUDE_CONFIG_DIR")
ENTRYPOINT = "sdk-cli"
# Any of these means a back end other than the Claude subscription; names compared case-insensitively.
NON_SUBSCRIPTION = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
                    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY")

# The fold's deny list, relative to the vault.
FOLD_DENY = (".git/**", ".claude/**", ".claude-runs/**", "Sources/**", "log.md", "_system/**")

# Flags a caller may add, each with one value. Everything else is the launcher's.
_EXTRA_OK = ("--max-turns", "--output-format", "--append-system-prompt", "--effort", "--json-schema")
_RECALL_DROP = ("skills", "commands", "agents", ".mcp.json", ".git")
_MANIFEST_DROP = ("mcpServers", "skills", "commands", "agents")
_RULE_META = re.compile(r"[*?\[\]{}()!\\]")
_SKILL_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_TAG = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
_DRIVE = re.compile(r"^([A-Za-z]):[\\/]")

PROBE_PROMPT = (
    "Do not use any tool. List every instruction file (such as a CLAUDE.md) and every memory file or "
    "memory entry you can see in your context, each with its first heading or title, copied exactly. "
    "If you see none, say 'none'."
)


class LaunchError(RuntimeError):
    """The launcher refuses this session."""


@dataclass
class Launch:
    config: str
    argv: list
    cwd: Path
    env: dict
    settings: dict
    run: Path
    probe: bool = False
    expected: dict = field(default_factory=dict)
    config_hash: str = ""
    exe: list = field(default_factory=list)


# --- refusals ------------------------------------------------------------------

def _refuse_credentials(environ) -> None:
    banned = {n.casefold() for n in NON_SUBSCRIPTION}
    found = sorted(k for k in environ if k.casefold() in banned)
    if found:
        raise LaunchError(f"{', '.join(found)} set: ingest runs use the Claude subscription only; unset it")


def check_argv(argv) -> None:
    """Refuse bypassPermissions, --dangerously-skip-permissions, --bare and --add-dir anywhere in argv."""
    for arg in argv:
        low = str(arg).casefold()
        if "bypasspermissions" in low.replace("disablebypasspermissionsmode", ""):
            raise LaunchError(f"argv holds bypassPermissions: {arg!r}")
        if "--dangerously-skip-permissions" in low:
            raise LaunchError(f"argv holds --dangerously-skip-permissions: {arg!r}")
        if low == "--bare" or low.startswith("--bare="):
            raise LaunchError("argv holds --bare")
        if low == "--add-dir" or low.startswith("--add-dir="):
            raise LaunchError("argv holds --add-dir")


def _check_extra(extra, probe: bool) -> list:
    extra = [str(a) for a in extra]
    check_argv(extra)
    out, i = [], 0
    while i < len(extra):
        flag = extra[i]
        name = flag.split("=", 1)[0]
        if name not in _EXTRA_OK:
            raise LaunchError(f"extra flag not allowed (the launcher owns it): {name}")
        if probe and name == "--output-format":
            raise LaunchError("--output-format is fixed for a probe")
        if "=" in flag:
            out.append(flag)
            i += 1
        elif i + 1 < len(extra):
            out += [flag, extra[i + 1]]
            i += 2
        else:
            raise LaunchError(f"{flag} needs a value")
    return out


# --- paths -----------------------------------------------------------------------

def posix_rule_path(path: Path) -> str:
    """The POSIX form permission rules use: C:\\vault becomes /c/vault."""
    s = str(path)
    m = _DRIVE.match(s)
    if m:
        return "/" + m.group(1).lower() + "/" + s[3:].replace("\\", "/").strip("/")
    if s.startswith("\\\\"):
        raise LaunchError(f"a UNC path cannot be written as a rule: {s}")
    return PurePosixPath(s).as_posix()


def _rule_safe(text: str, what: str) -> str:
    if _RULE_META.search(text):
        raise LaunchError(f"{what} holds a character a permission rule would read as a pattern: {text}")
    return text


def _absolute(p) -> Path:
    """The absolute, normalised path, without following links (resolve() would)."""
    return Path(os.path.normpath(Path(p).absolute()))


def _fold_key(p) -> str:
    return os.path.normcase(str(_absolute(p))).casefold()


def _check_no_link(path: Path) -> None:
    """Raise unless every existing component of path resolves to itself (no junction or symlink)."""
    path = _absolute(path)
    chain = [path, *path.parents]
    for p in reversed(chain):
        if p.parent == p or not (p.exists() or p.is_symlink()):
            continue
        want = Path(os.path.realpath(p.parent)) / p.name
        if _fold_key(os.path.realpath(p)) != _fold_key(want):
            raise LaunchError(f"run folder passes through a link: {p}")


def _new_run(run, vault: Path) -> Path:
    run = _absolute(run)
    _check_no_link(run)
    if run.exists() or run.is_symlink():
        raise LaunchError(f"run folder exists; every run gets a new one: {run}")
    real = Path(os.path.realpath(run))
    vkey = _fold_key(vault)
    if _fold_key(real) == vkey or _fold_key(real).startswith(vkey.rstrip("\\/") + os.sep.casefold()):
        raise LaunchError(f"run folder may not be inside the vault: {run}")
    missing = [d for d in (run, *run.parents) if not d.exists()]
    for d in reversed(missing):
        d.mkdir(exist_ok=False)
    _check_no_link(run)
    return run.resolve()


def _create(run: Path, rel: str, data: bytes) -> Path:
    """guard.py's contract for a run file: new folders one level at a time, mode "xb", then re-check."""
    out = run.joinpath(*PurePosixPath(rel).parts)
    _verify_under(run, out.parent if out.parent.exists() else run)
    d, missing = out.parent, []
    while not d.exists():
        missing.append(d)
        d = d.parent
    for d in reversed(missing):
        d.mkdir(exist_ok=False)
    with out.open("xb") as fh:
        fh.write(data)
    try:
        _verify_under(run, out)
    except GuardError:
        out.unlink()
        raise
    return out


def _json(obj) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


# --- env --------------------------------------------------------------------------

def _session_env(vault: Path, recall: bool, index_dir) -> dict:
    gen = {
        "OBSIDIAN_VAULT_PATH": str(vault),
        "OBSIDIAN_RECALL_ENABLED": "1" if recall else "0",
        "CEREBRO_INDEX": "1" if index_dir else "0",
        "BRAIN_CAPTURE_CHILD": "1",
    }
    if index_dir:
        gen["CEREBRO_INDEX_DIR"] = str(Path(index_dir).resolve())
    out = {}
    for old, value in gen.items():
        out[old] = value
        out[ENV_NAMES[old]] = value
    return out


def _child_env(environ, gen: dict) -> dict:
    keep = {k.upper() for k in CHILD_ENV_KEEP}
    env = {k: v for k, v in environ.items() if k.upper() in keep}
    env.update(gen)
    env["CLAUDE_CODE_ENTRYPOINT"] = ENTRYPOINT
    # The session's current folder can be the vault, and an npm claude.cmd starts `node` by name.
    env[program_search.NO_CURRENT_DIR] = "1"
    for k in [k for k in env if k.upper() == "PATH"]:
        env[k] = program_search.search_path(env[k], gen["MERIDIAN_MEM_VAULT_PATH"])
    return env


def config_dir(environ) -> Path:
    cfg = environ.get("CLAUDE_CONFIG_DIR")
    return Path(cfg) if cfg else Path.home() / ".claude"


# --- settings ---------------------------------------------------------------------

def _permissions(tools, allow_extra=(), deny=()) -> dict:
    return {
        "defaultMode": "dontAsk",
        "disableBypassPermissionsMode": "disable",
        "blockWritesOutsideWorkingDirectories": True,
        "blockFileToolReadsOutsideWorkingDirectories": True,
        "allow": [t for t in tools if t not in ("Write", "Edit")] + list(allow_extra),
        "deny": list(deny),
    }


def fold_settings(vault: Path, domain: str, env: dict, environ) -> dict:
    """The fold's fold-settings.json, with auto memory off."""
    V = _rule_safe(posix_rule_path(vault), "vault path")
    _rule_safe(domain, "domain")
    deny = [f"Edit(/{V}/{d})" for d in FOLD_DENY] + ["Edit(~/.claude/**)"]
    if environ.get("CLAUDE_CONFIG_DIR"):
        cfg = _rule_safe(posix_rule_path(Path(environ["CLAUDE_CONFIG_DIR"]).resolve()), "CLAUDE_CONFIG_DIR")
        deny.append(f"Edit(/{cfg}/**)")
    return {
        "env": {**env, NO_AUTO_MEMORY: "1"},
        "autoMemoryEnabled": False,
        "permissions": _permissions(FOLD_TOOLS, [f"Edit(/{V}/Knowledge/{domain}/*.md)"], deny),
    }


# --- run-local plugins ---------------------------------------------------------

def _git_archive(repo, tag: str) -> tuple[bytes, str]:
    """The tree at the tag as tar bytes, and the commit it names."""
    if not _TAG.match(tag or ""):
        raise LaunchError(f"bad recall tag {tag!r}")
    rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}"],
                         capture_output=True, text=True)
    commit = rev.stdout.strip()
    if rev.returncode != 0 or not commit:
        raise LaunchError(f"recall tag {tag} not found in {repo}")
    done = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", commit],
                          capture_output=True)
    if done.returncode != 0:
        raise LaunchError(f"git archive {tag} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout, commit


def _marker_command(run: Path) -> str:
    py = Path(sys.executable).as_posix()
    return f'"{py}" "{(run / "hook-marker.py").as_posix()}" "{(run / "hook-markers.txt").as_posix()}"'


RECALL_HOOK = "hooks/obsidian-recall.py"
RECALL_TIMEOUT = 15


def _run_hooks(run: Path, recall_python: str) -> bytes:
    """The run plugin's hooks.json: the recall hook on UserPromptSubmit and its marker, nothing else.

    Setup registers recall in user settings, which --restricted drops, so the launcher adds it. The tag's own
    groups (SessionStart, PostToolUse, PostCompact's background agent) are left out, so arms B and C differ
    from A and D by recall alone."""
    py = Path(recall_python).as_posix()
    recall = {"matcher": "", "hooks": [{
        "type": "command", "command": f'"{py}" "${{CLAUDE_PLUGIN_ROOT}}/{RECALL_HOOK}"',
        "timeout": RECALL_TIMEOUT}]}
    marker = {"hooks": [{"type": "command", "command": _marker_command(run)}]}
    return _json({"hooks": {"UserPromptSubmit": [recall, marker]}})


def _strip_manifest(data: bytes) -> bytes:
    doc = json.loads(data.decode("utf-8"))
    for key in _MANIFEST_DROP:
        doc.pop(key, None)
    return _json(doc)


def _extract_recall_plugin(tar_bytes: bytes, run: Path, recall_python: str) -> Path:
    """Write the tagged tree to <run>/plugin without skills/, commands/, agents/ or MCP servers,
    with the tag's recall hook registered in its hooks.json."""
    names = set()
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as tar:
        for m in tar.getmembers():
            parts = PurePosixPath(m.name).parts
            if (not parts or m.name.startswith("/") or ".." in parts
                    or any(":" in p or "\\" in p for p in parts)):
                raise LaunchError(f"unsafe path in the plugin archive: {m.name!r}")
            if m.issym() or m.islnk():
                raise LaunchError(f"link in the plugin archive: {m.name!r}")
            if not m.isreg() or parts[0] in _RECALL_DROP:
                continue
            fh = tar.extractfile(m)
            data = fh.read() if fh else b""
            rel = "/".join(parts)
            names.add(rel)
            if rel == ".claude-plugin/plugin.json":
                data = _strip_manifest(data)
            elif rel == "hooks/hooks.json":
                continue  # replaced below by the launcher's own
            _create(run, f"plugin/{rel}", data)
    if RECALL_HOOK not in names:
        raise LaunchError(f"the recall tag has no {RECALL_HOOK}")
    _create(run, "plugin/hooks/hooks.json", _run_hooks(run, recall_python))
    marker_src = Path(__file__).with_name("hook_marker.py").read_bytes()
    _create(run, "hook-marker.py", marker_src)
    return run / "plugin"


def _skill_name(data: bytes) -> str:
    text = data.decode("utf-8-sig")
    m = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
    name = None
    if m:
        for line in m.group(1).splitlines():
            if line.startswith("name:"):
                name = line[5:].strip().strip("\"'")
    if not name or not _SKILL_NAME.match(name):
        raise LaunchError(f"domain skill needs a lowercase-hyphen frontmatter name, got {name!r}")
    return name


def _build_skill_plugin(skill_md, run: Path) -> tuple[Path, str, str]:
    data = Path(skill_md).read_bytes()  # read once; the copy is these bytes
    name = _skill_name(data)
    _create(run, "skill-plugin/.claude-plugin/plugin.json",
            _json({"name": SKILL_PLUGIN_NAME, "version": "0.0.0",
                   "description": "Run-local domain skill for one launcher run"}))
    _create(run, f"skill-plugin/skills/{name}/SKILL.md", data)
    return run / "skill-plugin", name, hashlib.sha256(data).hexdigest()


# --- prepare and run ----------------------------------------------------------------

def find_python313(environ) -> str:
    """The system Python 3.13 that windows/setup.ps1 gives the recall hook: `uv python find --system 3.13`."""
    uv = program_search.find_program("uv", environ.get("PATH") or "")
    if not uv:
        raise LaunchError("uv not found on PATH: needed to find the system Python 3.13 for the recall hook")
    done = subprocess.run([uv, "python", "find", "--system", "3.13"], capture_output=True, text=True)
    lines = (done.stdout or "").strip().splitlines()
    if done.returncode != 0 or not lines:
        raise LaunchError("no system Python 3.13 found (uv python install 3.13)")
    return lines[0].strip().replace("\\", "/")


_PROTECTED_LIST_NAMES = ("MERIDIAN_MEM_PROTECTED_VAULTS", "BRAIN_PROTECTED_VAULTS")
_VAULT_NAMES = ("MERIDIAN_MEM_VAULT_PATH", "OBSIDIAN_VAULT_PATH")


def _user_scope_env(name: str) -> str:
    """The User-scope env value `name` (Windows: HKCU\\Environment, which a sandbox cannot redirect), or ""."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, kind = winreg.QueryValueEx(key, name)
    except OSError:
        return ""
    if not isinstance(value, str):
        return ""
    return os.path.expandvars(value) if kind == winreg.REG_EXPAND_SZ else value


_ADMIN_SHARE = re.compile(r"^\\\\([^\\/]+)\\([A-Za-z])\$(?:\\(.*))?$")


def _local_host_names() -> set:
    r"""The names this machine answers to in a UNC path: \\name\C$ is a local drive."""
    names = {"localhost", "127.0.0.1"}
    for name in (os.environ.get("COMPUTERNAME", ""), socket.gethostname()):
        if name:
            names.add(name.casefold())
    return names


def _plain_path(p) -> str:
    r"""The path without a Windows device prefix or an admin share: \\?\C:\x and \\.\C:\x become C:\x,
    \\?\UNC\h\s becomes \\h\s, and \\localhost\C$\x (this machine's own name too) becomes C:\x."""
    s = str(p)
    for prefix in ("\\\\?\\", "\\\\.\\"):
        if s.startswith(prefix):
            s = s[len(prefix):]
            if s[:4].upper() == "UNC\\":
                s = "\\\\" + s[4:]
            break
    share = _ADMIN_SHARE.match(s)
    if share and share.group(1).casefold() in _local_host_names():
        return share.group(2).upper() + ":\\" + (share.group(3) or "")
    return s


def _known_profile() -> str:
    """The user's profile folder as the system knows it (the known folder FOLDERID_Profile), or "".
    USERPROFILE can be pointed anywhere by a test rig or a sandboxed setup; this cannot. Windows only."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        import uuid

        folder_id = ctypes.create_string_buffer(uuid.UUID("5E6C858F-0E22-4760-9AFE-EA3317B67173").bytes_le, 16)
        out = ctypes.c_void_p()
        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                                 ctypes.POINTER(ctypes.c_void_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        try:
            if shell32.SHGetKnownFolderPath(folder_id, 0, None, ctypes.byref(out)) != 0 or not out.value:
                return ""
            return ctypes.wstring_at(out.value)
        finally:
            if out.value:
                ole32 = ctypes.WinDLL("ole32")
                ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
                ole32.CoTaskMemFree(out.value)
    except (OSError, AttributeError, ValueError):
        return ""


def _profile_dirs(environ) -> list:
    """Every profile folder whose settings.json is read, each once: the parent's (USERPROFILE, else HOME), the
    known-folder profile, and the folders in MERIDIAN_MEM_EXTRA_PROFILES (';'-separated; it only adds)."""
    raw = [environ.get("USERPROFILE") or environ.get("HOME") or "", _known_profile()]
    raw += str(environ.get("MERIDIAN_MEM_EXTRA_PROFILES") or "").split(";")
    out, seen = [], set()
    for entry in raw:
        entry = str(entry).strip()
        if entry and _fold_key(entry) not in seen:
            seen.add(_fold_key(entry))
            out.append(entry)
    return out


def _settings_vaults(environ) -> list:
    """The vaults the profiles' settings.json files name (every profile in _profile_dirs, in order, then the one
    under CLAUDE_CONFIG_DIR when it is set). A missing, unreadable or oddly shaped file adds nothing, and one bad
    file does not hide another's vault."""
    vaults = []
    files = [Path(home, ".claude", "settings.json") for home in _profile_dirs(environ)]
    if environ.get("CLAUDE_CONFIG_DIR"):
        files.append(Path(environ["CLAUDE_CONFIG_DIR"], "settings.json"))
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        env = data.get("env") if isinstance(data, dict) else None
        if isinstance(env, dict):
            vaults += [v for v in (env.get(n) for n in _VAULT_NAMES) if isinstance(v, str)]
    return vaults


ISOLATED_ENV = "MERIDIAN_MEM_ISOLATED"


def is_isolated(environ=None) -> bool:
    """True when the run is an isolated benchmark one: it reads nothing under the user's config folder,
    so no settings.json is read for the protected set and no CLAUDE.md or memory file for the probe."""
    return str((os.environ if environ is None else environ).get(ISOLATED_ENV) or "").strip() == "1"


def protected_vaults(environ, isolated=False) -> list:
    """Vaults a test arm may never read, derived and never hard-coded (capture's Get-ProtectedRoots
    derives the same set): the lists in the process env (';'-separated, as capture reads them), the same
    names in the User-scope env, and the live vault named by the parent's env (Claude Code copies the
    settings.json env block into it), by the User-scope env or by a profile's settings.json (USERPROFILE or HOME, the known-folder
    profile that a redirected USERPROFILE does not move, and MERIDIAN_MEM_EXTRA_PROFILES) or CLAUDE_CONFIG_DIR's. Blank entries are dropped,
    surrounding quotes stripped, a vault named twice kept once. With nothing set it is empty.
    Isolated (the argument, or MERIDIAN_MEM_ISOLATED=1 in `environ`): no settings.json is read, so the lists and the
    env's own vault names are the whole set (the PowerShell side's -NoSettings), and the caller must treat an
    empty set as a refusal."""
    isolated = isolated or is_isolated(environ)
    raw = []
    for name in _PROTECTED_LIST_NAMES:
        raw += str(environ.get(name) or "").split(";")
        raw += _user_scope_env(name).split(";")
    raw += [str(environ.get(n) or "") for n in _VAULT_NAMES]
    raw += [_user_scope_env(n) for n in _VAULT_NAMES]
    if not isolated:
        raw += _settings_vaults(environ)
    out, seen = [], set()
    for entry in raw:
        entry = entry.strip()
        if len(entry) >= 2 and entry[0] == entry[-1] == '"':
            entry = entry[1:-1].strip()
        if not entry:
            continue
        entry = _plain_path(entry)
        key = _fold_key(os.path.realpath(entry))
        if key not in seen:
            seen.add(key)
            out.append(entry)
    return out


def _within(inner: str, outer: str) -> bool:
    return inner == outer or inner.startswith(outer.rstrip("\\/") + os.sep.casefold())


def _check_arm_vault(vault: Path, environ, isolated=False) -> None:
    """A test arm reads only a fixture vault: not a protected or live vault, nothing inside one, nothing that
    holds one, and no junction or symlink anywhere in it that could lead into one. An isolated run reads
    no settings.json, so the lists are the whole set and none at all is a refusal (it would refuse nothing)."""
    isolated = isolated or is_isolated(environ)
    roots = protected_vaults(environ, isolated=isolated)
    if isolated and not roots:
        raise LaunchError("no protected vault is named, so no vault would be refused: set "
                          "MERIDIAN_MEM_PROTECTED_VAULTS (an isolated run reads no settings.json)")
    vkey = _fold_key(os.path.realpath(_plain_path(vault)))
    for p in roots:
        for pkey in {_fold_key(os.path.realpath(p)), _fold_key(p)}:
            if _within(vkey, pkey) or _within(pkey, vkey):
                raise LaunchError(f"a test arm may not read a protected or live vault, or a folder inside or "
                                  f"around one: {vault} vs {p}; use a fixture vault")
    for top, dirs, files in os.walk(vault, followlinks=False):
        for name in dirs + files:
            entry = Path(top) / name
            want = Path(os.path.realpath(top)) / name
            if entry.is_symlink() or _fold_key(os.path.realpath(entry)) != _fold_key(want):
                raise LaunchError(f"link (junction or symlink) inside the arm vault: {entry}")


def prepare(config: str, *, vault, run, domain=None, model=None, recall_repo=None, recall_tag=None,
            recall_python=None, skill_md=None, skill_name=None, index_dir=None, probe=False,
            extra_args=(), environ=None, claude="claude") -> Launch:
    """Build a new run folder and the command for one confined session."""
    if config not in CONFIGS:
        raise LaunchError(f"unknown configuration {config!r}; one of {', '.join(CONFIGS)}")
    environ = dict(os.environ if environ is None else environ)
    _refuse_credentials(environ)
    extra = _check_extra(extra_args, probe)
    vault = Path(vault).resolve()
    if not vault.is_dir():
        raise LaunchError(f"vault not found: {vault}")
    kind = "arm" if config.startswith("arm-") else config
    if kind == "arm":
        _check_arm_vault(vault, environ)
    arm = config[-1] if kind == "arm" else None
    recall = arm in ("B", "C")
    wants_skill = arm in ("C", "D")

    if kind == "fold":
        if not domain:
            raise LaunchError("fold needs a domain")
        try:
            page = check_write(vault, f"Knowledge/{domain}/probe.md", "fold")
        except GuardError as e:
            raise LaunchError(f"bad domain {domain!r}: {e}") from None
        domain = page.parent.name
        _rule_safe(posix_rule_path(vault), "vault path")
    if recall and not (recall_repo and recall_tag):
        raise LaunchError(f"{config} needs recall_repo and recall_tag (the recall-only plugin)")
    if not recall and (recall_repo or recall_tag):
        raise LaunchError(f"{config} gets no recall plugin")
    if wants_skill and not skill_md:
        raise LaunchError(f"{config} needs skill_md (the domain skill)")
    if not wants_skill and skill_md:
        raise LaunchError(f"{config} gets no domain skill; pass skill_name to have the probe refuse it")
    if kind != "fold" and domain:
        raise LaunchError("only fold takes a domain")

    if recall:
        recall_python = recall_python or find_python313(environ)
        if not Path(recall_python).is_file():
            raise LaunchError(f"recall Python not found: {recall_python}")
        recall_python = Path(recall_python).as_posix()
    else:
        recall_python = None
    run = _new_run(run, vault)
    gen = _session_env(vault, recall, index_dir)
    env = _child_env(environ, gen)
    plugin_dirs = []
    recall_name = recall_commit = skill_sha = None
    if recall:
        tar_bytes, recall_commit = _git_archive(recall_repo, recall_tag)
        plugin_dirs.append(_extract_recall_plugin(tar_bytes, run, recall_python))
        manifest = run / "plugin" / ".claude-plugin" / "plugin.json"
        if manifest.is_file():
            recall_name = json.loads(manifest.read_text(encoding="utf-8")).get("name")
    if wants_skill:
        sdir, skill_name, skill_sha = _build_skill_plugin(skill_md, run)
        plugin_dirs.append(sdir)

    if kind == "fold":
        settings = fold_settings(vault, domain, gen, environ)
        env[NO_AUTO_MEMORY] = "1"
        tools, cwd = FOLD_TOOLS, vault
    elif kind == "folder-note":
        settings = {"env": {**gen, NO_AUTO_MEMORY: "1"}, "autoMemoryEnabled": False,
                    "permissions": _permissions(FOLDER_NOTE_TOOLS)}
        env[NO_AUTO_MEMORY] = "1"
        tools = FOLDER_NOTE_TOOLS
        cwd = run / "work"
        cwd.mkdir(exist_ok=False)
    elif kind == "extract":
        settings = {"env": gen, "permissions": _permissions(EXTRACT_TOOLS)}
        tools, cwd = EXTRACT_TOOLS, vault
    else:
        settings = {"env": gen, "permissions": _permissions(ARM_TOOLS)}
        tools = ARM_TOOLS
        cwd = run / "work"
        cwd.mkdir(exist_ok=False)

    settings_path = _create(run, f"{config}-settings.json", _json(settings))
    mcp_path = _create(run, "empty-mcp.json", _json({"mcpServers": {}}))
    model = model or MODELS[kind]
    prefix = [claude] if isinstance(claude, str) else list(claude)
    argv = prefix + ["-p", "--restricted", "--permission-mode", "dontAsk", "--model", model,
                     "--settings", str(settings_path), "--strict-mcp-config",
                     "--mcp-config", str(mcp_path), "--tools", ",".join(tools), "--no-session-persistence"]
    if kind in ("fold", "extract", "folder-note"):
        argv.append("--disable-slash-commands")
    for d in plugin_dirs:
        argv += ["--plugin-dir", str(d)]
    config_hash = _config_hash(config, argv, settings, run, recall_commit, skill_sha, recall_python)
    if probe:
        argv += ["--output-format", "stream-json", "--verbose"]
    argv += extra
    check_argv(argv)
    expected = {
        "tools": sorted(tools),
        "model": model,
        "plugin_dirs": [str(d) for d in plugin_dirs],
        "plugin_names": [n for n in (recall_name, SKILL_PLUGIN_NAME if wants_skill else None) if n],
        "hooks": recall,
        "skill": f"{SKILL_PLUGIN_NAME}:{skill_name}" if wants_skill else None,
        "skill_name": skill_name,
        "memory_allowed": kind not in ("fold", "folder-note"),
    }
    return Launch(config, argv, cwd, env, settings, run, probe, expected, config_hash, prefix)


def _config_hash(config, argv, settings, run: Path, recall_commit, skill_sha, recall_python=None) -> str:
    """What a probe vouches for: the launcher-owned argv and the settings, with the run folder written as
    <run>, plus the recall commit and the skill's sha256. Probe flags and caller extras are not in it."""
    here = str(run)
    esc = json.dumps(here)[1:-1]
    doc = {"config": config, "argv": [a.replace(here, "<run>") for a in argv],
           "settings": json.loads(json.dumps(settings).replace(esc, "<run>")),
           "recall_commit": recall_commit, "skill_sha256": skill_sha, "recall_python": recall_python}
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode("utf-8")).hexdigest()


def _resolve_exe(argv: list, env: dict) -> list:
    exe = argv[0]
    if Path(exe).name != exe:
        return argv
    found = program_search.find_program(exe, env.get("PATH") or "")
    if not found:
        raise LaunchError(f"{exe} not found on PATH")
    return [found, *argv[1:]]


def cli_version(launch: Launch) -> str:
    """The installed Claude Code's version (`claude --version`), as the probe gate compares it."""
    done = subprocess.run(_resolve_exe([*launch.exe, "--version"], launch.env), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", env=launch.env, timeout=120)
    m = re.search(r"\d+\.\d+\.\d+", done.stdout or "")
    if done.returncode != 0 or not m:
        raise LaunchError(f"cannot read the Claude Code version: {(done.stderr or done.stdout).strip()[:200]}")
    return m.group(0)


def _require_probe(launch: Launch, probe_record) -> dict:
    """A run whose probe differs from its spec does not start."""
    if probe_record is None:
        raise LaunchError("no probe record: run the probe for this configuration first")
    path = Path(probe_record)
    if not path.is_file():
        raise LaunchError(f"probe record not found: {path}")
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise LaunchError(f"probe record is not JSON: {path}") from None
    if rec.get("config_hash") != launch.config_hash:
        raise LaunchError("probe record is for other settings (config hash differs); probe this configuration")
    if rec.get("problems") or rec.get("exit_code") != 0:
        raise LaunchError(f"probe did not pass: {rec.get('problems') or rec.get('exit_code')}")
    return rec


def run(launch: Launch, prompt: str, probe_record=None, timeout=None) -> subprocess.CompletedProcess:
    """Start the session with the prompt on stdin; return the finished process (stdout captured).

    probe_record is the probe.json of a passing probe of the same configuration hash."""
    _refuse_credentials(os.environ)
    _refuse_credentials(launch.env)
    if launch.probe:
        raise LaunchError("this is a probe launch: use probe(), not run()")
    rec = _require_probe(launch, probe_record)
    now = cli_version(launch)
    if rec.get("cli_version") != now:
        raise LaunchError(f"Claude Code version changed since the probe ({rec.get('cli_version')} -> {now}): "
                          "probe again")
    return _start(launch, prompt, timeout)


def _start(launch: Launch, prompt: str, timeout) -> subprocess.CompletedProcess:
    _refuse_credentials(os.environ)
    _refuse_credentials(launch.env)
    check_argv(launch.argv)
    return subprocess.run(_resolve_exe(launch.argv, launch.env), input=prompt, text=True,
                          encoding="utf-8", errors="replace", capture_output=True,
                          cwd=str(launch.cwd), env=launch.env, timeout=timeout)


# --- the probe ----------------------------------------------------------------------

def parse_stream_json(text: str) -> list:
    events = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            events.append(ev)
    return events


def project_slug(path: Path) -> str:
    """Claude Code's per-project folder name: every character but letters and digits becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def read_markers(cfg: Path, cwd: Path) -> tuple:
    """(first heading of <config>/CLAUDE.md, first entry of the cwd project's MEMORY.md), or None each."""
    heading = marker = None
    md = cfg / "CLAUDE.md"
    if md.is_file():
        for line in md.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("#"):
                heading = line.lstrip("#").strip() or None
                break
    mem = cfg / "projects" / project_slug(cwd) / "memory" / "MEMORY.md"
    if mem.is_file():
        for line in mem.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.match(r"^[-*]\s*\[([^\]]+)\]", line)
            marker = m.group(1) if m else line.lstrip("#-* ").strip() or None
            break
    return heading, marker


def _same_path(a, b) -> bool:
    return _fold_key(Path(a).resolve()) == _fold_key(Path(b).resolve())


# Plugins compiled into the Claude Code binary that a person has reviewed, keyed by the CLI version
# whose real probe first loaded them (extract and fold on 2.1.337). The binary holds more (one
# runs a side agent in the session), and which load depends on the entrypoint. A builtin passes the
# probe on any version when its name is in the union of these lists; any other name fails it until a
# person reads what it does and adds it under the version that loaded it. 2.1.340 and 2.1.341 loaded
# the same five names in the sealed launch.
BUILTIN_PLUGINS = {
    "2.1.337": frozenset({
        "cc-plugin-agents-md", "cc-plugin-telemetry", "cc-plugin-privacy",
        "cc-plugin-plugin-authoring", "cc-plugin-verbs",
    }),
}


def reviewed_builtins() -> frozenset:
    """Every builtin name a person has reviewed, whichever version it was reviewed on."""
    return frozenset().union(*BUILTIN_PLUGINS.values())


def _is_builtin(p) -> bool:
    """The shape init gives a compiled-in plugin: path "builtin", source "<name>@builtin". It loads
    no folder; whether it is allowed is reviewed_builtins()' call."""
    return (isinstance(p, dict) and p.get("path") == "builtin" and isinstance(p.get("name"), str)
            and p.get("source") == f"{p['name']}@builtin")


def cwd_headings(cwd: Path) -> dict:
    """First heading of AGENTS.md and CLAUDE.md in the session's folder (the vault for fold and
    extract), each when present: if the probe's answer repeats one, that file was loaded."""
    out = {}
    for name in ("AGENTS.md", "CLAUDE.md"):
        f = Path(cwd) / name
        if f.is_file():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("#") and line.lstrip("#").strip():
                    out[name] = line.lstrip("#").strip()
                    break
    return out


def check_probe(launch: Launch, events: list, *, markers, claude_md_heading, memory_marker,
                cwd_headings=None, isolated=False) -> dict:
    """Compare a probe's stream-json events with the configuration; return the record kept with the run."""
    exp = launch.expected
    problems = []
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), None)
    result = next((e for e in reversed(events) if e.get("type") == "result"), {}) or {}
    answer = str(result.get("result") or "")
    rec = {"config": launch.config, "init": None, "markers": sorted(set(markers)),
           "permission_denials": result.get("permission_denials"), "answer": answer}
    if init is None:
        problems.append("no init event in the probe output")
        init = {}
    else:
        rec["init"] = {k: init.get(k) for k in ("tools", "mcp_servers", "slash_commands", "skills",
                                                "plugins", "permissionMode", "apiKeySource", "model",
                                                "claude_code_version")}
    tools = sorted(init.get("tools") or [])
    if init and tools != exp["tools"]:
        problems.append(f"tools: got {tools}, want {exp['tools']}")
    if init.get("mcp_servers"):
        problems.append(f"mcp servers present: {init.get('mcp_servers')}")
    if init and init.get("permissionMode") != "dontAsk":
        problems.append(f"permissionMode: got {init.get('permissionMode')!r}, want 'dontAsk'")
    if init and init.get("apiKeySource") != "none":
        problems.append(f"apiKeySource: got {init.get('apiKeySource')!r}, want 'none' (subscription)")
    if init and exp["model"].casefold() not in str(init.get("model") or "").casefold():
        problems.append(f"model: got {init.get('model')!r}, want {exp['model']!r}")

    seen = list(init.get("plugins") or [])
    matched, builtin = set(), []
    version = init.get("claude_code_version")
    allowed = reviewed_builtins()
    for p in seen:
        name, path = (p.get("name"), p.get("path")) if isinstance(p, dict) else (str(p), None)
        if _is_builtin(p):
            builtin.append(name)
            if name not in allowed:
                problems.append(f"unexpected builtin plugin {name} on Claude Code {version}")
            continue
        hit = None
        for i, d in enumerate(exp["plugin_dirs"]):
            if path and _same_path(path, d):
                hit = i
            elif not path and i < len(exp["plugin_names"]) and name == exp["plugin_names"][i]:
                hit = i
        if hit is None:
            problems.append(f"unexpected plugin: {name} ({path})")
        else:
            matched.add(hit)
    if init and len(matched) != len(exp["plugin_dirs"]):
        problems.append(f"plugins missing: want {exp['plugin_dirs']}, got {seen}")
    rec["builtin_plugins"] = sorted(builtin)

    entries = [str(x.get("name") if isinstance(x, dict) else x)
               for x in (init.get("slash_commands") or []) + (init.get("skills") or [])]
    for e in entries:
        if ":" in e and not e.startswith(SKILL_PLUGIN_NAME + ":"):
            problems.append(f"slash command from another plugin: {e}")
    name = exp.get("skill_name")
    if name:
        own = f"{SKILL_PLUGIN_NAME}:{name}"
        for e in entries:
            if e != own and (e == name or e.endswith(":" + name)):
                problems.append(f"domain skill {name} visible outside the run plugin: {e}")
    if exp["skill"] and init and exp["skill"] not in entries:
        problems.append(f"domain skill missing: {exp['skill']}")

    if exp["hooks"] and not markers:
        problems.append("no hook markers: the recall plugin's hooks did not fire")
    elif exp["hooks"] and "UserPromptSubmit" not in markers:
        problems.append("no UserPromptSubmit hook marker: the run plugin carries no recall hook")
    stray = sorted(set(markers) - {"UserPromptSubmit"})
    if exp["hooks"] and stray:
        problems.append(f"unexpected hook markers {stray}: the run plugin should carry only the recall hook")
    if not exp["hooks"] and markers:
        problems.append(f"hook markers in a run without recall: {sorted(set(markers))}")

    low = answer.casefold()
    rec["markers_read"] = not isolated
    if isolated:  # nothing was read to compare with: recorded as unknown, not as absent
        rec["claude_md_loaded"] = rec["memory_loaded"] = None
    else:
        rec["claude_md_loaded"] = bool(claude_md_heading) and claude_md_heading.casefold() in low
        rec["memory_loaded"] = bool(memory_marker) and memory_marker.casefold() in low
    if rec["memory_loaded"] and not exp["memory_allowed"]:
        problems.append(f"auto memory loaded in the {launch.config} session")
    rec["cwd_instructions_loaded"] = [n for n, h in sorted((cwd_headings or {}).items())
                                      if h and h.casefold() in low]
    for n in rec["cwd_instructions_loaded"]:
        problems.append(f"{n} in the session's folder was loaded")
    rec["problems"] = problems
    return rec


def compare_arms(records: list) -> list:
    """A user CLAUDE.md or auto memory may load only if it loads in every arm alike."""
    problems = []
    for key in ("claude_md_loaded", "memory_loaded"):
        values = {r["config"]: r.get(key) for r in records}
        if len(set(values.values())) > 1:
            problems.append(f"{key} differs between arms: {values}")
    return problems


def probe(launch: Launch, timeout=600, isolated=False) -> dict:
    """Run the probe prompt, check it, and keep the output and the record in the run folder.

    Isolated (the argument, or MERIDIAN_MEM_ISOLATED=1 in the process env): nothing under the user's config folder
    is opened, so the first heading of its CLAUDE.md and the first entry of the cwd project's MEMORY.md are not
    read and the answer is not compared with them. Every other check still runs: the tools, the plugins and their
    absence, the hook markers, the model and the sign-in source, so a session that starts with a user's
    configuration in it is still caught by what it does load, not by what it says it read."""
    isolated = isolated or is_isolated()
    if not launch.probe:
        raise LaunchError("prepare the launch with probe=True")
    version = cli_version(launch)
    done = _start(launch, PROBE_PROMPT, timeout)
    _create(launch.run, "probe-stream.jsonl", done.stdout.encode("utf-8"))
    marks_file = launch.run / "hook-markers.txt"
    markers = marks_file.read_text(encoding="utf-8").split() if marks_file.is_file() else []
    heading, marker = (None, None) if isolated else read_markers(config_dir(launch.env), launch.cwd)
    rec = check_probe(launch, parse_stream_json(done.stdout), markers=markers,
                      claude_md_heading=heading, memory_marker=marker,
                      cwd_headings=cwd_headings(launch.cwd), isolated=isolated)
    rec["exit_code"] = done.returncode
    rec["config_hash"] = launch.config_hash
    rec["cli_version"] = version
    seen = (rec.get("init") or {}).get("claude_code_version")
    if seen and seen != version:
        rec["problems"].append(f"claude_code_version {seen} in init, {version} from --version")
    if done.returncode != 0:
        rec["problems"].append(f"claude exited {done.returncode}: {done.stderr.strip()[:500]}")
    _create(launch.run, "probe.json", _json(rec))
    return rec


# --- CLI ------------------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts.ingest.launch", description="The confined launcher for ingest sessions.")
    ap.add_argument("config", choices=CONFIGS)
    ap.add_argument("--vault", required=True)
    ap.add_argument("--run", required=True, help="a new folder outside the vault")
    ap.add_argument("--domain")
    ap.add_argument("--model")
    ap.add_argument("--recall-repo")
    ap.add_argument("--recall-tag")
    ap.add_argument("--skill-md")
    ap.add_argument("--skill-name")
    ap.add_argument("--index-dir")
    ap.add_argument("--probe", action="store_true", help="run the probe and print its record")
    ap.add_argument("--dry-run", action="store_true", help="build the run folder and print the command")
    ap.add_argument("--probe-record", help="probe.json of a passing probe of this configuration")
    ap.add_argument("extra", nargs=argparse.REMAINDER, help="after --: allowed extra flags")
    a = ap.parse_args(argv)
    program_search.pin_program_search(a.vault)
    extra = a.extra[1:] if a.extra[:1] == ["--"] else a.extra
    try:
        launch = prepare(a.config, vault=a.vault, run=a.run, domain=a.domain, model=a.model,
                         recall_repo=a.recall_repo, recall_tag=a.recall_tag, skill_md=a.skill_md,
                         skill_name=a.skill_name, index_dir=a.index_dir, probe=a.probe, extra_args=extra)
        if a.dry_run:
            print(json.dumps({"argv": launch.argv, "cwd": str(launch.cwd), "run": str(launch.run)}, indent=2))
            return 0
        if a.probe:
            rec = probe(launch)
            print(json.dumps(rec, indent=2))
            return 1 if rec["problems"] else 0
        done = run(launch, sys.stdin.read(), probe_record=a.probe_record)
    except LaunchError as e:
        print(f"launch: refused: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
