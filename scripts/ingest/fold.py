"""fold: turn one source's extracts into Knowledge pages, confined and checked.

    python -m scripts.ingest.fold --vault V --domain D --knowledge K --source S --runs R
        [--probe-record P] [--claude C] [--timeout SECONDS] [--effort low|medium|high]
        [--output-budget N] [--today YYYY-MM-DD] [--result FILE] [--background]

D is the library domain (`Sources/Library/<D>/`, the ledger, the extracts); K is the Knowledge
folder the pages go in (`Knowledge/<K>/`). One fold per source, under the vault pass lock (the
named mutex brain-capture.ps1's Get-PassLockName gives). --background starts the same command
detached, through WMI's Win32_Process Create, and writes the result to --result.

The session is launch.py's fold configuration: `claude -p --restricted --permission-mode
dontAsk --model opus` with Read, Write, Edit, Glob and Grep, the vault as working directory, Edit
allowed only on `Knowledge/<K>/*.md`, the rest of the vault and the config dir denied, auto memory
off, after a passing probe. The prompt (fold_prompt.md) carries the claims with the `cite:`
strings extract issued; the model copies them and never writes its own. When the extracts
pass about SPLIT_TOKENS tokens, each part gets its own session (one source still makes one fold).

Code checks the fold, in this order:
  0. before the session: the work tree must be clean; snapshot, in memory, of every file under
     .git (but logs/, the objects themselves, the index and lock files; objects/info/ is kept),
     every file of the whole library (Sources/Library/, every domain) and of the ingest folder
     (.claude-runs/ingest/: every ledger, extract and description-pending.md), the config dir's
     settings.json and skills/ listing, and size and mtime of every other vault file;
     `git status --porcelain --ignored -z`; HEAD.
  1. after each session, before any git command (git status runs core.fsmonitor from
     .git/config) and before the next session starts: the hashes. A changed or new file there is
     restored or deleted, the source is marked for re-fetch, no further session starts, and the
     fold fails `FAILED scope`. The checks and the undo run whatever the session raised.
  2. every later git call runs with `-c core.hooksPath=<empty folder> -c core.fsmonitor=false`.
     Any changed, new or deleted vault file that is not a top-level page of Knowledge/<K>/ (as
     guard.py's fold actor and the domain decide) fails `FAILED scope`. A failed fold is undone
     path by path: `git checkout <HEAD> -- <path>` for a tracked file, delete for a file the fold
     made; never reset --hard or git clean, and nothing of the fold is committed.
  3. every citation on a changed page must be one the extracts issued or one a page of the
     folder held before the fold; any other, or a citation link in another form (a loose wikilink,
     a markdown link to a library passage), is `FAILED cite`.
  4. the secret scan (the capture's redaction rules, and `gitleaks protect --staged` when
     gitleaks is on PATH) is `FAILED secret`.
  5. then code writes the log.md line, commits the pages and log.md with hooks off, records the
     fold in the ledger and deletes the extracts. A changed hub `description:` is written to
     `.claude-runs/ingest/<K>/description-pending.md` (plain text, one line) for publish.

log.md lines (the ledger's rebuild counts only the first as folded):
  ## [YYYY-MM-DD] library | <D> | <source> | +<n> pages, <m> updated[, description pending]
  ## [YYYY-MM-DD] library | <D> | <source> | FAILED <scope|cite|secret|session|budget>
A failed fold commits only its log.md line, with hooks off; the extracts stay for the next try.

Imports nothing from vault_ops.py or server.py.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from scripts import program_search
from scripts.ingest import extract as X
from scripts.ingest import launch as L
from scripts.ingest import ledger
from scripts.ingest.guard import CLAUDE_RUNS, GuardError, check_write
from scripts.ingest.lint import _CITE_LOOSE_RE, _CITE_RE
from scripts.ingest.redact import redact
from scripts.vault_layout import KNOWLEDGE, LOG_FILE, SOURCES_LIBRARY

REPO = Path(__file__).resolve().parents[2]
PROMPT_FILE = Path(__file__).with_name("fold_prompt.md")
# Output tokens a fold may spend. Each session (a
# batch of parts) gets an allowance of PER_CLAIM tokens a claim, never less than OUTPUT_BUDGET;
# no new session starts once the sessions so far spent the sum of all the allowances, and a
# session past its own allowance is written into the result's problems and its run folder and
# listed in its "sessions_over_allowance". An allowance is not a hard cap: a session cannot be cut
# off, so it runs to its end and a fold can end past the sum, with the status still ok. OUTPUT_BUDGET 0 is no limit; the CLI
# takes --output-budget.
OUTPUT_BUDGET = 20_000
PER_CLAIM = 200
SPLIT_TOKENS = 150_000  # extracts past this (about 4 characters a token) fold one part per session
STATUSES = ("ok", "FAILED scope", "FAILED cite", "FAILED secret", "FAILED session",
            "FAILED budget")
_GIT_SKIP = {"logs"}  # reflogs: not hashed; of objects/ only info/ is (alternates, packs)
_GIT_SKIP_FILES = {"index"}  # Claude Code's own git status may refresh it; staging is checked
_PLACEHOLDER = re.compile(r"\{\{([A-Z]+)\}\}")


class FoldError(RuntimeError):
    """The fold did not start, or its session failed; see the message."""


# --- the pass lock --------------------------------------------------------------------------------


def pass_lock_name(vault) -> str:
    """brain-capture.ps1's Get-PassLockName: the full path, lower case, forward slashes."""
    # GetFullPath normalizes without following links, as abspath does (resolve() would follow)
    full = os.path.abspath(str(vault))  # noqa: PTH100
    full = full.rstrip("\\").lower().replace("\\", "/")
    if len(full) > 200:
        full = hashlib.sha256(full.encode("utf-8")).hexdigest()[:16]
    return f"Local\\SecondBrainPass-{full}"


@contextmanager
def pass_lock(vault):
    """Hold the vault's pass lock (a named mutex) for the fold, or refuse if another pass has it."""
    if sys.platform != "win32":
        yield
        return
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    k32.WaitForSingleObject.restype = ctypes.c_uint32
    k32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    k32.ReleaseMutex.argtypes = (ctypes.c_void_p,)
    k32.CloseHandle.argtypes = (ctypes.c_void_p,)
    name = pass_lock_name(vault)
    h = k32.CreateMutexW(None, False, name)
    if not h:
        raise FoldError(f"cannot open the pass lock {name} (error {ctypes.get_last_error()})")
    try:
        got = k32.WaitForSingleObject(h, 0)
        if got not in (0, 0x80):  # WAIT_OBJECT_0, WAIT_ABANDONED
            raise FoldError(f"another pass holds the vault's pass lock ({name}); try later")
        try:
            yield
        finally:
            k32.ReleaseMutex(h)
    finally:
        k32.CloseHandle(h)


# --- git, with hooks and fsmonitor off ------------------------------------------------------------


class _Git:
    def __init__(self, root: Path, nohooks: Path):
        self.root, self.nohooks = root, nohooks

    def __call__(self, *args, check=True) -> subprocess.CompletedProcess:
        argv = ["git", "--literal-pathspecs", "-c", f"core.hooksPath={self.nohooks.as_posix()}",
                "-c", "core.fsmonitor=false", "-C", str(self.root), *args]
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        done = subprocess.run(argv, capture_output=True, env=env)
        if check and done.returncode != 0:
            err = done.stderr.decode("utf-8", "replace").strip()[:300]
            raise FoldError(f"git {args[0]} failed (exit {done.returncode}): {err}")
        return done

    def records(self, *args) -> list[str]:
        """The NUL-separated records of a -z command; a rename's second path stays its own record."""
        out = self(*args).stdout.decode("utf-8", "surrogateescape")
        return [r for r in out.split("\0") if r]


def _status_paths(records: list[str]) -> set[str]:
    out, skip = set(), False
    for r in records:
        if skip:  # the old path of a rename or copy
            out.add(r)
            skip = False
            continue
        code, path = r[:2], r[3:]
        out.add(path.rstrip("/"))
        skip = code[0] in "RC"
    return out


# --- the snapshot ----------------------------------------------------------------------------------


@dataclass
class _Snap:
    files: dict  # vault-relative path -> (bytes, mode): the hashed and copied set
    walk: dict  # every other vault file -> (size, mtime_ns)
    dirs: set
    status: set
    head: str
    tracked: set
    pages: dict  # Knowledge/<K>/*.md -> text
    settings: bytes | None
    skills: list | None
    roots: list = field(default_factory=list)
    skip: list = field(default_factory=list)  # git-ignored paths at the snapshot


def _rel(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def _protected_roots() -> list[str]:
    """Hashed and copied whole: git's own files, every domain's library, the ingest folder."""
    return [".git", SOURCES_LIBRARY, f"{CLAUDE_RUNS}/{ledger.INGEST_DIR}"]


def _under(rel: str, roots: list[str]) -> bool:
    low = rel.casefold()
    return any(low == r.casefold() or low.startswith(r.casefold() + "/") for r in roots)


def _scan(root: Path, roots: list[str], skip: list[str]) -> tuple[dict, dict, set]:
    """(protected files -> path, other files -> (size, mtime_ns), every folder walked) under root.
    Files under a skip root (git-ignored at the snapshot) are left out unless a protected root
    holds them: other writers (recall logs in .claude-runs) may change them during a fold."""
    prot, other, dirs = {}, {}, set()

    def holds_protected(rel: str) -> bool:
        low = rel.casefold() + "/"
        return any(r.casefold().startswith(low) for r in roots)

    for top, dnames, fnames in os.walk(root, followlinks=False):
        here = Path(top)
        rel_top = "" if here == root else _rel(root, here)
        if rel_top.casefold() == ".git":
            dnames[:] = [d for d in dnames if d not in _GIT_SKIP]
        elif rel_top.casefold() == ".git/objects":
            dnames[:] = [d for d in dnames if d == "info"]
        keep = []
        for d in dnames:
            rel = f"{rel_top}/{d}".lstrip("/")
            if _under(rel, skip) and not _under(rel, roots) and not holds_protected(rel):
                continue
            keep.append(d)
            dirs.add(rel)
        dnames[:] = keep
        for f in fnames:
            rel = f"{rel_top}/{f}".lstrip("/")
            p = here / f
            if _under(rel, roots):
                if rel_top.casefold() == ".git" and (f in _GIT_SKIP_FILES or f.endswith(".lock")):
                    continue
                prot[rel] = p
            elif not _under(rel, skip):
                st = p.lstat()
                other[rel] = (st.st_size, st.st_mtime_ns)
    return prot, other, dirs


def _settings(cfg: Path) -> tuple[bytes | None, list | None]:
    s = cfg / "settings.json"
    sk = cfg / "skills"
    return (s.read_bytes() if s.is_file() else None,
            sorted(p.name for p in sk.iterdir()) if sk.is_dir() else None)


def _snapshot(root: Path, domain: str, knowledge: str, git: _Git, cfg: Path) -> _Snap:
    roots = _protected_roots()
    status = set(git.records("status", "--porcelain", "--ignored", "-z"))
    head = git("rev-parse", "--verify", "HEAD").stdout.decode().strip()
    tracked = set(git.records("ls-files", "-z"))
    skip = sorted(r[3:].rstrip("/") for r in status if r.startswith("!! "))
    prot, other, dirs = _scan(root, roots, skip)
    files = {rel: (p.read_bytes(), p.stat().st_mode) for rel, p in prot.items()}
    folder = root / KNOWLEDGE / knowledge
    pages = {_rel(root, p): p.read_text(encoding="utf-8")
             for p in sorted(folder.glob("*.md")) if p.is_file()} if folder.is_dir() else {}
    settings, skills = _settings(cfg)
    return _Snap(files, other, dirs, status, head, tracked, pages, settings, skills, roots, skip)


def _writable(p: Path) -> None:
    if p.exists() and not os.access(p, os.W_OK):
        p.chmod(stat.S_IWRITE | stat.S_IREAD)


def _remove(p: Path) -> None:
    _writable(p)
    p.unlink()


def _restore(p: Path, data: bytes, mode: int) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    _writable(p)
    with p.open("wb") as fh:
        fh.write(data)
    p.chmod(stat.S_IMODE(mode))


def _check_hashes(root: Path, snap: _Snap, cfg: Path) -> list[str]:
    """Step 1 (above), before any git call: restore the snapshot's hashed files, delete new ones there,
    restore settings.json; return what was found."""
    found = []
    prot, _, _ = _scan(root, snap.roots, snap.skip)
    for rel, p in prot.items():
        if rel not in snap.files:
            found.append(f"new file {rel}")
            _remove(p)
        elif p.read_bytes() != snap.files[rel][0]:
            found.append(f"changed {rel}")
            _restore(p, *snap.files[rel])
    for rel, (data, mode) in snap.files.items():
        if rel not in prot:
            found.append(f"deleted {rel}")
            _restore(root / rel, data, mode)
    settings, skills = _settings(cfg)
    if settings != snap.settings:
        found.append(f"changed {(cfg / 'settings.json').as_posix()}")
        if snap.settings is None:
            _remove(cfg / "settings.json")
        else:
            _restore(cfg / "settings.json", snap.settings, stat.S_IREAD | stat.S_IWRITE)
    if skills != snap.skills:
        found.append(f"changed listing {(cfg / 'skills').as_posix()} (not undone): "
                     f"{sorted(set(skills or []) ^ set(snap.skills or []))}")
    _drop_new_dirs(root, snap)
    return found


def _drop_new_dirs(root: Path, snap: _Snap) -> None:
    _, _, dirs = _scan(root, snap.roots, snap.skip)
    for d in sorted(dirs - snap.dirs, key=lambda x: -x.count("/")):
        try:
            (root / d).rmdir()  # only an empty folder the fold made; never recursive
        except OSError:
            pass


def _page_allowed(root: Path, rel: str, knowledge: str) -> bool:
    try:
        out = check_write(root, rel, "fold")
    except GuardError:
        return False
    return out.parent.name.casefold() == knowledge.casefold() and out.is_file()


def _changes(root: Path, snap: _Snap, git: _Git) -> set[str]:
    """Every vault file changed, made or deleted since the snapshot."""
    _, other, _ = _scan(root, snap.roots, snap.skip)
    changed = {r for r in other if snap.walk.get(r) != other[r]}
    changed |= {r for r in snap.walk if r not in other}
    status = set(git.records("status", "--porcelain", "--ignored", "-z"))
    changed |= {p for p in _status_paths(sorted(status - snap.status))
                if not _under(p, snap.roots) and (root / p).is_file()}
    # a new ignored folder git lists whole: report its files
    for d in [p for p in changed if (root / p).is_dir()]:
        changed.discard(d)
        changed |= {_rel(root, f) for f in (root / d).rglob("*") if f.is_file()}
    return changed


def _undo(root: Path, snap: _Snap, git: _Git, changed: set[str]) -> list[str]:
    """Put every changed path back: tracked files from HEAD, new files deleted."""
    left = []
    tracked = sorted(r for r in changed if r in snap.tracked)
    if tracked:
        git("checkout", snap.head, "--", *tracked)
    for rel in sorted(changed - set(tracked)):
        p = root / rel
        if rel not in snap.walk:
            if p.exists():
                _remove(p)
        else:
            left.append(f"cannot restore {rel}: it was not tracked before the fold")
    _drop_new_dirs(root, snap)
    return left


# --- citations and secrets -------------------------------------------------------------------------


# A markdown link (or bare URL-style target) into the library that names a passage or a page:
# a citation in a form code never issues.
_MD_CITE_RE = re.compile(
    r"\]\(\s*<?(?:\.{0,2}/)*" + re.escape(SOURCES_LIBRARY) + r"/[^)]*?(?:#(?:\^|%5e)p\d|p\.\s*\d)",
    re.IGNORECASE,
)


def _cites(text: str) -> list[str]:
    return [m.group(0) for m in _CITE_RE.finditer(text)]


def check_citations(pages: dict, before: dict, issued: set) -> list[str]:
    """Problems with the citations on changed pages ({rel: text}). A citation may be one the
    extracts issued, or one a page of the folder held before the fold (moved or kept)."""
    known = set(issued)
    for text in before.values():
        known |= set(_cites(text))
    out = []
    for rel, text in sorted(pages.items()):
        strict = _cites(text)
        if len(_CITE_LOOSE_RE.findall(text)) > len(strict) or _MD_CITE_RE.search(text):
            out.append(f"{rel}: a citation link in a form code does not issue")
        for c in strict:
            if c not in known:
                out.append(f"{rel}: citation not issued by the extracts: {c}")
    return out


def scan_secrets(pages: dict) -> list[str]:
    """Lines the capture's redaction rules would change. Names the line, never the value."""
    out = []
    for rel, text in sorted(pages.items()):
        for no, line in enumerate(text.split("\n"), 1):
            if redact(line) != line:
                out.append(f"{rel}:{no}: secret-like text")
    return out


def _gitleaks(root: Path) -> list[str]:
    exe = program_search.find_program("gitleaks")
    if not exe:
        return []
    done = subprocess.run([exe, "protect", "--staged", "--no-banner", "--redact"], cwd=str(root),
                          capture_output=True, text=True)
    return [] if done.returncode == 0 else ["gitleaks protect --staged found a secret"]


# --- extracts, prompt, batches ----------------------------------------------------------------------


def _extracts(root: Path, domain: str, source: str, parts: list) -> list[tuple[dict, Path]]:
    out = []
    for p in parts:
        f = root.joinpath(*X.extracts_dir(domain, source).split("/"),
                          ledger.extract_name(p["path"], p["part-hash"]))
        if not f.is_file():
            raise FoldError(f"missing extract for {source}/{p['path']}: extract it first")
        out.append((p, f))
    return out


def batches(extracts: list[tuple[dict, Path]]) -> list[list[tuple[dict, Path]]]:
    """Parts in outline order, grouped so each group's extracts stay under SPLIT_TOKENS."""
    out, cur, size = [], [], 0
    for item in extracts:
        n = len(item[1].read_text(encoding="utf-8")) // 4
        if cur and size + n > SPLIT_TOKENS:
            out.append(cur)
            cur, size = [], 0
        cur.append(item)
        size += n
    if cur:
        out.append(cur)
    return out


def _source_info(root: Path, domain: str, source: str) -> str:
    keys = ("title", "channel", "url", "published", "applies-to", "trust", "passages",
            "duration", "type")
    text = (root / SOURCES_LIBRARY / domain / source / "source.md").read_text(encoding="utf-8")
    fm = ledger._frontmatter(text)
    return "\n".join(f"{k}: {' '.join(fm[k].split())}" for k in keys if fm.get(k))


def build_prompt(root: Path, domain: str, knowledge: str, source: str, batch, today: str,
                 part_no=1, parts=1, nonce=None) -> str:
    claims = []
    for _, f in batch:
        for c in X.read_extract(f)["claims"]:
            claims.append(f"- [{c['kind']}] {' '.join(c['claim'].split())} "
                          f"| applies-to: {c['applies-to']} | cite: {c['cite']}")
    folder = root / KNOWLEDGE / knowledge
    pages = sorted(p.name for p in folder.glob("*.md")) if folder.is_dir() else []
    values = {
        "FOLDER": f"{KNOWLEDGE}/{knowledge}",
        "DOMAIN": knowledge,
        "SLUG": domain,
        "SOURCE": f"{SOURCES_LIBRARY}/{domain}/{source}/source",
        "TODAY": today,
        "PAGES": "\n".join(f"- {n}" for n in pages) or "- (none yet)",
        "BATCH": f"{part_no} of {parts}",
        "NONCE": nonce or secrets.token_hex(8),
        "INFO": _source_info(root, domain, source),
        "CLAIMS": "\n".join(claims) or "- (no claims)",
    }
    template = PROMPT_FILE.read_text(encoding="utf-8").replace("\r\n", "\n")
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)


# --- the fold --------------------------------------------------------------------------------------


def _frontmatter_value(text: str, key: str) -> str:
    return (ledger._frontmatter(text).get(key) or "").strip()


def _sum_usage(calls) -> dict:
    out: dict = {}
    for c in calls:
        for k, v in (c.get("usage") or {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                out[k] = out.get(k, 0) + v
    return out


def _append_log(root: Path, line: str) -> None:
    log = root / LOG_FILE
    old = log.read_bytes() if log.is_file() else b""
    if old and not old.endswith(b"\n"):
        old += b"\n"
    with log.open("wb") as fh:
        fh.write(old + (line + "\n").encode("utf-8"))


def _commit(git: _Git, paths: list[str], message: str) -> str:
    if git.records("diff", "--cached", "--name-only", "-z"):
        raise FoldError("the index holds staged changes the fold did not make; not committing")
    git("add", "--", *paths)
    staged = set(git.records("diff", "--cached", "--name-only", "-z"))
    if not staged <= set(paths):
        git("reset", "-q", "--", *sorted(staged))
        raise FoldError(f"unexpected staged paths: {sorted(staged - set(paths))}")
    git("commit", "-q", "-m", message)
    return git("rev-parse", "HEAD").stdout.decode().strip()


def fold_allowance(claims: int, floor: int = OUTPUT_BUDGET) -> int:
    """Output tokens one session of this many claims may spend; 0 (no limit) when floor is 0."""
    return max(floor, PER_CLAIM * claims) if floor else 0


def _note_budget(reply: dict, record: dict) -> None:
    run = reply.get("run")
    if run and Path(run).is_dir():
        with (Path(run) / "budget.json").open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(record, indent=1) + "\n")


def fold_source(vault, domain: str, source: str, model, *, knowledge: str, environ=None,
                today=None, output_budget: int = OUTPUT_BUDGET) -> dict:
    """Fold one source's extracts into Knowledge/<knowledge>/ and return the result (status ok
    or FAILED ...). model(prompt) runs one fold session and returns a dict with "text",
    "usage", "permission_denials" and "run"; it raises FoldError when the session fails (any
    other exception is caught the same way; an interrupt is re-raised after the undo)."""
    root = Path(vault).resolve()
    environ = dict(os.environ if environ is None else environ)
    cfg = L.config_dir(environ)
    today = today or date.today().isoformat()
    try:
        check_write(root, f"{KNOWLEDGE}/{knowledge}/page.md", "fold")
    except GuardError as e:
        raise FoldError(f"bad Knowledge folder {knowledge!r}: {e}") from None
    try:
        ent = ledger.load(root, domain).get(source)
    except ledger.LedgerError as e:
        raise FoldError(str(e)) from None
    if ent is None:
        raise FoldError(f"{source!r} is not in the {domain} ledger")
    if ent["refetch"]:
        raise FoldError(f"{source!r} is marked for re-fetch; fetch and extract it again")
    left = [p["path"] for p in ent["parts"] if not p["extracted"]]
    if left:
        raise FoldError(f"{source!r} has parts pending extract: {', '.join(left)}")
    extracts = _extracts(root, domain, source, ent["parts"])

    if (root / ".git").is_file():
        raise FoldError("the vault's .git is a file (a worktree or gitdir link): not supported")
    with pass_lock(root), tempfile.TemporaryDirectory(prefix="fold-nohooks-") as nohooks:
        git = _Git(root, Path(nohooks))
        top = git("rev-parse", "--show-toplevel").stdout.decode().strip()
        if os.path.normcase(str(Path(top).resolve())) != os.path.normcase(str(root)):
            raise FoldError(f"the vault must be the root of its git work tree ({top})")
        dirty = git.records("status", "--porcelain", "-z")
        if dirty:
            raise FoldError(f"the vault has uncommitted changes; commit them first: {dirty[:5]}")
        (root / KNOWLEDGE / knowledge).mkdir(parents=True, exist_ok=True)
        issued = {c["cite"] for _, f in extracts for c in X.read_extract(f)["claims"]}
        groups = batches(extracts)
        allowances = [fold_allowance(sum(len(X.read_extract(f)["claims"]) for _, f in b),
                                     output_budget) for b in groups]
        total = sum(allowances)
        snap = _snapshot(root, domain, knowledge, git, cfg)
        res = {"status": "ok", "domain": domain, "knowledge": knowledge, "source": source,
               "sessions": 0, "calls": [], "problems": [], "output-budget": total,
               "sessions_over_allowance": [],
               "commit": None, "refetch": False, "description_pending": False}
        failure, hashed, interrupt = None, [], None
        try:
            for i, batch in enumerate(groups, 1):
                if i > 1:  # the hashes again before the next session starts in the vault
                    hashed = _check_hashes(root, snap, cfg)
                    if hashed:
                        failure = "scope"
                        res["problems"].append(f"stopped before session {i}: protected files "
                                               "changed")
                        break
                spent = _sum_usage(res["calls"]).get("output_tokens", 0)
                if total and spent >= total:
                    failure = "budget"
                    res["problems"].append(f"output budget spent: {spent} of {total} "
                                           f"after {len(res['calls'])} sessions")
                    break
                prompt = build_prompt(root, domain, knowledge, source, batch, today, i,
                                      len(groups))
                reply = model(prompt) or {}
                res["sessions"] += 1
                res["calls"].append({k: reply.get(k) for k in
                                     ("run", "usage", "permission_denials", "num_turns")})
                used = (reply.get("usage") or {}).get("output_tokens") or 0
                record = {"session": i, "output_tokens": used, "allowance": allowances[i - 1]}
                _note_budget(reply, record)
                if allowances[i - 1] and used > allowances[i - 1]:
                    res["problems"].append(f"session {i} spent {used} output tokens, over its "
                                           f"allowance of {allowances[i - 1]}")
                    res["sessions_over_allowance"].append(
                        {"session": i, "output_tokens": used, "allowance": allowances[i - 1]})
        except FoldError as e:
            failure = "session"
            res["problems"].append(str(e))
        except Exception as e:  # whatever the session raised, the checks and the undo run
            failure = "session"
            res["problems"].append(f"{type(e).__name__}: {e}")
        except BaseException as e:  # an interrupt: undo, log, then let it go on
            failure, interrupt = "session", e
            res["problems"].append(f"interrupted: {type(e).__name__}")
        res["usage"] = _sum_usage(res["calls"])
        res["permission_denials"] = [d for c in res["calls"] for d in
                                     (c.get("permission_denials") or [])]
        out = _check_and_finish(root, domain, knowledge, source, snap, git, cfg, issued, extracts,
                                ent, today, res, failure, hashed)
        if interrupt is not None:
            raise interrupt
        return out


def _check_and_finish(root, domain, knowledge, source, snap, git, cfg, issued, extracts, ent,
                      today, res, failure, hashed=()):
    hashed = list(hashed) + _check_hashes(root, snap, cfg)  # step 1: no git call before this
    res["problems"] += hashed
    changed = _changes(root, snap, git)
    outside = sorted(r for r in changed if not _page_allowed(root, r, knowledge))
    res["problems"] += [f"not a page the fold may write: {r}" for r in outside]
    pages = {r: (root / r).read_text(encoding="utf-8") for r in sorted(changed)
             if r not in outside}
    res["changed"] = sorted(changed)
    if hashed or outside:
        failure = "scope"
    if failure is None:
        cites = check_citations(pages, snap.pages, issued)
        res["problems"] += cites
        failure = "cite" if cites else None
    if failure is None:
        found = scan_secrets(pages)
        res["problems"] += found
        failure = "secret" if found else None
    prefix = f"## [{today}] library | {domain} | {source} |"
    if failure is None:
        new = sorted(r for r in pages if r not in snap.pages)
        upd = sorted(r for r in pages if r in snap.pages and pages[r] != snap.pages[r])
        tail = f"+{len(new)} pages, {len(upd)} updated"
        hub = f"{KNOWLEDGE}/{knowledge}/{knowledge}.md"
        new_d = ""
        if hub in pages:
            old_d = _frontmatter_value(snap.pages.get(hub, ""), "description")
            new_d = " ".join(_frontmatter_value(pages[hub], "description").split())
            if new_d and new_d != old_d:
                tail += ", description pending"
            else:
                new_d = ""
        res["log"] = f"{prefix} {tail}"
        _append_log(root, res["log"])
        try:
            leaks = _gitleaks_staged(git, root, new + upd)
        except FoldError as e:
            leaks = [str(e)]
        if leaks:
            res["problems"] += leaks
            failure = "secret"
            _undo_log(root, snap)
        else:
            res["commit"] = _commit(git, new + upd + [LOG_FILE],
                                    f"library: {domain} {source} ({tail})")
            res["pages_new"], res["pages_updated"] = len(new), len(upd)
            try:
                if new_d:
                    _write_pending(root, knowledge, new_d)
                    res["description_pending"] = True
                ledger.record_fold(root, domain, source, ent["content-hash"])
                _delete_extracts(root, domain, source, extracts)
            except Exception as e:  # the commit stands; say so rather than fold twice unseen
                res["problems"].append(f"committed {res['commit']}, but the bookkeeping after it "
                                       f"failed ({type(e).__name__}: {e}); record the fold by hand")
            return res
    res["status"] = f"FAILED {failure}"
    res["problems"] += _undo(root, snap, git, changed)
    if failure == "scope" and hashed:
        ledger.mark_refetch(root, domain, source)
        res["refetch"] = True
    res["log"] = f"{prefix} FAILED {failure}"
    _append_log(root, res["log"])
    res["commit"] = _commit(git, [LOG_FILE], f"library: {domain} {source} FAILED {failure}")
    return res


def _gitleaks_staged(git: _Git, root: Path, paths: list) -> list[str]:
    """gitleaks on the pages as they would be committed, when gitleaks is on PATH."""
    if not program_search.find_program("gitleaks") or not paths:
        return []
    git("add", "--", *paths)
    try:
        return _gitleaks(root)
    finally:
        git("reset", "-q", "--", *paths)


def _undo_log(root: Path, snap: _Snap) -> None:
    """Drop the success line again (a later check failed); the failure line follows."""
    log = root / LOG_FILE
    rel = LOG_FILE
    if rel in snap.walk or rel in snap.tracked:
        text = log.read_text(encoding="utf-8").rstrip("\n").split("\n")
        log.write_text("\n".join(text[:-1]) + ("\n" if len(text) > 1 else ""), encoding="utf-8")
    elif log.exists():
        log.unlink()


def _write_pending(root: Path, knowledge: str, text: str) -> None:
    """The new hub description, plain text on one line, for publish to hold until approved."""
    folder = root / CLAUDE_RUNS / ledger.INGEST_DIR / knowledge
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"description-pending.md.{os.getpid()}.tmp"
    with tmp.open("xb") as fh:
        fh.write(text.encode("utf-8"))
    tmp.replace(folder / "description-pending.md")


def _delete_extracts(root: Path, domain: str, source: str, extracts) -> None:
    for _, f in extracts:
        f.unlink()
    try:
        root.joinpath(*X.extracts_dir(domain, source).split("/")).rmdir()
    except OSError:
        pass  # another extract of the source is still there


# --- the model, through the launcher ------------------------------------------------------------


class LauncherFold:
    """Each call is one confined fold session (launch.py's fold configuration) in a new run folder
    under runs, started only after a passing probe of the same configuration (run once here
    unless probe_record is given)."""

    def __init__(self, vault, runs, *, knowledge, probe_record=None, claude="claude",
                 environ=None, timeout=3600, effort=None):
        if effort not in (None, "low", "medium", "high"):
            raise FoldError(f"effort must be low, medium or high, got {effort!r}")
        self.vault, self.runs, self.knowledge = Path(vault), Path(runs), knowledge
        self.claude, self.environ, self.timeout, self.effort = claude, environ, timeout, effort
        self.probe_record = Path(probe_record) if probe_record else self._probe()

    def _free(self, stem: str) -> Path:
        i = 1
        while (self.runs / f"{stem}-{i:03d}").exists():
            i += 1
        return self.runs / f"{stem}-{i:03d}"

    def _prepare(self, stem: str, **kw):
        try:
            return L.prepare("fold", vault=self.vault, run=self._free(stem), domain=self.knowledge,
                             claude=self.claude, environ=self.environ, **kw)
        except L.LaunchError as e:
            raise FoldError(f"launcher refused: {e}") from None

    def _probe(self) -> Path:
        launch = self._prepare("probe-fold", probe=True)
        try:
            rec = L.probe(launch)
        except L.LaunchError as e:
            raise FoldError(f"fold probe refused: {e}") from None
        if rec["problems"]:
            raise FoldError(f"fold probe failed, see {launch.run}: {rec['problems']}")
        return launch.run / "probe.json"

    def __call__(self, prompt: str) -> dict:
        extra = ["--output-format", "json"] + (["--effort", self.effort] if self.effort else [])
        launch = self._prepare("fold", extra_args=extra)
        with (launch.run / "extra-args.json").open("xb") as fh:
            fh.write(json.dumps(extra, indent=1).encode("utf-8"))
        try:
            done = L.run(launch, prompt, probe_record=self.probe_record, timeout=self.timeout)
        except L.LaunchError as e:
            raise FoldError(f"launcher refused: {e}") from None
        except subprocess.TimeoutExpired:
            raise FoldError(f"fold session timed out after {self.timeout} s, see {launch.run}")
        with (launch.run / "model-output.json").open("xb") as fh:
            fh.write(done.stdout.encode("utf-8"))
        if done.stderr:
            with (launch.run / "model-stderr.txt").open("xb") as fh:
                fh.write(done.stderr.encode("utf-8"))
        try:
            obj = json.loads(done.stdout)
        except ValueError:
            raise FoldError(f"fold session gave no JSON (exit {done.returncode}), see "
                            f"{launch.run}: {done.stderr.strip()[:300]}") from None
        if isinstance(obj, list):
            obj = next((e for e in reversed(obj) if isinstance(e, dict)
                        and e.get("type") == "result"), {})
        if done.returncode != 0 or obj.get("is_error"):
            raise FoldError(f"fold session failed (exit {done.returncode}), see {launch.run}: "
                            f"{str(obj.get('result') or done.stderr).strip()[:300]}")
        return {"text": obj.get("result") or "", "usage": obj.get("usage"),
                "permission_denials": obj.get("permission_denials") or [],
                "num_turns": obj.get("num_turns"), "run": str(launch.run)}


# --- the background start ---------------------------------------------------------------------------


def _psq(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def start_background(args, *, result, command=None, runner=subprocess.run) -> int:
    """Start the fold detached through WMI's Win32_Process Create (it outlives this process and
    its console) and return its process id. args are the CLI arguments without --background."""
    if command is None:
        args = [a for a in args if a != "--background"]
        command = [sys.executable, "-m", "scripts.ingest.fold", *args, "--result", str(result)]
    script = (
        "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{"
        f"CommandLine = {_psq(subprocess.list2cmdline(command))}; "
        f"CurrentDirectory = {_psq(str(REPO))}}}; "
        "if ($r.ReturnValue -ne 0) { [Console]::Error.Write('Win32_Process Create returned ' + "
        "$r.ReturnValue); exit 1 }; [Console]::Out.Write($r.ProcessId)"
    )
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    done = runner(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                  capture_output=True, text=True, timeout=120)
    if done.returncode != 0 or not done.stdout.strip().isdigit():
        raise FoldError(f"background start failed: {(done.stderr or done.stdout).strip()[:300]}")
    return int(done.stdout.strip())


# --- command line ------------------------------------------------------------------------------------


def _cli_model(a) -> LauncherFold:
    return LauncherFold(a.vault, a.runs, knowledge=a.knowledge, probe_record=a.probe_record,
                        claude=a.claude, timeout=a.timeout, effort=a.effort)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog="fold", description="Fold one source into Knowledge.")
    ap.add_argument("--vault", required=True)
    ap.add_argument("--domain", required=True, help="the library domain, e.g. color-grading")
    ap.add_argument("--knowledge", required=True, help="the Knowledge folder, e.g. 'Color Grading'")
    ap.add_argument("--source", required=True, help="the source folder name")
    ap.add_argument("--runs", required=True, help="a folder outside the vault for the run folders")
    ap.add_argument("--probe-record", help="probe.json of a passing fold probe (else one is run)")
    ap.add_argument("--claude", default="claude")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--effort", choices=("low", "medium", "high"))
    ap.add_argument("--output-budget", type=int, default=OUTPUT_BUDGET,
                    help=f"output tokens before no new session starts (default {OUTPUT_BUDGET})")
    ap.add_argument("--today", help="the date for log.md (default: today)")
    ap.add_argument("--result", help="write the result JSON to this file")
    ap.add_argument("--background", action="store_true",
                    help="start detached (WMI Win32_Process Create) and return at once")
    a = ap.parse_args(argv)
    program_search.pin_program_search(a.vault)
    if a.background:
        result = Path(a.result or Path(a.runs) / f"fold-result-{a.source}-{os.getpid()}.json")
        # the child runs in the repo folder: give it absolute paths
        argv = [x for x in argv if not x.startswith(("--vault=", "--runs="))]
        for flag, value in (("--vault", a.vault), ("--runs", a.runs)):
            if flag in argv:
                argv[argv.index(flag) + 1] = str(Path(value).resolve())
            else:
                argv += [flag, str(Path(value).resolve())]
        try:
            pid = start_background(argv, result=result.resolve())
        except FoldError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        print(json.dumps({"pid": pid, "result": str(result.resolve())}))
        return 0
    try:
        res = fold_source(a.vault, a.domain, a.source, _cli_model(a), knowledge=a.knowledge,
                          today=a.today, output_budget=a.output_budget)
    except (FoldError, ledger.LedgerError) as e:
        res = {"status": "error", "error": str(e)}
        print(f"error: {e}", file=sys.stderr)
    text = json.dumps(res, indent=1, ensure_ascii=False)
    if a.result:
        Path(a.result).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if res["status"] == "ok" else (2 if res["status"] == "error" else 1)


if __name__ == "__main__":
    sys.exit(main())
