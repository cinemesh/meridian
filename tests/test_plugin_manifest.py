"""The plugin's identity files agree with each other and with what the repo ships.

Claude Code reads `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`; uv reads
`pyproject.toml` and `uv.lock`. These checks keep the four in step: one name, one version, an MCP
launch line that pins its `mcp` and points at a server that exists, hook commands that name files
the plugin carries, and a dependency list that is exactly what the shipped Python imports.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tomllib

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / ".claude-plugin" / "plugin.json"
MARKET = REPO / ".claude-plugin" / "marketplace.json"
PYPROJECT = REPO / "pyproject.toml"
HOOKS = REPO / "hooks" / "hooks.json"

PLUGIN_ID = "meridian-memory"
ROOT_VAR = "${CLAUDE_PLUGIN_ROOT}/"
# Folders whose Python files ship with the plugin (tests and dev tools do not).
SHIPPED = ("hooks", "scripts", "integrations", "windows")
# Import name -> distribution name, where the two differ.
DIST_FOR = {"yaml": "pyyaml", "youtube_transcript_api": "youtube-transcript-api"}
# Features that left the plugin; a keyword must not promise them.
GONE = ("crew", "codex", "multi-agent")


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def plugin() -> dict:
    return _json(PLUGIN)


@pytest.fixture(scope="module")
def market() -> dict:
    return _json(MARKET)


@pytest.fixture(scope="module")
def project() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def entry(market) -> dict:
    found = [p for p in market["plugins"] if p["name"] == PLUGIN_ID]
    assert len(found) == 1, market["plugins"]
    return found[0]


# --- one name, one version -------------------------------------------------------------------


def test_every_identity_file_carries_the_plugin_id(plugin, market, entry, project):
    assert plugin["name"] == PLUGIN_ID
    assert market["name"] == PLUGIN_ID
    assert entry["name"] == PLUGIN_ID
    assert project["project"]["name"] == PLUGIN_ID


def test_one_version_everywhere(plugin, market, entry, project):
    versions = {plugin["version"], entry["version"], market["metadata"]["version"],
                project["project"]["version"]}
    assert len(versions) == 1, versions
    assert re.fullmatch(r"\d+\.\d+\.\d+", plugin["version"])


def test_the_marketplace_entry_matches_the_plugin(plugin, entry):
    for key in ("name", "version", "license", "author"):
        assert entry.get(key) == plugin.get(key), key
    assert entry.get("homepage") == plugin.get("homepage")


def test_licence_is_mit_and_the_file_is_there(plugin, entry):
    assert plugin["license"] == entry["license"] == "MIT"
    assert (REPO / "LICENSE").is_file()


def test_the_marketplace_lists_one_plugin_at_its_root(market, entry):
    assert len(market["plugins"]) == 1
    assert entry["source"] == "./"
    assert market["owner"]["name"]


def test_keywords_promise_nothing_that_is_gone(entry):
    words = [k.lower() for k in entry["keywords"]]
    assert words and len(set(words)) == len(words)
    assert not [k for k in words if any(g in k for g in GONE)]


def test_descriptions_are_ascii_and_one_line(plugin, market, entry, project):
    for text in (plugin["description"], market["metadata"]["description"], entry["description"],
                 project["project"]["description"]):
        assert text.strip() and "\n" not in text
        assert text.isascii(), text


# --- what the manifest points at ---------------------------------------------------------------


def test_commands_folder_holds_every_command_file(plugin):
    folder = (REPO / plugin["commands"]).resolve()
    assert folder.is_dir()
    files = sorted(REPO.glob("commands/*.md"))
    assert files, "no command files"
    for f in files:
        assert f.resolve().parent == folder, f


def test_the_mcp_server_launch_pins_mcp_and_names_a_real_server(plugin):
    servers = plugin["mcpServers"]
    assert list(servers) == ["vault"]
    vault = servers["vault"]
    assert vault["command"] == "uv"
    args = vault["args"]
    assert "--no-project" in args
    assert args[args.index("--with") + 1] == "mcp<2"
    assert args[args.index("--python") + 1] == "3.13"
    assert args[args.index("--directory") + 1] == "${CLAUDE_PLUGIN_ROOT}"
    script = [a for a in args if a.startswith(ROOT_VAR)]
    assert len(script) == 1 and args[-1] == script[0]
    assert (REPO / script[0][len(ROOT_VAR):]).is_file()


def _hook_commands() -> list[str]:
    data = _json(HOOKS)
    return [h["command"] for groups in data["hooks"].values() for g in groups for h in g["hooks"]
            if h.get("type") == "command"]


def test_each_hook_command_names_a_file_the_plugin_ships():
    commands = _hook_commands()
    assert commands
    for cmd in commands:
        paths = re.findall(re.escape(ROOT_VAR) + r"([^\s\"']+)", cmd)
        assert paths, cmd
        for rel in paths:
            assert (REPO / rel).is_file(), cmd


def test_the_manifest_leaves_hooks_to_the_default_file(plugin):
    # Claude Code loads hooks/hooks.json by itself; naming it again would load it twice.
    assert "hooks" not in plugin


_UNPINNED_MCP = re.compile(r"""(?:--with[\s=]+|pip install\s+|uv add\s+)["']?mcp(?![<>=~!\w-])""")


def test_no_tracked_file_installs_mcp_unpinned():
    hits = []
    for rel in _tracked():
        path = REPO / rel
        if rel == "tests/test_plugin_manifest.py" or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:4096]:
            continue
        for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            if _UNPINNED_MCP.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:120]}")
    assert hits == []


@pytest.mark.parametrize("line,bad", [
    ("uv run --with mcp python server.py", True),
    ('uv run --with "mcp" python', True),
    ("pip install mcp", True),
    ('uv run --with "mcp<2" python', False),
    ('uv run --with "mcp>=1,<2" pytest', False),
    ("uv run --with mcp-proxy x", False),
])
def test_the_unpinned_mcp_pattern(line, bad):
    assert bool(_UNPINNED_MCP.search(line)) is bad


# --- pyproject: settings and dependencies ---------------------------------------------------------


def test_pytest_and_ruff_settings(project):
    pt = project["tool"]["pytest"]["ini_options"]
    assert pt["testpaths"] == ["tests"]
    assert pt["pythonpath"] == ["."]
    ruff = project["tool"]["ruff"]
    assert ruff["line-length"] == 100
    assert ruff["target-version"] == "py310"
    assert sorted(ruff["lint"]["select"]) == ["F", "I", "PTH"]


def test_the_dev_group_carries_pytest(project):
    assert any(_dist(d) == "pytest" for d in project["dependency-groups"]["dev"])


def test_the_embed_extra_carries_fastembed(project):
    assert any(_dist(d) == "fastembed" for d in project["project"]["optional-dependencies"]["embed"])


def _dist(requirement: str) -> str:
    return re.split(r"[<>=!~;\[\s]", requirement, maxsplit=1)[0].strip().lower().replace("_", "-")


def _tracked() -> list[str]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not on PATH")
    out = subprocess.run([git, "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def _local_modules() -> set[str]:
    """Module and package names the repo itself provides (tracked files only, so a local .venv
    cannot hide a third-party import)."""
    names: set[str] = set()
    for rel in _tracked():
        parts = Path(rel).parts
        names.update(parts[:-1])
        if rel.endswith(".py"):
            names.add(Path(rel).stem)
    return names


def _third_party_imports() -> dict[str, set[str]]:
    """Import name -> the shipped files that import it, for every import outside the standard
    library and the repo itself."""
    local = _local_modules()
    found: dict[str, set[str]] = {}
    for folder in SHIPPED:
        for path in (REPO / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    top = name.split(".")[0]
                    if top in sys.stdlib_module_names or top in local or top == "__future__":
                        continue
                    found.setdefault(top, set()).add(str(path.relative_to(REPO)))
    return found


def test_declared_dependencies_are_exactly_what_the_shipped_code_imports(project):
    imported = {DIST_FOR.get(name, name).lower() for name in _third_party_imports()}
    assert imported, "the scan found no third-party import; it is broken"
    declared = {_dist(d) for d in project["project"]["dependencies"]}
    for extra in project["project"].get("optional-dependencies", {}).values():
        declared |= {_dist(d) for d in extra}
    assert sorted(imported - declared) == [], "imported but not declared"
    assert sorted(declared - imported) == [], "declared but never imported"


def test_the_mcp_pin_in_pyproject_matches_the_launch_line(project, plugin):
    mcp = [d for d in project["project"]["dependencies"] if _dist(d) == "mcp"]
    assert len(mcp) == 1 and "<2" in mcp[0]


# --- the lock ------------------------------------------------------------------------------------


def test_the_lock_names_the_project_at_its_version(project):
    lock = tomllib.loads((REPO / "uv.lock").read_text(encoding="utf-8"))
    own = [p for p in lock["package"] if p["name"] == PLUGIN_ID]
    assert len(own) == 1
    assert own[0]["version"] == project["project"]["version"]


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")
def test_the_lock_is_current():
    run = subprocess.run(["uv", "lock", "--locked", "--python", "3.13", "--directory", str(REPO)],
                         capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
