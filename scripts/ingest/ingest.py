"""ingest: take sources into the knowledge base, end to end, on the owner's yes.

    python -m scripts.ingest.ingest --vault V --domain D [--knowledge K]
        (--url U ... | --file F ... | --folder DIR | --list FILE | --stdin --title T)
        [--licence L] [--slug S] [--pages A-B] [--chapters A-B] [--runs R]
        [--dry-run] [--private-ok] [--background] [--max-sonnet N] [--max-opus N]
        [--json] [--today YYYY-MM-DD]
    python -m scripts.ingest.ingest --vault V --domain D --plan TOKEN [--private-ok] [--background]
    python -m scripts.ingest.ingest --status TOKEN [--runs R]

D is the library slug (`color-grading`), K the Knowledge folder (default: D's words capitalised,
`Color Grading`). R holds plans, results and session folders, outside the vault (default:
meridian_env.data_dir("ingest-runs")). Input kinds may be mixed; they expand in the order above:
--folder takes its top-level .md, .markdown, .txt, .html, .htm and .pdf files by name, --list one
URL per line (# comments and blank lines skipped).

The pipeline is the ingest modules' own functions, called in-process:
  1. plan: every input is fetched into a scratch copy under R/plans/<token>/ (the vault is not
     touched), each source's state is read from the vault (new, to resume, already folded, or
     changed), and the estimate (estimate.py) is printed as one block before any model call.
     The plan record is R/plans/<token>.json; the token is 32 lowercase hex characters.
  2. preflight, at plan and again at apply: the vault is the root of its git work tree, with a
     clean tree; git ignores Sources/Library/<D>/ and .claude-runs/ (this command never edits
     .gitignore); no non-subscription credential is set; yt-dlp is at its minimum when a YouTube
     input is present; the vault pass lock is free.
  3. apply, under the pass lock, per source in order: the scratch copy is written into the vault
     with fetch.write_source after its hash is checked again, then ledger.register_source,
     extract.extract_source (Sonnet), fold.fold_source (Opus); then lint on Knowledge/<K>, report
     only. No publish step: the owner runs publish.py by hand.

--dry-run stops after step 1 and the preflight: exit 0 when an apply would go ahead, 1 when it
would refuse (one "apply would refuse: <reason>" line per reason), 2 on a usage or fetch error.
Every path is checked before the file system sees it (local_path.check): --vault, --runs, --file,
--folder and --list on the command line, and everything a plan file names at --plan (its token,
vault, scratch folder, slugs, part paths, hashes and caps must be what this command wrote, or the
plan is refused as damaged; the scratch folder is always R/plans/<token>/, never the file's own).
A --file, --folder or --stdin source is private: the plan says so and apply refuses it
without --private-ok. --plan applies a plan once, within 24 h, for the same vault, while its
scratch copies are unchanged; the plan is then renamed <token>.used and its scratch copies are
deleted (an expired plan's copies are deleted when any run finds it). --background starts the
apply detached (fold.start_background) with every value on its command line, and prints
{"pid", "result"}; --status TOKEN prints the result, or {"status": "running"} while there is none.
A plan keeps the caps it was made with; --max-sonnet / --max-opus on the --plan line replace them.

Batch rules: a source folded at the same hash is skipped; one whose library folder exists with that
hash is not written again; one whose folder holds another hash is refused (the old folder must be
deleted under the pass lock first) and the batch goes on, as it does after a fetch error; a fold
FAILED scope or FAILED secret stops the batch, and so does a model whose probe fails ("stopped:
probe failed"; the probe runs once, not again for each source). A batch with any error, refused
source, failed fetch or failed session ends "done with errors" and exits 1, never "ok".

Budget: calls are counted per model (input + output + cache creation tokens, probes included;
cache reads are reported, not capped) and no call starts once a model's cap is reached ("stopped:
budget"); the ledger keeps the progress. A session that fails is counted too: its usage is read
from the run folder it left (model-output.json's result event; probe-stream.jsonl for a probe).
When there is none (a session that timed out, or one that never wrote its output), its usage is
unknown and it is counted at its worst case: the prompt's estimate (characters / 4) plus the
model's output cap (WORST_OUTPUT), plus the per-call overhead (estimate.CALL_OVERHEAD). The
result lists every failed session in "failed_sessions", and its status says how many were counted at the worst case. A session or probe that succeeds
but reports no usage (none, not a dict, or no whole number for a counted kind) is counted at the
same worst case and listed in "sessions_without_usage"; that alone does not change the status.
A fold session's output allowance (fold.fold_allowance) is not a hard cap: a session that spends
past it still ends, the status stays ok and it is listed in "sessions_over_allowance" (also per
source), so the overrun is visible; only the budget above stops the next session or call.
For a fold session the worst case leaves out the cache creation of its tool turns
(estimate.FOLD_TURN_ALLOWANCE) and of its reads, so there it is a floor.

Imports nothing from vault_ops.py or server.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from scripts import meridian_env, program_search
from scripts.ingest import estimate as E
from scripts.ingest import extract as X
from scripts.ingest import fetch as F
from scripts.ingest import fold as FD
from scripts.ingest import launch as L
from scripts.ingest import ledger
from scripts.ingest import lint as LN
from scripts.ingest import local_path as LP
from scripts.ingest.guard import _DOMAIN_RE, GuardError, check_write
from scripts.vault_layout import KNOWLEDGE, SOURCES_LIBRARY

TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")
PLAN_TTL_S = 24 * 3600
CAP = 2_000_000  # tokens per model per batch (Sonnet 2M, Opus 2M)
PRIVATE_SENTENCE = "This is a private document; its claims will be committed to the vault repo."
FOLDER_TYPES = (".md", ".markdown", ".txt", ".html", ".htm", ".pdf")
IGNORE_LINES = ("/Sources/Library/", "/.claude-runs/")
STOPS = ("FAILED scope", "FAILED secret")
COUNTED = ("input_tokens", "output_tokens", "cache_creation_input_tokens")
WORST_OUTPUT = {"sonnet": X.OUTPUT_BUDGET, "opus": FD.OUTPUT_BUDGET}  # a failed call, no usage
STEMS = {"sonnet": "extract", "opus": "fold"}  # the launcher models' run folder names
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_HASH_RE = re.compile(r"sha256:[0-9a-f]{64}")
_PART_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]*")


class UsageError(ValueError):
    """A bad argument: exit 2, nothing written."""


class Refused(RuntimeError):
    """The plan cannot be applied: exit 1, nothing written in the vault."""


class Used(Refused):
    """The plan was taken by another apply: no result is written for this one (it would hide the
    running one's status)."""


class BudgetStop(RuntimeError):
    """A model's cap per batch is reached: no further call starts."""


class ProbeStop(RuntimeError):
    """A model's probe failed: the batch stops, the probe is not run again for the next source."""


@dataclass
class Hooks:
    """What the tests replace. None means the real thing."""

    opener: Callable | None = None  # url_safety's opener
    resolve: Callable | None = None  # url_safety's resolver
    run: Callable | None = None  # fetch's yt-dlp runner (fetch_youtube, check_tools)
    transcript_api: Callable | None = None
    extract_model: Callable | None = None  # (vault, runs) -> model(prompt)
    fold_model: Callable | None = None  # (vault, runs, knowledge) -> model(prompt)
    environ: dict | None = None
    background_runner: Callable | None = None  # fold.start_background's runner
    stdin: str | None = None
    now: Callable | None = None


@dataclass
class Input:
    kind: str  # url | file | text
    value: str  # the URL, the absolute file path, or the title of pasted text
    private: bool
    text: str | None = None


# --- names and paths ------------------------------------------------------------------------------


def knowledge_for(domain: str) -> str:
    return " ".join(w.capitalize() for w in domain.split("-"))


def check_token(token) -> str:
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise UsageError("a plan token is 32 lowercase hex characters")
    return token


def default_runs() -> Path:
    return meridian_env.data_dir("ingest-runs")


def local(raw, what: str) -> Path:
    """raw as a checked real path (local_path.check), or UsageError before any file system call."""
    try:
        return Path(LP.check(raw, what))
    except LP.LocalPathError as e:
        raise UsageError(str(e)) from None


def _key(p) -> str:
    return os.path.normcase(str(Path(p).resolve()))


def _inside(path, root) -> bool:
    p, r = _key(path), _key(root)
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def _plans(runs: Path) -> Path:
    return runs / "plans"


def _result_path(runs: Path, token: str) -> Path:
    return runs / "results" / f"{token}.json"


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _rmtree(path: Path) -> None:
    """Delete a scratch folder (its raw copies are read-only; it holds no link)."""
    if not path.is_dir() or path.is_symlink():
        return
    for p in path.rglob("*"):
        if p.is_file() and not p.is_symlink():
            p.chmod(stat.S_IWRITE | stat.S_IREAD)
    shutil.rmtree(path)


# --- inputs ---------------------------------------------------------------------------------------


def expand_inputs(a, vault: Path, stdin_text) -> list[Input]:
    out = []
    for u in a.url or []:
        out.append(Input("url", u, False))
    files = [local(f, "--file") for f in a.file or []]
    if a.folder:
        d = local(a.folder, "--folder")
        if not d.is_dir():
            raise UsageError(f"--folder {a.folder} is not a folder")
        if _inside(d, vault):
            raise UsageError("--folder must lie outside the vault")
        # each entry is checked before it is looked at: a link in the folder may lead elsewhere
        names = sorted((p.name for p in d.iterdir() if p.suffix.lower() in FOLDER_TYPES))
        files += [f for f in (local(d / n, "--folder entry") for n in names) if f.is_file()]
    for f in files:
        if not f.is_file():
            raise UsageError(f"no such file: {f}")
        if _inside(f, vault):
            raise UsageError(f"{f} is inside the vault: --file takes documents from outside it")
        out.append(Input("file", str(f.resolve()), True))
    if a.list:
        listing = local(a.list, "--list")
        try:
            lines = listing.read_text(encoding="utf-8-sig").splitlines()
        except OSError as e:
            raise UsageError(f"cannot read --list {a.list}: {e}") from None
        out += [Input("url", s, False) for s in (x.strip() for x in lines)
                if s and not s.startswith("#")]
    if a.stdin:
        if not a.title:
            raise UsageError("--stdin needs --title")
        text = stdin_text if stdin_text is not None else sys.stdin.read()
        out.append(Input("text", a.title, True, text))
    return out


# --- git and the preflight ------------------------------------------------------------------------


def _git(vault: Path, *args) -> tuple[int, str, str]:
    """git without optional locks or fsmonitor, so a read never writes the index."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    p = subprocess.Popen(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C",
                          str(vault), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env)
    out, err = p.communicate(timeout=120)
    return p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace").strip()


def preflight(vault: Path, domain: str, inputs: list[Input], environ, run=None) -> list[str]:
    """Reasons an apply would refuse, before any write."""
    out = []
    if (vault / ".git").is_file():
        out.append("the vault's .git is a file (a worktree or gitdir link): not supported")
    code, top, err = _git(vault, "rev-parse", "--show-toplevel")
    if code != 0:
        out.append(f"the vault is not a git work tree: {err[:200]}")
    elif _key(top.strip()) != _key(vault):
        out.append(f"the vault must be the root of its git work tree ({top.strip()})")
    else:
        code, dirty, err = _git(vault, "status", "--porcelain")
        if code != 0 or dirty.strip():
            out.append("the vault has uncommitted changes; commit them first")
        probes = ((IGNORE_LINES[0], f"{SOURCES_LIBRARY}/{domain}/x"),
                  (IGNORE_LINES[1], ".claude-runs/x"))
        missing = [line for line, rel in probes if _git(vault, "check-ignore", "-q", rel)[0]]
        if missing:
            out.append("git must ignore the library and the run folder: add "
                       + " and ".join(f'"{m}"' for m in missing)
                       + " to the vault's .gitignore (this command never edits it)")
    banned = {n.casefold() for n in L.NON_SUBSCRIPTION}
    found = sorted(k for k in environ if k.casefold() in banned)
    if found:
        out.append(f"{', '.join(found)} set: ingest runs use the Claude subscription only")
    if any(i.kind == "url" and F.youtube_id(i.value) for i in inputs):
        ok, msg = F.check_tools(run)
        if not ok:
            out.append(f"a YouTube input needs yt-dlp at its minimum: {msg}")
    try:
        with FD.pass_lock(vault):
            pass
    except FD.FoldError as e:
        out.append(str(e))
    return out


# --- the plan -------------------------------------------------------------------------------------


def _scratch(runs: Path, token: str) -> Path:
    return _plans(runs) / token


def _source_files(root: Path, domain: str, slug: str) -> list[tuple[str, bytes]]:
    folder = root.joinpath(*SOURCES_LIBRARY.split("/"), domain, slug)
    return sorted((p.relative_to(folder).as_posix(), p.read_bytes())
                  for p in folder.rglob("*") if p.is_file())


def _digest(files) -> str:
    h = hashlib.sha256()
    for rel, data in files:
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return "sha256:" + h.hexdigest()


def _fetch(scratch: Path, domain: str, inp: Input, a, hooks: Hooks) -> dict:
    kw = {"slug": a.slug, "licence": a.licence, "today": a.today}
    if inp.kind == "url":
        return F.fetch_url(scratch, domain, inp.value, pages=a.pages, chapters=a.chapters,
                           resolve=hooks.resolve, opener=hooks.opener, run=hooks.run,
                           transcript_api=hooks.transcript_api, **kw)
    if inp.kind == "file":
        return F.fetch_file(scratch, domain, inp.value, pages=a.pages, chapters=a.chapters, **kw)
    return F.fetch_text(scratch, domain, inp.text or "", title=inp.value, **kw)


def make_plan(a, inputs, vault: Path, domain: str, knowledge: str, runs: Path, hooks,
              now: float) -> dict:
    """Fetch every input into a new scratch copy and write nothing in the vault."""
    token = secrets.token_hex(16)
    scratch = _scratch(runs, token)
    scratch.mkdir(parents=True)
    plan = {"version": 1, "token": token, "created": now,
            "created_at": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds"),
            "vault": str(vault), "domain": domain, "knowledge": knowledge,
            "licence": a.licence, "today": a.today, "scratch": str(scratch),
            "inputs": [{"kind": i.kind, "value": i.value} for i in inputs],
            "sources": [], "errors": []}
    for inp in inputs:
        try:
            res = _fetch(scratch, domain, inp, a, hooks)
        except Exception as e:  # noqa: BLE001 - a fetch error is recorded; the batch goes on
            plan["errors"].append({"input": inp.value, "error": f"{e}"})
            continue
        slug = res["source"].rsplit("/", 1)[1]
        plan["sources"].append({
            "input": inp.value, "kind": inp.kind, "private": inp.private, "slug": slug,
            "content-hash": res["content-hash"], "passages": res["passages"],
            "parts": res["parts"], "files-sha256": _digest(_source_files(scratch, domain, slug)),
        })
    return plan


def _source_state(vault: Path, domain: str, src: dict, led) -> tuple[str, list, str]:
    """(new | resume | done | changed | refused, pending part paths, reason)."""
    slug, chash = src["slug"], src["content-hash"]
    paths = [p["path"] for p in src["parts"]]
    folder = vault.joinpath(*SOURCES_LIBRARY.split("/"), domain, slug)
    on_disk = None
    if folder.exists():
        head = folder / "source.md"
        text = head.read_text(encoding="utf-8") if head.is_file() else ""
        on_disk = ledger._frontmatter(text).get("content-hash")
        if on_disk != chash:
            return ("changed", [], "source changed; re-fetch needs the old folder deleted "
                    "under the pass lock")
    ent = (led or {}).get(slug)
    if ent and ent["content-hash"] == chash:
        if ent["refetch"]:
            return "refused", [], "marked for re-fetch in the ledger"
        if ent["folded"]:
            return "done", [], ""
        paths = [p["path"] for p in ent["parts"] if not p["extracted"]]
    elif on_disk is None:
        return "new", paths, ""
    root = vault.resolve()
    owed = []
    for p in src["parts"]:
        if p["path"] not in paths:
            continue
        name = ledger.extract_name(p["path"], p["part-hash"])
        if not root.joinpath(*X.extracts_dir(domain, slug).split("/"), name).is_file():
            owed.append(p["path"])
    return "resume", owed, ""


def assess(plan: dict, vault: Path, runs: Path, caps: dict) -> tuple[list, dict, str]:
    """Each planned source's state against the vault now, and the estimate."""
    domain, knowledge = plan["domain"], plan["knowledge"]
    led_error = ""
    try:
        led = ledger.load(vault, domain)
    except ledger.LedgerError as e:
        led, led_error = None, f"the {domain} ledger is unreadable: {e}"
    folder = vault / KNOWLEDGE / knowledge
    pages = ([p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md")) if p.is_file()]
             if folder.is_dir() else [])
    scratch = _scratch(runs, plan["token"])
    rows, ests = [], []
    for src in plan["sources"]:
        status, pending, reason = _source_state(vault, domain, src, led)
        rows.append({**src, "status": status, "pending": pending, "reason": reason})
        if status in ("new", "resume"):
            ests.append(E.source_estimate(scratch, domain, src["slug"], pending,
                                          all_parts=[p["path"] for p in src["parts"]], fold=True,
                                          pages=pages))
    est = E.combine(ests, [r["status"] for r in rows], caps)
    return rows, est, led_error


def refusals(rows, est, pre: list[str], private_ok: bool, led_error: str) -> list[str]:
    out = list(pre)
    if led_error:
        out.append(led_error)
    if not private_ok and _private(rows):
        out.append("private documents are planned: apply needs --private-ok (MCP: private_ok=true)")
    if est["over"]:
        out.append(f"the estimate is over the cap per batch for {' and '.join(est['over'])}: "
                   "raise it with --max-sonnet / --max-opus")
    return out


def _private(rows: list) -> list:
    """Private sources still owed a write (an already folded one commits nothing new)."""
    return [r for r in rows if r["private"] and r["status"] in ("new", "resume")]


def notes(plan: dict, rows: list) -> list[str]:
    """The lines after the block: private sources, refused sources, fetch errors."""
    out = [f"private: {r['slug']}: {PRIVATE_SENTENCE}" for r in _private(rows)]
    out += [f"refused: {r['slug']}: {r['reason']}" for r in rows
            if r["status"] in ("changed", "refused")]
    out += [f"fetch failed: {e['input']}: {e['error']}" for e in plan["errors"]]
    return out


def _expire(runs: Path, token: str) -> None:
    p = _plans(runs) / f"{token}.json"
    _rmtree(_scratch(runs, token))
    if p.is_file():
        p.replace(p.with_name(f"{token}.expired"))


def sweep_expired(runs: Path, now: float) -> None:
    """Delete the scratch copies of plans older than 24 h (private documents included)."""
    folder = _plans(runs)
    if not folder.is_dir():
        return
    for p in folder.glob("*.json"):
        try:
            created = json.loads(p.read_text(encoding="utf-8")).get("created", 0)
        except (OSError, ValueError):
            continue
        if TOKEN_RE.fullmatch(p.stem) and now - float(created) > PLAN_TTL_S:
            _expire(runs, p.stem)


def _damaged(why: str) -> Refused:
    return Refused(f"the plan file is damaged ({why}); run the dry run again")


def _check_caps(caps) -> dict:
    if not isinstance(caps, dict) or set(caps) != set(E.MODELS) or not all(
            isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in caps.values()):
        raise _damaged("caps")
    return dict(caps)


def _check_part(part) -> None:
    path = part.get("path") if isinstance(part, dict) else None
    if not isinstance(path, str) or not path.endswith(".md") or "\\" in path or ":" in path:
        raise _damaged(f"part path {path!r}")
    if not all(_PART_RE.fullmatch(x) and x not in (".", "..") for x in path.split("/")):
        raise _damaged(f"part path {path!r}")
    if not isinstance(part.get("part-hash"), str) or not _HASH_RE.fullmatch(part["part-hash"]):
        raise _damaged("part hash")


def check_plan(plan, runs: Path, token: str, vault: Path) -> dict:
    """Everything a plan file names that becomes a path, checked as text against what this command
    writes; nothing in the file is opened or followed (the plan's own scratch is never used)."""
    if not isinstance(plan, dict):
        raise _damaged("not an object")
    if plan.get("token") != token:
        raise _damaged("its token is not the one asked for")
    if not isinstance(plan.get("vault"), str) or LP.text_refusal(plan["vault"]):
        raise _damaged("vault")
    if os.path.normcase(plan["vault"]) != os.path.normcase(str(vault)):
        raise Refused(f"this plan is for another vault ({plan['vault']})")
    if os.path.normcase(str(plan.get("scratch"))) != os.path.normcase(str(_scratch(runs, token))):
        raise _damaged("its scratch folder is not R/plans/<token>")
    for k in ("domain", "knowledge"):
        if not isinstance(plan.get(k), str):
            raise _damaged(k)
    if not isinstance(plan.get("created"), (int, float)) or isinstance(plan["created"], bool):
        raise _damaged("created")
    if "caps" in plan:
        _check_caps(plan["caps"])
    srcs, errors = plan.get("sources"), plan.get("errors", [])
    if not isinstance(srcs, list) or not isinstance(errors, list):
        raise _damaged("sources")
    for src in srcs:
        if not isinstance(src, dict) or not isinstance(src.get("slug"), str) \
                or not _SLUG_RE.fullmatch(src["slug"]):
            raise _damaged(f"slug {src.get('slug') if isinstance(src, dict) else src!r}")
        if not isinstance(src.get("content-hash"), str) \
                or not _HASH_RE.fullmatch(src["content-hash"]):
            raise _damaged("content hash")
        if not isinstance(src.get("parts"), list) or not src["parts"]:
            raise _damaged("parts")
        for part in src["parts"]:
            _check_part(part)
    return plan


def load_plan(runs: Path, token: str, vault: Path, domain: str, now: float) -> dict:
    folder = _plans(runs)
    path = folder / f"{token}.json"
    if not path.is_file():
        if (folder / f"{token}.used").exists():
            raise Used("this plan was used already; run the dry run again")
        if (folder / f"{token}.expired").exists():
            raise Refused("this plan expired (older than 24 h); run the dry run again")
        raise Refused("unknown plan token")
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise _damaged("not JSON") from None
    check_plan(plan, runs, token, vault)
    if now - float(plan["created"]) > PLAN_TTL_S:
        _expire(runs, token)
        raise Refused("this plan expired (older than 24 h); run the dry run again")
    if plan["domain"] != domain:
        raise Refused(f"this plan is for the domain {plan['domain']!r}")
    scratch = _scratch(runs, token)
    for src in plan["sources"]:
        files = _source_files(scratch, domain, src["slug"])
        if _digest(files) != src["files-sha256"]:
            raise Refused(f"the scratch copy of {src['slug']} changed since the plan; "
                          "run the dry run again")
    return plan


# --- the budget -----------------------------------------------------------------------------------


class Meter:
    """Tokens and calls per model; check() refuses a call once the model's cap is reached."""

    def __init__(self, caps: dict):
        self.caps = dict(caps)
        self.usage = {m: {} for m in E.MODELS}
        self.calls = dict.fromkeys(E.MODELS, 0)
        self.probes = dict.fromkeys(E.MODELS, 0)
        self.failed = []  # one record per failed session, probes included
        self.unreported = []  # one record per successful session or probe without usage

    def spent(self, model: str) -> int:
        return sum(self.usage[model].get(k, 0) for k in COUNTED)

    def check(self, model: str) -> None:
        if self.spent(model) >= self.caps[model]:
            raise BudgetStop(f"{model} cap reached: {self.spent(model):,} of "
                             f"{self.caps[model]:,} tokens (input + output + cache creation)")

    def add(self, model: str, usage) -> None:
        for k, v in (usage or {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                self.usage[model][k] = self.usage[model].get(k, 0) + v

    def snapshot(self) -> dict:
        return {m: (self.calls[m], dict(self.usage[m])) for m in E.MODELS}

    def worst(self, model: str, prompt: str) -> dict:
        return {"input_tokens": E.tokens(prompt) + E.CALL_OVERHEAD,
                "output_tokens": WORST_OUTPUT[model]}

    def success(self, model: str, usage, prompt: str, what: str = "session") -> None:
        """Count a session or probe that succeeded: its usage, else its worst case."""
        if not reported(usage):
            usage = self.worst(model, prompt)
            self.unreported.append({"model": model, "what": what, "counted": "worst case",
                                    "usage": dict(usage)})
        self.add(model, usage)

    def failure(self, model: str, run, usage, prompt: str, error: BaseException) -> None:
        """Count a failed session: the usage it reported, else its worst case."""
        if reported(usage):
            counted = "reported"
        else:
            counted = "worst case"
            usage = self.worst(model, prompt)
        self.add(model, usage)
        self.failed.append({"model": model, "run": str(run) if run else None,
                            "error": f"{type(error).__name__}: {error}"[:500],
                            "counted": counted, "usage": dict(usage)})

    def estimated(self) -> int:
        return sum(1 for f in self.failed if f["counted"] == "worst case")


def reported(usage) -> bool:
    """True when usage is a dict holding a whole number for at least one counted kind."""
    return isinstance(usage, dict) and any(
        isinstance(usage.get(k), int) and not isinstance(usage.get(k), bool) for k in COUNTED)


def _run_folders(sessions: Path, stem: str) -> set:
    try:
        return {p.name for p in sessions.iterdir()
                if p.is_dir() and re.fullmatch(rf"{stem}-\d{{3,}}", p.name)}
    except OSError:
        return set()


def _new_run(sessions: Path, stem: str, before: set):
    new = sorted(_run_folders(sessions, stem) - before)
    return sessions / new[-1] if new else None


def _result_usage(path: Path) -> dict:
    """The usage of the result event in a session's output (one JSON value, or JSON lines)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        events = json.loads(text)
    except ValueError:
        events = L.parse_stream_json(text)
    if isinstance(events, dict):
        events = [events]
    if not isinstance(events, list):
        return {}
    result = next((e for e in reversed(events) if isinstance(e, dict)
                   and e.get("type") == "result"), {})
    usage = result.get("usage")
    return usage if isinstance(usage, dict) else {}


def metered(model, meter: Meter, name: str, sessions: Path):
    """model wrapped so each call is checked against the cap first and counted after, a failed one
    too: its usage is read from the run folder it left under sessions, else its worst case. A
    reply without usage is counted at its worst case as well."""
    stem = STEMS[name]

    def call(prompt: str):
        meter.check(name)
        before = _run_folders(sessions, stem)
        try:
            reply = model(prompt)
        except BaseException as e:
            meter.calls[name] += 1
            run = _new_run(sessions, stem, before)
            used = _result_usage(run / "model-output.json") if run else {}
            meter.failure(name, run, used, prompt, e)
            raise
        meter.calls[name] += 1
        meter.success(name, reply.get("usage") if isinstance(reply, dict) else None, prompt)
        return reply

    return call


def probe_usage(model) -> dict:
    """The usage of the probe a launcher model ran when it was built (its result event)."""
    rec = getattr(model, "probe_record", None)
    stream = Path(rec).with_name("probe-stream.jsonl") if rec else None
    if not stream or not stream.is_file():
        return {}
    events = L.parse_stream_json(stream.read_text(encoding="utf-8"))
    result = next((e for e in reversed(events) if e.get("type") == "result"), {}) or {}
    return result.get("usage") or {}


def _default_extract(vault, runs):
    return X.LauncherModel(vault, runs)


def _default_fold(vault, runs, knowledge):
    return FD.LauncherFold(vault, runs, knowledge=knowledge)


# --- apply ----------------------------------------------------------------------------------------


class _Models:
    """The two models, built only when a call is owed (so a probe runs only then)."""

    def __init__(self, vault: Path, sessions: Path, knowledge: str, hooks: Hooks, meter: Meter):
        self.vault, self.sessions, self.knowledge = vault, sessions, knowledge
        self.hooks, self.meter = hooks, meter
        self._extract = self._fold = None

    def _built(self, name: str, make):
        self.meter.check(name)
        self.sessions.mkdir(parents=True, exist_ok=True)
        stem = f"probe-{STEMS[name]}"
        before = _run_folders(self.sessions, stem)
        try:
            model = make()
        except Exception as e:
            self.meter.probes[name] += 1
            run = _new_run(self.sessions, stem, before)
            used = _result_usage(run / "probe-stream.jsonl") if run else {}
            self.meter.failure(name, run, used, L.PROBE_PROMPT, e)
            raise ProbeStop(f"the {name} probe failed: {e}") from None
        if getattr(model, "probe_record", None):  # a probe ran: count it, without usage too
            self.meter.probes[name] += 1
            self.meter.success(name, probe_usage(model), L.PROBE_PROMPT, "probe")
        return metered(model, self.meter, name, self.sessions)

    def extract(self):
        if self._extract is None:
            make = self.hooks.extract_model or _default_extract
            self._extract = self._built("sonnet", lambda: make(self.vault, self.sessions))
        return self._extract

    def fold(self):
        if self._fold is None:
            make = self.hooks.fold_model or _default_fold
            self._fold = self._built("opus",
                                     lambda: make(self.vault, self.sessions, self.knowledge))
        return self._fold


def _usage_since(meter: Meter, before: dict) -> tuple[dict, dict]:
    calls, usage = {}, {}
    for m in E.MODELS:
        n0, u0 = before[m]
        calls[m] = meter.calls[m] - n0
        usage[m] = {k: v - u0.get(k, 0) for k, v in meter.usage[m].items() if v - u0.get(k, 0)}
    return calls, usage


def _one(row: dict, plan: dict, vault: Path, runs: Path, models: _Models, meter: Meter, environ,
         today) -> dict:
    domain, slug = plan["domain"], row["slug"]
    out = {"input": row["input"], "slug": slug, "content-hash": row["content-hash"],
           "status": None, "problems": []}
    if row["status"] == "done":
        out["status"] = "skipped: already folded"
        return out
    if row["status"] in ("changed", "refused"):
        out["status"] = f"refused: {row['reason']}"
        return out
    folder = vault.joinpath(*SOURCES_LIBRARY.split("/"), domain, slug)
    if not folder.exists():
        files = _source_files(_scratch(runs, plan["token"]), domain, slug)
        if _digest(files) != row["files-sha256"]:
            raise Refused(f"the scratch copy of {slug} changed since the plan")
        F.write_source(vault, domain, slug, files)
    ledger.register_source(vault, domain, slug, row["content-hash"], row["parts"],
                           row["passages"])
    if ledger.pending_parts(vault, domain, slug):
        meter.check("sonnet")
        X.extract_source(vault, domain, slug, models.extract())
    meter.check("opus")
    res = FD.fold_source(vault, domain, slug, models.fold(), knowledge=plan["knowledge"],
                         environ=environ, today=today)
    out["status"] = res["status"]
    out["problems"] = res.get("problems", [])
    out["sessions_over_allowance"] = res.get("sessions_over_allowance", [])
    for k in ("log", "commit", "pages_new", "pages_updated", "description_pending"):
        if k in res:
            out[k] = res[k]
    return out


def apply(plan: dict, rows: list, est: dict, vault: Path, runs: Path, hooks: Hooks, caps: dict,
          environ, today) -> dict:
    """Run the batch under the pass lock and return the result (also written to R/results)."""
    meter = Meter(caps)
    models = _Models(vault, runs / "sessions" / plan["token"], plan["knowledge"], hooks, meter)
    result = {"token": plan["token"], "status": "ok", "vault": str(vault),
              "domain": plan["domain"], "knowledge": plan["knowledge"], "estimate": est,
              "sources": [], "lint": []}
    try:
        with FD.pass_lock(vault):
            for row in rows:
                before = meter.snapshot()
                stop = None
                try:
                    out = _one(row, plan, vault, runs, models, meter, environ, today)
                    if out["status"] == "FAILED session" and meter.spent("opus") >= caps["opus"]:
                        stop = "stopped: budget"
                    elif out["status"] in STOPS:
                        stop = f"stopped: {out['status']}"
                except BudgetStop as e:
                    out = {"input": row["input"], "slug": row["slug"],
                           "content-hash": row["content-hash"], "status": "stopped: budget",
                           "problems": [str(e)]}
                    stop = "stopped: budget"
                except ProbeStop as e:
                    out = {"input": row["input"], "slug": row["slug"],
                           "content-hash": row["content-hash"], "status": "stopped: probe failed",
                           "problems": [str(e)]}
                    stop = "stopped: probe failed"
                except (X.ExtractError, FD.FoldError, F.FetchError, ledger.LedgerError,
                        GuardError, OSError) as e:
                    out = {"input": row["input"], "slug": row["slug"],
                           "content-hash": row["content-hash"], "status": f"error: {e}",
                           "problems": []}
                out["calls"], out["usage"] = _usage_since(meter, before)
                result["sources"].append(out)
                if stop:
                    result["status"] = stop
                    break
            for err in plan["errors"]:
                result["sources"].append({"input": err["input"], "status": "fetch failed",
                                          "problems": [err["error"]]})
            if result["status"] == "ok" and (meter.failed or any(
                    _is_error(s["status"]) for s in result["sources"])):
                result["status"] = "done with errors"
            if (vault / KNOWLEDGE / plan["knowledge"]).is_dir():
                try:
                    result["lint"] = [f._asdict() for f in LN.lint(vault, plan["knowledge"])]
                except LN.LintError as e:
                    result["lint"] = [{"error": str(e)}]
    except Exception as e:
        result["status"] = f"error: {type(e).__name__}: {e}"
        raise
    except BaseException as e:
        result["status"] = f"interrupted: {type(e).__name__}"
        raise
    finally:
        result["calls"] = {**meter.calls, "probe": dict(meter.probes)}
        result["usage"] = meter.usage
        result["failed_sessions"] = meter.failed
        result["sessions_without_usage"] = meter.unreported
        result["sessions_over_allowance"] = [
            {"slug": s.get("slug"), **o} for s in result["sources"]
            for o in s.get("sessions_over_allowance", [])]
        n = meter.estimated()
        if n:
            result["status"] += (f"; {n} failed session{'s' if n > 1 else ''} without usage "
                                 "data counted at the worst case")
        result["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _rmtree(_scratch(runs, plan["token"]))
        _write_json(_result_path(runs, plan["token"]), result)
    return result


def _is_error(status: str) -> bool:
    return status.startswith(("error:", "refused:", "FAILED", "stopped:", "fetch failed"))


def _note_result(runs: Path, token, result: dict) -> None:
    """Write result for a known plan's token unless a result is there (a finished run's result is
    never replaced)."""
    known = any((_plans(runs) / f"{token}{ext}").exists() for ext in (".json", ".used", ".expired"))
    if token and known and not _result_path(runs, token).exists():
        _write_json(_result_path(runs, token), result)


def _note_refusal(runs: Path, token, reasons: list) -> None:
    """A refused --plan run (a background child too) leaves a result, so --status does not say
    running for ever. Not for a plan another run took (Used): that one's status stays running."""
    _note_result(runs, token, {"token": token, "status": "refused", "refusals": list(reasons)})


# --- status and the background start --------------------------------------------------------------


def status(runs: Path, token: str) -> tuple[int, dict]:
    """The result of a token's run: exit 0 with it (whatever its status), 0 with running while
    the plan waits or runs, 1 when nothing is known."""
    check_token(token)
    res = _result_path(runs, token)
    if res.is_file():
        return 0, json.loads(res.read_text(encoding="utf-8"))
    folder = _plans(runs)
    if (folder / f"{token}.json").is_file() or (folder / f"{token}.used").exists():
        return 0, {"status": "running"}
    return 1, {"status": "unknown", "error": "no plan or result for this token"}


def background(plan: dict, a, vault: Path, runs: Path, caps: dict, hooks: Hooks) -> dict:
    """Start the apply detached; the child gets every resolved value on its command line (a WMI
    start gives it the user's stored environment, not this one)."""
    token = plan["token"]
    result = _result_path(runs, token)
    command = [sys.executable, "-m", "scripts.ingest.ingest", "--vault", str(vault),
               "--domain", plan["domain"], "--knowledge", plan["knowledge"], "--runs", str(runs),
               "--plan", token, "--max-sonnet", str(caps["sonnet"]), "--max-opus",
               str(caps["opus"]), "--json"]
    if a.private_ok:
        command.append("--private-ok")
    if a.today:
        command += ["--today", a.today]
    pid = FD.start_background([], result=result, command=command,
                              runner=hooks.background_runner or subprocess.run)
    return {"pid": pid, "result": str(result), "token": token}


# --- command line ---------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ingest", description="Take sources into the knowledge "
                                 "base: plan, estimate, then fetch, extract, fold and lint.")
    ap.add_argument("--vault")
    ap.add_argument("--domain", help="the library slug, e.g. color-grading")
    ap.add_argument("--knowledge", help="the Knowledge folder (default: the domain's words "
                    "capitalised)")
    ap.add_argument("--url", action="append", help="a web page, PDF or YouTube URL (repeatable)")
    ap.add_argument("--file", action="append", help="a local document outside the vault")
    ap.add_argument("--folder", help="a folder outside the vault: its top-level documents")
    ap.add_argument("--list", help="a file of URLs, one per line")
    ap.add_argument("--stdin", action="store_true", help="pasted text on stdin (needs --title)")
    ap.add_argument("--title")
    ap.add_argument("--licence", default="personal-local", choices=F.LICENCES)
    ap.add_argument("--slug", help="the source folder name (one input only)")
    ap.add_argument("--pages", type=F._range)
    ap.add_argument("--chapters", type=F._range)
    ap.add_argument("--runs", help="plans, results and sessions, outside the vault")
    ap.add_argument("--dry-run", action="store_true", help="plan and estimate only")
    ap.add_argument("--plan", help="apply this plan's token")
    ap.add_argument("--private-ok", action="store_true",
                    help="the owner agreed to commit claims from private documents")
    ap.add_argument("--background", action="store_true", help="apply detached")
    ap.add_argument("--status", help="print the result of this token's run")
    ap.add_argument("--max-sonnet", type=int, help=f"tokens per batch (default: the plan's, "
                    f"else {CAP:,})")
    ap.add_argument("--max-opus", type=int, help=f"tokens per batch (default: the plan's, "
                    f"else {CAP:,})")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--today", help="the date for fetch and log.md (default: today)")
    return ap


def _say(a, obj: dict, lines=()) -> None:
    if a.json:
        print(json.dumps(obj, indent=1, ensure_ascii=False))
    else:
        for line in lines:
            print(line)


def _common(a, hooks: Hooks) -> tuple[Path, str, str, Path, list]:
    """Check the arguments before anything is written; raise UsageError. Every path is checked
    as text (local_path) before the file system sees it."""
    if not a.vault or not a.domain:
        raise UsageError("--vault and --domain are required")
    vault = local(a.vault, "--vault")
    if not vault.is_dir():
        raise UsageError(f"no such vault folder: {a.vault}")
    domain = a.domain
    if F.slugify(domain, 60) != domain or not _DOMAIN_RE.match(domain):
        raise UsageError(f"bad domain {domain!r}: a slug of lowercase words and hyphens")
    knowledge = a.knowledge or knowledge_for(domain)
    try:
        check_write(vault, f"{KNOWLEDGE}/{knowledge}/x.md", "fold")
    except GuardError as e:
        raise UsageError(f"bad Knowledge folder {knowledge!r}: {e}") from None
    runs = local(a.runs, "--runs") if a.runs else local(default_runs(), "the runs folder")
    if _inside(runs, vault):
        raise UsageError("--runs must lie outside the vault")
    if any(v is not None and v <= 0 for v in (a.max_sonnet, a.max_opus)):
        raise UsageError("--max-sonnet and --max-opus take a positive number of tokens")
    if a.plan is not None:
        check_token(a.plan)
        if a.url or a.file or a.folder or a.list or a.stdin:
            raise UsageError("--plan takes no inputs: they are in the plan")
        if a.dry_run:
            raise UsageError("--plan applies a plan: it takes no --dry-run")
        return vault, domain, knowledge, runs, []
    if a.background and a.dry_run:
        raise UsageError("--background applies: it takes no --dry-run")
    inputs = expand_inputs(a, vault, hooks.stdin)
    if not inputs:
        raise UsageError("no input: give --url, --file, --folder, --list or --stdin")
    if a.slug and len(inputs) > 1:
        raise UsageError("--slug names one source: give one input")
    return vault, domain, knowledge, runs, inputs


def _caps(a, plan: dict | None = None) -> dict:
    """The plan's caps (default CAP each), with --max-sonnet / --max-opus in their place."""
    caps = _check_caps(plan["caps"]) if plan and "caps" in plan else dict.fromkeys(E.MODELS, CAP)
    if a.max_sonnet is not None:
        caps["sonnet"] = a.max_sonnet
    if a.max_opus is not None:
        caps["opus"] = a.max_opus
    return caps


def main(argv=None, hooks: Hooks | None = None) -> int:
    hooks = hooks or Hooks()
    a = build_parser().parse_args(argv)
    program_search.pin_program_search(a.vault or "")
    environ = dict(os.environ if hooks.environ is None else hooks.environ)
    now = (hooks.now or time.time)()
    try:
        if a.status is not None:
            check_token(a.status)
            runs = local(a.runs, "--runs") if a.runs else local(default_runs(), "the runs folder")
            code, obj = status(runs, a.status)
            print(json.dumps(obj, indent=1, ensure_ascii=False))
            return code
        vault, domain, knowledge, runs, inputs = _common(a, hooks)
    except UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        _say(a, {"error": str(e)})
        return 2
    sweep_expired(runs, now)
    if not a.plan:
        return _run(a, hooks, vault, domain, knowledge, runs, inputs, environ, now, {})
    # a --plan run (a background child too) always leaves a result for its token, unless the plan
    # is another run's: an error before apply is written, so --status never says running for ever
    state = {"took": False}
    mine = _plans(runs) / f"{a.plan}.json"
    try:
        return _run(a, hooks, vault, domain, knowledge, runs, [], environ, now, state)
    except Exception as e:
        msg = f"error: {type(e).__name__}: {e}"
        if state["took"] or mine.is_file():
            _note_result(runs, a.plan, {"token": a.plan, "status": msg})
        print(msg, file=sys.stderr)
        _say(a, {"error": msg})
        return 1
    except BaseException as e:
        if state["took"] or mine.is_file():
            _note_result(runs, a.plan, {"token": a.plan,
                                        "status": f"interrupted: {type(e).__name__}"})
        raise


def _run(a, hooks: Hooks, vault: Path, domain: str, knowledge: str, runs: Path, inputs, environ,
         now: float, state: dict) -> int:
    try:
        if a.plan:
            plan = load_plan(runs, a.plan, vault, domain, now)
            if a.knowledge and a.knowledge != plan["knowledge"]:
                raise Refused(f"this plan is for the Knowledge folder {plan['knowledge']!r}")
            try:
                check_write(vault, f"{KNOWLEDGE}/{plan['knowledge']}/x.md", "fold")
            except GuardError:
                raise _damaged("knowledge") from None
            caps = _caps(a, plan)
        else:
            caps = _caps(a)
            plan = make_plan(a, inputs, vault, domain, knowledge, runs, hooks, now)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        _say(a, {"error": str(e), "refused": True}, [f"refused: {e}"])
        if not isinstance(e, Used):
            _note_refusal(runs, a.plan, [str(e)])
        return 1
    rows, est, led_error = assess(plan, vault, runs, caps)
    # applying a plan fetches nothing, so yt-dlp is checked only when inputs are fetched
    pre = preflight(vault, domain, [] if a.plan else inputs, environ, hooks.run)
    refused = refusals(rows, est, pre, a.private_ok, led_error)
    lines = E.block(est) + notes(plan, rows)
    plan.update({"estimate": est, "caps": caps, "private": [r["slug"] for r in _private(rows)],
                 "refusals": refused})
    if not a.plan:
        _write_json(_plans(runs) / f"{plan['token']}.json", plan)
    summary = [{k: r[k] for k in ("input", "slug", "status", "private", "content-hash", "reason")}
               for r in rows]
    if a.dry_run:
        code = 2 if plan["errors"] else (1 if refused else 0)
        _say(a, {"token": plan["token"], "estimate": est, "block": lines, "sources": summary,
                 "private": plan["private"], "errors": plan["errors"], "refusals": refused,
                 "exit": code},
             lines + [f"apply would refuse: {r}" for r in refused] + [f"plan: {plan['token']}"])
        return code
    if not a.json:
        for line in lines:
            print(line, flush=True)
    if refused:
        _say(a, {"token": plan["token"], "estimate": est, "block": lines, "refusals": refused,
                 "status": "refused"}, [f"refused: {r}" for r in refused])
        _note_refusal(runs, a.plan, refused)
        return 1
    if a.background:
        try:
            started = background(plan, a, vault, runs, caps, hooks)
        except FD.FoldError as e:
            print(f"error: {e}", file=sys.stderr)
            _say(a, {"error": str(e)})
            return 2
        print(json.dumps(started))
        return 0
    path = _plans(runs) / f"{plan['token']}.json"
    try:
        path.replace(path.with_name(f"{plan['token']}.used"))
    except FileNotFoundError:  # another apply took it between the load and now
        msg = "this plan was used already; run the dry run again"
        print(f"refused: {msg}", file=sys.stderr)
        _say(a, {"error": msg, "refused": True}, [f"refused: {msg}"])
        return 1
    state["took"] = True
    try:
        result = apply(plan, rows, est, vault, runs, hooks, caps, environ, a.today)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        _say(a, {"error": str(e), "refused": True}, [f"refused: {e}"])
        return 1
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
