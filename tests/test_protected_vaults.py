"""scripts/ingest/launch.py protected_vaults: one derived set, nothing hard-coded.

The set is the lists in the process env (MERIDIAN_MEM_PROTECTED_VAULTS, BRAIN_PROTECTED_VAULTS), the same
names in the User-scope env (the Windows registry, which a sandbox cannot redirect), and the vault the
settings.json of each profile names: USERPROFILE (else HOME), the known-folder profile (which a redirected
USERPROFILE does not move) and MERIDIAN_MEM_EXTRA_PROFILES. The parent env's vault counts too. The
PowerShell side derives the same set
(windows/capture/tests/test-protected-vaults.ps1). Synthetic folders only: no real vault, no real profile.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ingest import launch as L

# Taken at import, before the autouse fixture in conftest.py replaces them with stubs.
from scripts.ingest.launch import _known_profile as real_known_profile
from scripts.ingest.launch import _user_scope_env as real_user_scope_env

LIST_NAMES = ("MERIDIAN_MEM_PROTECTED_VAULTS", "BRAIN_PROTECTED_VAULTS")
VAULT_NAMES = ("MERIDIAN_MEM_VAULT_PATH", "OBSIDIAN_VAULT_PATH")
ENV = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}


def _keys(roots) -> set:
    return {L._fold_key(os.path.realpath(r)) for r in roots}


def _settings(home, body) -> dict:
    """A profile folder with a settings.json holding `body` (text, or a dict to dump); returns the env for it."""
    claude = home / ".claude"
    claude.mkdir(parents=True, exist_ok=True)
    text = body if isinstance(body, str) else json.dumps(body)
    (claude / "settings.json").write_text(text, encoding="utf-8")
    return {"USERPROFILE": str(home)}


@pytest.fixture
def prot(tmp_path):
    p = tmp_path / "protected vault"
    (p / "Logs").mkdir(parents=True)
    return p


def test_nothing_configured_protects_nothing(tmp_path):
    assert L.protected_vaults(dict(ENV)) == []
    assert L.protected_vaults(dict(ENV, USERPROFILE=str(tmp_path / "no-such-profile"))) == []


def test_no_vault_path_is_written_into_the_launcher():
    """No string in launch.py opens with a drive path, so no vault can be a built-in fallback."""
    assert not re.findall(r"""["'][A-Za-z]:[\\/]""", Path(L.__file__).read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", LIST_NAMES)
def test_process_env_list(prot, name):
    assert _keys(L.protected_vaults(dict(ENV, **{name: str(prot)}))) == _keys([prot])


@pytest.mark.parametrize("name", LIST_NAMES)
def test_user_scope_list(prot, name, monkeypatch):
    monkeypatch.setattr(L, "_user_scope_env", lambda n: str(prot) if n == name else "")
    assert _keys(L.protected_vaults(dict(ENV))) == _keys([prot])


@pytest.mark.parametrize("name", VAULT_NAMES)
def test_vault_settings_json_names_a_vault(prot, tmp_path, name):
    env = dict(ENV, **_settings(tmp_path / "profile", {"env": {name: str(prot)}}))
    assert _keys(L.protected_vaults(env)) == _keys([prot])


@pytest.mark.parametrize("name", VAULT_NAMES)
def test_vault_in_the_parent_env_is_protected(prot, name):
    assert _keys(L.protected_vaults(dict(ENV, **{name: str(prot)}))) == _keys([prot])


def test_all_sources_together_each_once(tmp_path, monkeypatch):
    a, b, c, d, e = (tmp_path / n for n in "abcde")
    for p in (a, b, c, d, e):
        p.mkdir()
    monkeypatch.setattr(L, "_user_scope_env", lambda n: str(c) if n == LIST_NAMES[0] else str(a).upper() + "\\")
    env = dict(ENV, BRAIN_PROTECTED_VAULTS=f" {a} ;; {b} ", OBSIDIAN_VAULT_PATH=str(e),
               **_settings(tmp_path / "profile", {"env": {"MERIDIAN_MEM_VAULT_PATH": str(d)}}))
    got = L.protected_vaults(env)
    assert _keys(got) == _keys([a, b, c, d, e])
    assert len({L._fold_key(os.path.realpath(g)) for g in got}) == len(got) == 5


@pytest.mark.parametrize("value", ["", "   ", ";", " ; ; ", '""', "\t"])
@pytest.mark.parametrize("name", LIST_NAMES)
def test_blank_values_are_ignored_everywhere(value, name, monkeypatch):
    assert L.protected_vaults(dict(ENV, **{name: value})) == []
    monkeypatch.setattr(L, "_user_scope_env", lambda n: value if n == name else "")
    assert L.protected_vaults(dict(ENV)) == []


@pytest.mark.parametrize("value", ["", "   ", '""', "\t"])
@pytest.mark.parametrize("name", VAULT_NAMES)
def test_a_blank_user_scope_vault_is_ignored(value, name, monkeypatch):
    """A vault name holds one path, not a list: only blanks and quotes are dropped from it."""
    monkeypatch.setattr(L, "_user_scope_env", lambda n: value if n == name else "")
    assert L.protected_vaults(dict(ENV)) == []


@pytest.mark.parametrize("body", [
    None, "", "{ not json", "null", "[1, 2]", "{}", '{"hooks": {}}', '{"env": null}', '{"env": "x"}',
    '{"env": {"OTHER": "keep"}}', '{"env": {"OBSIDIAN_VAULT_PATH": ""}}', '{"env": {"OBSIDIAN_VAULT_PATH": "  "}}',
    '{"env": {"OBSIDIAN_VAULT_PATH": null}}', '{"env": {"OBSIDIAN_VAULT_PATH": 5}}',
    '{"env": {"OBSIDIAN_VAULT_PATH": {"a": 1}}}',
])
def test_a_missing_or_odd_settings_json_is_not_an_error(tmp_path, body):
    env = dict(ENV, USERPROFILE=str(tmp_path / "profile"))
    if body is not None:
        env.update(_settings(tmp_path / "profile", body))
    assert L.protected_vaults(env) == []


def test_settings_json_with_a_bom_is_read(prot, tmp_path):
    claude = tmp_path / "profile" / ".claude"
    claude.mkdir(parents=True)
    (claude / "settings.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"env": {"OBSIDIAN_VAULT_PATH": str(prot)}}).encode())
    assert _keys(L.protected_vaults(dict(ENV, USERPROFILE=str(tmp_path / "profile")))) == _keys([prot])


def _spellings(prot, tmp_path):
    out = {"plain": str(prot), "trailing separator": str(prot) + os.sep, "trailing slashes": str(prot) + "//",
           "upper case": str(prot).upper(), "lower case": str(prot).lower(),
           "forward slashes": str(prot).replace("\\", "/"), "padded": f"  {prot}  ", "quoted": f'"{prot}"'}
    if os.name == "nt":
        drive, rest = os.path.splitdrive(str(prot))
        if len(drive) == 2 and drive[1] == ":":
            out["admin share"] = "\\\\localhost\\" + drive[0] + "$" + rest
        out["device prefix"] = "\\\\?\\" + str(prot)
        buf = __import__("ctypes").create_unicode_buffer(1024)
        if __import__("ctypes").windll.kernel32.GetShortPathNameW(str(prot), buf, 1024) and buf.value.lower() != str(prot).lower():
            out["8.3 short name"] = buf.value
    return out


@pytest.mark.parametrize("source", ["process env list", "User-scope list", "settings.json", "known-folder settings.json"])
def test_every_spelling_of_a_protected_vault_is_refused_for_an_arm(prot, tmp_path, monkeypatch, source):
    """Each way of writing the vault, in each source, refuses the vault, a folder in it and one holding it."""
    missed = []
    for label, spelled in _spellings(prot, tmp_path).items():
        env = dict(ENV)
        monkeypatch.setattr(L, "_user_scope_env", lambda n: "")
        if source == "process env list":
            env["BRAIN_PROTECTED_VAULTS"] = spelled
        elif source == "User-scope list":
            monkeypatch.setattr(L, "_user_scope_env", lambda n, s=spelled: s if n == "MERIDIAN_MEM_PROTECTED_VAULTS" else "")
        else:
            if label in ("padded", "quoted"):
                continue  # one JSON string is one path: padding and quotes belong to lists
            profile = tmp_path / f"profile-{abs(hash(label))}"
            body = {"env": {"OBSIDIAN_VAULT_PATH": spelled}}
            if source == "settings.json":
                env.update(_settings(profile, body))
            else:
                _settings(profile, body)
                monkeypatch.setattr(L, "_known_profile", lambda p=profile: str(p))
        for bad in (prot, prot / "Logs", tmp_path):
            try:
                L._check_arm_vault(bad, env)
            except L.LaunchError as err:
                assert "protected" in str(err) or "live" in str(err)
            else:
                missed.append(f"{label}: {bad}")
        for good in (tmp_path / "protected vaultstorm", tmp_path / "other vault"):
            good.mkdir(exist_ok=True)
            try:
                L._check_arm_vault(good, env)
            except L.LaunchError:
                missed.append(f"{label}: {good} was refused")
    assert not missed, missed


def test_a_relative_entry_and_an_absolute_one_are_the_same_vault(prot, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    env = dict(ENV, BRAIN_PROTECTED_VAULTS="protected vault")
    with pytest.raises(L.LaunchError, match="protected|live"):
        L._check_arm_vault(prot, env)
    with pytest.raises(L.LaunchError, match="protected|live"):
        L._check_arm_vault(prot / "Logs", env)


@pytest.mark.skipif(sys.platform != "win32", reason="the User-scope env is the Windows registry")
def test_the_real_user_scope_read():
    assert real_user_scope_env("Path")
    assert real_user_scope_env("MERIDIAN_MEM_NO_SUCH_NAME_X") == ""


@pytest.mark.skipif(sys.platform == "win32", reason="there is no User-scope env off Windows")
def test_no_user_scope_env_off_windows():
    assert real_user_scope_env("PATH") == ""


def test_the_powershell_side_derives_the_same_set(prot, tmp_path):
    """The same sources through brain-capture.ps1's Get-ProtectedRoots give the same vault (Windows only)."""
    if sys.platform != "win32":
        pytest.skip("PowerShell side is Windows only")
    script = Path(L.__file__).resolve().parents[2] / "windows" / "capture" / "brain-capture.ps1"
    profile = tmp_path / "profile"
    env = dict(os.environ, BRAIN_PROTECTED_VAULTS="", MERIDIAN_MEM_PROTECTED_VAULTS="", **_settings(profile, {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}}))
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           f". '{script}' -Lib; Get-ProtectedRoots"],
                          capture_output=True, text=True, env=env, timeout=120)
    ps = [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]
    # (a real User-scope value on this machine may add to the PowerShell side, so: contained, not equal)
    assert _keys(L.protected_vaults(dict(ENV, USERPROFILE=str(profile)))) == _keys([prot]) <= _keys(ps)


# --- a redirected USERPROFILE must not unprotect the real vault ---------------------------------------------

def _known(monkeypatch, profile) -> None:
    """Stand in for the known-folder profile (SHGetKnownFolderPath), which a sandbox cannot redirect."""
    monkeypatch.setattr(L, "_known_profile", lambda: str(profile))


def test_the_known_folder_profile_names_the_vault_under_a_sandboxed_userprofile(prot, tmp_path, monkeypatch):
    sandbox = tmp_path / "sandbox profile"          # no settings.json: what a test rig or a sandboxed setup has
    sandbox.mkdir()
    real = tmp_path / "real profile"
    _settings(real, {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}})
    env = dict(ENV, USERPROFILE=str(sandbox))
    assert L.protected_vaults(env) == []             # the hole, before the known folder is a source
    _known(monkeypatch, real)
    assert _keys(L.protected_vaults(env)) == _keys([prot])
    for bad in (prot, prot / "Logs", tmp_path):
        with pytest.raises(L.LaunchError, match="protected|live"):
            L._check_arm_vault(bad, env)
    for good in (tmp_path / "protected vaultstorm", tmp_path / "other vault"):
        good.mkdir()
        L._check_arm_vault(good, env)


@pytest.mark.parametrize("name", VAULT_NAMES)
def test_either_vault_name_in_the_known_folder_settings(prot, tmp_path, monkeypatch, name):
    _settings(tmp_path / "real", {"env": {name: str(prot)}})
    _known(monkeypatch, tmp_path / "real")
    assert _keys(L.protected_vaults(dict(ENV, USERPROFILE=str(tmp_path / "sandbox")))) == _keys([prot])


def test_a_malformed_sandbox_settings_cannot_hide_the_known_folder_vault(prot, tmp_path, monkeypatch):
    env = dict(ENV, **_settings(tmp_path / "sandbox", "{ not json"))
    _settings(tmp_path / "real", {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}})
    _known(monkeypatch, tmp_path / "real")
    assert _keys(L.protected_vaults(env)) == _keys([prot])


def test_userprofile_and_the_known_folder_are_a_union_and_a_shared_vault_counts_once(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    env = dict(ENV, **_settings(tmp_path / "sandbox", {"env": {"OBSIDIAN_VAULT_PATH": str(a)}}))
    _settings(tmp_path / "real", {"env": {"OBSIDIAN_VAULT_PATH": str(b), "MERIDIAN_MEM_VAULT_PATH": str(a).upper()}})
    _known(monkeypatch, tmp_path / "real")
    got = L.protected_vaults(env)
    assert _keys(got) == _keys([a, b]) and len(got) == 2


def test_the_known_folder_equal_to_userprofile_lists_the_vault_once(prot, tmp_path, monkeypatch):
    env = dict(ENV, **_settings(tmp_path / "profile", {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}}))
    _known(monkeypatch, tmp_path / "profile")
    assert len(L.protected_vaults(env)) == 1


@pytest.mark.parametrize("known", ["", "   ", "no-such-profile"])
def test_nothing_usable_at_the_known_folder_is_not_an_error(tmp_path, monkeypatch, known):
    _known(monkeypatch, tmp_path / known if known.strip() else known)
    assert L.protected_vaults(dict(ENV)) == []


def test_extra_profiles_are_read_too_and_only_add(prot, tmp_path):
    _settings(tmp_path / "extra", {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}})
    value = f" ; {tmp_path / 'extra'} ;; {tmp_path / 'missing'} "
    assert _keys(L.protected_vaults(dict(ENV, MERIDIAN_MEM_EXTRA_PROFILES=value))) == _keys([prot])
    assert L.protected_vaults(dict(ENV, MERIDIAN_MEM_EXTRA_PROFILES=" ; ")) == []


def test_home_is_the_profile_only_when_userprofile_is_not_set(prot, tmp_path):
    _settings(tmp_path / "h", {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}})
    assert L.protected_vaults(dict(ENV)) == []
    assert _keys(L.protected_vaults(dict(ENV, HOME=str(tmp_path / "h")))) == _keys([prot])


@pytest.mark.skipif(sys.platform != "win32", reason="SHGetKnownFolderPath is Windows only")
def test_the_real_known_profile_is_the_same_under_a_redirected_userprofile(tmp_path):
    """Run under a USERPROFILE that points at an empty folder: the known-folder profile does not move, and it
    is the folder PowerShell's [Environment]::GetFolderPath('UserProfile') names."""
    redirected = dict(os.environ, USERPROFILE=str(tmp_path), HOME=str(tmp_path))
    root = Path(L.__file__).resolve().parents[2]
    code = "from scripts.ingest import launch; print(launch._known_profile())"
    py = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(redirected, PYTHONPATH=str(root)),
                        cwd=root, timeout=120)
    ps = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('UserProfile')"],
                        capture_output=True, text=True, env=redirected, timeout=120)
    got, want = py.stdout.strip(), ps.stdout.strip()
    assert got and want and os.path.normcase(got) == os.path.normcase(want)
    assert os.path.normcase(got) != os.path.normcase(str(tmp_path))
    assert Path(got).is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="there is no known-folder profile call off Windows")
def test_no_known_profile_off_windows():
    assert real_known_profile() == ""


def test_powershell_and_python_give_the_same_set_under_a_redirected_userprofile(prot, tmp_path):
    """A sandboxed USERPROFILE with no settings.json, the vault named only by a second profile (the stand-in for
    the known folder, which both sides read through MERIDIAN_MEM_EXTRA_PROFILES): both give that vault."""
    if sys.platform != "win32":
        pytest.skip("PowerShell side is Windows only")
    script = Path(L.__file__).resolve().parents[2] / "windows" / "capture" / "brain-capture.ps1"
    sandbox = tmp_path / "sandbox profile"
    sandbox.mkdir()
    _settings(tmp_path / "real profile", {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}})
    env = dict(os.environ, BRAIN_PROTECTED_VAULTS="", MERIDIAN_MEM_PROTECTED_VAULTS="", USERPROFILE=str(sandbox),
               MERIDIAN_MEM_EXTRA_PROFILES=str(tmp_path / "real profile"))
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           f". '{script}' -Lib; Get-ProtectedRoots"],
                          capture_output=True, text=True, env=env, timeout=120)
    ps = [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]
    py = L.protected_vaults(dict(ENV, USERPROFILE=str(sandbox), MERIDIAN_MEM_EXTRA_PROFILES=str(tmp_path / "real profile")))
    # (the real known folder and User scope on this machine may add to either side, so: contained, not equal)
    assert _keys(py) == _keys([prot]) <= _keys(ps)


def test_plain_path_turns_an_admin_share_into_its_drive_path():
    assert L._plain_path("\\\\localhost\\C$\\a b\\c") == "C:\\a b\\c"
    assert L._plain_path("\\\\LOCALHOST\\d$") == "D:\\"
    assert L._plain_path("\\\\127.0.0.1\\C$\\x") == "C:\\x"
    assert L._plain_path("\\\\server\\share\\x") == "\\\\server\\share\\x"      # a real share is left alone
    assert L._plain_path("\\\\localhost\\data\\x") == "\\\\localhost\\data\\x"   # not an admin share
    assert L._plain_path("\\\\?\\C:\\x") == "C:\\x"


# --- an isolated run reads no settings.json ----------------------------------------------------

def test_isolated_protected_vaults_ignore_settings_json(prot, tmp_path):
    env = dict(ENV, **_settings(tmp_path / "profile", {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}}))
    assert _keys(L.protected_vaults(env)) == _keys([prot])
    assert L.protected_vaults(dict(env, MERIDIAN_MEM_ISOLATED="1")) == []
    assert L.protected_vaults(env, isolated=True) == []
    other = tmp_path / "other"
    other.mkdir()
    both = dict(env, MERIDIAN_MEM_PROTECTED_VAULTS=str(other))
    assert _keys(L.protected_vaults(both, isolated=True)) == _keys([other])


def test_an_isolated_arm_with_no_protected_list_is_refused(tmp_path):
    arm = tmp_path / "fixture vault"
    arm.mkdir()
    with pytest.raises(L.LaunchError, match="no protected vault"):
        L._check_arm_vault(arm, dict(ENV), isolated=True)
    other = tmp_path / "other"
    other.mkdir()
    L._check_arm_vault(arm, dict(ENV, MERIDIAN_MEM_PROTECTED_VAULTS=str(other)), isolated=True)
    L._check_arm_vault(arm, dict(ENV))  # not isolated: an empty set is still legal


def test_powershell_and_python_agree_on_the_no_settings_set(prot, tmp_path):
    """Get-ProtectedRoots -NoSettings and protected_vaults(isolated=True): the env list only, no settings.json."""
    if sys.platform != "win32":
        pytest.skip("PowerShell side is Windows only")
    script = Path(L.__file__).resolve().parents[2] / "windows" / "capture" / "brain-capture.ps1"
    listed = tmp_path / "listed vault"
    listed.mkdir()
    profile = tmp_path / "profile"
    env = dict(os.environ, BRAIN_PROTECTED_VAULTS="", MERIDIAN_MEM_PROTECTED_VAULTS=str(listed),
               **_settings(profile, {"env": {"OBSIDIAN_VAULT_PATH": str(prot)}}))
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           f". '{script}' -Lib; Get-ProtectedRoots -NoSettings"],
                          capture_output=True, text=True, env=env, timeout=120)
    ps = [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]
    py = L.protected_vaults(dict(ENV, USERPROFILE=str(profile), MERIDIAN_MEM_PROTECTED_VAULTS=str(listed)),
                            isolated=True)
    assert _keys(py) == _keys([listed])  # settings.json is not read: the vault it names is not in the set
    assert _keys(py) <= _keys(ps) and _keys([prot]).isdisjoint(_keys(ps))


# --- CLAUDE_CONFIG_DIR: Claude Code's settings.json is there when it is set -------------------------------------

def _config_dir(folder: Path, vault: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(json.dumps({"env": {"MERIDIAN_MEM_VAULT_PATH": str(vault)}}),
                                          encoding="utf-8")
    return folder


def test_the_claude_config_dir_settings_json_names_a_vault(prot, tmp_path):
    cfg = _config_dir(tmp_path / "moved profile", prot)
    assert _keys(L.protected_vaults(dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)))) == _keys([prot])
    assert L.protected_vaults(dict(ENV, CLAUDE_CONFIG_DIR=str(cfg)), isolated=True) == []


def test_powershell_and_python_both_read_the_claude_config_dir_settings(prot, tmp_path):
    if sys.platform != "win32":
        pytest.skip("PowerShell side is Windows only")
    script = Path(L.__file__).resolve().parents[2] / "windows" / "capture" / "brain-capture.ps1"
    cfg = _config_dir(tmp_path / "moved profile", prot)
    sandbox = tmp_path / "sandbox profile"
    sandbox.mkdir()
    env = dict(os.environ, BRAIN_PROTECTED_VAULTS="", MERIDIAN_MEM_PROTECTED_VAULTS="", USERPROFILE=str(sandbox),
               CLAUDE_CONFIG_DIR=str(cfg))
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           f". '{script}' -Lib; Get-ProtectedRoots"],
                          capture_output=True, text=True, env=env, timeout=120)
    ps = [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]
    py = L.protected_vaults(dict(ENV, USERPROFILE=str(sandbox), CLAUDE_CONFIG_DIR=str(cfg)))
    # (the real known folder and User scope on this machine may add to either side, so: contained, not equal)
    assert _keys(py) == _keys([prot]) <= _keys(ps)
