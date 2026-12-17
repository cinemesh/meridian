"""The SessionStart loader: the skill root line always, the vault's rules only inside it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _bash import find_bash

REPO = Path(__file__).resolve().parents[1]
LOADER = REPO / "hooks" / "load_vault_context.py"
WRAPPER = REPO / "hooks" / "load_vault_context.sh"


def clean_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_", "BRAIN_"))
        and k != "CLAUDE_PLUGIN_ROOT"
    }
    env["MERIDIAN_MEM_ENV_FILE"] = str(tmp_path / "no-such-config" / ".env")
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(extra)
    return env


def run_loader(payload, env, script=LOADER) -> subprocess.CompletedProcess:
    data = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(script)], input=data.encode("utf-8"), env=env,
        capture_output=True, timeout=60,
    )


def context_of(proc: subprocess.CompletedProcess) -> str:
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.decode("utf-8"))["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    return out["additionalContext"]


def skill_line(root: Path) -> str:
    return f"**Skill root**: {root.as_posix()}"


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = tmp_path / "Vault Home"
    (v / "Projects").mkdir(parents=True)
    (v / "Knowledge").mkdir()
    (v / "_CLAUDE.md").write_text("# Vault rules\n\nKeep notes agent-first.\n", encoding="utf-8")
    (v / "Projects" / "Projects.md").write_text(
        '---\ntype: folder\nabstract: "Live client work, one note per project"\n---\n# Projects\n',
        encoding="utf-8")
    (v / "Knowledge" / "Knowledge.md").write_text("---\ntype: folder\n---\n# no abstract\n",
                                                  encoding="utf-8")
    ep = v / "Sources" / "Episodes"
    ep.mkdir(parents=True)
    (ep / "Episodes.md").write_text("---\nabstract: EPISODE-SECRET-ABSTRACT\n---\n", encoding="utf-8")
    (ep / "2026-12-01-abc.md").write_text("EPISODE-SECRET-BODY\n", encoding="utf-8")
    return v


def test_outside_the_vault_gives_the_skill_root_line_only(tmp_path, vault):
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    text = context_of(run_loader({"cwd": str(tmp_path / "elsewhere"), "source": "startup"}, env))
    assert text == skill_line(REPO)


def test_no_vault_configured_gives_the_skill_root_line_only(tmp_path, vault):
    text = context_of(run_loader({"cwd": str(vault)}, clean_env(tmp_path)))
    assert text == skill_line(REPO)


def test_skill_root_comes_from_claude_plugin_root_when_set(tmp_path):
    root = tmp_path / "plugin root"
    env = clean_env(tmp_path, CLAUDE_PLUGIN_ROOT=str(root))
    text = context_of(run_loader({"cwd": str(tmp_path)}, env))
    assert text == skill_line(root)


def test_inside_the_vault_loads_header_manual_and_room_lines(tmp_path, vault):
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    text = context_of(run_loader({"cwd": str(vault / "Projects"), "source": "startup"}, env))
    assert text.startswith(skill_line(REPO) + "\n")
    assert f"**Vault**: {vault.as_posix()}" in text
    assert "Projects/" in text and "Sources/inbox/" in text
    assert "Keep notes agent-first." in text
    assert "Room Projects/: Live client work, one note per project" in text
    assert "Room Knowledge/" not in text


def test_case_and_slashes_are_ignored_when_matching_the_vault(tmp_path, vault):
    configured = vault.as_posix().upper() + "/"
    cwd = str(vault / "Projects").replace("/", "\\").lower()
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=configured)
    assert "Keep notes agent-first." in context_of(run_loader({"cwd": cwd}, env))


def test_a_sibling_folder_with_the_vault_as_prefix_is_outside(tmp_path, vault):
    sibling = vault.parent / (vault.name + "-old")
    sibling.mkdir()
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert context_of(run_loader({"cwd": str(sibling)}, env)) == skill_line(REPO)


def test_vault_path_is_read_through_the_config_file(tmp_path, vault):
    config = tmp_path / "meridian.env"
    config.write_text(f"MERIDIAN_MEM_VAULT_PATH={vault}\n", encoding="utf-8")
    env = clean_env(tmp_path, MERIDIAN_MEM_ENV_FILE=str(config))
    assert "Keep notes agent-first." in context_of(run_loader({"cwd": str(vault)}, env))


def test_episode_text_never_reaches_the_block(tmp_path, vault):
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    text = context_of(run_loader({"cwd": str(vault)}, env))
    assert "EPISODE-SECRET" not in text


def test_a_manual_that_is_not_utf8_gives_the_pointer(tmp_path, vault):
    (vault / "_CLAUDE.md").write_bytes(b"# Vault rules\n\nCaf\xe9 notes stay agent-first.\n")
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    text = context_of(run_loader({"cwd": str(vault)}, env))
    assert "agent-first" not in text
    assert f"{vault.as_posix()}/_CLAUDE.md" in text and "@../_CLAUDE.md" in text


def test_an_old_episodes_room_in_any_case_is_not_listed(tmp_path, vault):
    old = vault / "episodes"
    old.mkdir()
    (old / "episodes.md").write_text("---\nabstract: OLD-EPISODE-ROOM\n---\n", encoding="utf-8")
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert "OLD-EPISODE-ROOM" not in context_of(run_loader({"cwd": str(vault)}, env))


def test_a_room_that_is_a_junction_is_not_listed(tmp_path, vault):
    target = tmp_path / "elsewhere" / "Linked"
    target.mkdir(parents=True)
    (target / "Linked.md").write_text("---\nabstract: LINKED-ROOM\n---\n", encoding="utf-8")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(vault / "Linked"))
    else:
        (vault / "Linked").symlink_to(target, target_is_directory=True)
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert "LINKED-ROOM" not in context_of(run_loader({"cwd": str(vault)}, env))


def test_no_research_line_and_no_plugin_scan(tmp_path, vault):
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    text = context_of(run_loader({"cwd": str(vault)}, env))
    own = text.replace(vault.as_posix(), "VAULT").replace(REPO.as_posix(), "ROOT")
    assert "research" not in own.lower()
    source = LOADER.read_text(encoding="utf-8")
    assert "research" not in source and "plugin_scan" not in source
    assert "plugins" not in source


@pytest.mark.parametrize("stdin", ["", "not json", "[1, 2]", '{"cwd": 5}'])
def test_bad_stdin_gives_the_skill_root_line_and_exit_0(tmp_path, vault, stdin):
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert context_of(run_loader(stdin, env)) == skill_line(REPO)


def test_a_loader_error_gives_the_skill_root_line_alone(tmp_path, vault):
    root = tmp_path / "broken plugin"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "meridian_env.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    env = clean_env(tmp_path, CLAUDE_PLUGIN_ROOT=str(root), MERIDIAN_MEM_VAULT_PATH=str(vault))
    assert context_of(run_loader({"cwd": str(vault)}, env)) == skill_line(root)


def test_build_context_is_the_seam(tmp_path, vault, monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("loader_seam", LOADER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for key in [k for k in os.environ if k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_"))]:
        monkeypatch.delenv(key)
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    monkeypatch.setenv("MERIDIAN_MEM_ENV_FILE", str(tmp_path / "missing.env"))
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", str(vault))
    text = mod.build_context({"cwd": str(vault)})
    assert text.startswith(skill_line(REPO))
    assert "Keep notes agent-first." in text


def test_the_wrapper_passes_stdin_to_the_loader(tmp_path, vault):
    bash = find_bash()
    if bash is None:
        pytest.skip("no bash on this machine")
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault))
    proc = subprocess.run(
        [bash, WRAPPER.as_posix()], input=json.dumps({"cwd": str(vault)}).encode("utf-8"),
        env=env, capture_output=True, timeout=120,
    )
    text = context_of(proc)
    assert "Keep notes agent-first." in text


@pytest.mark.skipif(os.name != "nt", reason="Git Bash turns a /c/ path into a Windows one for the programs it starts")
@pytest.mark.parametrize("off", [{"MSYS_NO_PATHCONV": "1"}, {"MSYS2_ARG_CONV_EXCL": "*"}], ids=lambda e: next(iter(e)))
def test_the_wrapper_works_with_git_bash_path_conversion_off(tmp_path, vault, off):
    bash = find_bash()
    if bash is None:
        pytest.skip("no bash on this machine")
    env = clean_env(tmp_path, MERIDIAN_MEM_VAULT_PATH=str(vault), **off)
    proc = subprocess.run([bash, WRAPPER.as_posix()], input=json.dumps({"cwd": str(vault)}).encode("utf-8"),
                          env=env, capture_output=True, timeout=120)
    assert "Keep notes agent-first." in context_of(proc)
