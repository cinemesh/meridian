"""Recall never injects certain places, though search still finds them.

The new places: Sources/Library/ (book parts and cues.tsv), Knowledge/Skills/**/SKILL.md, notes with
`type: hub`, and .claude-runs/. Also: Episodes of an excluded project in either Episode root, the
capture inbox (new and old), and, on the index path, lower-case Episode roots,
junctions or symlinks into Episodes, and `type: episode` copies outside the roots. Each case is
checked on its own, with a control that injects, so no other rule can mask it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "hooks" / "obsidian-recall.py"
ENGINE = REPO / "integrations" / "obsidian-mcp-server"


def _note(vault: Path, rel: str, body: str, kind: str = "concept", extra: str = "") -> Path:
    path = vault / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(f"---\ntype: {kind}\ndate: 2026-11-20\n{extra}---\n\n{body}\n", encoding="utf-8")
    return path


def _env(vault: Path, tmp_path: Path, index: str, home: Path | None = None) -> dict:
    families = ("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_", "BRAIN_")
    env = {name: value for name, value in os.environ.items() if not name.startswith(families)}
    env.update({
        "MERIDIAN_MEM_ENV_FILE": str(tmp_path / "missing" / ".env"),
        "MERIDIAN_MEM_VAULT_PATH": str(vault),
        "MERIDIAN_MEM_RECALL_ENABLED": "1",
        "MERIDIAN_MEM_INDEX": index,
        "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / f"idx-{index}"),
        "MERIDIAN_MEM_EMBED": "0",
        "MERIDIAN_MEM_CAPTURE_HOME": str(home or tmp_path / "capture-home"),
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def _recall(env: dict, prompt: str, cwd: Path) -> tuple[str, int]:
    payload = {"prompt": prompt, "transcript_path": "", "cwd": str(cwd)}
    proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), env=env, cwd=str(cwd),
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr
    if not proc.stdout.strip():
        return "", 0
    return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"], 0


SEARCH = (
    "import json, sys; sys.path[:0] = [sys.argv[1]]; import vault_ops; "
    "print(json.dumps([r['path'] for r in vault_ops.search(sys.argv[2], limit=20, semantic=False, episodes=True)]))"
)


def _search(env: dict, prompt: str) -> list[str]:
    proc = subprocess.run([sys.executable, "-c", SEARCH, str(ENGINE), prompt], env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = tmp_path.joinpath("vault")
    for i in range(8):
        _note(v, f"Knowledge/Filler {i}.md", f"weekly item {i}: meetings, reviews and planning")
    return v


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    plain = tmp_path.joinpath("work", "plainproject")
    plain.mkdir(parents=True)
    return plain


# One prompt per place; each body carries a word found nowhere else in the vault.
PLACES = [
    ("Sources/Library/zorblax-handbook/part-03.md", "concept",
     "Zorblax calibration torque is 42 newton metres on every rig.",
     "what is the zorblax calibration torque on the rig"),
    ("Knowledge/Skills/flombert-deploy/SKILL.md", "skill",
     "Flombert deploys need the blue switch thrown before the push.",
     "how do flombert deploys need the switch thrown"),
    ("Knowledge/Domains/Gravelock.md", "hub",
     "Gravelock hub: links every gravelock decision and gravelock person.",
     "which gravelock decision links matter here"),
]


@pytest.mark.parametrize("index", ["0", "1"])
@pytest.mark.parametrize("rel,kind,body,prompt", PLACES, ids=["library-part", "skill", "hub"])
def test_new_places_are_found_by_search_but_never_injected(vault, tmp_path, workdir, index, rel, kind, body,
                                                           prompt):
    _note(vault, rel, body, kind=kind)
    env = _env(vault, tmp_path, index)
    assert rel in _search(env, prompt)
    text, _ = _recall(env, prompt, workdir)
    assert body.split()[0] not in text
    assert text == ""


@pytest.mark.parametrize("index", ["0", "1"])
def test_control_an_ordinary_note_and_a_folder_note_are_injected(vault, tmp_path, workdir, index):
    _note(vault, "Knowledge/Quorvane.md", "Quorvane pumps run at 900 rpm in winter.")
    _note(vault, "Projects/Projects.md", "Snarfle projects live here, one note per snarfle project.",
          kind="folder", extra='abstract: "projects"\n')
    env = _env(vault, tmp_path, index)
    assert "900 rpm" in _recall(env, "what speed do quorvane pumps run at", workdir)[0]
    assert "Snarfle" in _recall(env, "where do snarfle projects live", workdir)[0]


@pytest.mark.parametrize("index", ["0", "1"])
def test_cues_tsv_and_claude_runs_are_never_injected(vault, tmp_path, workdir, index):
    lib = vault / "Sources" / "Library" / "zorblax-handbook"
    lib.mkdir(parents=True)
    (lib / "cues.tsv").write_text("cue\tpart\nplinkwort valve\tpart-01\n", encoding="utf-8")
    _note(vault, ".claude-runs/notes/run.md", "Plinkwort valve run summary for the night pass.")
    env = _env(vault, tmp_path, index)
    assert _recall(env, "what about the plinkwort valve run", workdir)[0] == ""


def _hook():
    spec = importlib.util.spec_from_file_location("recall_never_inject", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("place", [
    "Sources/Library/book/cues.tsv",
    "Sources/Library/book/part-01.md",
    "sources/library/book/part-01.md",
    ".claude-runs/recall-seen/abc.json",
    ".claude-runs/x.md",
    "Knowledge/Skills/a/b/SKILL.md",
    "Knowledge/Skills/a/skill.md",
    "Sources/inbox/drop.md",
    "Logs/inbox/drop.md",
    "_CLAUDE.md",
])
def test_the_filter_names_each_place(tmp_path, place):
    assert _hook()._never_inject(tmp_path, place)


@pytest.mark.parametrize("neighbour", [
    "Knowledge/Skills/a/notes.md",
    "Knowledge/Library.md",
    "Sources/Sessions/2026-11-01.md",
])
def test_the_filter_leaves_neighbours_alone(tmp_path, neighbour):
    assert not _hook()._never_inject(tmp_path, neighbour)


# ---- Episodes of an excluded project ------------------------------------------------------------------------


def _excluding(tmp_path: Path, project: Path) -> Path:
    home = tmp_path / "capture-home-excl"
    if not home.is_dir():
        home.mkdir()
    (home / "capture-exclude.txt").write_text(f"{project}\n", encoding="utf-8")
    return home


def _episode(vault: Path, rel: str, cwd: Path, body: str, frontmatter: bool = True) -> Path:
    path = vault / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    head = (f'---\ntype: episode\ndate: 2026-11-18\nsession: "abcd1234-0000"\ncwd: "{cwd.as_posix()}"\n---\n\n'
            if frontmatter else "")
    path.write_text(f"{head}## Session 2026-11-18\n\nUser: {body}\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("root", ["Sources/Episodes", "Episodes"])
def test_an_excluded_project_episode_is_not_injected_from_either_root(vault, tmp_path, workdir, root):
    secret = tmp_path / "work" / "secretproj"
    secret.mkdir(parents=True)
    _episode(vault, f"{root}/2026-11-18-abcd1234.md", secret, "The vexatron key rotates every 9 days, port 7781.")
    env = _env(vault, tmp_path, "1", home=_excluding(tmp_path, secret))
    assert "vexatron" not in _recall(env, "how often does the vexatron key rotate", workdir)[0]
    env_open = _env(vault, tmp_path, "1")
    assert "vexatron" in _recall(env_open, "how often does the vexatron key rotate", workdir)[0].lower()


# ---- the index path (meridian_index), each case on its own ----------------------------------------------------


@pytest.fixture
def index_module(tmp_path, monkeypatch):
    for key in [k for k in os.environ if k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_"))]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("MERIDIAN_MEM_ENV_FILE", str(tmp_path / "missing" / ".env"))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index-dir"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.syspath_prepend(str(ENGINE))
    import meridian_index

    return meridian_index


def _paths(index_module, vault: Path, query: str, episodes: bool) -> list[str]:
    return [h["path"] for h in index_module.search(vault, query, limit=10, semantic=False, episodes=episodes)]


@pytest.mark.parametrize("rel", ["sources/episodes/2026-11-18-aaaa1111.md", "EPISODES/2026/a.md"])
def test_index_lower_or_upper_case_episode_root_is_an_episode(index_module, vault, rel):
    path = vault / rel
    folder = path.parent
    folder.mkdir(parents=True)
    path.write_text("User: the lowcasequark setting is 12\n", encoding="utf-8")  # no frontmatter
    assert index_module._is_episode(rel)
    assert rel not in _paths(index_module, vault, "lowcasequark setting", episodes=False)


def _make_dir_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("target_inside", [True, False], ids=["into-episodes", "out-of-vault"])
def test_index_never_walks_a_junction_or_directory_link(index_module, vault, tmp_path, target_inside):
    target = (vault / "Sources" / "Episodes") if target_inside else (tmp_path / "outside")
    target.mkdir(parents=True)
    (target / "2026-11-18-bbbb2222.md").write_text("User: the junctionquark value is 5\n", encoding="utf-8")
    link = vault / "Knowledge" / "eps"
    _make_dir_link(link, target)
    hits = _paths(index_module, vault, "junctionquark value", episodes=True)
    assert not [h for h in hits if h.startswith("Knowledge/eps/")]


def test_index_never_follows_a_file_symlink(index_module, vault, tmp_path):
    outside = tmp_path / "outside-file.md"
    outside.write_text("User: the symquark value is 5\n", encoding="utf-8")
    try:
        (vault / "Knowledge" / "linked.md").symlink_to(outside)
    except OSError:
        pytest.skip("this account cannot create symlinks")
    assert "Knowledge/linked.md" not in _paths(index_module, vault, "symquark value", episodes=True)


def test_index_type_episode_outside_the_roots_is_an_episode(index_module, vault, tmp_path):
    _episode(vault, "Knowledge/copied-session.md", tmp_path / "work" / "any", "the typequark value is 3")
    assert "Knowledge/copied-session.md" not in _paths(index_module, vault, "typequark value", episodes=False)
    assert "Knowledge/copied-session.md" in _paths(index_module, vault, "typequark value", episodes=True)


def test_recall_type_episode_outside_the_roots_keeps_its_project_exclusion(vault, tmp_path, workdir):
    secret = tmp_path / "work" / "secretproj"
    secret.mkdir(parents=True)
    _episode(vault, "Knowledge/copied-session.md", secret, "The drazzle quota is 4400 per hour.")
    env = _env(vault, tmp_path, "1", home=_excluding(tmp_path, secret))
    assert "drazzle" not in _recall(env, "what is the drazzle quota per hour", workdir)[0].lower()
    env_open = _env(vault, tmp_path, "1")
    assert "drazzle" in _recall(env_open, "what is the drazzle quota per hour", workdir)[0].lower()


def test_recall_lower_case_root_episode_keeps_its_project_exclusion(vault, tmp_path, workdir):
    secret = tmp_path / "work" / "secretproj"
    secret.mkdir(parents=True)
    _episode(vault, "sources/episodes/2026-11-18-cccc3333.md", secret, "The brontile cache holds 64 entries.")
    env = _env(vault, tmp_path, "1", home=_excluding(tmp_path, secret))
    assert "brontile" not in _recall(env, "how many entries does the brontile cache hold", workdir)[0].lower()
    env_open = _env(vault, tmp_path, "1")
    assert "brontile" in _recall(env_open, "how many entries does the brontile cache hold", workdir)[0].lower()


@pytest.mark.parametrize("rel", ["Sources/inbox/drop.md", "Logs/inbox/drop.md"])
def test_inbox_notes_are_never_injected(vault, tmp_path, workdir, rel):
    _note(vault, rel, "Wimbleton invoices are due on the 3rd.")
    env = _env(vault, tmp_path, "1")
    assert _recall(env, "when are wimbleton invoices due", workdir)[0] == ""


# ---- frontmatter in any YAML form: each form on its own --------------------------------------------

FILLER_FIELD = 'summary: "' + "a long line of filler words " * 110 + '"\n'  # about 3 KB, ahead of the field


def _copied_episode(vault: Path, rel: str, frontmatter: str, body: str) -> None:
    path = vault / rel
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(f"---\n{frontmatter}date: 2026-11-18\n---\n\n## Session\n\nUser: {body}\n", encoding="utf-8")


FORMS = [
    ("type-with-comment", "Knowledge/copied-a.md", 'type: episode   # pasted from a session\ncwd: "{cwd}"\n'),
    ("type-flow-list", "Knowledge/copied-b.md", 'type: [episode]\ncwd: "{cwd}"\n'),
    ("type-block-list", "Knowledge/copied-c.md", 'type:\n  - episode\ncwd: "{cwd}"\n'),
    ("type-past-2kb", "Knowledge/copied-d.md", FILLER_FIELD + 'type: episode\ncwd: "{cwd}"\n'),
    ("cwd-past-2kb", "Knowledge/copied-e.md", "type: episode\n" + FILLER_FIELD + 'cwd: "{cwd}"\n'),
    ("cwd-past-2kb-in-root", "Sources/Episodes/2026-11-18-eeee5555.md", FILLER_FIELD + 'cwd: "{cwd}"\n'),
    ("cwd-single-quoted", "Knowledge/copied-f.md", "type: episode\ncwd: '{cwd}'\n"),
]


@pytest.mark.parametrize("rel,frontmatter", [f[1:] for f in FORMS], ids=[f[0] for f in FORMS])
def test_an_excluded_project_episode_stays_out_in_every_frontmatter_form(vault, tmp_path, workdir, rel,
                                                                         frontmatter):
    secret = tmp_path / "work" / "secretproj"
    secret.mkdir(parents=True)
    _copied_episode(vault, rel, frontmatter.format(cwd=secret.as_posix()), "The quillotron limit is 3300 a day.")
    prompt = "what is the quillotron limit a day"
    env = _env(vault, tmp_path, "1", home=_excluding(tmp_path, secret))
    assert "quillotron" not in _recall(env, prompt, workdir)[0].lower()
    assert "quillotron" in _recall(_env(vault, tmp_path, "1"), prompt, workdir)[0].lower()


@pytest.mark.parametrize("frontmatter", ["type: hub # a hub\n", "type: [hub]\n", "type:\n  - hub\n",
                                         FILLER_FIELD + "type: hub\n"],
                         ids=["comment", "flow-list", "block-list", "past-2kb"])
def test_a_hub_in_any_frontmatter_form_is_never_injected(tmp_path, frontmatter):
    _copied_episode(tmp_path, "Knowledge/Domains/Hubby.md", frontmatter, "links")
    assert _hook()._never_inject(tmp_path, "Knowledge/Domains/Hubby.md")


def test_a_frontmatter_block_that_never_closes_is_never_injected(tmp_path):
    note = tmp_path / "Knowledge" / "Endless.md"
    note.parent.mkdir(parents=True)
    note.write_text("---\ntype: concept\n" + "field: value\n" * 20000, encoding="utf-8")
    assert _hook()._never_inject(tmp_path, "Knowledge/Endless.md")


@pytest.mark.parametrize("frontmatter", ["type: episode # pasted\n", "type: [episode, note]\n",
                                         "type:\n  - episode\n", FILLER_FIELD + "type: episode\n"],
                         ids=["comment", "flow-list", "block-list", "past-2kb"])
def test_index_type_episode_in_any_form_is_an_episode(index_module, vault, frontmatter):
    _copied_episode(vault, "Knowledge/pasted.md", frontmatter, "the formquark value is 8")
    assert "Knowledge/pasted.md" not in _paths(index_module, vault, "formquark value", episodes=False)
    assert "Knowledge/pasted.md" in _paths(index_module, vault, "formquark value", episodes=True)


@pytest.mark.parametrize("frontmatter", ["type: concept # not an episode\n", "type: [concept]\n"],
                         ids=["comment", "flow-list"])
def test_index_other_types_in_those_forms_stay_notes(index_module, vault, frontmatter):
    _copied_episode(vault, "Knowledge/plain.md", frontmatter, "the plainquark value is 8")
    assert "Knowledge/plain.md" in _paths(index_module, vault, "plainquark value", episodes=False)


# ---- the Episode line filter covers every Episode --------------------------------------------------


@pytest.mark.parametrize("rel", ["Sources/Episodes/2026-11-18-dddd4444.md", "sources/episodes/2026-11-18-dddd4444.md",
                                 "Knowledge/copied-session.md"], ids=["root", "lower-case-root", "type-episode"])
def test_the_episode_line_filter_covers_every_episode(vault, tmp_path, workdir, rel):
    _episode(vault, rel, tmp_path / "work" / "any", "I really dislike zibbet work.")
    env = _env(vault, tmp_path, "1")
    prompt = "what about the zibbet quota"
    assert "zibbet" not in _recall(env, prompt, workdir)[0].lower()
    assert "zibbet" in _recall(dict(env, MERIDIAN_MEM_RECALL_EPISODE_FILTER="0"), prompt, workdir)[0].lower()


# ---- root note names in any case ------------------------------------------------------------------


@pytest.mark.parametrize("name", ["_claude.md", "INDEX.md", "Log.md", "home.md"])
def test_root_rule_notes_are_never_injected_in_any_case(tmp_path, name):
    assert _hook()._never_inject(tmp_path, name)
