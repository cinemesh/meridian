"""Tests for scripts/meridian_env.py: the settings lookup, the env-name map and the folder resolvers.

Every test runs with a fake home folder and with every mapped name removed from the process
env, so the machine's own settings never leak in.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import meridian_env  # noqa: E402

from scripts.ingest import launch  # noqa: E402

NAME_PATTERN = r"\b(CEREBRO|BRAIN|OBSIDIAN)_[A-Z0-9_]+"
NEW_DIR = ("meridian-memory",)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fake HOME with nothing configured; returns its path."""
    fake = tmp_path / "home"
    fake.mkdir()
    monkeypatch.setenv("HOME", str(fake))
    monkeypatch.setenv("USERPROFILE", str(fake))
    for old, new in meridian_env.ENV_MAP.items():
        monkeypatch.delenv(old, raising=False)
        monkeypatch.delenv(new, raising=False)
    return fake


def _config_file(home: Path, text: str | bytes, folder=NEW_DIR) -> Path:
    target = home.joinpath(".config", *folder)
    target.mkdir(parents=True, exist_ok=True)
    path = target / ".env"
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8", newline="")
    return path


# --- precedence -------------------------------------------------------------------------------


def test_vault_path_reads_the_old_name_from_the_env(home, monkeypatch):
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", "C:/v")
    assert meridian_env.vault_path() == "C:/v"


def test_vault_path_is_empty_when_nothing_is_set(home):
    assert meridian_env.vault_path() == ""


def test_new_name_beats_old_name_in_the_env(home, monkeypatch):
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", "A")
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", "B")
    assert meridian_env.vault_path() == "A"
    assert meridian_env.env_value("OBSIDIAN_VAULT_PATH") == "A"
    assert meridian_env.env_value("MERIDIAN_MEM_VAULT_PATH") == "A"


def test_old_name_in_the_env_beats_new_name_in_the_file(home, monkeypatch):
    _config_file(home, "MERIDIAN_MEM_VAULT_PATH=C\n")
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", "B")
    assert meridian_env.vault_path() == "B"


def test_old_name_in_the_file_alone_is_read(home):
    _config_file(home, "OBSIDIAN_VAULT_PATH=D\n")
    assert meridian_env.vault_path() == "D"
    assert meridian_env.env_value("MERIDIAN_MEM_VAULT_PATH") == "D"


def test_new_name_beats_old_name_in_the_file(home):
    _config_file(home, "MERIDIAN_MEM_VAULT_PATH=new\nOBSIDIAN_VAULT_PATH=old\n")
    assert meridian_env.vault_path() == "new"


def test_blank_env_value_counts_as_missing(home, monkeypatch):
    monkeypatch.setenv("MERIDIAN_MEM_VAULT_PATH", "   ")
    _config_file(home, "MERIDIAN_MEM_VAULT_PATH=E\n")
    assert meridian_env.vault_path() == "E"


def test_values_are_stripped_and_default_is_returned_when_missing(home, monkeypatch):
    monkeypatch.setenv("OBSIDIAN_RECALL_ENABLED", "  0  ")
    assert meridian_env.env_value("OBSIDIAN_RECALL_ENABLED") == "0"
    assert meridian_env.env_value("OBSIDIAN_RECALL_MAX_NOTES", "4") == "4"


def test_unmapped_name_is_read_as_given(home, monkeypatch):
    monkeypatch.setenv("SOME_OTHER_KNOB", "x")
    assert meridian_env.env_value("SOME_OTHER_KNOB") == "x"


@pytest.mark.parametrize("old,new", sorted(meridian_env.ENV_MAP.items()))
def test_each_old_name_set_alone_is_read_under_its_new_name(home, monkeypatch, old, new):
    monkeypatch.setenv(old, "set-" + old.lower())
    assert meridian_env.env_value(new) == "set-" + old.lower()
    assert meridian_env.env_value(old) == "set-" + old.lower()


# --- the config file and folder ---------------------------------------------------------------


def test_new_env_file_override_beats_the_old_one(home, tmp_path, monkeypatch):
    new_file = tmp_path / "new.env"
    old_file = tmp_path / "old.env"
    new_file.write_text("OBSIDIAN_VAULT_PATH=from-new\n", encoding="utf-8")
    old_file.write_text("OBSIDIAN_VAULT_PATH=from-old\n", encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_ENV_FILE", str(new_file))
    monkeypatch.setenv("OBSIDIAN_ENV_FILE", str(old_file))
    assert meridian_env.env_file() == new_file
    assert meridian_env.vault_path() == "from-new"


def test_old_env_file_override_expands_the_home_tilde(home, monkeypatch):
    monkeypatch.setenv("OBSIDIAN_ENV_FILE", "~/x.env")
    assert meridian_env.env_file() == home / "x.env"


def test_env_file_defaults_to_the_config_folder(home):
    assert meridian_env.env_file() == meridian_env.config_dir() / ".env"


def test_asking_for_the_config_folder_does_not_make_it(home):
    assert meridian_env.config_dir() == home.joinpath(".config", *NEW_DIR)
    assert not (home / ".config").exists()


def test_file_parsing_keeps_only_well_formed_assignments(home):
    text = '\ufeffexport K="v"\r\nK2=\'w\'\r\n# c\r\nnoequals\r\n=x\r\n\r\n'
    path = _config_file(home, text)
    assert meridian_env._file_values(path) == {"K": "v", "K2": "w"}
    assert meridian_env.env_value("K") == "v"
    assert meridian_env.env_value("K2") == "w"


def test_file_parsing_spaces_and_last_assignment_wins(home):
    _config_file(home, "  K3 =  first \nK3=second\nK4='\"inner\"'\nK5=\"unmatched'\n")
    assert meridian_env.env_value("K3") == "second"
    assert meridian_env.env_value("K4") == '"inner"'
    assert meridian_env.env_value("K5") == "\"unmatched'"


def test_file_in_place_of_a_folder_gives_no_values(home):
    home.joinpath(".config", *NEW_DIR, ".env").mkdir(parents=True)
    assert meridian_env.vault_path() == ""


def test_missing_file_gives_no_values(home, monkeypatch, tmp_path):
    monkeypatch.setenv("MERIDIAN_MEM_ENV_FILE", str(tmp_path / "nope.env"))
    assert meridian_env.vault_path() == ""


def test_undecodable_file_gives_no_values(home):
    _config_file(home, b"\xff\xfe\x80OBSIDIAN_VAULT_PATH=\xc3\x28zz\x00\x9f\n")
    assert meridian_env.vault_path() == ""


def test_a_line_that_is_not_utf8_is_skipped_alone(home):
    _config_file(home, b"# caf\xe9 notes\nOBSIDIAN_VAULT_PATH=C:/v\nK7=\xff\nK8=ok\n")
    assert meridian_env.vault_path() == "C:/v"
    assert meridian_env.env_value("K7") == ""
    assert meridian_env.env_value("K8") == "ok"


def test_capture_home_ignores_the_config_file(home, tmp_path):
    """Its PowerShell twin reads only the process env, so the config file must not move it."""
    _config_file(home, f"MERIDIAN_MEM_CAPTURE_HOME={tmp_path / 'from-file'}\n")
    assert meridian_env.capture_home() == home.joinpath(".claude", "meridian-memory", "capture")


def test_file_values_are_data_not_commands(home, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _config_file(home, "OBSIDIAN_VAULT_PATH=$(touch pwned)\nK6=`touch pwned2`\n")
    assert meridian_env.vault_path() == "$(touch pwned)"
    assert meridian_env.env_value("K6") == "`touch pwned2`"
    assert not (tmp_path / "pwned").exists()
    assert not (tmp_path / "pwned2").exists()


def test_reading_never_writes_the_process_env(home, monkeypatch):
    import os

    _config_file(home, "OBSIDIAN_VAULT_PATH=D\n")
    before = dict(os.environ)
    meridian_env.vault_path()
    meridian_env.env_value("OBSIDIAN_RECALL_ENABLED")
    assert dict(os.environ) == before


# --- the map ----------------------------------------------------------------------------------


def _names_in_tree() -> set[str]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not on PATH")
    run = subprocess.run(
        [git, "-C", str(REPO), "grep", "-o", "-h", "-E", NAME_PATTERN, "--", "."],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if run.returncode not in (0, 1):
        pytest.skip("not a git checkout: " + run.stderr.strip())
    return {n for n in run.stdout.split() if not n.endswith("_")}


def test_every_env_name_in_the_tree_is_mapped():
    names = _names_in_tree()
    assert names, "the grep found no env names; the pattern or the checkout is wrong"
    missing = sorted(names - set(meridian_env.ENV_MAP))
    assert missing == []


def test_targets_are_unique_and_prefixed():
    targets = list(meridian_env.ENV_MAP.values())
    assert meridian_env.PREFIX == "MERIDIAN_MEM_"
    assert len(set(targets)) == len(targets)
    assert all(t.startswith(meridian_env.PREFIX) for t in targets)
    assert not set(targets) & set(meridian_env.ENV_MAP)


def _rule(old: str) -> str:
    match = re.match(r"(CEREBRO|BRAIN|OBSIDIAN)_(.+)", old)
    assert match, old
    return "MERIDIAN_MEM_" + match.group(2)


def test_targets_follow_the_naming_rule():
    for old, new in meridian_env.ENV_MAP.items():
        if old == "AI_FIRST_SKIP_CHECKS":
            continue
        assert new == _rule(old), old


def test_embed_names_do_not_clash_with_the_meridian_embed_model():
    assert meridian_env.ENV_MAP["CEREBRO_EMBED_MODEL"] == "MERIDIAN_MEM_EMBED_MODEL"
    assert list(meridian_env.ENV_MAP.values()).count("MERIDIAN_MEM_EMBED_MODEL") == 1


# The settings of the old Ollama embedding search (bge-m3), which left with that search: no code
# reads them, so the map has no row for them. Spelled in pieces so the tree grep above skips them.
_OLLAMA_ERA = ["OBSIDIAN_" + rest for rest in (
    "EMBED_BACKEND", "EMBED_EXCLUDE", "EMBED_KEY", "EMBED_MODEL", "EMBED_URL",
    "RRF_LEX_DEPTH", "RRF_SEMANTIC_WEIGHT", "SEARCH_SEMANTIC")]


def test_the_ollama_embedding_settings_are_gone():
    assert sorted(set(_OLLAMA_ERA) & set(meridian_env.ENV_MAP)) == []
    assert not [t for t in meridian_env.ENV_MAP.values() if "OLLAMA" in t]


def test_skip_checks_extra_row(home, monkeypatch):
    assert meridian_env.ENV_MAP["AI_FIRST_SKIP_CHECKS"] == "MERIDIAN_MEM_SKIP_CHECKS"
    monkeypatch.setenv("AI_FIRST_SKIP_CHECKS", "R4")
    assert meridian_env.env_value("MERIDIAN_MEM_SKIP_CHECKS") == "R4"


def test_launcher_env_names_agree_with_the_map():
    for old, new in launch.ENV_NAMES.items():
        assert meridian_env.ENV_MAP.get(old) == new, old


# --- the module itself ------------------------------------------------------------------------


def test_public_interface():
    assert set(meridian_env.__all__) == {
        "ENV_MAP", "PREFIX", "capture_home", "config_dir", "data_dir", "env_file", "env_value",
        "vault_path",
    }


def test_module_imports_only_the_standard_library():
    tree = ast.parse((REPO / "scripts" / "meridian_env.py").read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            imported.add(node.module.split(".")[0])
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)


def test_there_is_one_settings_module():
    assert [p.name for p in sorted((REPO / "scripts").rglob("*_env.py"))] == ["meridian_env.py"]


# --- the capture folder (keyed on ledger/) -------------------------------------------------------

CAPTURE_OLD = (".claude", "brain-capture")
CAPTURE_NEW = (".claude", "meridian-memory", "capture")


def test_capture_home_is_the_new_folder_when_neither_exists(home):
    assert meridian_env.capture_home() == home.joinpath(*CAPTURE_NEW)
    assert not (home / ".claude").exists()


def test_capture_home_is_the_old_folder_while_only_it_exists(home):
    home.joinpath(*CAPTURE_OLD).mkdir(parents=True)
    assert meridian_env.capture_home() == home.joinpath(*CAPTURE_OLD)


def test_capture_home_rules_only_new_folder_keeps_the_old_one(home):
    """A new folder that holds only session-rules.json cannot take over from the ledger's folder."""
    home.joinpath(*CAPTURE_OLD, "ledger").mkdir(parents=True)
    home.joinpath(*CAPTURE_NEW).mkdir(parents=True)
    home.joinpath(*CAPTURE_NEW, "session-rules.json").write_text("{}", encoding="utf-8")
    assert meridian_env.capture_home() == home.joinpath(*CAPTURE_OLD)


def test_capture_home_new_folder_wins_when_both_hold_a_ledger(home):
    home.joinpath(*CAPTURE_OLD, "ledger").mkdir(parents=True)
    home.joinpath(*CAPTURE_NEW, "ledger").mkdir(parents=True)
    assert meridian_env.capture_home() == home.joinpath(*CAPTURE_NEW)


def test_capture_home_new_ledger_beats_a_bare_old_folder(home):
    home.joinpath(*CAPTURE_OLD).mkdir(parents=True)
    home.joinpath(*CAPTURE_NEW, "ledger").mkdir(parents=True)
    assert meridian_env.capture_home() == home.joinpath(*CAPTURE_NEW)


def test_capture_home_env_override_old_name_then_new_name(home, monkeypatch, tmp_path):
    home.joinpath(*CAPTURE_NEW, "ledger").mkdir(parents=True)
    monkeypatch.setenv("BRAIN_CAPTURE_HOME", str(tmp_path / "by-old"))
    assert meridian_env.capture_home() == tmp_path / "by-old"
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(tmp_path / "by-new"))
    assert meridian_env.capture_home() == tmp_path / "by-new"


# --- the data folder (index, models) -------------------------------------------------------------


@pytest.fixture
def local(tmp_path, monkeypatch):
    base = tmp_path / "local"
    base.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(base))
    return base


@pytest.mark.parametrize("leaf", ["index", "models"])
def test_data_dir_is_the_new_folder_when_neither_exists(local, leaf):
    assert meridian_env.data_dir(leaf) == local / "meridian-memory" / leaf
    assert list(local.iterdir()) == []


@pytest.mark.parametrize("leaf", ["index", "models"])
def test_data_dir_keeps_the_old_folder_while_only_it_exists(local, leaf):
    (local / "cerebro" / leaf).mkdir(parents=True)
    assert meridian_env.data_dir(leaf) == local / "cerebro" / leaf


def test_data_dir_prefers_the_new_folder_when_both_exist(local):
    (local / "cerebro" / "index").mkdir(parents=True)
    (local / "meridian-memory" / "index").mkdir(parents=True)
    assert meridian_env.data_dir("index") == local / "meridian-memory" / "index"


def test_data_dir_is_chosen_per_folder(local):
    """A new models folder does not move the index, which still lives only in the old folder."""
    (local / "cerebro" / "index").mkdir(parents=True)
    (local / "meridian-memory" / "models").mkdir(parents=True)
    assert meridian_env.data_dir("index") == local / "cerebro" / "index"
    assert meridian_env.data_dir("models") == local / "meridian-memory" / "models"


def test_data_dir_without_localappdata_uses_the_home_cache(home, monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert meridian_env.data_dir("index") == home / ".cache" / "meridian-memory" / "index"


# --- the PowerShell twin ---------------------------------------------------------------------------

CAPTURE_PS = REPO / "windows" / "capture" / "brain-capture.ps1"


def _ps_rows() -> dict[str, str]:
    """New -> old, as the PowerShell twin's table spells them."""
    text = CAPTURE_PS.read_text(encoding="utf-8")
    block = re.search(r"\$MeridianEnvBefore = @\{(.*?)\n\}", text, re.S)
    assert block, "the PowerShell env table was not found"
    rows = dict(re.findall(r"^\s*(MERIDIAN_MEM_[A-Z0-9_]+) = '([A-Z0-9_]+)'\s*$", block.group(1), re.M))
    assert rows
    return rows


def test_powershell_table_rows_are_rows_of_the_map():
    for new, old in _ps_rows().items():
        assert meridian_env.ENV_MAP.get(old) == new, old


def test_every_powershell_lookup_has_a_row():
    rows = _ps_rows()
    asked = set()
    for path in (REPO / "windows").rglob("*.ps1"):
        if "tests" in path.relative_to(REPO).parts:
            continue  # the shipped scripts; a test may ask for a missing row on purpose
        asked.update(re.findall(r"Get-MeridianEnv '([A-Z0-9_]+)'", path.read_text(encoding="utf-8")))
    assert asked, "no Get-MeridianEnv call found"
    assert sorted(asked - set(rows)) == []


_OLD = r"(?:CEREBRO|BRAIN|OBSIDIAN)_[A-Z0-9_]+"
_OLD_NAME = re.compile(_OLD)


# The guards below hold the rule that old names live only in the fallback tables: an old name may
# appear in shipped code only beside its Meridian name (a fallback pair, a row of a map, a message
# naming both), or where a value is written under it for a child process. Anything else (a constant,
# os.getenv, os.environ[...], "in os.environ", [Environment]::GetEnvironmentVariable, a bare $env:
# read) is a read that skips the new name, and fails here.


def _names(name: str, line: str) -> bool:
    """Whether `line` holds `name` as a whole name (MERIDIAN_MEM_INDEX is not in ..._INDEX_DIR)."""
    return re.search(r"(?<![A-Z0-9_])" + re.escape(name) + r"(?![A-Z0-9_])", line) is not None


def python_old_name_uses(text: str) -> list[str]:
    """`line: name` for each old env name in Python source that is not paired with its new name or
    written for a child (a subscript assignment, or a key of a dict literal)."""
    tree = ast.parse(text)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    lines = text.splitlines()
    bad = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and _OLD_NAME.fullmatch(node.value)):
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.Subscript) and parent.slice is node and isinstance(parent.ctx, ast.Store):
            continue
        if isinstance(parent, ast.Dict) and any(k is node for k in parent.keys):
            continue
        new = meridian_env.ENV_MAP.get(node.value)
        if new and any(_names(new, lines[i]) for i in range(node.lineno - 1, node.end_lineno)):
            continue
        bad.append(f"{node.lineno}: {node.value}")
    return bad


def powershell_old_name_uses(text: str) -> list[str]:
    """The same rule for PowerShell, by line: an old name in code (not a comment line, not the
    $MeridianEnvBefore table) needs its new name on the same line, unless it is a `$env:OLD =`
    write."""
    bad = []
    in_table = False
    for n, line in enumerate(text.splitlines(), 1):
        code = line.strip()
        if code.startswith("$MeridianEnvBefore = @{"):
            in_table = True
            continue
        if in_table:
            in_table = code != "}"
            continue
        if code.startswith("#"):
            continue
        for m in _OLD_NAME.finditer(line):
            name = m.group(0)
            new = meridian_env.ENV_MAP.get(name)
            if new and _names(new, line):
                continue
            if line[:m.start()].endswith("$env:") and re.match(r"\s*=(?!=)", line[m.end():]):
                continue
            bad.append(f"{n}: {name}")
    return bad


def _shipped(pattern: str, folders: tuple[str, ...]) -> list[Path]:
    return [p for folder in folders for p in (REPO / folder).rglob(pattern)
            if "tests" not in p.relative_to(REPO).parts and p.name != "meridian_env.py"]


def test_no_python_code_reads_an_old_name_outside_the_fallback_tables():
    """Old names are read through meridian_env (new name first) or in a pair with the new name."""
    hits = [f"{p.relative_to(REPO)}:{h}" for p in _shipped("*.py", ("hooks", "scripts", "integrations", "windows"))
            for h in python_old_name_uses(p.read_text(encoding="utf-8"))]
    assert hits == []


def test_no_powershell_code_reads_an_old_name_outside_the_fallback_tables():
    """Shipped scripts read through Get-MeridianEnv; they may still write an old name for a child."""
    hits = [f"{p.relative_to(REPO)}:{h}" for p in _shipped("*.ps1", ("windows",))
            for h in powershell_old_name_uses(p.read_text(encoding="utf-8"))]
    assert hits == []


# Each shape of read the guards must catch (the first guards saw only a written-out
# environ.get("OLD")), and the shapes they must let through.
@pytest.mark.parametrize("src", [
    '_N = "CEREBRO_INDEX"\nos.environ.get(_N)\n',
    'import os\nos.getenv("OBSIDIAN_VAULT_PATH")\n',
    'import os\nx = os.environ["BRAIN_CAPTURE_HOME"]\n',
    'import os\nx = os.environ.get("CEREBRO_INDEX", "")\n',
    'import os\non = "BRAIN_CAPTURE_CHILD" in os.environ\n',
    'import os\nos.environ.pop("OBSIDIAN_VAULT_PATH", None)\n',
    'NAMES = ("CEREBRO_INDEX", "MERIDIAN_MEM_INDEX_DIR")\n',
])
def test_the_python_guard_catches_each_kind_of_old_name_read(src):
    assert python_old_name_uses(src)


@pytest.mark.parametrize("src", [
    'INDEX = ("MERIDIAN_MEM_INDEX", "CEREBRO_INDEX")\n',
    'MAP = {"CEREBRO_INDEX": "MERIDIAN_MEM_INDEX"}\n',
    'env = {}\nenv["BRAIN_CAPTURE_CHILD"] = "1"\n',
    'env = {"OBSIDIAN_VAULT_PATH": "v"}\n',
    'doc = "set CEREBRO_INDEX=1 to switch it on"\n',
])
def test_the_python_guard_lets_pairs_maps_and_child_writes_through(src):
    assert python_old_name_uses(src) == []


@pytest.mark.parametrize("src", [
    "$v = [Environment]::GetEnvironmentVariable('BRAIN_CAPTURE_HOME')",
    "$v = [Environment]::GetEnvironmentVariable('OBSIDIAN_VAULT_PATH', 'User')",
    "$n = 'CEREBRO_INDEX'",
    "$both = 'CEREBRO_INDEX', 'MERIDIAN_MEM_INDEX_DIR'",
    "$v = $env:OBSIDIAN_VAULT_PATH",
    "if ($env:BRAIN_CAPTURE_CHILD -eq '1') { }",
    "$v = (Get-Item Env:BRAIN_CAPTURE_HOME).Value",
])
def test_the_powershell_guard_catches_each_kind_of_old_name_read(src):
    assert powershell_old_name_uses(src)


@pytest.mark.parametrize("src", [
    "$env:BRAIN_CAPTURE_CHILD = '1'",
    "foreach ($n in 'MERIDIAN_MEM_VAULT_PATH', 'OBSIDIAN_VAULT_PATH') { }",
    "# the old OBSIDIAN_VAULT_PATH is read second",
    "$MeridianEnvBefore = @{\n  MERIDIAN_MEM_INDEX = 'CEREBRO_INDEX'\n}",
])
def test_the_powershell_guard_lets_pairs_comments_and_child_writes_through(src):
    assert powershell_old_name_uses(src) == []


# --- the renamed modules ---------------------------------------------------------------------------

MCP = REPO / "integrations" / "obsidian-mcp-server"


def test_index_modules_carry_the_meridian_names():
    assert sorted(p.name for p in MCP.glob("meridian_*.py")) == [
        "meridian_embed.py", "meridian_index.py", "meridian_redact.py",
    ]
    assert sorted(MCP.glob("cerebro_*.py")) == []


def test_no_python_file_imports_an_old_module_name():
    hits = []
    for path in REPO.rglob("*.py"):
        if ".venv" in path.parts or ".git" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            hits += [f"{path.relative_to(REPO)}: {n}" for n in names
                     if n.split(".")[0].startswith("cerebro_")
                     or (n.split(".")[-1].endswith("_env") and n.split(".")[-1] != "meridian_env")]
    assert hits == []
