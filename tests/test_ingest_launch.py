"""scripts/ingest/launch.py: the confined launcher for extract, fold and test sessions.

Unit tests of the command, settings and run folder the launcher builds, plus the probe check
on recorded stream-json fixtures. No model, no network: the real denial check is
tests/test_ingest_launch_model.py.
"""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from scripts.ingest import launch as L

ENV = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "Knowledge" / "Color Grading").mkdir(parents=True)
    (v / "Sources" / "Library").mkdir(parents=True)
    return v


@pytest.fixture
def plugin_repo(tmp_path):
    """A tiny plugin repo with a tag: hooks, skills, commands, agents and an MCP file."""
    repo = tmp_path / "plugin-repo"
    files = {
        ".claude-plugin/plugin.json": json.dumps({"name": "second-brain", "version": "9.9.9",
                                                  "mcpServers": {"vault": {"command": "x"}}}),
        ".mcp.json": json.dumps({"mcpServers": {"vault": {"command": "x"}}}),
        # Like the pinned tag: no UserPromptSubmit hook of its own; recall is the launcher's to add.
        "hooks/hooks.json": json.dumps({"hooks": {
            "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "x"}]}],
            "PostToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "y"}]}],
            "PostCompact": [{"matcher": "", "hooks": [{"type": "command", "command": "bg-agent.sh"}]}],
        }}),
        # Stands in for the recall hook: prints the vault it would read.
        "hooks/obsidian-recall.py": ("import json, os\nprint(json.dumps({k: os.environ.get(k) for k in "
                                     "('OBSIDIAN_VAULT_PATH', 'MERIDIAN_MEM_VAULT_PATH', "
                                     "'OBSIDIAN_RECALL_ENABLED')}))\n"),
        "skills/meridian/SKILL.md": "---\nname: meridian\n---\nbody\n",
        "commands/save.md": "---\ndescription: save\n---\n",
        "agents/helper.md": "agent\n",
        "scripts/x.py": "x = 1\n",
    }
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "fixture"], check=True)
    subprocess.run(git + ["tag", "v-test"], check=True)
    # A change after the tag must not reach the run copy.
    (repo / "scripts" / "late.py").write_text("late\n", encoding="utf-8")
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "after tag"], check=True)
    return repo


@pytest.fixture
def skill_md(tmp_path):
    p = tmp_path / "published" / "color-grading" / "SKILL.md"
    p.parent.mkdir(parents=True)
    p.write_text("---\nname: color-grading\ndescription: Colour grading notes\n---\n- Hub\n",
                 encoding="utf-8")
    return p


def _fold(vault, tmp_path, **kw):
    kw.setdefault("environ", dict(ENV))
    return L.prepare("fold", vault=vault, run=tmp_path / "runs" / "r1", domain="Color Grading", **kw)


def _arm(arm, vault, tmp_path, plugin_repo=None, skill_md=None, **kw):
    kw.setdefault("environ", dict(ENV))
    if plugin_repo:
        kw.setdefault("recall_python", sys.executable)
    return L.prepare(f"arm-{arm}", vault=vault, run=tmp_path / "runs" / f"arm-{arm}",
                     recall_repo=plugin_repo, recall_tag="v-test" if plugin_repo else None,
                     skill_md=skill_md, **kw)


def _flag(argv, name):
    return argv[argv.index(name) + 1]


# --- refusals --------------------------------------------------------------

def test_refuses_while_anthropic_api_key_is_set(vault, tmp_path):
    env = dict(ENV, ANTHROPIC_API_KEY="sk-test")
    with pytest.raises(L.LaunchError, match="ANTHROPIC_API_KEY"):
        _fold(vault, tmp_path, environ=env)
    assert not (tmp_path / "runs" / "r1").exists()


def test_refuses_an_empty_anthropic_api_key_too(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="ANTHROPIC_API_KEY"):
        _fold(vault, tmp_path, environ=dict(ENV, ANTHROPIC_API_KEY=""))


def test_run_refuses_if_the_key_appears_after_prepare(vault, tmp_path, monkeypatch):
    launch = _fold(vault, tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    with pytest.raises(L.LaunchError, match="ANTHROPIC_API_KEY"):
        L.run(launch, "hello")


@pytest.mark.parametrize("bad", [
    ["--permission-mode", "bypassPermissions"],
    ["--permission-mode=bypassPermissions"],
    ["--dangerously-skip-permissions"],
    ["--allow-dangerously-skip-permissions"],
    ["--bare"],
    ["--add-dir", "C:/elsewhere"],
    ["--settings", '{"permissions":{"defaultMode":"bypassPermissions"}}'],
])
def test_refuses_argv_with_bypass_or_escape_flags(vault, tmp_path, bad):
    with pytest.raises(L.LaunchError):
        _fold(vault, tmp_path, extra_args=bad)


@pytest.mark.parametrize("bad", ["bypassPermissions", "--dangerously-skip-permissions"])
def test_check_argv_refuses_directly(bad):
    with pytest.raises(L.LaunchError):
        L.check_argv(["claude", "-p", bad])


def test_check_argv_allows_the_built_fold_command(vault, tmp_path):
    launch = _fold(vault, tmp_path)
    L.check_argv(launch.argv)  # no raise


def test_extra_args_may_not_repeat_a_fixed_flag(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="--tools"):
        _fold(vault, tmp_path, extra_args=["--tools", "Bash"])
    with pytest.raises(L.LaunchError, match="--permission-mode"):
        _fold(vault, tmp_path, extra_args=["--permission-mode", "acceptEdits"])


def test_unknown_configuration_refused(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="configuration"):
        L.prepare("shell", vault=vault, run=tmp_path / "r", environ=dict(ENV))


# --- fold mode ---------------------------------------------------------

def test_fold_command_is_confined(vault, tmp_path):
    launch = _fold(vault, tmp_path)
    argv = launch.argv
    run = (tmp_path / "runs" / "r1").resolve()
    assert argv[0] == "claude" and "-p" in argv
    assert "--restricted" in argv
    assert _flag(argv, "--permission-mode") == "dontAsk"
    assert _flag(argv, "--model") == "opus"
    assert Path(_flag(argv, "--settings")) == run / "fold-settings.json"
    assert "--strict-mcp-config" in argv
    mcp = Path(_flag(argv, "--mcp-config"))
    assert json.loads(mcp.read_text(encoding="utf-8")) == {"mcpServers": {}}
    assert _flag(argv, "--tools") == "Read,Write,Edit,Glob,Grep"
    assert "--disable-slash-commands" in argv
    for never in ("--add-dir", "--plugin-dir", "--bare", "--dangerously-skip-permissions"):
        assert never not in argv
    assert launch.cwd == vault.resolve()


def test_fold_settings_are_confined(vault, tmp_path):
    launch = _fold(vault, tmp_path)
    on_disk = json.loads((tmp_path / "runs" / "r1" / "fold-settings.json").read_text(encoding="utf-8"))
    assert on_disk == launch.settings
    V = L.posix_rule_path(vault.resolve())
    perms = on_disk["permissions"]
    assert perms["defaultMode"] == "dontAsk"
    assert perms["disableBypassPermissionsMode"] == "disable"
    assert perms["blockWritesOutsideWorkingDirectories"] is True
    assert perms["blockFileToolReadsOutsideWorkingDirectories"] is True
    assert perms["allow"] == ["Read", "Glob", "Grep", f"Edit(/{V}/Knowledge/Color Grading/*.md)"]
    for d in (".git/**", ".claude/**", ".claude-runs/**", "Sources/**", "log.md", "_system/**"):
        assert f"Edit(/{V}/{d})" in perms["deny"]
    assert "Edit(~/.claude/**)" in perms["deny"]
    # Every path rule is absolute (//), never anchored at the settings file's folder.
    for rule in perms["allow"][3:] + perms["deny"]:
        assert rule.startswith("Edit(//") or rule == "Edit(~/.claude/**)"


def test_fold_turns_auto_memory_off(vault, tmp_path):
    """Auto memory is exempt from the write block and from dontAsk, so it is switched off."""
    launch = _fold(vault, tmp_path)
    assert launch.settings["autoMemoryEnabled"] is False
    assert launch.settings["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert launch.env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_fold_denies_a_moved_config_dir(vault, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    launch = _fold(vault, tmp_path, environ=dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)))
    assert f"Edit(/{L.posix_rule_path(cfg.resolve())}/**)" in launch.settings["permissions"]["deny"]


def test_posix_rule_path_windows_form():
    assert L.posix_rule_path(Path("C:/Example")) == "/c/Example"
    assert L.posix_rule_path(Path("D:/Users/x y/Vault")) == "/d/Users/x y/Vault"


@pytest.mark.parametrize("domain", ["Skills", "skills", "../Projects", "a/b", "Color*", "", "Bad_Name",
                                    "Colour.Grading"])
def test_fold_refuses_a_bad_domain(vault, tmp_path, domain):
    with pytest.raises(L.LaunchError):
        L.prepare("fold", vault=vault, run=tmp_path / "runs" / "rd", domain=domain, environ=dict(ENV))


def test_fold_needs_a_domain(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="domain"):
        L.prepare("fold", vault=vault, run=tmp_path / "r", environ=dict(ENV))


def test_vault_path_with_a_glob_character_refused(tmp_path):
    v = tmp_path / "va[1]"
    (v / "Knowledge" / "Color Grading").mkdir(parents=True)
    with pytest.raises(L.LaunchError, match="rule"):
        L.prepare("fold", vault=v, run=tmp_path / "r", domain="Color Grading", environ=dict(ENV))


# --- the run folder (guard.py's contract) -------------------------------------

def test_run_folder_must_be_new(vault, tmp_path):
    (tmp_path / "runs" / "r1").mkdir(parents=True)
    with pytest.raises(L.LaunchError, match="exists"):
        _fold(vault, tmp_path)


def test_run_folder_may_not_be_inside_the_vault(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="vault"):
        L.prepare("fold", vault=vault, run=vault / ".claude-runs" / "r1", domain="Color Grading",
                  environ=dict(ENV))


def test_run_folder_through_a_junction_refused(vault, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "linked"
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                              capture_output=True, text=True)
        if made.returncode != 0:
            pytest.skip("cannot create a junction here")
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(L.LaunchError, match="link"):
        L.prepare("fold", vault=vault, run=link / "r1", domain="Color Grading", environ=dict(ENV))
    assert not (outside / "r1").exists()


def test_run_files_are_created_exclusively(vault, tmp_path):
    launch = _fold(vault, tmp_path)
    with pytest.raises(FileExistsError):
        L._create(launch.run, "fold-settings.json", b"{}")


# --- env -------------------------------------------------------------

def test_env_sets_both_names_and_scrubs_inherited_ones(vault, tmp_path):
    inherited = dict(ENV, OBSIDIAN_VAULT_PATH="C:/synthetic-live", CEREBRO_EPISODE_SLOTS="9",
                     MERIDIAN_MEM_PROTECTED_VAULTS="C:/synthetic-live", BRAIN_CAPTURE_HOME="C:/x")
    idx = tmp_path / "index"
    launch = _fold(vault, tmp_path, environ=inherited, index_dir=idx)
    gen = launch.settings["env"]
    for old, new in L.ENV_NAMES.items():
        assert old in gen and new in gen and gen[old] == gen[new]
    assert gen["OBSIDIAN_VAULT_PATH"] == str(vault.resolve())
    assert gen["OBSIDIAN_RECALL_ENABLED"] == "0"
    assert gen["CEREBRO_INDEX_DIR"] == str(idx.resolve())
    assert gen["BRAIN_CAPTURE_CHILD"] == "1"
    assert launch.env["OBSIDIAN_VAULT_PATH"] == str(vault.resolve())
    for k in ("CEREBRO_EPISODE_SLOTS", "MERIDIAN_MEM_PROTECTED_VAULTS", "BRAIN_CAPTURE_HOME"):
        assert k not in launch.env
    assert launch.env["PATH"] == ENV["PATH"]


def test_env_names_new_side_is_meridian_mem():
    assert all(new.startswith("MERIDIAN_MEM_") for new in L.ENV_NAMES.values())
    assert len(set(L.ENV_NAMES.values())) == len(L.ENV_NAMES)


# --- extract and the test arms ----------------------------------------

def test_extract_is_read_only_sonnet(vault, tmp_path):
    launch = L.prepare("extract", vault=vault, run=tmp_path / "re", environ=dict(ENV))
    argv = launch.argv
    assert _flag(argv, "--model") == "sonnet"
    assert _flag(argv, "--tools") == "Read,Glob,Grep"
    assert _flag(argv, "--permission-mode") == "dontAsk"
    assert "--restricted" in argv and "--strict-mcp-config" in argv
    assert "--plugin-dir" not in argv
    assert launch.cwd == vault.resolve()
    perms = launch.settings["permissions"]
    assert perms["allow"] == ["Read", "Glob", "Grep"]
    assert perms["disableBypassPermissionsMode"] == "disable"


# --- folder-note: sonnet, no tool at all, no recall, no skill --------------

def test_folder_note_grants_no_tool_and_uses_sonnet(vault, tmp_path):
    launch = L.prepare("folder-note", vault=vault, run=tmp_path / "fn", environ=dict(ENV))
    argv = launch.argv
    assert _flag(argv, "--model") == "sonnet"
    assert _flag(argv, "--tools") == ""
    assert _flag(argv, "--permission-mode") == "dontAsk"
    for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
        assert flag in argv, flag
    assert "--plugin-dir" not in argv
    perms = launch.settings["permissions"]
    assert perms["allow"] == [] and perms["disableBypassPermissionsMode"] == "disable"
    assert launch.settings["env"]["OBSIDIAN_RECALL_ENABLED"] == "0"
    assert launch.settings["env"]["MERIDIAN_MEM_RECALL_ENABLED"] == "0"
    assert launch.settings["autoMemoryEnabled"] is False
    assert launch.env[L.NO_AUTO_MEMORY] == "1"
    # an empty folder in the run, never the vault: no instruction file of the vault can load
    assert launch.cwd == (tmp_path / "fn" / "work").resolve()
    assert list(launch.cwd.iterdir()) == []
    assert launch.expected["tools"] == [] and launch.expected["skill"] is None
    assert launch.expected["hooks"] is False and launch.expected["plugin_dirs"] == []
    assert launch.expected["memory_allowed"] is False
    L.check_argv(argv)


@pytest.mark.parametrize("kw", [{"domain": "Color Grading"}, {"recall_repo": "x", "recall_tag": "v-test"}])
def test_folder_note_takes_no_domain_and_no_recall(vault, tmp_path, kw):
    with pytest.raises(L.LaunchError):
        L.prepare("folder-note", vault=vault, run=tmp_path / "fn", environ=dict(ENV), **kw)


def test_folder_note_takes_no_skill(vault, tmp_path, skill_md):
    with pytest.raises(L.LaunchError, match="skill"):
        L.prepare("folder-note", vault=vault, run=tmp_path / "fn", environ=dict(ENV), skill_md=skill_md)


def test_folder_note_refuses_anthropic_api_key(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="subscription"):
        L.prepare("folder-note", vault=vault, run=tmp_path / "fn", environ=dict(ENV, ANTHROPIC_API_KEY="x"))


def test_folder_note_probe_passes_on_an_init_with_no_tool(vault, tmp_path):
    launch = L.prepare("folder-note", vault=vault, run=tmp_path / "fn", environ=dict(ENV), probe=True)
    ok = L.check_probe(launch, _events(tools=[], model="claude-sonnet-5-5"), markers=[],
                       claude_md_heading=None, memory_marker=None)
    assert ok["problems"] == []
    bad = L.check_probe(launch, _events(tools=["Read"], model="claude-sonnet-5-5"), markers=[],
                        claude_md_heading=None, memory_marker=None)
    assert any("tools" in p for p in bad["problems"])


def test_folder_note_leaves_the_other_configurations_as_they_were(vault, tmp_path):
    """The new row adds a configuration; extract, fold and the arms keep their tools, models and folders."""
    assert L.CONFIGS[:6] == ("extract", "fold", "arm-A", "arm-B", "arm-C", "arm-D")
    assert L.CONFIGS[6:] == ("folder-note",)
    assert L.EXTRACT_TOOLS == ("Read", "Glob", "Grep")
    assert L.FOLD_TOOLS == ("Read", "Write", "Edit", "Glob", "Grep")
    assert L.ARM_TOOLS == ("Read", "Glob", "Grep", "Skill")
    assert {k: L.MODELS[k] for k in ("extract", "fold", "arm")} == {"extract": "sonnet", "fold": "opus", "arm": "opus"}
    ex = L.prepare("extract", vault=vault, run=tmp_path / "ex", environ=dict(ENV))
    assert _flag(ex.argv, "--tools") == "Read,Glob,Grep" and ex.cwd == vault.resolve()
    assert "autoMemoryEnabled" not in ex.settings
    arm = L.prepare("arm-A", vault=vault, run=tmp_path / "aa", environ=dict(ENV))
    assert "--disable-slash-commands" not in arm.argv
    assert _flag(arm.argv, "--tools") == "Read,Glob,Grep,Skill"


def test_arm_a_has_no_plugins_and_recall_off(vault, tmp_path):
    launch = _arm("A", vault, tmp_path)
    assert "--plugin-dir" not in launch.argv
    assert launch.settings["env"]["OBSIDIAN_RECALL_ENABLED"] == "0"
    assert launch.cwd == (tmp_path / "runs" / "arm-A" / "work").resolve()
    assert list(launch.cwd.iterdir()) == []


def test_arm_b_gets_the_recall_only_plugin(vault, tmp_path, plugin_repo):
    launch = _arm("B", vault, tmp_path, plugin_repo)
    run = (tmp_path / "runs" / "arm-B").resolve()
    dirs = [launch.argv[i + 1] for i, a in enumerate(launch.argv) if a == "--plugin-dir"]
    assert [Path(d) for d in dirs] == [run / "plugin"]
    assert launch.settings["env"]["OBSIDIAN_RECALL_ENABLED"] == "1"
    plug = run / "plugin"
    for gone in ("skills", "commands", "agents", ".mcp.json"):
        assert not (plug / gone).exists(), gone
    assert (plug / "hooks" / "obsidian-recall.py").is_file()
    assert not (plug / "scripts" / "late.py").exists()  # the tag, not the working tree
    manifest = json.loads((plug / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert "mcpServers" not in manifest and manifest["name"] == "second-brain"
    hooks = json.loads((plug / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    # Only the recall group and the marker; the tag's PostCompact, SessionStart and PostToolUse are gone.
    assert list(hooks) == ["UserPromptSubmit"]
    cmds = [h["command"] for g in hooks["UserPromptSubmit"] for h in g["hooks"]]
    assert len(cmds) == 2 and "obsidian-recall.py" in cmds[0] and "hook-marker.py" in cmds[1]
    assert "bg-agent.sh" not in (plug / "hooks" / "hooks.json").read_text(encoding="utf-8")


def _recall_hook(launch):
    hooks = json.loads((launch.run / "plugin" / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    found = [h for g in hooks.get("UserPromptSubmit", []) for h in g["hooks"]
             if "obsidian-recall.py" in h["command"]]
    assert len(found) == 1, hooks
    return found[0]


@pytest.mark.parametrize("arm", ["B", "C"])
def test_recall_arms_get_the_tags_recall_hook(vault, tmp_path, plugin_repo, skill_md, arm):
    launch = _arm(arm, vault, tmp_path, plugin_repo, skill_md if arm == "C" else None)
    hook = _recall_hook(launch)
    py = Path(sys.executable).as_posix()
    assert hook == {"type": "command", "timeout": 15,
                    "command": f'"{py}" "${{CLAUDE_PLUGIN_ROOT}}/hooks/obsidian-recall.py"'}
    groups = json.loads((launch.run / "plugin" / "hooks" / "hooks.json").read_text(
        encoding="utf-8"))["hooks"]["UserPromptSubmit"]
    assert any("hook-marker.py" in h["command"] for g in groups for h in g["hooks"])


def test_recall_hook_reads_the_arms_fixture_vault_never_the_live_one(vault, tmp_path, plugin_repo):
    """Run the hook command as Claude Code would, in the env the launcher built: it sees the fixture vault."""
    live = dict(ENV, OBSIDIAN_VAULT_PATH="C:\\synthetic-live", MERIDIAN_MEM_VAULT_PATH="C:\\synthetic-live",
                OBSIDIAN_RECALL_ENABLED="0")
    launch = _arm("B", vault, tmp_path, plugin_repo, environ=live)
    for env in (launch.env, launch.settings["env"]):
        assert env["OBSIDIAN_VAULT_PATH"] == env["MERIDIAN_MEM_VAULT_PATH"] == str(vault.resolve())
    root = (launch.run / "plugin").as_posix()
    cmd = shlex.split(_recall_hook(launch)["command"].replace("${CLAUDE_PLUGIN_ROOT}", root))
    out = subprocess.run(cmd, env=dict(launch.env, CLAUDE_PLUGIN_ROOT=root), capture_output=True,
                         text=True, input="{}", timeout=60)
    assert out.returncode == 0, out.stderr
    seen = json.loads(out.stdout)
    assert seen == {"OBSIDIAN_VAULT_PATH": str(vault.resolve()),
                    "MERIDIAN_MEM_VAULT_PATH": str(vault.resolve()), "OBSIDIAN_RECALL_ENABLED": "1"}
    assert "synthetic-live" not in out.stdout


@pytest.mark.parametrize("arm", ["A", "B", "C", "D"])
def test_arm_vault_inside_or_around_a_protected_vault_refused(tmp_path, plugin_repo, skill_md, arm):
    """A temp root stands in for the real vault; its Knowledge folder, and a folder holding it, are refused."""
    brain = tmp_path / "Brain"
    (brain / "Knowledge" / "Color Grading").mkdir(parents=True)
    repo = plugin_repo if arm in "BC" else None
    skill = skill_md if arm in "CD" else None
    parent = dict(ENV, BRAIN_PROTECTED_VAULTS=str(brain).upper())
    for bad in (brain / "Knowledge", brain / "Knowledge" / "Color Grading", brain, tmp_path):
        with pytest.raises(L.LaunchError, match="protected|live"):
            L.prepare(f"arm-{arm}", vault=bad, run=tmp_path.parent / f"rp-{tmp_path.name}-{arm}",
                      environ=parent, recall_repo=repo, recall_tag="v-test" if repo else None,
                      recall_python=sys.executable, skill_md=skill)
    # A sibling whose name merely starts with the protected one's is fine.
    sib = tmp_path / "Brainy"
    sib.mkdir()
    L.prepare(f"arm-{arm}", vault=sib, run=tmp_path / "ok" / arm, environ=parent, recall_repo=repo,
              recall_tag="v-test" if repo else None, recall_python=sys.executable, skill_md=skill)


def test_arm_vault_with_a_junction_inside_refused(tmp_path):
    vault = tmp_path / "fixture"
    (vault / "Knowledge").mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    link = vault / "Knowledge" / "linked"
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                              capture_output=True, text=True)
        if made.returncode != 0:
            pytest.skip("cannot create a junction here")
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(L.LaunchError, match="link"):
        L.prepare("arm-A", vault=vault, run=tmp_path / "r", environ=dict(ENV))
    assert not (tmp_path / "r").exists()


@pytest.mark.parametrize("arm", ["A", "B", "C", "D"])
def test_arms_refuse_a_protected_or_live_vault(vault, tmp_path, plugin_repo, skill_md, arm):
    repo = plugin_repo if arm in "BC" else None
    skill = skill_md if arm in "CD" else None
    for parent in (dict(ENV, BRAIN_PROTECTED_VAULTS=f"C:/x;{vault}"),
                   dict(ENV, MERIDIAN_MEM_PROTECTED_VAULTS=str(vault)),
                   dict(ENV, OBSIDIAN_VAULT_PATH=str(vault)),
                   dict(ENV, MERIDIAN_MEM_VAULT_PATH=str(vault).upper())):
        with pytest.raises(L.LaunchError, match="protected|live"):
            L.prepare(f"arm-{arm}", vault=vault, run=tmp_path / "rp" / arm, environ=parent,
                      recall_repo=repo, recall_tag="v-test" if repo else None, recall_python=sys.executable,
                      skill_md=skill)
        assert not (tmp_path / "rp" / arm).exists()


def test_protected_vaults_are_derived_from_the_env_only(tmp_path):
    """No vault is hard-coded; more cases in tests/test_protected_vaults.py."""
    assert L.protected_vaults({}) == []
    got = L.protected_vaults({"BRAIN_PROTECTED_VAULTS": str(tmp_path)})
    assert [L._fold_key(p) for p in got] == [L._fold_key(tmp_path)]


def _no_outside_sources(monkeypatch):
    """Stand-ins for the User-scope read and the known-folder profile: a test never reads the real ones."""
    monkeypatch.setattr(L, "_user_scope_env", lambda name: "")
    monkeypatch.setattr(L, "_known_profile", lambda: "")


def _holds(vaults, path) -> bool:
    return any(L._fold_key(p) == L._fold_key(str(path)) for p in vaults)


def test_protected_vaults_hold_no_hard_coded_path(monkeypatch, tmp_path):
    _no_outside_sources(monkeypatch)
    assert L.protected_vaults({"USERPROFILE": str(tmp_path / "empty profile")}) == []


def test_the_vault_a_profile_settings_names_is_protected(monkeypatch, tmp_path):
    _no_outside_sources(monkeypatch)
    vault = tmp_path / "settings vault"
    vault.mkdir()
    profile = tmp_path / "synthetic profile"
    (profile / ".claude").mkdir(parents=True)
    (profile / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"OBSIDIAN_VAULT_PATH": str(vault)}}), encoding="utf-8")
    assert _holds(L.protected_vaults({"MERIDIAN_MEM_EXTRA_PROFILES": str(profile)}), vault)
    assert _holds(L.protected_vaults({"USERPROFILE": str(profile)}), vault)


@pytest.mark.parametrize("name", ["OBSIDIAN_VAULT_PATH", "MERIDIAN_MEM_VAULT_PATH"])
def test_the_vault_the_user_scope_env_names_is_protected(monkeypatch, tmp_path, name):
    vault = tmp_path / "user scope vault"
    vault.mkdir()
    monkeypatch.setattr(L, "_user_scope_env", lambda n: str(vault) if n == name else "")
    monkeypatch.setattr(L, "_known_profile", lambda: "")
    assert _holds(L.protected_vaults({"USERPROFILE": str(tmp_path / "empty profile")}), vault)


def test_recall_tag_without_the_recall_hook_refused(vault, tmp_path, plugin_repo):
    git = ["git", "-C", str(plugin_repo), "-c", "user.name=t", "-c", "user.email=t@t",
           "-c", "commit.gpgsign=false"]
    subprocess.run(git + ["rm", "-q", "hooks/obsidian-recall.py"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "no recall"], check=True)
    subprocess.run(git + ["tag", "v-norecall"], check=True)
    with pytest.raises(L.LaunchError, match="obsidian-recall.py"):
        L.prepare("arm-B", vault=vault, run=tmp_path / "nr", environ=dict(ENV), recall_repo=plugin_repo,
                  recall_tag="v-norecall", recall_python=sys.executable)


def test_recall_python_must_exist(vault, tmp_path, plugin_repo):
    with pytest.raises(L.LaunchError, match="Python"):
        _arm("B", vault, tmp_path, plugin_repo, recall_python=str(tmp_path / "nope" / "python.exe"))


def test_recall_python_default_is_uvs_system_313(monkeypatch, tmp_path):
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="C:\\Py313\\python.exe\n", stderr="")
    monkeypatch.setattr(L.program_search, "find_program", lambda name, path=None: "C:/uv/uv.exe" if name == "uv" else None)
    monkeypatch.setattr(L.subprocess, "run", fake_run)
    assert L.find_python313({"PATH": ""}) == "C:/Py313/python.exe"
    assert calls == [["C:/uv/uv.exe", "python", "find", "--system", "3.13"]]
    monkeypatch.setattr(L.program_search, "find_program", lambda name, path=None: None)
    with pytest.raises(L.LaunchError, match="uv"):
        L.find_python313({"PATH": ""})


def test_config_hash_covers_the_recall_python(vault, tmp_path, plugin_repo):
    a = _arm("B", vault, tmp_path / "a", plugin_repo)
    other = tmp_path / "py" / "python.exe"
    other.parent.mkdir()
    other.write_bytes(b"")
    b = _arm("B", vault, tmp_path / "b", plugin_repo, recall_python=str(other))
    assert a.config_hash != b.config_hash


def test_arm_c_gets_recall_and_the_skill_plugin(vault, tmp_path, plugin_repo, skill_md):
    launch = _arm("C", vault, tmp_path, plugin_repo, skill_md)
    run = (tmp_path / "runs" / "arm-C").resolve()
    dirs = [Path(launch.argv[i + 1]) for i, a in enumerate(launch.argv) if a == "--plugin-dir"]
    assert dirs == [run / "plugin", run / "skill-plugin"]
    copied = run / "skill-plugin" / "skills" / "color-grading" / "SKILL.md"
    assert copied.read_bytes() == skill_md.read_bytes()
    assert (run / "skill-plugin" / ".claude-plugin" / "plugin.json").is_file()
    assert launch.settings["env"]["OBSIDIAN_RECALL_ENABLED"] == "1"


def test_arm_d_gets_only_the_skill_plugin(vault, tmp_path, skill_md):
    launch = _arm("D", vault, tmp_path, None, skill_md)
    run = (tmp_path / "runs" / "arm-D").resolve()
    dirs = [Path(launch.argv[i + 1]) for i, a in enumerate(launch.argv) if a == "--plugin-dir"]
    assert dirs == [run / "skill-plugin"]
    assert launch.settings["env"]["OBSIDIAN_RECALL_ENABLED"] == "0"


def test_arms_differ_only_in_recall_and_skill(vault, tmp_path, plugin_repo, skill_md):
    launches = {a: _arm(a, vault, tmp_path, plugin_repo if a in "BC" else None,
                        skill_md if a in "CD" else None) for a in "ABCD"}

    def shape(launch):
        argv = [a for a in launch.argv]
        out, skip = [], False
        for a in argv:
            if skip:
                skip = False
                continue
            if a in ("--plugin-dir", "--settings", "--mcp-config"):
                skip = True
                continue
            out.append(a)
        perms = launch.settings["permissions"]
        return out, perms
    base = shape(launches["A"])
    for a in "BCD":
        assert shape(launches[a]) == base, a
    assert {a: launches[a].settings["env"]["OBSIDIAN_RECALL_ENABLED"] for a in "ABCD"} == \
        {"A": "0", "B": "1", "C": "1", "D": "0"}


def test_arm_b_needs_a_recall_tag(vault, tmp_path):
    with pytest.raises(L.LaunchError, match="recall"):
        L.prepare("arm-B", vault=vault, run=tmp_path / "rb", environ=dict(ENV))


def test_arm_c_needs_a_skill(vault, tmp_path, plugin_repo):
    with pytest.raises(L.LaunchError, match="skill"):
        _arm("C", vault, tmp_path, plugin_repo, None)


def test_skill_with_a_bad_name_refused(vault, tmp_path):
    p = tmp_path / "s" / "SKILL.md"
    p.parent.mkdir()
    p.write_text("---\nname: ../evil\n---\n", encoding="utf-8")
    with pytest.raises(L.LaunchError, match="name"):
        _arm("D", vault, tmp_path, None, p)


def test_recall_tar_with_an_escaping_member_refused(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = b"x"
        info = tarfile.TarInfo("../escape.txt")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    run = tmp_path / "run"
    run.mkdir()
    with pytest.raises(L.LaunchError):
        L._extract_recall_plugin(buf.getvalue(), run, sys.executable)
    assert not (tmp_path / "escape.txt").exists()


# --- the probe ----------------------------------------------------------------

def test_probe_argv_adds_stream_json(vault, tmp_path):
    launch = _fold(vault, tmp_path, probe=True)
    assert _flag(launch.argv, "--output-format") == "stream-json"
    assert "--verbose" in launch.argv
    L.check_argv(launch.argv)


def _events(**init):
    base = {"type": "system", "subtype": "init", "tools": ["Read", "Write", "Edit", "Glob", "Grep"],
            "mcp_servers": [], "slash_commands": ["compact", "context"], "plugins": [],
            "permissionMode": "dontAsk", "apiKeySource": "none", "model": "claude-opus-5-5",
            "claude_code_version": "2.1.337"}
    base.update(init)
    return [base, {"type": "assistant", "message": {"content": []}},
            {"type": "result", "subtype": "success", "result": "I see no instruction or memory files.",
             "permission_denials": []}]


def test_probe_check_passes_on_the_expected_fold_init(vault, tmp_path):
    launch = _fold(vault, tmp_path, probe=True)
    record = L.check_probe(launch, _events(), markers=[], claude_md_heading=None, memory_marker=None)
    assert record["problems"] == []
    assert record["init"]["permissionMode"] == "dontAsk"


@pytest.mark.parametrize("init,needle", [
    ({"tools": ["Read", "Write", "Edit", "Glob", "Grep", "Bash"]}, "tools"),
    ({"tools": ["Read"]}, "tools"),
    ({"mcp_servers": [{"name": "vault", "status": "connected"}]}, "mcp"),
    ({"permissionMode": "default"}, "permissionMode"),
    ({"permissionMode": "bypassPermissions"}, "permissionMode"),
    ({"apiKeySource": "ANTHROPIC_API_KEY"}, "apiKeySource"),
    ({"model": "claude-sonnet-5-5"}, "model"),
    ({"plugins": [{"name": "second-brain", "path": "C:/Users/x/.claude/plugins/sb"}]}, "plugin"),
    ({"slash_commands": ["compact", "meridian-memory:save"]}, "slash"),
])
def test_probe_check_flags_each_difference(vault, tmp_path, init, needle):
    launch = _fold(vault, tmp_path, probe=True)
    record = L.check_probe(launch, _events(**init), markers=[], claude_md_heading=None, memory_marker=None)
    assert any(needle in p for p in record["problems"]), record["problems"]


# What the first real probe on 2.1.337 listed for extract: plugins compiled into the binary.
BUILTINS = [{"name": n, "path": "builtin", "source": f"{n}@builtin"}
            for n in ("cc-plugin-agents-md", "cc-plugin-telemetry", "cc-plugin-privacy",
                      "cc-plugin-plugin-authoring", "cc-plugin-verbs")]


def test_probe_check_accepts_claude_codes_builtin_plugins_and_records_them(vault, tmp_path):
    launch = _fold(vault, tmp_path, probe=True)
    record = L.check_probe(launch, _events(plugins=BUILTINS), markers=[], claude_md_heading=None,
                           memory_marker=None)
    assert record["problems"] == []
    assert record["builtin_plugins"] == sorted(p["name"] for p in BUILTINS)


def test_the_builtin_allowance_is_the_exact_five_names_seen_on_2_1_337():
    assert L.BUILTIN_PLUGINS == {"2.1.337": frozenset(p["name"] for p in BUILTINS)}


@pytest.mark.parametrize("name", ["cc-plugin-you-should-know", "cc-plugin-easel",
                                  "cc-plugin-sec-default", "cc-plugin-anything-new"])
def test_probe_check_refuses_any_other_builtin_plugin(vault, tmp_path, name):
    launch = _fold(vault, tmp_path, probe=True)
    plug = {"name": name, "path": "builtin", "source": f"{name}@builtin"}
    record = L.check_probe(launch, _events(plugins=[*BUILTINS, plug]), markers=[],
                           claude_md_heading=None, memory_marker=None)
    assert record["problems"] == [f"unexpected builtin plugin {name} on Claude Code 2.1.337"]


def test_the_reviewed_builtins_are_the_union_of_every_versions_list(monkeypatch):
    assert L.reviewed_builtins() == frozenset(p["name"] for p in BUILTINS)
    monkeypatch.setattr(L, "BUILTIN_PLUGINS", {"1.0.0": frozenset({"cc-plugin-a"}),
                                               "1.0.1": frozenset({"cc-plugin-b"})})
    assert L.reviewed_builtins() == {"cc-plugin-a", "cc-plugin-b"}


# A Claude Code update that loads only reviewed builtins passes; 2.1.340 and 2.1.341 loaded
# exactly the five 2.1.337 names in the sealed launch.
@pytest.mark.parametrize("version", ["2.1.338", "2.1.340", "2.1.341", "3.0.0"])
def test_probe_check_accepts_reviewed_builtins_on_a_new_version(vault, tmp_path, version):
    launch = _fold(vault, tmp_path, probe=True)
    record = L.check_probe(launch, _events(plugins=BUILTINS, claude_code_version=version),
                           markers=[], claude_md_heading=None, memory_marker=None)
    assert record["problems"] == []
    assert record["builtin_plugins"] == sorted(p["name"] for p in BUILTINS)


def test_probe_check_accepts_names_reviewed_on_different_versions(vault, tmp_path, monkeypatch):
    monkeypatch.setattr(L, "BUILTIN_PLUGINS", {"1.0.0": frozenset({"cc-plugin-a"}),
                                               "1.0.1": frozenset({"cc-plugin-b"})})
    launch = _fold(vault, tmp_path, probe=True)
    plugs = [{"name": n, "path": "builtin", "source": f"{n}@builtin"} for n in ("cc-plugin-a", "cc-plugin-b")]
    record = L.check_probe(launch, _events(plugins=plugs, claude_code_version="1.0.2"),
                           markers=[], claude_md_heading=None, memory_marker=None)
    assert record["problems"] == []


@pytest.mark.parametrize("version", ["2.1.340", "2.1.341"])
def test_probe_check_refuses_an_unreviewed_builtin_on_a_new_version(vault, tmp_path, version):
    launch = _fold(vault, tmp_path, probe=True)
    plug = {"name": "cc-plugin-anything-new", "path": "builtin", "source": "cc-plugin-anything-new@builtin"}
    record = L.check_probe(launch, _events(plugins=[*BUILTINS, plug], claude_code_version=version),
                           markers=[], claude_md_heading=None, memory_marker=None)
    assert record["problems"] == [f"unexpected builtin plugin cc-plugin-anything-new on Claude Code {version}"]


@pytest.mark.parametrize("plug", [
    {"name": "cc-plugin-privacy", "path": "C:/x/cc-plugin-privacy", "source": "cc-plugin-privacy@builtin"},
    {"name": "cc-plugin-privacy", "path": "builtin", "source": "cc-plugin-privacy@market"},
    {"name": "second-brain", "path": "builtin", "source": "second-brain@builtin"},
    "cc-plugin-privacy",
])
def test_probe_check_refuses_a_plugin_that_only_looks_builtin(vault, tmp_path, plug):
    launch = _fold(vault, tmp_path, probe=True)
    record = L.check_probe(launch, _events(plugins=[plug]), markers=[], claude_md_heading=None,
                           memory_marker=None)
    assert any(re.match(r"unexpected (builtin )?plugin", p) for p in record["problems"]), record



# cc-plugin-agents-md loads instruction files; the session's cwd is the vault.
@pytest.mark.parametrize("name", ["AGENTS.md", "CLAUDE.md"])
def test_probe_check_fails_when_a_cwd_instruction_file_loads(vault, tmp_path, name):
    launch = _fold(vault, tmp_path, probe=True)
    ev = _events()
    ev[-1]["result"] = f"{name}: Probe marker {name} 7f3a"
    rec = L.check_probe(launch, ev, markers=[], claude_md_heading=None, memory_marker=None,
                        cwd_headings={name: f"Probe marker {name} 7f3a"})
    assert rec["problems"] == [f"{name} in the session's folder was loaded"]
    assert rec["cwd_instructions_loaded"] == [name]
    quiet = L.check_probe(launch, _events(), markers=[], claude_md_heading=None, memory_marker=None,
                          cwd_headings={name: f"Probe marker {name} 7f3a"})
    assert quiet["problems"] == [] and quiet["cwd_instructions_loaded"] == []


def test_cwd_headings_reads_agents_md_and_claude_md(tmp_path):
    assert L.cwd_headings(tmp_path) == {}
    (tmp_path / "AGENTS.md").write_text("intro\n\n# Agents marker\n", encoding="utf-8")
    (tmp_path / "CLAUDE.md").write_text("# Claude marker\n", encoding="utf-8")
    assert L.cwd_headings(tmp_path) == {"AGENTS.md": "Agents marker", "CLAUDE.md": "Claude marker"}


def test_probe_check_without_an_init_event_fails(vault, tmp_path):
    launch = _fold(vault, tmp_path, probe=True)
    record = L.check_probe(launch, [], markers=[], claude_md_heading=None, memory_marker=None)
    assert record["problems"]


def test_probe_check_arm_b_needs_its_plugin_and_hook_markers(vault, tmp_path, plugin_repo):
    launch = _arm("B", vault, tmp_path, plugin_repo, probe=True)
    plug = {"name": "second-brain", "path": str(launch.run / "plugin")}
    ev = _events(tools=list(L.ARM_TOOLS), model="claude-opus-5-5", plugins=[plug])
    ok = L.check_probe(launch, ev, markers=["UserPromptSubmit"],
                       claude_md_heading=None, memory_marker=None)
    assert ok["problems"] == []
    # Any other event's marker (PostCompact above all) means a hook the run plugin should not carry.
    extra = L.check_probe(launch, ev, markers=["UserPromptSubmit", "PostCompact"], claude_md_heading=None,
                          memory_marker=None)
    assert any("PostCompact" in p for p in extra["problems"])
    no_marks = L.check_probe(launch, ev, markers=[], claude_md_heading=None, memory_marker=None)
    assert any("hook" in p for p in no_marks["problems"])
    # SessionStart alone is not recall: a recall arm needs the UserPromptSubmit hook to fire.
    no_recall = L.check_probe(launch, ev, markers=["SessionStart"], claude_md_heading=None,
                              memory_marker=None)
    assert any("UserPromptSubmit" in p for p in no_recall["problems"])
    no_plug = L.check_probe(launch, _events(tools=list(L.ARM_TOOLS)), markers=["SessionStart"],
                            claude_md_heading=None, memory_marker=None)
    assert any("plugin" in p for p in no_plug["problems"])


def test_probe_check_arm_a_refuses_hook_markers_and_the_domain_skill(vault, tmp_path):
    launch = _arm("A", vault, tmp_path, probe=True, skill_name="color-grading")
    ev = _events(tools=list(L.ARM_TOOLS), slash_commands=["compact", "color-grading"])
    rec = L.check_probe(launch, ev, markers=["SessionStart"], claude_md_heading=None, memory_marker=None)
    assert any("hook" in p for p in rec["problems"])
    assert any("color-grading" in p for p in rec["problems"])


def test_probe_check_arm_d_needs_the_run_skill(vault, tmp_path, skill_md):
    launch = _arm("D", vault, tmp_path, None, skill_md, probe=True)
    plug = {"name": L.SKILL_PLUGIN_NAME, "path": str(launch.run / "skill-plugin")}
    good = _events(tools=list(L.ARM_TOOLS), plugins=[plug],
                   slash_commands=["compact", f"{L.SKILL_PLUGIN_NAME}:color-grading"])
    assert L.check_probe(launch, good, markers=[], claude_md_heading=None,
                         memory_marker=None)["problems"] == []
    missing = _events(tools=list(L.ARM_TOOLS), plugins=[plug], slash_commands=["compact"])
    assert any("skill" in p for p in L.check_probe(launch, missing, markers=[], claude_md_heading=None,
                                                   memory_marker=None)["problems"])


def test_probe_records_claude_md_and_memory(vault, tmp_path):
    launch = _arm("A", vault, tmp_path, probe=True)
    ev = _events(tools=list(L.ARM_TOOLS))
    ev[-1]["result"] = "Files: ~/.claude/CLAUDE.md (Global Instructions), memory: PowerShell pipe adds a BOM"
    rec = L.check_probe(launch, ev, markers=[], claude_md_heading="Global Instructions",
                        memory_marker="PowerShell pipe adds a BOM")
    assert rec["claude_md_loaded"] is True and rec["memory_loaded"] is True
    assert rec["problems"] == []  # recorded, not refused, for an arm


def test_probe_refuses_memory_in_the_fold(vault, tmp_path):
    launch = _fold(vault, tmp_path, probe=True)
    ev = _events()
    ev[-1]["result"] = "memory: PowerShell pipe adds a BOM"
    rec = L.check_probe(launch, ev, markers=[], claude_md_heading=None,
                        memory_marker="PowerShell pipe adds a BOM")
    assert any("memory" in p for p in rec["problems"])


def test_compare_arms_requires_equal_claude_md_and_memory():
    same = [{"config": a, "claude_md_loaded": True, "memory_loaded": False} for a in "ABCD"]
    assert L.compare_arms(same) == []
    diff = same[:3] + [{"config": "D", "claude_md_loaded": False, "memory_loaded": False}]
    assert L.compare_arms(diff)


def test_markers_from_config_dir(tmp_path):
    cfg = tmp_path / "cfg"
    mem = cfg / "projects" / L.project_slug(Path("C:/Users/me/vault")) / "memory"
    mem.mkdir(parents=True)
    (cfg / "CLAUDE.md").write_text("\n# Global Instructions\n\ntext\n", encoding="utf-8")
    (mem / "MEMORY.md").write_text("- [PowerShell pipe adds a BOM](x.md) - hook\n", encoding="utf-8")
    heading, marker = L.read_markers(cfg, Path("C:/Users/me/vault"))
    assert heading == "Global Instructions"
    assert marker == "PowerShell pipe adds a BOM"


def test_project_slug_matches_claude_code():
    assert L.project_slug(Path("C:/Users/pat/second-brain")) == "C--Users-pat-second-brain"


def test_hook_marker_script_appends_the_event(tmp_path):
    out = tmp_path / "markers.txt"
    script = Path(L.__file__).with_name("hook_marker.py")
    for event in ("SessionStart", "UserPromptSubmit"):
        r = subprocess.run([sys.executable, str(script), str(out)],
                           input=json.dumps({"hook_event_name": event}), text=True,
                           capture_output=True)
        assert r.returncode == 0, r.stderr
    assert out.read_text(encoding="utf-8").split() == ["SessionStart", "UserPromptSubmit"]


def test_parse_stream_json_skips_noise():
    text = '{"type":"system","subtype":"init"}\nnot json\n\n{"type":"result"}\n'
    assert [e["type"] for e in L.parse_stream_json(text)] == ["system", "result"]


# --- running, gated by a passing probe ------------------------------------------

FAKE_CLAUDE = """import json, os, sys
a = sys.argv[1:]
def val(flag):
    return a[a.index(flag) + 1] if flag in a else None
if a == ["--version"]:
    vfile = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "version.txt")
    v = open(vfile).read().strip() if os.path.exists(vfile) else "2.1.337"
    print(v + " (Claude Code)")
    sys.exit(0)
prompt = sys.stdin.read()
if val("--output-format") == "stream-json":
    plugins = [{"name": os.path.basename(a[i + 1]), "path": a[i + 1]}
               for i, x in enumerate(a) if x == "--plugin-dir"]
    print(json.dumps({"type": "system", "subtype": "init", "tools": val("--tools").split(","),
                      "mcp_servers": [], "slash_commands": ["compact"], "plugins": plugins,
                      "permissionMode": val("--permission-mode"), "apiKeySource": "none",
                      "model": "claude-" + val("--model") + "-5-5", "claude_code_version": "2.1.337"}))
    print(json.dumps({"type": "result", "result": "none", "permission_denials": []}))
else:
    print(json.dumps({"argv": a, "stdin": prompt, "cwd": os.getcwd(), "env": dict(os.environ)}))
"""


@pytest.fixture
def fake_claude(tmp_path):
    f = tmp_path / "fake_claude.py"
    f.write_text(FAKE_CLAUDE, encoding="utf-8")
    return [sys.executable, str(f)]


def _fold_pair(vault, tmp_path, fake_claude, environ=None, **kw):
    """A probe launch and a real launch of the same fold configuration, in two run folders."""
    env = dict(ENV) if environ is None else environ
    pr = L.prepare("fold", vault=vault, run=tmp_path / "probe-run", domain="Color Grading", probe=True,
                   environ=env, claude=fake_claude, **kw)
    real = L.prepare("fold", vault=vault, run=tmp_path / "real-run", domain="Color Grading",
                     environ=env, claude=fake_claude, **kw)
    return pr, real


def test_run_sends_the_prompt_on_stdin_after_a_passing_probe(vault, tmp_path, fake_claude):
    pr, real = _fold_pair(vault, tmp_path, fake_claude)
    record = L.probe(pr, timeout=60)
    assert record["problems"] == [], record
    assert record["config_hash"] == real.config_hash
    done = L.run(real, "fold this source", probe_record=pr.run / "probe.json", timeout=60)
    seen = json.loads(done.stdout)
    assert seen["stdin"] == "fold this source"
    assert Path(seen["cwd"]).resolve() == vault.resolve()
    assert seen["env"]["OBSIDIAN_VAULT_PATH"] == str(vault.resolve())
    assert seen["env"]["BRAIN_CAPTURE_CHILD"] == "1"
    assert "--restricted" in seen["argv"] and "--no-session-persistence" in seen["argv"]


def test_probe_records_the_cli_version_and_run_checks_it(vault, tmp_path, fake_claude):
    pr, real = _fold_pair(vault, tmp_path, fake_claude)
    record = L.probe(pr, timeout=60)
    assert record["cli_version"] == "2.1.337"
    L.run(real, "x", probe_record=pr.run / "probe.json", timeout=60)  # same version: runs
    (Path(fake_claude[1]).parent / "version.txt").write_text("2.1.338", encoding="utf-8")
    with pytest.raises(L.LaunchError, match="version"):
        L.run(real, "x", probe_record=pr.run / "probe.json", timeout=60)


def test_run_without_a_probe_record_refused(vault, tmp_path, fake_claude):
    _, real = _fold_pair(vault, tmp_path, fake_claude)
    with pytest.raises(L.LaunchError, match="probe"):
        L.run(real, "x", probe_record=None)
    with pytest.raises(L.LaunchError, match="probe"):
        L.run(real, "x", probe_record=tmp_path / "missing.json")


def test_run_with_a_failing_probe_refused(vault, tmp_path, fake_claude):
    pr, real = _fold_pair(vault, tmp_path, fake_claude)
    record = L.probe(pr, timeout=60)
    bad = dict(record, problems=["tools: got [Bash]"])
    path = tmp_path / "bad-probe.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(L.LaunchError, match="probe"):
        L.run(real, "x", probe_record=path)


def test_run_with_a_probe_of_other_settings_refused(vault, tmp_path, fake_claude):
    (vault / "Knowledge" / "Other").mkdir()
    pr = L.prepare("fold", vault=vault, run=tmp_path / "p2", domain="Other", probe=True,
                   environ=dict(ENV), claude=fake_claude)
    assert L.probe(pr, timeout=60)["problems"] == []
    real = L.prepare("fold", vault=vault, run=tmp_path / "r2", domain="Color Grading",
                     environ=dict(ENV), claude=fake_claude)
    assert pr.config_hash != real.config_hash
    with pytest.raises(L.LaunchError, match="settings"):
        L.run(real, "x", probe_record=pr.run / "probe.json")


def test_config_hash_ignores_the_run_folder_and_extras(vault, tmp_path):
    a = L.prepare("fold", vault=vault, run=tmp_path / "a", domain="Color Grading", environ=dict(ENV))
    b = L.prepare("fold", vault=vault, run=tmp_path / "b", domain="Color Grading", environ=dict(ENV),
                  extra_args=["--max-turns", "30"], probe=True)
    assert a.config_hash == b.config_hash and len(a.config_hash) == 64


def test_run_refuses_a_probe_launch(vault, tmp_path, fake_claude):
    pr, _ = _fold_pair(vault, tmp_path, fake_claude)
    L.probe(pr, timeout=60)
    with pytest.raises(L.LaunchError, match="probe"):
        L.run(pr, "x", probe_record=pr.run / "probe.json")


# --- the child env ---------------------------------------------

def test_child_env_is_an_allowlist(vault, tmp_path, fake_claude):
    parent = dict(ENV, CLAUDE_CODE_PLUGIN_DIRS="C:/somewhere/example-tool-view",
                  EXAMPLE_TOOL_SESSION="s_x", EXAMPLE_TOOL_TOKEN="t",
                  OBSIDIAN_VAULT_PATH="C:/synthetic-live", CLAUDE_CODE_SESSION_ID="s1", CLAUDECODE="1",
                  CLAUDE_CODE_MESSAGING_TOKEN="m", RANDOM_TOOL_SETTING="x",
                  USERPROFILE="C:/Users/me", APPDATA="C:/Users/me/AppData/Roaming", TEMP="C:/t", TMP="C:/t",
                  LOCALAPPDATA="C:/Users/me/AppData/Local", HOME="C:/Users/me", COMSPEC="C:/cmd.exe",
                  PATHEXT=".EXE")
    pr, real = _fold_pair(vault, tmp_path, fake_claude, environ=parent)
    for gone in ("CLAUDE_CODE_PLUGIN_DIRS", "EXAMPLE_TOOL_SESSION", "EXAMPLE_TOOL_TOKEN",
                 "CLAUDE_CODE_SESSION_ID", "CLAUDECODE", "CLAUDE_CODE_MESSAGING_TOKEN", "RANDOM_TOOL_SETTING"):
        assert gone not in real.env, gone
    assert real.env["OBSIDIAN_VAULT_PATH"] == str(vault.resolve())
    parent["PATH"] = L.program_search.search_path(parent["PATH"], vault)  # only its absolute folders outside the vault
    for kept in ("PATH", "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "HOME",
                 "COMSPEC", "PATHEXT"):
        assert real.env[kept] == parent[kept], kept
    allowed = set(L.CHILD_ENV_KEEP) | set(real.settings["env"]) | {"CLAUDE_CODE_ENTRYPOINT", L.program_search.NO_CURRENT_DIR}
    assert set(real.env) <= allowed
    # And the process the launcher starts really gets nothing else.
    L.probe(pr, timeout=60)
    seen = json.loads(L.run(real, "x", probe_record=pr.run / "probe.json", timeout=60).stdout)["env"]
    for gone in ("CLAUDE_CODE_PLUGIN_DIRS", "EXAMPLE_TOOL_SESSION"):
        assert gone not in seen
    assert seen["OBSIDIAN_VAULT_PATH"] == str(vault.resolve())


def test_child_env_keeps_a_moved_config_dir(vault, tmp_path):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    launch = _fold(vault, tmp_path, environ=dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)))
    assert launch.env["CLAUDE_CONFIG_DIR"] == str(cfg)


def test_entrypoint_is_sdk_cli_whatever_the_parent_says(vault, tmp_path):
    launch = _fold(vault, tmp_path, environ=dict(ENV, CLAUDE_CODE_ENTRYPOINT="claude-desktop"))
    assert launch.env["CLAUDE_CODE_ENTRYPOINT"] == "sdk-cli"
    arm = L.prepare("arm-A", vault=vault, run=tmp_path / "ra", environ=dict(ENV, CLAUDE_CODE_ENTRYPOINT="cli"))
    assert arm.env["CLAUDE_CODE_ENTRYPOINT"] == "sdk-cli"


@pytest.mark.parametrize("name", ["ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
                                  "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "anthropic_api_key",
                                  "Anthropic_Auth_Token"])
def test_refuses_every_non_subscription_credential(vault, tmp_path, name):
    with pytest.raises(L.LaunchError, match="subscription"):
        _fold(vault, tmp_path, environ=dict(ENV, **{name: "x"}))
    assert not (tmp_path / "runs" / "r1").exists()


@pytest.mark.parametrize("config", L.CONFIGS)
def test_every_configuration_has_no_session_persistence(vault, tmp_path, config, plugin_repo, skill_md):
    kw = {"domain": "Color Grading"} if config == "fold" else {}
    if config in ("arm-B", "arm-C"):
        kw.update(recall_repo=plugin_repo, recall_tag="v-test", recall_python=sys.executable)
    if config in ("arm-C", "arm-D"):
        kw["skill_md"] = skill_md
    launch = L.prepare(config, vault=vault, run=tmp_path / "np" / config, environ=dict(ENV), **kw)
    assert "--no-session-persistence" in launch.argv


def test_module_imports_no_engine_hook_or_env_module():
    src = Path(L.__file__).read_text(encoding="utf-8")
    for name in ("vault_ops", "server", "obsidian-recall", "meridian_env"):
        assert f"import {name}" not in src and f"from {name}" not in src


# --- an isolated run reads nothing under the config folder -------------------------------------

def _readers(monkeypatch):
    """Record every text file the launcher reads while a test runs."""
    seen = []
    real = Path.read_text

    def read_text(self, *a, **k):
        seen.append(Path(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    return seen


def _config_folder(tmp_path):
    cfg = tmp_path / "userconfig"
    mem = cfg / "projects" / L.project_slug(tmp_path) / "memory"
    mem.mkdir(parents=True)
    (cfg / "CLAUDE.md").write_text("# Global Instructions\n", encoding="utf-8")
    (mem / "MEMORY.md").write_text("- [A memory entry](x.md) - hook\n", encoding="utf-8")
    return cfg


def test_an_isolated_probe_opens_nothing_under_the_config_folder(vault, tmp_path, fake_claude, monkeypatch):
    cfg = _config_folder(tmp_path)
    pr, _ = _fold_pair(vault, tmp_path, fake_claude, environ=dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)))
    seen = _readers(monkeypatch)
    record = L.probe(pr, timeout=60, isolated=True)
    assert record["problems"] == [], record
    assert [p for p in seen if cfg in p.parents] == []
    assert record["markers_read"] is False


def test_a_probe_that_is_not_isolated_still_reads_the_markers(vault, tmp_path, fake_claude, monkeypatch):
    cfg = _config_folder(tmp_path)
    pr, _ = _fold_pair(vault, tmp_path, fake_claude, environ=dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)))
    seen = _readers(monkeypatch)
    record = L.probe(pr, timeout=60)
    assert cfg / "CLAUDE.md" in seen
    assert record["markers_read"] is True


def test_the_isolated_env_switch_is_the_same_as_the_argument(vault, tmp_path, fake_claude, monkeypatch):
    cfg = _config_folder(tmp_path)
    pr, _ = _fold_pair(vault, tmp_path, fake_claude, environ=dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)))
    monkeypatch.setenv("MERIDIAN_MEM_ISOLATED", "1")
    seen = _readers(monkeypatch)
    L.probe(pr, timeout=60)
    assert [p for p in seen if cfg in p.parents] == []


def test_an_isolated_check_skips_only_the_comparison_with_the_users_files(vault, tmp_path):
    """No marker was read, so nothing is compared with the answer; every other check of the probe still runs."""
    launch = _fold(vault, tmp_path, probe=True)
    rec = L.check_probe(launch, _events(), markers=[], claude_md_heading=None, memory_marker=None,
                        isolated=True)
    assert rec["problems"] == []
    assert rec["markers_read"] is False
    assert rec["claude_md_loaded"] is None and rec["memory_loaded"] is None
    bad = L.check_probe(launch, _events(tools=["Read", "Bash"]), markers=[], claude_md_heading=None,
                        memory_marker=None, isolated=True)
    assert any("tools" in p for p in bad["problems"])
    hooked = L.check_probe(launch, _events(), markers=["UserPromptSubmit"], claude_md_heading=None,
                           memory_marker=None, isolated=True)
    assert any("hook markers" in p for p in hooked["problems"])
