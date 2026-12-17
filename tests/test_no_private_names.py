"""No tracked file names a private tool, project, person or path.

The plugin is generic and meant for distribution, and its code holds nothing for an outside system.
What is specific to one user lives outside the repo: in that user's own setting files
(recall-exclude.txt, session-exclude-patterns.txt in the capture home), in environment variables a test
reads, or in CLAUDE.local.md, which git ignores. There is no allow list.

Two checks read every file git tracks:

- the private terms: the file that MERIDIAN_MEM_TEST_PRIVATE_TERMS names holds them, one regex a line,
  `#` for comments, matched in any case. The terms themselves are never in the repo. With the variable
  unset or empty there are no terms and that check skips; a named file that is missing or holds no
  term fails it.
- a generic check that needs no private input and always runs: no path under a session scratch folder
  in the user's Temp folder, and no <drive>:\\Users\\<name>, /home/<name> or /Users/<name> folder
  other than the placeholders the repo's examples use.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
ENV = "MERIDIAN_MEM_TEST_PRIVATE_TERMS"

# The user names the repo's examples use in a C:\Users\<name> path.
PLACEHOLDERS = {"someone", "me", "pat", "x", "user", "..."}
SEP = r"[/\\]+"
SCRATCH = re.compile(SEP.join(["AppData", "Local", "Temp", "claude"]) + SEP, re.I)
PROFILE = re.compile(r"(?:\b[a-z]:" + SEP + r"users|(?<![\w.:/])/(?:home|users))" + SEP
                     + r"([^/\\\s\"'`<>|*?:;,()\[\]{}$%]*)", re.I)


def read_terms(path: Path) -> re.Pattern:
    """One case-insensitive pattern for the regexes in a terms file (one a line, `#` comments).

    Term k (counted from 1, comments and blank lines skipped) is the group named tk.
    """
    text = path.read_text(encoding="utf-8-sig")
    terms = [line.strip() for line in text.splitlines()]
    terms = [t for t in terms if t and not t.startswith("#")]
    if not terms:
        raise ValueError(f"{path} holds no term")
    return re.compile("|".join(f"(?P<t{k}>{t})" for k, t in enumerate(terms, 1)), re.I)


def private_terms() -> re.Pattern | None:
    """The private terms from the file the variable names, or None when it is unset or empty."""
    named = os.environ.get(ENV, "").strip()
    if not named:
        return None
    path = Path(named)
    if not path.is_file():
        raise FileNotFoundError(f"{ENV} names {named}, which is not a file")
    return read_terms(path)


def generic_problem(line: str) -> str:
    """Why a line holds a path no tracked file may hold, or "" when it does not."""
    if SCRATCH.search(line):
        return "a session scratch folder"
    for m in PROFILE.finditer(line):
        name = m.group(1)
        if name and name.lower() not in PLACEHOLDERS:
            return f"the profile folder of {name}"
    return ""


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=str(REPO), capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def tracked_lines():
    """(path, line number, line) for every line of every tracked text file."""
    for rel in tracked_files():
        path = REPO / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            yield rel, n, line


needs_git = pytest.mark.skipif(not shutil.which("git") or not (REPO / ".git").exists(),
                               reason="needs a git checkout")


# ---- the private terms ------------------------------------------------------------------------

def test_a_terms_file_is_read_one_regex_a_line_in_any_case(tmp_path):
    f = tmp_path / "terms.txt"
    f.write_text("# made-up terms\n\nzorblax\n  quintweed  \nc:[\\\\/]+vaultzz\n# notaterm\n",
                 encoding="utf-8")
    rx = read_terms(f)
    for s in ["a ZORBLAX run", "the Quintweed tool", "C:\\VaultZZ\\x", "c:/vaultzz/x", "C:\\\\VAULTZZ"]:
        assert rx.search(s), s
    for s in ["a plain line about orchards", "notaterm", "# made-up terms", "C:\\Vault"]:
        assert not rx.search(s), s


def test_a_terms_file_with_a_byte_order_mark_and_crlf_is_read(tmp_path):
    f = tmp_path / "terms.txt"
    f.write_bytes(b"\xef\xbb\xbfzorblax\r\nquintweed\r\n")
    rx = read_terms(f)
    assert rx.search("ZORBLAX") and rx.search("quintweed") and not rx.search("zorbla")


@pytest.mark.parametrize("value", [None, "", "   "])
def test_the_variable_unset_or_empty_means_no_private_terms(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(ENV, raising=False)
    else:
        monkeypatch.setenv(ENV, value)
    assert private_terms() is None


def test_the_variable_names_the_terms_file(monkeypatch, tmp_path):
    f = tmp_path / "terms.txt"
    f.write_text("zorblax\n", encoding="utf-8")
    monkeypatch.setenv(ENV, str(f))
    assert private_terms().search("Zorblax")


def test_a_named_file_that_is_missing_or_holds_no_term_fails(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV, str(tmp_path / "missing.txt"))
    with pytest.raises(FileNotFoundError):
        private_terms()
    empty = tmp_path / "empty.txt"
    empty.write_text("# only a comment\n\n", encoding="utf-8")
    monkeypatch.setenv(ENV, str(empty))
    with pytest.raises(ValueError):
        private_terms()


@needs_git
def test_no_tracked_file_names_a_private_term():
    rx = private_terms()
    if rx is None:
        pytest.skip(f"{ENV} is not set: no private terms to check")
    # file:line and the term's number only: the log of a failing run must not hold the term
    bad = [f"{rel}:{n}: term {m.lastgroup[1:]}" for rel, n, line in tracked_lines()
           if (m := rx.search(line))]
    assert not bad, "\n" + "\n".join(bad)


# ---- the generic check (no private input) -----------------------------------------------------

def test_the_generic_check_finds_a_scratch_folder_and_another_users_folder():
    b, f = "\\", "/"
    bad = [f.join(["C:", "Users", "someone", "AppData", "Local", "Temp", "claude", "s", "1", "scratchpad"]),
           b.join(["C:", "Users", "x", "AppData", "Local", "Temp", "Claude", "abc", "t.md"]),
           (b * 2).join(["see C:", "Users", "pat", "AppData", "Local", "Temp", "claude", "x"]),
           b.join(["C:", "Users", "jdoe", "notes"]), f.join(["c:", "users", "Jdoe"]),
           (b * 2).join(["\"C:", "Users", "jdoe", "x\""]), b.join(["D:", "Users", "jdoe"]),
           f.join(["", "home", "jdoe", "notes"]), f.join(["see ", "Users", "jdoe"])]
    for s in bad:
        assert generic_problem(s), s
    good = [b.join(["C:", "Users", "someone", "AppData", "Local", "Temp", "toolrun", "s"]),
            f.join(["C:", "Users", "me", "AppData"]), b.join(["C:", "Users", "pat"]),
            b.join(["C:", "Users", "x", "y"]), f.join(["C:", "Users", "user", "Brain"]),
            b.join(["C:", "Users", "...", "Brain"]), b.join(["C:", "Users", "<name>", "Brain"]),
            b.join(["C:", "Users", "$env:USERNAME"]), "%USERPROFILE%\\.claude", "a plain line",
            f.join(["", "home", "user", "x"]), "https://example.com/users/jdoe", "docs/home/jdoe"]
    for s in good:
        assert not generic_problem(s), s


@needs_git
def test_no_tracked_file_holds_a_scratch_path_or_another_users_folder():
    bad = [f"{rel}:{n}: {why}: {line.strip()[:160]}" for rel, n, line in tracked_lines()
           if (why := generic_problem(line))]
    assert not bad, "\n" + "\n".join(bad)


@needs_git
def test_the_personal_instructions_file_is_ignored_and_untracked():
    r = subprocess.run(["git", "check-ignore", "-q", "CLAUDE.local.md"], cwd=str(REPO))
    assert r.returncode == 0, "CLAUDE.local.md is not ignored"
    assert "CLAUDE.local.md" not in tracked_files()
