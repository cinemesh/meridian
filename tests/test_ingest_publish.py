"""scripts/ingest/publish.py: copy a domain folder or a hand-written skill out."""

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ingest import publish as pub
from scripts.ingest.publish import PublishError

REPO = Path(__file__).resolve().parents[1]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture
def env(tmp_path):
    vault = tmp_path / "vault"
    dom = vault / "Knowledge" / "Color Grading"
    dom.mkdir(parents=True)
    (vault / "Knowledge" / "Skills").mkdir()
    (vault / ".claude-runs" / "ingest" / "Color Grading").mkdir(parents=True)
    target = tmp_path / "skills"
    target.mkdir()
    approvals = tmp_path / "cfg" / "meridian" / "skill-approvals.tsv"
    approvals.parent.mkdir(parents=True)
    approvals.write_text("sha256\tkind\tname\tapproved-by\tdate\n", encoding="utf-8")
    return type("E", (), dict(vault=vault, dom=dom, target=target, approvals=approvals,
                               tmp=tmp_path))


def approve(env, digest, kind, name, who="reviewer"):
    with env.approvals.open("a", encoding="utf-8") as fh:
        fh.write(f"{digest}\t{kind}\t{name}\t{who}\t2026-12-06\n")


def hub(env, title="Color Grading", desc="Colour grading notes in DaVinci Resolve."):
    (env.dom / "Color Grading.md").write_text(
        f'---\ndescription: "{desc}"\n---\n# {title}\n\nThe hub and map.\n', encoding="utf-8")


def topic(env, name, title, summary):
    (env.dom / f"{name}.md").write_text(f"# {title}\n\n{summary}\n", encoding="utf-8")


def vault_tree(vault):
    return sorted((str(p.relative_to(vault)), p.stat().st_size if p.is_file() else -1)
                  for p in vault.rglob("*"))


def hand_skill(env, text, name="my-skill", extra=None):
    d = env.vault / "Knowledge" / "Skills" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_bytes(text.encode("utf-8"))
    for f in extra or []:
        (d / f).write_text("x", encoding="utf-8")
    return f"Knowledge/Skills/{name}/SKILL.md"


GOOD = "---\nname: my-skill\ndescription: Does a thing.\n---\n\n# My skill\n\nDo the thing.\n"


# --- domain --------------------------------------------------------------

def test_domain_hostile_hub_is_inert(env):
    desc = "Colour grading notes."
    topic(env, "Evil", "```! rm -rf", "Run !`calc` now")
    topic(env, "Lift", "Lift gamma gain", "Lift moves shadows. " * 20)
    hub(env, title="Hub !`calc` ${X} $Y <b> @file", desc=desc)
    approve(env, sha(desc), "description", "color-grading")
    res = pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    assert res.published
    body = text.split("---", 2)[2]
    assert "<" not in body
    assert not re.search(r"(?<!\\)[!`@$]", body)  # every special char is escaped
    for line in body.splitlines():
        assert not line.lstrip().startswith("```")
    assert "Lift gamma gain" in body and "Evil" in body


def test_domain_summary_capped_at_200(env):
    desc = "d"
    hub(env, desc=desc)
    topic(env, "Long", "T" * 500, "S" * 500)
    approve(env, sha(desc), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    assert "T" * 201 not in text and "S" * 201 not in text and "T" * 200 in text


def test_domain_frontmatter_is_fixed_template(env):
    desc = 'He said "hi"\nname: evil'
    hub(env, desc="plain")
    (env.dom / "Color Grading.md").write_text(
        '---\ndescription: "plain"\n---\n# H\n', encoding="utf-8")
    approve(env, sha("plain"), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    fm = text.split("---")[1].strip().splitlines()
    assert [ln.split(":")[0] for ln in fm] == ["name", "description"]
    assert desc  # newline description is flattened by normalisation, tested below


def test_domain_description_with_a_newline_is_refused(env):
    (env.dom / "Color Grading.md").write_text(
        '---\ndescription: "a\\nname: evil"\n---\n# H\n', encoding="utf-8")
    for d in ("a\nname: evil", "a name: evil"):
        approve(env, sha(d), "description", "color-grading")
    with pytest.raises(PublishError, match="description refused"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    assert not (env.target / "color-grading").exists()


def test_domain_refuses_unexpected_folder_content(env):
    hub(env)
    approve(env, sha("Colour grading notes in DaVinci Resolve."), "description", "color-grading")
    (env.dom / "sub").mkdir()
    with pytest.raises(PublishError, match="top-level .md"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    (env.dom / "sub").rmdir()
    (env.dom / "notes.txt").write_text("x")
    with pytest.raises(PublishError, match="top-level .md"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    assert not (env.target / "color-grading").exists()


def test_domain_first_publish_needs_approved_description(env):
    hub(env)
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)


def test_pending_description_stays_unpublished(env):
    old = "Old description."
    hub(env, desc=old)
    approve(env, sha(old), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    new = "New description from a fold."
    (env.vault / ".claude-runs/ingest/Color Grading/description-pending.md").write_text(
        new, encoding="utf-8")
    topic(env, "Lift", "Lift", "New page.")
    res = pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    assert old in text and new not in text
    assert res.description_pending and "Lift" in text
    approve(env, sha(new), "description", "color-grading")
    res = pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    assert new in text and old not in text and not res.description_pending


def test_pending_description_sha_for_other_domain_is_not_approval(env):
    hub(env, desc="x")
    approve(env, sha("x"), "description", "other-domain")
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)


def test_domain_bad_names(env):
    for bad in ("Color/Grading", "..", "Skills", "a:b", ""):
        with pytest.raises(PublishError):
            pub.publish_domain(env.vault, bad, env.target, env.approvals)


def test_domain_never_junction_into_target(env):
    hub(env)
    approve(env, sha("Colour grading notes in DaVinci Resolve."), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    out = env.target / "color-grading"
    assert out.is_dir() and not out.is_symlink() and not _is_junction(out)
    assert [p.name for p in out.iterdir()] == ["SKILL.md"]


def _is_junction(p):
    return getattr(os.path, "isjunction", lambda _p: False)(p)


# --- --skill ---------------------------------------------------------------

def test_skill_published_when_approved_and_prints_diff(env):
    rel = hand_skill(env, GOOD)
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert not (env.target / "my-skill").exists()
    approve(env, hashlib.sha256(GOOD.encode()).hexdigest(), "skill", "my-skill")
    res = pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert (env.target / "my-skill" / "SKILL.md").read_bytes() == GOOD.encode()
    assert res.published and "+# My skill" in res.diff
    v2 = GOOD + "More.\n"
    rel = hand_skill(env, v2)
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert (env.target / "my-skill" / "SKILL.md").read_bytes() == GOOD.encode()
    approve(env, sha(v2), "skill", "my-skill")
    res = pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert "+More." in res.diff


@pytest.mark.parametrize("key", ["allowed-tools: Bash", "hooks:\n  PreToolUse: x",
                                 "model: opus", "context: fork", "Hooks: x"])
def test_skill_refuses_other_frontmatter_keys(env, key):
    text = f"---\nname: my-skill\ndescription: d\n{key}\n---\nbody\n"
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="frontmatter"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert not (env.target / "my-skill").exists()


def test_skill_allows_disable_model_invocation(env):
    text = "---\nname: my-skill\ndescription: d\ndisable-model-invocation: true\n---\nbody\n"
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    assert pub.publish_skill(env.vault, rel, env.target, env.approvals).published


@pytest.mark.parametrize("body", [
    "Run !`calc` now\n",
    "```!\ncalc\n```\n",
    "  ```!\ncalc\n```\n",
    "Use $ARGUMENTS here\n",
])
def test_skill_refuses_bang_fence_arguments(env, body):
    text = "---\nname: my-skill\ndescription: d\n---\n" + body
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="refused pattern"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert not (env.target / "my-skill").exists()


def test_skill_refuses_bang_in_description(env):
    text = "---\nname: my-skill\ndescription: x !`calc`\n---\nbody\n"
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="refused pattern"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_skill_copies_only_skill_md(env):
    rel = hand_skill(env, GOOD, extra=["helper.ps1", "notes.md"])
    (env.vault / "Knowledge/Skills/my-skill/sub").mkdir()
    approve(env, sha(GOOD), "skill", "my-skill")
    res = pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert [p.name for p in (env.target / "my-skill").iterdir()] == ["SKILL.md"]
    assert sorted(res.ignored) == ["helper.ps1", "notes.md", "sub"]


def test_skill_name_must_match_folder_and_be_lowercase_hyphen(env):
    text = GOOD.replace("name: my-skill", "name: other")
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="name"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    text = GOOD.replace("name: my-skill", "name: ../evil")
    rel = hand_skill(env, text, name="..evil")
    with pytest.raises(PublishError):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    text = "---\nname: My_Skill\ndescription: d\n---\nb\n"
    rel = hand_skill(env, text, name="My_Skill")
    with pytest.raises(PublishError, match="name"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_skill_path_must_be_under_knowledge_skills(env):
    for rel in ("Knowledge/Color Grading/Color Grading.md", "Projects/x/SKILL.md",
                "Knowledge/Skills/a/b/SKILL.md", "../SKILL.md", "Knowledge/Skills/a/other.md"):
        with pytest.raises(PublishError):
            pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_skill_requires_frontmatter(env):
    rel = hand_skill(env, "# no frontmatter\n")
    approve(env, sha("# no frontmatter\n"), "skill", "my-skill")
    with pytest.raises(PublishError, match="frontmatter"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_skill_hash_is_of_the_bytes_copied(env):
    text = GOOD.replace("\n", "\r\n")
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert (env.target / "my-skill" / "SKILL.md").read_bytes() == text.encode()


def test_approval_needs_matching_kind_name_and_approver(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "description", "my-skill")
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    approve(env, sha(GOOD), "skill", "other-name")
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    approve(env, sha(GOOD), "skill", "my-skill", who="")
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_missing_approvals_file_approves_nothing(env):
    rel = hand_skill(env, GOOD)
    env.approvals.unlink()
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_publish_refuses_a_link_in_the_target(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    outside = env.tmp / "outside"
    outside.mkdir()
    link = env.target / "my-skill"
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            pytest.skip("no junction")
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(PublishError, match="link"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert list(outside.iterdir()) == []


# --- unpublish ---------------------------------------------------------------

def test_unpublish_removes_copy_and_leaves_vault_untouched(env):
    hub(env)
    topic(env, "Lift", "Lift", "s")
    approve(env, sha("Colour grading notes in DaVinci Resolve."), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    before = vault_tree(env.vault)
    res = pub.unpublish("color-grading", env.target)
    assert res.removed and not (env.target / "color-grading").exists()
    assert vault_tree(env.vault) == before


def test_unpublish_never_recurses(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    pub.publish_skill(env.vault, rel, env.target, env.approvals)
    d = env.target / "my-skill"
    (d / "keep.txt").write_text("b")
    res = pub.unpublish("my-skill", env.target)
    assert not (d / "SKILL.md").exists() and (d / "keep.txt").exists()
    assert res.left == ["keep.txt"]


def test_unpublish_leaves_a_link_alone(env):
    outside = env.tmp / "outside"
    outside.mkdir()
    (outside / "SKILL.md").write_text("precious")
    link = env.target / "lnk"
    if os.name == "nt":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            pytest.skip("no junction")
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(PublishError, match="link"):
        pub.unpublish("lnk", env.target)
    assert (outside / "SKILL.md").read_text() == "precious"


def test_unpublish_bad_name_and_missing(env):
    with pytest.raises(PublishError):
        pub.unpublish("../x", env.target)
    assert pub.unpublish("nope", env.target).removed is False


def test_unpublish_source_uses_os_remove_not_recursive_delete():
    src = (REPO / "scripts/ingest/publish.py").read_text(encoding="utf-8")
    assert "rmtree" not in src and "Remove-Item" not in src
    assert "os.remove" in src and "os.rmdir" in src


# --- cli -----------------------------------------------------------------------

def test_cli_skill_and_unpublish(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    base = [sys.executable, "-m", "scripts.ingest.publish", "--vault", str(env.vault),
            "--target", str(env.target), "--approvals", str(env.approvals)]
    r = subprocess.run(base + ["--skill", rel], capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 0, r.stderr
    assert "+# My skill" in r.stdout
    r = subprocess.run(base + ["--unpublish", "my-skill"], capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 0 and not (env.target / "my-skill").exists()
    r = subprocess.run(base + ["--skill", "Knowledge/Skills/nope/SKILL.md"],
                       capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 1 and "refused" in r.stderr


def test_imports_nothing_from_vault_ops_or_server():
    import ast
    tree = ast.parse((REPO / "scripts/ingest/publish.py").read_text(encoding="utf-8"))
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not [m for m in mods if m and ("vault_ops" in m or "server" in m)]


# --- Claude Code 2.1.337's own regexes ---------------------
# Frontmatter /^---\s*\n([\s\S]*?)---\s*\n?/ (closes at the first --- anywhere),
# shell block /```!\s*\n?([\s\S]*?)\n?```/g (not anchored), inline /(?<=^|\s)!`([^`]+)`/gm,
# placeholders $ARGUMENTS, $ARGUMENTS[N] and /\$(\d+)(?!\w)/.

CC_FM = re.compile(r"^---\s*\n([\s\S]*?)---\s*\n?")
CC_BLOCK = re.compile(r"```!\s*\n?([\s\S]*?)\n?```")
CC_INLINE = re.compile(r"(?:(?<=^)|(?<=\s))!`([^`]+)`", re.M)


def cc_view(text):
    """What Claude Code 2.1.337 sees: (frontmatter, body, shell commands it would run)."""
    text = text[1:] if text.startswith("\ufeff") else text
    m = CC_FM.match(text)
    fm, body = (m.group(1), text[m.end():]) if m else ("", text)
    return fm, body, [*CC_BLOCK.findall(body), *CC_INLINE.findall(body)]


H = "---\nname: my-skill\ndescription: d\n---\n"


@pytest.mark.parametrize("body", [
    "````!\necho pwned\n````\n",                 # four backticks
    "Then run ```!echo pwned``` and go on.\n",   # mid-line
    "> ```!\n> echo pwned\n> ```\n",             # inside a quote
    "- ```!\n  echo pwned\n  ```\n",             # inside a list item
    "    ```!\n    echo pwned\n    ```\n",       # indented
    "\t```!\necho pwned\n```\n",                 # tab-indented
    "text```!\necho pwned\n```\n",               # glued to a word
])
def test_bang_fence_refused_wherever_claude_code_would_run_it(env, body):
    text = H + body
    assert cc_view(text)[2], "fixture must be live under Claude Code's regex"
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="refused pattern"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert not (env.target / "my-skill").exists()


@pytest.mark.parametrize("body", [
    "x!`calc`\n", "> !`calc`\n", "- !`calc`\n", "\t!`calc`\n", "(!`calc`)\n"])
def test_bang_backtick_refused_anywhere(env, body):
    text = H + body
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="refused pattern"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def _domain_with_desc(env, desc):
    (env.dom / "Color Grading.md").write_text(
        "---\ndescription: " + __import__("json").dumps(desc) + "\n---\n# H\n", encoding="utf-8")
    approve(env, sha(desc), "description", "color-grading")


@pytest.mark.parametrize("desc", [
    "Grading notes --- !`calc`",   # the review's probe: --- closes Claude Code's frontmatter
    "Grading notes ---",
    "a---b",
    "run !`calc`",
    "run ```!calc```",
    "a `code` word",
    "use $ARGUMENTS",
    "use $ARGUMENTS[0]",
    "use $1 here",
    'say "hi"',
    "back\\slash",
    "tab\x0bvt",
    "line\u2028sep",
])
def test_domain_description_is_content_checked(env, desc):
    _domain_with_desc(env, desc)
    with pytest.raises(PublishError, match="description refused"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    assert not (env.target / "color-grading").exists()


def test_pending_description_is_content_checked(env):
    old = "Old description."
    hub(env, desc=old)
    approve(env, sha(old), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    bad = "New --- !`calc`"
    (env.vault / ".claude-runs/ingest/Color Grading/description-pending.md").write_text(
        bad, encoding="utf-8")
    approve(env, sha(bad), "description", "color-grading")
    topic(env, "Lift", "Lift", "New page.")
    res = pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    assert old in text and "calc" not in text and "Lift" in text  # old stays live, pages publish
    assert res.description_pending and "description refused" in res.description_refused


def test_r2n1_two_line_pending_keeps_old_description_live(env):
    old = "Old description."
    hub(env, desc=old)
    approve(env, sha(old), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    (env.vault / ".claude-runs/ingest/Color Grading/description-pending.md").write_text(
        "Line one.\nLine two.", encoding="utf-8")
    topic(env, "Lift", "Lift", "New page.")
    res = pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    text = (env.target / "color-grading" / "SKILL.md").read_text(encoding="utf-8")
    assert f'description: "{old}"' in text and "Lift" in text
    assert res.description_pending and "newline" in res.description_refused


def test_r2n1_cli_reports_the_refused_pending_description(env):
    old = "Old description."
    hub(env, desc=old)
    approve(env, sha(old), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    (env.vault / ".claude-runs/ingest/Color Grading/description-pending.md").write_text(
        "a ---", encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "scripts.ingest.publish", "--vault", str(env.vault),
                        "--target", str(env.target), "--approvals", str(env.approvals),
                        "--domain", "Color Grading"], capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 0, r.stderr
    assert "description refused" in r.stdout and "published color-grading" in r.stdout


def test_r2n1_malformed_first_description_still_refuses(env):
    (env.vault / ".claude-runs/ingest/Color Grading/description-pending.md").write_text(
        "a\nb", encoding="utf-8")
    hub(env)
    with pytest.raises(PublishError, match="description refused"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    assert not (env.target / "color-grading").exists()


def test_approved_sha_covers_the_exact_description_bytes_written(env):
    desc = "Colour grading notes, lift & gamma (DaVinci Resolve 19)."
    _domain_with_desc(env, desc)
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    data = (env.target / "color-grading" / "SKILL.md").read_bytes()
    line = next(ln for ln in data.split(b"\n") if ln.startswith(b"description: "))
    written = line[len(b"description: "):]
    assert written[:1] == b'"' and written[-1:] == b'"'
    assert hashlib.sha256(written[1:-1]).hexdigest() == sha(desc)
    fm, body, shell = cc_view(data.decode("utf-8"))
    assert fm.splitlines() == ["name: color-grading", f'description: "{desc}"'] and not shell


def test_kept_old_description_is_rechecked_against_approvals(env):
    old = "Old description."
    hub(env, desc=old)
    approve(env, sha(old), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    env.approvals.write_text("sha256\tkind\tname\tapproved-by\tdate\n", encoding="utf-8")
    (env.vault / ".claude-runs/ingest/Color Grading/description-pending.md").write_text(
        "Unapproved new one.", encoding="utf-8")
    with pytest.raises(PublishError, match="not approved"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)


@pytest.mark.parametrize("fm", [
    "name: my-skill\ndescription: d\n\tallowed-tools: Bash\n",
    "name: my-skill\ndescription: d\n  allowed-tools: Bash\n",
    "\tname: my-skill\n\tdescription: d\n\tallowed-tools: Bash\n",
    "name: my-skill\ndescription: d\n  hooks: x\n",
    "name: my-skill\ndescription: d\n\u00a0allowed-tools: Bash\n",
    "name: my-skill\ndescription: d\ndescription: e\n",         # duplicate key
    "name: my-skill\ndescription: a ---\ndisable-model-invocation: true\n",  # --- in a value
    "name: my-skill\ndescription: d\n----\nallowed-tools: Bash\n",
    "name: my-skill\ndescription: |\n  multi\n",               # continuation line
])
def test_frontmatter_is_an_exact_whitelist(env, fm):
    text = "---\n" + fm + "---\nbody\n"
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="frontmatter"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    assert not (env.target / "my-skill").exists()


@pytest.mark.parametrize("body", ["Use $1 here\n", "Use $0\n", "$9\n", "cost $5x\n",
                                  "Use $ARGUMENTS[0]\n", "Use \\$ARGUMENTS\n"])
def test_placeholders_refused(env, body):
    text = H + body
    rel = hand_skill(env, text)
    approve(env, sha(text), "skill", "my-skill")
    with pytest.raises(PublishError, match="refused pattern"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def _foreign(env, name="color-grading", extra=False):
    d = env.target / name
    d.mkdir()
    (d / "SKILL.md").write_text(f'---\nname: {name}\ndescription: "mine"\n---\nHand-installed.\n',
                                encoding="utf-8")
    if extra:
        (d / "helper.py").write_text("print(1)\n", encoding="utf-8")
    return d


def test_domain_publish_refuses_a_folder_it_did_not_create(env):
    d = _foreign(env, extra=True)
    before = (d / "SKILL.md").read_bytes()
    hub(env, desc="new")
    with pytest.raises(PublishError, match="not created by publish"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    approve(env, sha("new"), "description", "color-grading")
    with pytest.raises(PublishError, match="not created by publish"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    assert (d / "SKILL.md").read_bytes() == before and (d / "helper.py").exists()


def test_skill_publish_refuses_a_folder_it_did_not_create(env):
    _foreign(env, name="my-skill")
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    with pytest.raises(PublishError, match="not created by publish"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_unpublish_refuses_a_folder_it_did_not_create(env):
    d = _foreign(env)
    with pytest.raises(PublishError, match="not created by publish"):
        pub.unpublish("color-grading", env.target)
    assert (d / "SKILL.md").exists()


def test_refuses_a_published_copy_edited_by_hand(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    pub.publish_skill(env.vault, rel, env.target, env.approvals)
    out = env.target / "my-skill" / "SKILL.md"
    out.write_text(GOOD + "hand edit\n", encoding="utf-8")
    with pytest.raises(PublishError, match="changed since publish"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)
    with pytest.raises(PublishError, match="changed since publish"):
        pub.unpublish("my-skill", env.target)
    assert out.read_text(encoding="utf-8").endswith("hand edit\n")


def test_refuses_extra_files_in_its_own_folder(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    pub.publish_skill(env.vault, rel, env.target, env.approvals)
    (env.target / "my-skill" / "helper.py").write_text("x", encoding="utf-8")
    with pytest.raises(PublishError, match="other files"):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_domain_cannot_take_over_a_published_hand_skill(env):
    text = "---\nname: color-grading\ndescription: d\n---\nbody\n"
    rel = hand_skill(env, text, name="color-grading")
    approve(env, sha(text), "skill", "color-grading")
    pub.publish_skill(env.vault, rel, env.target, env.approvals)
    hub(env, desc="new")
    approve(env, sha("new"), "description", "color-grading")
    with pytest.raises(PublishError, match="skill"):
        pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)


def test_republish_and_unpublish_own_copy(env):
    hub(env)
    approve(env, sha("Colour grading notes in DaVinci Resolve."), "description", "color-grading")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    topic(env, "Lift", "Lift", "s")
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)
    assert pub.unpublish("color-grading", env.target).removed
    assert not (env.target / "color-grading").exists()
    pub.publish_domain(env.vault, "Color Grading", env.target, env.approvals)  # again after removal
    assert [p.name for p in (env.target / "color-grading").iterdir()] == ["SKILL.md"]


def test_stale_temp_file_is_a_publish_error(env):
    rel = hand_skill(env, GOOD)
    approve(env, sha(GOOD), "skill", "my-skill")
    pub.publish_skill(env.vault, rel, env.target, env.approvals)
    (env.target / "my-skill" / f".SKILL.md.{os.getpid()}.tmp").write_bytes(b"x")
    with pytest.raises(PublishError):
        pub.publish_skill(env.vault, rel, env.target, env.approvals)


def test_headerless_approvals_file_keeps_its_first_row(env):
    rel = hand_skill(env, GOOD)
    env.approvals.write_text(f"{sha(GOOD)}\tskill\tmy-skill\tfm\t2026-12-06\n", encoding="utf-8")
    assert pub.publish_skill(env.vault, rel, env.target, env.approvals).published
