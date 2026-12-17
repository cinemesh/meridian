"""The README and docs/ say what the code does, and name nothing the code lacks.

Each check takes one fact from the code (the commands folder, the MCP server's tools, setup's param
block, the env-name map, the files on disk) and holds the pages to it both ways: a page may not
name a command, tool, switch, setting or path the code lacks, and the reference pages must list
every one of the public ones. Checked pages: README.md, INSTALL_FOR_AGENTS.md, windows/README.md and
docs/*.md, except the ones in NOT_CHECKED.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
# CONTRIBUTING has its own owner. UNPUBLISHED names maintainer notes the public tree leaves out.
NOT_CHECKED = {"docs/CONTRIBUTING.md"}
UNPUBLISHED = ("NOTICE.md", "GO-LIVE.md")
LLM_WIKI_URL = "https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f"
README = "README.md"
ARCHITECTURE = "docs/architecture.md"
INSTALL = "docs/install.md"
WINDOWS = "windows/README.md"
SETTINGS_PAGE = "docs/configuration.md"
SERVER = REPO / "integrations" / "obsidian-mcp-server" / "server.py"
SETUP = REPO / "windows" / "setup.ps1"

sys.path.insert(0, str(REPO / "scripts"))
from meridian_env import ENV_MAP  # noqa: E402

OLD_FOR_NEW = {new: old for old, new in ENV_MAP.items()}


def _pages() -> dict[str, str]:
    """Every checked page, keyed by its repo-relative path."""
    found = {}
    chosen = [REPO / README, REPO / "INSTALL_FOR_AGENTS.md", REPO / WINDOWS,
              *sorted((REPO / "docs").glob("*.md"))]
    for page in chosen:
        rel = page.relative_to(REPO).as_posix()
        if rel not in NOT_CHECKED and page.is_file():
            found[rel] = page.read_text(encoding="utf-8")
    return found


PAGES = _pages()
CHECKED = sorted(PAGES)


def _page(rel: str) -> str:
    assert rel in PAGES, f"{rel} is missing"
    return PAGES[rel]


def _prose(text: str) -> str:
    """The page with each fenced block blanked line for line, so link checks skip examples."""
    kept, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            kept.append("")
        else:
            kept.append("" if fenced else line)
    return "\n".join(kept)


def test_the_reference_pages_exist():
    wanted = {README, "INSTALL_FOR_AGENTS.md", ARCHITECTURE, INSTALL, SETTINGS_PAGE,
              "docs/how-recall-works.md", "docs/capture-and-privacy.md", "docs/faq.md"}
    assert wanted <= set(PAGES), sorted(wanted - set(PAGES))


# ---- commands -------------------------------------------------------------------------------------

SLASH = re.compile(r"/meridian-memory:([a-z0-9][a-z0-9-]*)")
COMMANDS = sorted(p.stem for p in (REPO / "commands").glob("*.md"))


@pytest.mark.parametrize("rel", CHECKED)
def test_each_command_named_has_its_file(rel):
    missing = sorted(set(SLASH.findall(PAGES[rel])) - set(COMMANDS))
    assert not missing, f"{rel} names commands with no commands/<name>.md: {missing}"


def test_architecture_lists_every_command():
    named = set(SLASH.findall(_page(ARCHITECTURE)))
    assert set(COMMANDS) <= named, sorted(set(COMMANDS) - named)


# ---- MCP tools ------------------------------------------------------------------------------------

def _registered_tools() -> set[str]:
    """The functions server.py decorates with mcp.tool."""
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    tools = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            for deco in node.decorator_list:
                target = deco.func if isinstance(deco, ast.Call) else deco
                if isinstance(target, ast.Attribute) and target.attr == "tool":
                    tools.add(node.name)
    return tools


TOOLS = _registered_tools()
TOOL = re.compile(r"\b((?:obsidian|brain|ingest)_[a-z_]+)\b")
FULL_TOOL = re.compile(r"mcp__plugin_meridian-memory_vault__([a-z_]+)")


def test_the_server_registers_tools():
    assert {"obsidian_search", "ingest_plan", "brain_ls"} <= TOOLS, sorted(TOOLS)


@pytest.mark.parametrize("rel", CHECKED)
def test_each_tool_named_is_registered(rel):
    named = set(TOOL.findall(PAGES[rel])) | set(FULL_TOOL.findall(PAGES[rel]))
    unknown = sorted(named - TOOLS)
    assert not unknown, f"{rel} names tools server.py does not register: {unknown}"


def test_architecture_lists_every_tool():
    named = set(TOOL.findall(_page(ARCHITECTURE)))
    assert TOOLS <= named, sorted(TOOLS - named)


# ---- setup switches -------------------------------------------------------------------------------

def _setup_switches() -> set[str]:
    """The parameter names in setup.ps1's param( ... ) block, lower case."""
    text = SETUP.read_text(encoding="utf-8-sig")
    opening = re.search(r"(?im)^param\(", text)
    assert opening, "setup.ps1 has no param block"
    depth, end = 0, opening.end() - 1
    for end in range(opening.end() - 1, len(text)):
        depth += {"(": 1, ")": -1}.get(text[end], 0)
        if depth == 0:
            break
    return {m.lower() for m in re.findall(r"\]\s*\$([A-Za-z][A-Za-z0-9]*)", text[opening.end():end])}


SWITCHES = _setup_switches()
AFTER_SETUP = re.compile(r"setup\.ps1(.*)$", re.M)
DASH_WORD = re.compile(r"(?<![\w-])-([A-Za-z][A-Za-z0-9]*)")


@pytest.mark.parametrize("rel", CHECKED)
def test_each_switch_given_to_setup_is_declared(rel):
    used = {w for tail in AFTER_SETUP.findall(PAGES[rel]) for w in DASH_WORD.findall(tail)}
    unknown = sorted(w for w in used if w.lower() not in SWITCHES)
    assert not unknown, f"{rel} gives setup.ps1 switches it does not declare: {unknown}"


def test_install_page_tables_exactly_the_declared_switches():
    table = {m.lower() for m in re.findall(r"^\| `-([A-Za-z][A-Za-z0-9]*)", _page(INSTALL), re.M)}
    assert table == SWITCHES, (sorted(table - SWITCHES), sorted(SWITCHES - table))


# ---- settings -------------------------------------------------------------------------------------

NEW_ENV = re.compile(r"\bMERIDIAN_MEM_[A-Z0-9_]*[A-Z0-9]\b")
OLD_ENV = re.compile(r"\b(?:OBSIDIAN|CEREBRO|BRAIN)_[A-Z0-9_]*[A-Z0-9]\b|\bAI_FIRST_SKIP_CHECKS\b")
TEST_ONLY_ENV = {"MERIDIAN_MEM_TEST_PRIVATE_TERMS"}  # read by the test suite, not by Meridian
# Read by Meridian under this name only: it never had an old one, so ENV_MAP has no row for it.
NEW_ONLY_ENV = {"MERIDIAN_MEM_EXTRA_PROFILES": ("windows/capture/brain-capture.ps1",
                                                "scripts/ingest/launch.py"),
                "MERIDIAN_MEM_PLUGIN_ROOT": ("windows/scheduled/run-agent.ps1",),
                "MERIDIAN_MEM_ISOLATED": ("scripts/ingest/launch.py",)}


@pytest.mark.parametrize("rel", CHECKED)
def test_each_setting_named_is_in_the_map(rel):
    text = PAGES[rel]
    stray_new = sorted(set(NEW_ENV.findall(text)) - set(OLD_FOR_NEW) - TEST_ONLY_ENV - set(NEW_ONLY_ENV))
    stray_old = sorted(set(OLD_ENV.findall(text)) - set(ENV_MAP))
    assert not stray_new, f"{rel}: MERIDIAN_MEM_ names that are no value of ENV_MAP: {stray_new}"
    assert not stray_old, f"{rel}: old names that are no key of ENV_MAP: {stray_old}"



def test_each_new_only_setting_is_read_where_it_says():
    for name, readers in NEW_ONLY_ENV.items():
        assert name not in OLD_FOR_NEW, name
        for rel in readers:
            assert name in (REPO / rel).read_text(encoding="utf-8-sig"), (name, rel)

def test_settings_page_holds_every_pair_on_one_row():
    rows = [line for line in _page(SETTINGS_PAGE).splitlines() if line.startswith("|")]
    lost = sorted(old for old, new in ENV_MAP.items()
                  if not any(f"`{new}`" in row and f"`{old}`" in row for row in rows))
    assert not lost, f"pairs missing from {SETTINGS_PAGE}: {lost}"


def test_the_settings_page_names_the_config_folder_the_code_reads():
    import meridian_env

    assert "`~/" + "/".join(meridian_env._CONFIG_DIR) + "`" in _page(SETTINGS_PAGE)


OLD_SLASH = re.compile(r"(?<![\w./~-])/obsidian-")


@pytest.mark.parametrize("rel", CHECKED)
def test_old_names_only_where_they_are_explained(rel):
    """No old command names; old setting names only on the settings page, beside the new ones."""
    text = PAGES[rel]
    assert not OLD_SLASH.search(text), f"{rel} shows an old /obsidian- command"
    if rel == SETTINGS_PAGE:
        return
    old = sorted(set(OLD_ENV.findall(text)))
    assert not old, f"{rel} shows old setting names: {old}"


# ---- paths ----------------------------------------------------------------------------------------

TOP = ("commands", "hooks", "scripts", "windows", "integrations", "references", "tests", "docs",
       ".claude-plugin")
REPO_PATH = re.compile(r"`((?:%s)/[^`\s]*)`" % "|".join(re.escape(t) for t in TOP))


def _exists(named: str) -> bool:
    named = named.rstrip("/")
    if "*" in named:
        return any(REPO.glob(named))
    if "<" in named:  # a placeholder such as commands/<name>.md
        return (REPO / named.split("<")[0]).is_dir()
    return (REPO / named).exists()


@pytest.mark.parametrize("rel", CHECKED)
def test_each_repo_path_named_exists(rel):
    missing = sorted({p for p in REPO_PATH.findall(PAGES[rel]) if not _exists(p)})
    assert not missing, f"{rel} names repo paths that do not exist: {missing}"


def _parts() -> list[str]:
    """The files a reader of the architecture page should find there: every module and script."""
    parts = [p for p in REPO.glob("scripts/*.py") if p.name != "__init__.py"]
    parts += [p for p in REPO.glob("hooks/*") if p.is_file()]
    parts += list(REPO.glob("integrations/obsidian-mcp-server/*.py"))
    parts += list(REPO.glob("windows/*.ps1")) + list(REPO.glob("windows/*.py"))
    for sub in ("capture", "scheduled", "tasks"):
        parts += list(REPO.glob(f"windows/{sub}/*.ps1"))
    return sorted(p.relative_to(REPO).as_posix() for p in parts)


def test_architecture_names_every_module_and_script():
    page = _page(ARCHITECTURE)
    unnamed = [p for p in _parts() if f"`{p}`" not in page]
    assert not unnamed, f"{ARCHITECTURE} does not name: {unnamed}"


# ---- README ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("rel", [README, "docs/comparison.md", "site/src/pages/index.md",
                                 "site/src/pages/comparison.md"])
def test_the_llm_wiki_idea_is_credited_with_its_link(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    assert text.count(LLM_WIKI_URL) == 1
    assert re.search(r"Andrej\s+Karpathy", text)
    assert re.search(r"not\s+involved\s+in\s+Meridian", text), "the credit must not read as an endorsement"
    assert not re.search(r"(?i)\bfork(ed)?\b", text), "Meridian is no fork of it"


def test_readme_links_every_public_docs_page():
    readme = _page(README)
    unlinked = [rel for rel in CHECKED if rel.startswith("docs/") and f"]({rel})" not in readme]
    assert not unlinked, unlinked


def test_readme_says_which_systems_it_runs_on():
    assert re.search(r"(?i)macos and linux are not supported", _page(README))


@pytest.mark.parametrize("rel", CHECKED)
def test_no_page_points_at_the_unpublished_files(rel):
    named = [name for name in UNPUBLISHED if name in PAGES[rel]]
    assert not named, f"{rel} names files the public tree does not carry: {named}"


# ---- links ----------------------------------------------------------------------------------------

LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _anchors(page: Path) -> set[str]:
    seen: dict[str, int] = {}
    out = set()
    for line in _prose(page.read_text(encoding="utf-8")).splitlines():
        m = re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            base = _slug(m.group(1))
            n = seen.get(base, 0)
            seen[base] = n + 1
            out.add(base if n == 0 else f"{base}-{n}")
    return out


@pytest.mark.parametrize("rel", CHECKED)
def test_each_relative_link_and_anchor_resolves(rel):
    here = (REPO / rel).parent
    broken = []
    for target in LINK.findall(_prose(PAGES[rel])):
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            continue  # http, https, mailto
        path_part, _, anchor = target.partition("#")
        dest = (here / path_part).resolve() if path_part else REPO / rel
        if not dest.exists():
            broken.append(target)
        elif anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
            broken.append(target)
    assert not broken, f"{rel}: {broken}"


# ---- text -----------------------------------------------------------------------------------------

SESSION_ID = re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
DRAFT_MARK = re.compile(r"\bTODO\b|\bTBD\b|\bFIXME\b|<!--")


@pytest.mark.parametrize("rel", CHECKED)
def test_ascii_only(rel):
    odd = sorted({hex(ord(ch)) for ch in PAGES[rel] if ord(ch) > 127})
    assert not odd, f"{rel} holds non-ASCII characters: {odd}"


@pytest.mark.parametrize("rel", CHECKED)
def test_no_session_ids_or_draft_marks(rel):
    assert not SESSION_ID.findall(PAGES[rel]), rel
    assert not DRAFT_MARK.findall(PAGES[rel]), (rel, DRAFT_MARK.findall(PAGES[rel]))


# ---- the Windows page and the install page agree -----------------------------------------------------

OLD_PATH = re.compile(r"(?<![\w-])second-brain[\\/]|[\\/]second-brain(?![\w@-])")
RUN_LINE = re.compile(r"^\s*(?:git (?:clone|-C|fetch|checkout|pull)\b|powershell\b.*setup\.ps1).*$", re.M)


@pytest.mark.parametrize("rel", CHECKED)
def test_no_page_uses_the_old_folders_or_a_branch_clone(rel):
    assert not OLD_PATH.findall(PAGES[rel]), (rel, OLD_PATH.findall(PAGES[rel]))
    assert "clone -b" not in PAGES[rel], rel


def test_windows_page_runs_setup_and_git_only_as_the_install_page_does():
    install = {line.strip() for line in _page(INSTALL).splitlines()}
    stray = [line.strip() for line in RUN_LINE.findall(_page(WINDOWS)) if line.strip() not in install]
    assert not stray, stray


def test_windows_page_names_the_owner_url_at_most_once():
    assert len(re.findall(r"github\.com/[\w-]+/meridian", _page(WINDOWS))) <= 1


# ---- numbers the pages quote come from the code -----------------------------------------------------

RECALL = REPO / "hooks" / "obsidian-recall.py"
LOADER = REPO / "hooks" / "load_vault_context.py"
INDEX = REPO / "integrations" / "obsidian-mcp-server" / "meridian_index.py"


def _default(path: Path, name: str) -> str:
    """The last number on the line that first assigns `name`: its literal, or the default it falls back to."""
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(rf"\s*{name}\s*=\s*(.*)$", line)
        if m:
            numbers = re.findall(r"(?<![\w.])\d[\d_]*(?:\.\d+)?", m.group(1).split("#")[0])
            assert numbers, (path.name, name, line)
            return numbers[-1].replace("_", "")
    raise AssertionError(f"{name} is not assigned in {path.name}")


CODE = {
    "MAX_CHARS": _default(RECALL, "MAX_CHARS"),
    "MAX_NOTES": _default(RECALL, "MAX_NOTES"),
    "MAX_SOURCES": _default(RECALL, "MAX_SOURCES"),
    "MAX_FACTS": _default(RECALL, "MAX_FACTS"),
    "FACT_CHARS": _default(RECALL, "FACT_CHARS"),
    "MIN_PROMPT_CHARS": _default(RECALL, "MIN_PROMPT_CHARS"),
    "MIN_GATE_IDF": _default(RECALL, "MIN_GATE_IDF"),
    "MIN_NOTES_FOR_IDF_GATE": _default(RECALL, "MIN_NOTES_FOR_IDF_GATE"),
    "DEADLINE_S": _default(RECALL, "DEADLINE_S"),
    "REPEAT_SKIP": _default(RECALL, "REPEAT_SKIP"),
    "REPEAT_KEEP_DAYS": _default(RECALL, "REPEAT_KEEP_DAYS"),
    "CARD_FACTS": _default(RECALL, "CARD_FACTS"),
    "HINT_MIN_MORE": _default(RECALL, "HINT_MIN_MORE"),
    "HINT_MIN_NOTES": _default(RECALL, "HINT_MIN_NOTES"),
    "CAP_BYTES": _default(LOADER, "CAP_BYTES"),
    "EPISODE_SLOTS": _default(INDEX, "EPISODE_SLOTS"),
    "TIE_BAND": _default(INDEX, "TIE_BAND"),
    "FACT_FLOOR": _default(RECALL, "FACT_FLOOR"),
}


def _window() -> str:
    """WINDOW, the hits recall reads (notes first): MAX_NOTES plus a literal."""
    for line in RECALL.read_text(encoding="utf-8").splitlines():
        m = re.match(r"WINDOW\s*=\s*MAX_NOTES\s*\+\s*(\d+)\b", line)
        if m:
            return str(int(CODE["MAX_NOTES"]) + int(m.group(1)))
    raise AssertionError("WINDOW = MAX_NOTES + <n> is not in the recall hook")


CODE["WINDOW"] = _window()
SECONDS = str(int(float(CODE["DEADLINE_S"])))
QUOTED = [
    (README, "at most {MAX_CHARS} characters per prompt"),
    (README, "at most {MAX_NOTES} search hits and {MAX_CHARS} characters"),
    ("docs/how-recall-works.md", "at most {MAX_NOTES} search hits and {MAX_CHARS} characters"),
    ("docs/how-recall-works.md", "shorter than {MIN_PROMPT_CHARS} characters"),
    ("docs/how-recall-works.md", "next {REPEAT_SKIP} prompts"),
    ("docs/how-recall-works.md", "removed after\n{REPEAT_KEEP_DAYS} days"),
    ("docs/how-recall-works.md", "a vault of {MIN_NOTES_FOR_IDF_GATE} notes or more"),
    ("docs/how-recall-works.md", "`MERIDIAN_MEM_RECALL_MIN_IDF` ({MIN_GATE_IDF})"),
    ("docs/how-recall-works.md", "({SECONDS} seconds)"),
    ("docs/how-recall-works.md", "at most {MAX_SOURCES} hits that are left"),
    ("docs/how-recall-works.md", "at most {CARD_FACTS} lines"),
    ("docs/how-recall-works.md", "at least {HINT_MIN_MORE} matching lines in {HINT_MIN_NOTES} or more"),
    ("docs/how-recall-works.md", "| Characters in the whole block | {MAX_CHARS} |"),
    ("docs/how-recall-works.md", "| Search hits shown in one block | {MAX_NOTES} |"),
    ("docs/how-recall-works.md", "| Hits considered after the filters | {MAX_SOURCES} |"),
    ("docs/how-recall-works.md", "| Lines per hit | {MAX_FACTS} |"),
    ("docs/how-recall-works.md", "| Characters per line | {FACT_CHARS}, "),
    ("docs/how-recall-works.md", "at most {CAP_BYTES_COMMA} bytes"),
    ("docs/how-recall-works.md", "the last {EPISODE_SLOTS} places"),
    ("docs/how-recall-works.md", "within {TIE_BAND} of an Episode"),
    ("docs/how-recall-works.md", "Recall reads the top {WINDOW} hits"),
    ("docs/how-recall-works.md", "pushed below the top {WINDOW} hits, up to {WINDOW} of them"),
    ("docs/how-recall-works.md", "the first {WINDOW} hits that are not Episodes"),
    ("docs/how-recall-works.md", "among the first\n  {MAX_SOURCES} remaining notes lead"),
    ("docs/faq.md", "under {MIN_PROMPT_CHARS} characters"),
    ("docs/faq.md", "last {REPEAT_SKIP} prompts"),
    ("docs/faq.md", "about {SECONDS} seconds"),
]
SETTING_DEFAULTS = {
    "MERIDIAN_MEM_RECALL_MAX_CHARS": "MAX_CHARS", "MERIDIAN_MEM_RECALL_MAX_NOTES": "MAX_NOTES",
    "MERIDIAN_MEM_RECALL_MAX_SOURCES": "MAX_SOURCES", "MERIDIAN_MEM_RECALL_MIN_IDF": "MIN_GATE_IDF",
    "MERIDIAN_MEM_RECALL_DEADLINE_S": "DEADLINE_S", "MERIDIAN_MEM_RECALL_CARD_FACTS": "CARD_FACTS",
    "MERIDIAN_MEM_RECALL_HINT_MIN_MORE": "HINT_MIN_MORE",
    "MERIDIAN_MEM_RECALL_HINT_MIN_NOTES": "HINT_MIN_NOTES",
    "MERIDIAN_MEM_EPISODE_SLOTS": "EPISODE_SLOTS", "MERIDIAN_MEM_TIE_BAND": "TIE_BAND",
}


@pytest.mark.parametrize("rel,template", QUOTED)
def test_each_quoted_number_is_the_code_default(rel, template):
    values = dict(CODE, SECONDS=SECONDS, CAP_BYTES_COMMA=f"{int(CODE['CAP_BYTES']):,}")
    phrase = template.format(**values)
    assert phrase in PAGES[rel], f"{rel} should say {phrase!r} (from the code)"


@pytest.mark.parametrize("setting", sorted(SETTING_DEFAULTS))
def test_settings_page_defaults_are_the_code_defaults(setting):
    rows = [line for line in _page(SETTINGS_PAGE).splitlines() if line.startswith(f"| `{setting}` |")]
    assert len(rows) == 1, (setting, rows)
    default = rows[0].split("|")[3]
    assert f"`{CODE[SETTING_DEFAULTS[setting]]}`" in default, (setting, default)


def test_the_weights_table_gives_the_code_defaults(engine):
    vo, _ = engine

    page = PAGES["docs/how-recall-works.md"]
    for note_is, weight in (
            ("A person or an entity", vo._SEARCH_ENTITY_BOOST), ("A journal page", vo._SEARCH_LOG_WEIGHT),
            ("A note that has ended", vo._STATUS_FADE), ("`log.md` and the ingest library", vo._SEARCH_DEWEIGHT_FACTOR),
            ("A note a year old", vo._AFTER_A_YEAR[False]),
            ("The same, when the prompt asks how things stand now", vo._AFTER_A_YEAR[True])):
        assert f"| {note_is} | {weight} |" in page, note_is
    settings = _page(SETTINGS_PAGE)
    for name, weight in (("ENTITY_BOOST", vo._SEARCH_ENTITY_BOOST), ("LOG_WEIGHT", vo._SEARCH_LOG_WEIGHT),
                         ("STATUS_FADE", vo._STATUS_FADE), ("DEWEIGHT", vo._SEARCH_DEWEIGHT_FACTOR)):
        row = next(line for line in settings.splitlines() if f"`MERIDIAN_MEM_SEARCH_{name}`" in line)
        assert f"| `{weight}` |" in row, row


def test_the_weights_section_names_every_other_word_for_a_type(engine):
    page = PAGES["docs/how-recall-works.md"]
    section = page[page.index("### How a note is weighted"):]
    missing = [word for word in engine[0]._SAME_TYPE if f"`{word}`" not in section]
    assert not missing, missing


@pytest.mark.parametrize("rel", ["CLAUDE.md", "docs/CONTRIBUTING.md", "site/src/pages/contributing.md"])
def test_a_contributor_page_names_every_module_the_note_check_imports(rel):
    tree = ast.parse((REPO / "hooks" / "validate_note.py").read_text(encoding="utf-8"))
    used = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    ours = sorted(name for name in used if (REPO / "scripts" / f"{name}.py").is_file())
    text = " ".join((REPO / rel).read_text(encoding="utf-8").split())
    rule = re.search(r"imports (`scripts/.*?), so all (\w+)", text)
    assert rule and re.findall(r"`scripts/(\w+)\.py`", rule.group(1)) == ours
    assert rule.group(2) == {4: "four", 5: "five", 6: "six"}[len(ours) + 1]


# ---- what the pages may not promise -----------------------------------------------------------------


@pytest.mark.parametrize("rel, start, end", [
    ("docs/install.md", "**Scheduled tasks.**", "**Commands**"),
    ("site/src/pages/update-and-remove.md", "**Scheduled tasks.**", "**Commands**"),
    ("site/src/pages/scheduled-passes.md", "Older installs registered four Windows scheduled tasks", "## "),
    ("windows/README.md", "Older installs also registered four Windows scheduled tasks", "## "),
])
def test_a_page_on_the_old_tasks_says_they_run_the_old_runner(rel, start, end):
    # setup.ps1 never changes a scheduled task, and it leaves the old runner folder where it is.
    text = " ".join((REPO / rel).read_text(encoding="utf-8").split())
    tasks = text[text.index(start):]
    tasks = tasks[:tasks.index(end)]
    assert "they keep running the old runner" in tasks
    assert "new `run-agent.ps1`" not in tasks and "new runner" not in tasks and "cannot overlap" not in tasks


OVERCLAIMS = (
    r"(?i)billed per token",
    r"(?i)so it runs on your subscription",
    r"(?i)capture[^.\n]*make no (?:network|model) call",
)


@pytest.mark.parametrize("rel", CHECKED)
def test_no_page_overclaims_billing_or_the_network(rel):
    found = [rx for rx in OVERCLAIMS if re.search(rx, PAGES[rel])]
    assert not found, (rel, found)


def test_privacy_page_says_what_the_api_key_scrub_does_not_cover():
    page = _page("docs/capture-and-privacy.md")
    for needed in ("apiKeyHelper", "CLAUDE_CODE_USE_BEDROCK", "apiKeySource"):
        assert needed in page, needed


def test_recall_page_states_the_notes_first_rules_the_hook_has():
    code = RECALL.read_text(encoding="utf-8")
    page = PAGES["docs/how-recall-works.md"]
    # "half the best line" is FACT_FLOOR; the curated folders are the projects and knowledge rooms.
    assert CODE["FACT_FLOOR"] == "0.5" and page.count("half the best") >= 2
    assert re.search(r"CURATED_DIRS = \(f\"\{_layout\.PROJECTS\}/\", f\"\{_layout\.KNOWLEDGE\}/\"\)", code)
    assert "those in `Projects/` or `Knowledge/`" in page
    assert 'stats.get("note_idf")' in code and "word\nrarity counted over notes alone" in page
