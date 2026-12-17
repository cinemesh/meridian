"""The project card names only the repository that holds the working folder.

In a git worktree `.git` is a file, so the hook's walk did not stop at the repo root; it climbed to the
first parent repo with a `.git` folder and took that repo's remote. Every Keel worktree sits under a parent
repo (`keel`), so a session in any worktree got the Keel card. Rules under test:
- the walk stops at the first `.git`, file or folder;
- a `.git` file is followed (`gitdir:`, then `commondir`) to the shared config, which names the remote;
- nothing past the repo that holds the working folder is read.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(not GIT, reason="needs git")


def _write(v, rel, body, type_="project"):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {type_}\ndate: 2026-11-20\n---\n\n{body}\n", encoding="utf-8")


def _git(cwd, *args):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.test"}
    subprocess.run([GIT, *args], cwd=str(cwd), env=env, check=True, capture_output=True)


def _repo(path, remote):
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "remote", "add", "origin", f"https://github.example.test/acme/{remote}.git")
    (path / "README.md").write_text("x\n", encoding="utf-8")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    for i in range(36):
        _write(v, f"Notes/Note {i}.md", f"weekly work item {i}: meetings, reviews and planning", type_="concept")
    _write(v, "Projects/Keel.md", "# Keel\n\n- Keel always uses pnpm, never npm.\n- Keel day rate is 900.\n")
    _write(v, "Projects/Quarry.md", "# Quarry\n\n- Quarry commit messages are \"QRY-<ticket>: <summary>\".\n")
    return v


def _run(vault, prompt, tmp_path, cwd):
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1",
           "MERIDIAN_MEM_INDEX": "0", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_EMBED": "0",
           "MERIDIAN_MEM_RECALL_MIN_IDF": "99", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt, "transcript_path": "", "cwd": str(cwd)}), env=env,
                       cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""


PROMPT = "thanks, that looks fine to me now"


@pytest.fixture()
def keel_layout(tmp_path):
    """The Keel case: a parent repo (remote keel) holding a worktree of another repo (remote quarry)."""
    parent = _repo(tmp_path / "keel", "keel")
    main = _repo(tmp_path / "clones" / "quarry-main", "quarry")
    wt = parent / "workspaces" / "quarry" / "my-branch"
    wt.parent.mkdir(parents=True)
    _git(main, "worktree", "add", "-q", "-b", "my-branch", str(wt))
    assert (wt / ".git").is_file()
    return parent, main, wt


def test_a_worktree_never_gets_the_parent_repos_card(vault, tmp_path, keel_layout):
    _, _, wt = keel_layout
    ctx = _run(vault, PROMPT, tmp_path, wt)
    assert "[[Keel]]" not in ctx and "day rate" not in ctx, ctx


def test_a_worktree_gets_its_own_repos_card_through_the_shared_config(vault, tmp_path, keel_layout):
    _, _, wt = keel_layout
    ctx = _run(vault, PROMPT, tmp_path, wt)
    assert "(Projects/Quarry.md)" in ctx, ctx


def test_a_subfolder_of_a_worktree_stops_at_the_worktree(vault, tmp_path, keel_layout):
    _, _, wt = keel_layout
    sub = wt / "deep" / "er"
    sub.mkdir(parents=True)
    ctx = _run(vault, PROMPT, tmp_path, sub)
    assert "[[Keel]]" not in ctx and "(Projects/Quarry.md)" in ctx, ctx


def test_a_plain_repo_inside_a_parent_repo_stops_at_its_own_git_folder(vault, tmp_path, keel_layout):
    parent, _, _ = keel_layout
    nested = _repo(parent / "workspaces" / "other" / "plain", "unrelated-thing")
    assert "[[Keel]]" not in _run(vault, PROMPT, tmp_path, nested)


def test_a_worktree_of_a_repo_with_no_remote_gets_the_main_checkouts_card(vault, tmp_path):
    # The names were the remote (none) and the worktree folder (feature-x), so Projects/Larkspur.md
    # was missed: every Keel worktree of a local-only repo. The main checkout's folder now names it too.
    _write(vault, "Projects/Larkspur.md", "# Larkspur\n\n- Larkspur deploys always go through the blue pool.\n")
    main = tmp_path / "src" / "larkspur"
    main.mkdir(parents=True)
    _git(main, "init", "-q", "-b", "main")
    (main / "README.md").write_text("x\n", encoding="utf-8")
    _git(main, "add", "README.md")
    _git(main, "commit", "-q", "-m", "init")
    parent = _repo(tmp_path / "keel", "keel")
    wt = parent / "workspaces" / "larkspur" / "feature-x"
    wt.parent.mkdir(parents=True)
    _git(main, "worktree", "add", "-q", "-b", "feature-x", str(wt))
    ctx = _run(vault, PROMPT, tmp_path, wt)
    assert "(Projects/Larkspur.md)" in ctx and "[[Keel]]" not in ctx, ctx


def test_the_parent_repo_itself_still_gets_its_card(vault, tmp_path, keel_layout):
    parent, _, _ = keel_layout
    assert "(Projects/Keel.md)" in _run(vault, PROMPT, tmp_path, parent)


# ---- Generic folder names and claimed names ----------------------------------------------
# A cwd of .../client-x/api got the [[Api gateway]] card (the first word of a title equal to the folder name was
# enough, and the folder could be any subfolder); a cloned repo whose package.json said "keel" got the Keel card.
# Rules: the name comes from the repo root or its remote, never a subfolder; generic folder names name nothing;
# a manifest name counts only in a repo with no remote (or no repo); a first-word match needs 5+ characters.

def test_a_generic_folder_name_never_names_a_project(vault, tmp_path):
    _write(vault, "Projects/Api gateway.md", "# Api gateway\n\n- Api gateway rate limit is 50 rps.\n")
    _write(vault, "Projects/Scripts.md", "# Scripts\n\n- Scripts always run under pwsh 7.\n")
    for leaf in ("api", "scripts"):
        d = tmp_path / "client-x" / leaf
        d.mkdir(parents=True)
        ctx = _run(vault, PROMPT, tmp_path, d)
        assert "Api gateway" not in ctx and "[[Scripts]]" not in ctx, (leaf, ctx)


def test_a_subfolder_of_a_repo_does_not_name_a_project(vault, tmp_path):
    repo = _repo(tmp_path / "unrelated-thing", "unrelated-thing")
    sub = repo / "quarry"
    sub.mkdir()
    assert "Quarry" not in _run(vault, PROMPT, tmp_path, sub)


def test_a_cloned_repos_package_name_cannot_claim_a_project(vault, tmp_path):
    repo = _repo(tmp_path / "some-fork", "some-fork")
    (repo / "package.json").write_text('{"name": "keel"}\n', encoding="utf-8")
    assert "[[Keel]]" not in _run(vault, PROMPT, tmp_path, repo)


def test_a_local_repos_package_name_still_names_it(vault, tmp_path):
    repo = tmp_path / "checkout-9"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "package.json").write_text('{"name": "quarry"}\n', encoding="utf-8")
    sub = repo / "src"
    sub.mkdir()
    for d in (repo, sub):
        assert "(Projects/Quarry.md)" in _run(vault, PROMPT, tmp_path, d), d


def test_a_short_name_matches_only_a_whole_title(vault, tmp_path):
    _write(vault, "Projects/Kit tooling.md", "# Kit tooling\n\n- Kit tooling always pins node 20.\n")
    _write(vault, "Projects/Quarry deploys.md", "# Quarry deploys\n\n- Quarry deploys always go out on Tuesdays.\n")
    kit = _repo(tmp_path / "kit", "kit")
    assert "Kit tooling" not in _run(vault, PROMPT, tmp_path, kit)
    quarry = _repo(tmp_path / "quarry", "quarry")
    assert "(Projects/Quarry deploys.md)" in _run(vault, PROMPT, tmp_path, quarry)
