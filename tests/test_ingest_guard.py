"""scripts/ingest/guard.py: which paths each ingest actor may write."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ingest.guard import GuardError, check_write
from scripts.vault_layout import SOURCES_LIBRARY


@pytest.fixture
def vault(tmp_path):
    base = tmp_path / "vault"
    for sub in ("Knowledge/Color Grading", "Sources/Library", ".claude-runs", ".git"):
        (base / sub).mkdir(parents=True)
    return base


def _refused(vault, rel, actor, match=None):
    with pytest.raises(GuardError, match=match):
        check_write(vault, rel, actor)


def _link(link: Path, target: Path) -> None:
    """A directory junction on Windows, a symlink elsewhere; skip when neither can be made."""
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                              capture_output=True, text=True)
        if made.returncode != 0:
            pytest.skip("cannot create a junction here")
    else:
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            pytest.skip("cannot create a symlink here")


def test_constant_value():
    assert SOURCES_LIBRARY == "Sources/Library"


# --- fetch ---------------------------------------------------------------

def test_fetch_may_create_a_file_in_a_new_source_folder(vault):
    out = check_write(vault, "Sources/Library/color-grading/vid1/source.md", "fetch")
    assert out == vault.resolve() / "Sources" / "Library" / "color-grading" / "vid1" / "source.md"


def test_fetch_may_create_a_chapter_part(vault):
    check_write(vault, "Sources/Library/manuals/book/01-intro/02-setup.md", "fetch")


@pytest.mark.parametrize("rel", [
    "Sources/Library/source.md",                  # no domain/source folder
    "Sources/Library/color-grading/source.md",    # no source folder
    "Sources/inbox/x.md",
    "Knowledge/Color Grading/page.md",
    "log.md",
    ".git/config",
    ".claude-runs/ingest/x.jsonl",
    "Sources/Library",
    "Sources/Library/d/s",
])
def test_fetch_refused_outside_a_source_folder(vault, rel):
    _refused(vault, rel, "fetch")


def test_fetch_never_overwrites(vault):
    f = vault / "Sources" / "Library" / "d" / "s" / "source.md"
    f.parent.mkdir(parents=True)
    f.write_text("raw", encoding="utf-8")
    with pytest.raises(GuardError, match="exists"):
        check_write(vault, "Sources/Library/d/s/source.md", "fetch")
    check_write(vault, "Sources/Library/d/s/cues.tsv", "fetch")  # a sibling that is new


# --- fold ----------------------------------------------------------------

def test_fold_may_write_a_top_level_page(vault):
    out = check_write(vault, "Knowledge/Color Grading/Scopes.md", "fold")
    assert out == vault.resolve() / "Knowledge" / "Color Grading" / "Scopes.md"


def test_fold_may_edit_an_existing_page(vault):
    page = vault / "Knowledge" / "Color Grading" / "Color Grading.md"
    page.write_text("hub", encoding="utf-8")
    check_write(vault, "Knowledge/Color Grading/Color Grading.md", "fold")


@pytest.mark.parametrize("rel", [
    "Knowledge/Color Grading/sub/Page.md",        # not top level
    "Knowledge/Color Grading/page.txt",           # not .md
    "Knowledge/Color Grading/page.md.exe",
    "Knowledge/Page.md",                          # no domain folder
    "Knowledge/Skills/x/SKILL.md",
    "Knowledge/Skills/x.md",
    "Knowledge/Bad$Domain/Page.md",               # domain charset
    "Sources/Library/d/s/source.md",
    "Sources/inbox/x.md",
    "log.md",
    "_system/Bases/x.md",
    ".git/hooks/pre-commit",
    ".git/config",
    ".claude-runs/ingest/d.jsonl",
    "Projects/p.md",
])
def test_fold_refused(vault, rel):
    _refused(vault, rel, "fold")


# --- mcp -----------------------------------------------------------------

@pytest.mark.parametrize("rel", [
    "Projects/p.md",
    "Knowledge/Color Grading/Scopes.md",
    "Sources/inbox/note.md",
    "Sources/Sessions/s.md",
    "log.md",
])
def test_mcp_may_write_ordinary_notes(vault, rel):
    check_write(vault, rel, "mcp")


@pytest.mark.parametrize("rel", [
    "Sources/Library/d/s/source.md",
    "Sources/Library",
    "Sources/Library/new.md",
    ".claude-runs/ingest/d.jsonl",
    ".claude-runs",
    ".git/config",
    ".git/hooks/pre-commit",
])
def test_mcp_refused(vault, rel):
    _refused(vault, rel, "mcp")


# --- path tricks ----------------------------------------------------------

@pytest.mark.parametrize("actor,rel", [
    ("fetch", "Sources/Library/d/../../../outside.md"),
    ("fetch", "Sources/Library/d/s/../../../../outside.md"),
    ("fold", "Knowledge/Color Grading/../../outside.md"),
    ("fold", "Knowledge/Color Grading/../../Sources/Library/d/s/source.md"),
    ("mcp", "Projects/../../outside.md"),
    ("mcp", "Projects/../.git/config"),
    ("mcp", "Projects/../Sources/Library/d/s/source.md"),
])
def test_dotdot_refused(vault, actor, rel):
    _refused(vault, rel, actor)


@pytest.mark.parametrize("actor", ["fetch", "fold", "mcp"])
def test_absolute_and_drive_paths_refused(vault, actor, tmp_path):
    for rel in (str(tmp_path / "x.md"), "/etc/x.md", "C:/x.md", "C:x.md", "//host/share/x.md"):
        _refused(vault, rel, actor)


@pytest.mark.parametrize("rel", [
    "sources/library/d/s/source.md",
    "SOURCES/LIBRARY/d/s/source.md",
    "Sources/LIBRARY/x.md",
    ".GIT/config",
    ".Claude-Runs/x.md",
    ".git./config",
    ".git /config",
    "Sources/Library./d/s/x.md",
    "Sources\\Library\\d\\s\\source.md",
    ".git::$DATA/config",
])
def test_mcp_case_and_spelling_variants_refused(vault, rel):
    _refused(vault, rel, "mcp")


def test_fold_case_variant_of_domain_folder_is_normalised(vault):
    out = check_write(vault, "knowledge/color grading/Scopes.md", "fold")
    assert out.parts[-3:] == ("Knowledge", "Color Grading", "Scopes.md")


def test_fold_case_variant_of_forbidden_zone_refused(vault):
    _refused(vault, "sources/LIBRARY/d/s/source.md", "fold")


def test_backslash_spelling_of_a_good_path_is_read_as_separators(vault):
    check_write(vault, "Knowledge\\Color Grading\\Scopes.md", "fold")


def test_junction_out_of_the_vault_refused(vault, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _link(vault / "Knowledge" / "Escape", outside)
    for actor in ("fold", "mcp"):
        _refused(vault, "Knowledge/Escape/Page.md", actor)


def test_junction_into_the_library_refused_for_mcp_and_fold(vault):
    target = vault / "Sources" / "Library"
    _link(vault / "Knowledge" / "Sneaky", target)
    for actor in ("fold", "mcp"):
        _refused(vault, "Knowledge/Sneaky/source.md", actor)


@pytest.mark.parametrize("look, real", [
    ("Epi\u017fodes", "Episodes"),  # long s: casefolds to s
    ("\u212anots", "Knots"),  # Kelvin sign: casefolds to k
])
def test_a_case_fold_look_alike_link_is_seen_as_a_link(vault, look, real):
    # NTFS keeps these names apart from the plain spelling, so a folder of that name can be a link to
    # the real one; a comparison by casefold would take the link's target for the written path.
    (vault / "Sources" / real).mkdir(parents=True)
    _link(vault / "Sources" / look, vault / "Sources" / real)
    _refused(vault, f"Sources/{look}/x.md", "mcp", match="link")


def test_a_real_folder_with_a_look_alike_name_is_its_own_folder(vault):
    look = vault / "Sources" / "Epi\u017fodes"
    try:
        look.mkdir(parents=True)
        (vault / "Sources" / "Episodes").mkdir()
    except FileExistsError:
        pytest.skip("this file system folds the long s into s")
    out = check_write(vault, "Sources/Epi\u017fodes/x.md", "mcp")
    assert out.parent.name == "Epi\u017fodes"


def test_ascii_case_variants_still_pass_the_link_check(vault):
    out = check_write(vault, "KNOWLEDGE/color grading/x.md", "mcp")
    assert out.parts[-3:] == ("Knowledge", "Color Grading", "x.md")


def test_junction_into_git_refused_for_mcp(vault):
    _link(vault / "Projects", vault / ".git")
    _refused(vault, "Projects/config", "mcp")


def test_junction_inside_the_source_folder_refused_for_fetch(vault, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    lib = vault / "Sources" / "Library" / "d"
    lib.mkdir()
    _link(lib / "s", outside)
    _refused(vault, "Sources/Library/d/s/source.md", "fetch")


def test_vault_itself_may_be_reached_through_a_link(vault, tmp_path):
    alias = tmp_path / "alias"
    _link(alias, vault)
    out = check_write(alias, "Knowledge/Color Grading/Scopes.md", "fold")
    assert out == vault.resolve() / "Knowledge" / "Color Grading" / "Scopes.md"


# --- misc ----------------------------------------------------------------

def test_unknown_actor_refused(vault):
    _refused(vault, "Projects/p.md", "root")


@pytest.mark.parametrize("rel", ["", ".", "Projects/", "Projects/\x00.md"])
def test_empty_and_odd_paths_refused(vault, rel):
    _refused(vault, rel, "mcp")


def test_guard_error_is_a_value_error():
    assert issubclass(GuardError, ValueError)


def test_import_pulls_in_no_vault_engine_or_server():
    code = (
        "import sys, scripts.ingest.guard;"
        "bad=[m for m in ('scripts.vault_ops','vault_ops','server','scripts.server') if m in sys.modules];"
        "sys.exit(1 if bad else 0)"
    )
    res = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1])
    assert res.returncode == 0


# --- config paths, reserved names, exclusive create ---

@pytest.mark.parametrize("rel", [
    ".claude/settings.json",
    ".claude/hooks/x.py",
    ".CLAUDE/settings.json",
    ".obsidian/plugins/p/main.js",
    ".Obsidian/app.json",
    ".gitignore",
    ".GitIgnore",
])
def test_mcp_refuses_tool_config_paths(vault, rel):
    _refused(vault, rel, "mcp")


def test_mcp_still_writes_lookalikes(vault):
    for rel in ("Projects/.gitignore", "Projects/.claude/x.md", "claude/x.md", ".gitignored/x.md"):
        check_write(vault, rel, "mcp")


@pytest.mark.parametrize("name", [
    "CON", "con", "PRN", "AUX", "NUL", "COM1", "com9", "LPT1", "lpt9", "CONIN$", "CONOUT$",
    "CON.md", "nul.txt", "COM1.tar.gz",
])
@pytest.mark.parametrize("actor,tpl", [
    ("mcp", "Projects/{}"),
    ("mcp", "Projects/{}/x.md"),
    ("fold", "Knowledge/Color Grading/{}"),
    ("fetch", "Sources/Library/d/s/{}"),
    ("fetch", "Sources/Library/d/{}/x.md"),
])
def test_reserved_device_names_refused(vault, name, actor, tpl):
    _refused(vault, tpl.format(name), actor, match="reserved")


def test_names_that_only_contain_a_reserved_word_are_fine(vault):
    for name in ("CONSOLE.md", "COM10.md", "console", "nullable.md", "COM.md"):
        check_write(vault, f"Projects/{name}", "mcp")


def test_create_exclusive_writes_once(vault):
    from scripts.ingest.guard import create_exclusive

    out = create_exclusive(vault, "Sources/Library/d/s/source.md", b"raw")
    assert out.read_bytes() == b"raw"
    _refused(vault, "Sources/Library/d/s/source.md", "fetch", match="exists")
    with pytest.raises(GuardError):
        create_exclusive(vault, "Sources/Library/d/s/source.md", b"again")
    assert out.read_bytes() == b"raw"


def test_create_exclusive_refuses_what_the_guard_refuses(vault):
    from scripts.ingest.guard import create_exclusive

    with pytest.raises(GuardError):
        create_exclusive(vault, "Sources/inbox/x.md", b"x")


def test_create_exclusive_catches_a_swap_after_the_check(vault, tmp_path, monkeypatch):
    """A folder turned into a junction between check and create must not let the write escape."""
    import scripts.ingest.guard as g

    outside = tmp_path / "outside"
    outside.mkdir()
    real_check = g.check_write

    def swapping_check(v, rel, actor):
        out = real_check(v, rel, actor)
        _link(Path(v) / "Sources" / "Library" / "d", outside)
        return out

    monkeypatch.setattr(g, "check_write", swapping_check)
    with pytest.raises(GuardError):
        g.create_exclusive(vault, "Sources/Library/d/s/source.md", b"x")
    assert list(outside.rglob("*")) == []


def test_docstring_states_the_caller_contract():
    import scripts.ingest.guard as g

    doc = g.__doc__
    assert "exclusive create" in doc and "exist_ok=False" in doc and "re-check" in doc


# --- Windows extended path forms ------------------------------------

def _resolve_as(monkeypatch, name, form):
    """Make Path.resolve return `form(real)` for files called `name`, as Windows can mid-create."""
    plain = Path.resolve

    def resolve(self, strict=False):
        real = plain(self, strict)
        return Path(form(real)) if real.name == name else real

    monkeypatch.setattr(Path, "resolve", resolve)


EXTENDED = r"\\?" + "\\"  # the four characters \\?\
DEVICE = r"\\." + "\\"  # \\.\
VOLUME = EXTENDED + "Volume{0b1c2d3e-0000-0000-0000-000000000000}" + "\\"
WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="extended path forms are Windows only")


@WINDOWS_ONLY
def test_an_extended_drive_form_inside_the_vault_is_allowed(vault, monkeypatch):
    _resolve_as(monkeypatch, "x.md", lambda real: EXTENDED + str(real))
    out = check_write(vault, "Knowledge/x.md", "mcp")
    assert str(out) == str(vault.resolve() / "Knowledge" / "x.md")
    assert not str(out).startswith(EXTENDED)


@WINDOWS_ONLY
def test_an_extended_form_pointing_outside_is_refused(vault, monkeypatch, tmp_path):
    outside = tmp_path / "elsewhere" / "x.md"
    _resolve_as(monkeypatch, "x.md", lambda real: EXTENDED + str(outside))
    _refused(vault, "Knowledge/x.md", "mcp")


@WINDOWS_ONLY
@pytest.mark.parametrize("rel", ["Sources/Library/d/s/x.md", ".claude-runs/x.md", ".git/x.md"])
def test_an_extended_form_into_a_refused_tree_is_still_refused(vault, monkeypatch, rel):
    _resolve_as(monkeypatch, "x.md", lambda real: EXTENDED + str(real))
    _refused(vault, rel, "mcp")


@WINDOWS_ONLY
@pytest.mark.parametrize("form", [
    lambda real: DEVICE + str(real),
    lambda real: VOLUME + str(real)[3:],
], ids=["device", "volume-guid"])
def test_device_and_volume_forms_are_refused(vault, monkeypatch, form):
    _resolve_as(monkeypatch, "x.md", form)
    _refused(vault, "Knowledge/x.md", "mcp")


@WINDOWS_ONLY
def test_plain_form_rewrites_only_the_drive_and_unc_extended_forms():
    from scripts.ingest.guard import _plain

    assert str(_plain(Path(EXTENDED + r"C:\v\a.md"))) == r"C:\v\a.md"
    assert str(_plain(Path(EXTENDED + r"UNC\srv\share\a.md"))) == r"\\srv\share\a.md"
    for kept in (DEVICE + r"C:\v\a.md", VOLUME + r"v\a.md"):
        assert str(_plain(Path(kept))) == str(Path(kept))
