#!/usr/bin/env python3
"""Replay real prompts through the recall hook against a vault copy, and compare two replays.

The recall logs hold no prompt text, so the prompts come from the Claude Code transcripts. Three subcommands:

  collect   reads the user turns of the sessions the session rules keep (session-exclude-patterns.txt, the
            rules capture and the hook use), leaves out the turns whose working folder a cwd: rule of
            recall-exclude.txt matches, removes what strip: rules match, and writes one JSON line per
            prompt: id, session_id, ts, cwd, transcript_path, prompt. Prints the session and prompt counts.

  run       replays each prompt, in time order, through <plugin root>/hooks/obsidian-recall.py as a
            subprocess, with the hook's stdin JSON (session_id, transcript_path, cwd, prompt). The env starts
            from the live hook's: every OBSIDIAN_, CEREBRO_ and MERIDIAN_MEM_ key in settings.json `env`.
            The vault and index paths are then pointed at the copy and the given index folder, and no other
            key of those families is inherited from this process. The output's first line lists the key
            names used, never their values. The index is built in full before the first prompt. Each prompt
            records the injected sources (path and kind), chars, the abstain flag and reason, and the wall time.
            The hook's no-repeat ledger (<vault>/.claude-runs/recall-seen) is cleared first, so a run never
            starts from what an earlier run on the same copy already gave.

            --asof replays without leaks: every Episode file (the copy's own, and with --add-episodes the
            staged ones) is held out of the copy and put in only once its session has ended before the
            prompt, and never for the prompt's own session. The index refresh after each addition is timed
            apart from the hook's wall time. Held files are put back at the end.

  trace     re-runs a plain run's prompts through the same hook, in one process of the run's interpreter,
            with the hook's search wrapped. The header holds every indexed doc's weight, title and day. Per
            prompt it records the search results (and which of them are never injected), the card, the prompt
            terms' IDF, the notes the hook injected and the sha256 of its brief. It clears the no-repeat
            ledger first too: the run it traces started from an empty one.

  compare   maps the paths of a "before" run through a layout-migration manifest and sorts every changed prompt: one whose
            sources changed, or whose brief picked other lines of the same sources (the brief compared with
            paths and link targets dropped; a "More in N other notes" hint counts):
              path            (a) the same notes and the same lines: each note's text is equal once link
                              targets are dropped, its links name the same notes once the manifest's renames
                              are applied (read from the two vault copies), and only paths and link targets
                              in the brief differ;
              log             a Logs/<day> source replaced by log.md;
              rescore         (b) each trace reproduces its run (its notes are the run's sources and its
                              brief's sha256 the run's), every note involved is the same note on both sides,
                              every note the after run added was among the before search's results or card or
                              changed its own weight, title, day or link text, and the two traces show which
                              migration inputs to the ranking or the lines differ (its signals): card,
                              index_page (a never-injected page took or left a search slot), folder_weight,
                              title, freshness (the day), link_text, path_length (the brief's heads, inside the
                              same budget) or corpus (the prompt terms' IDF);
              excepted        an unexplained change recorded in --exceptions: the same prompt id, the
                              same before and after source lists and the same after brief sha256, with
                              its cause and proof. It has its own tolerance (excepted), never rescore's;
              unexplained     (c) anything else, a trace that does not reproduce its run included.
            rescore says the migration's inputs differ for the prompt, not that they caused the change. To
            confirm a cause, replay the prompts on a copy of the after vault with the link rewrites and the
            index page reverted, and check that they give the before brief again (a separate, written step).
            Each metric is checked against a tolerances.json written before the runs. The private report
            lists every changed prompt by id. Exit 0 when every tolerance holds, 1 when one fails, 2 on bad
            input.

The prompt sets, the run outputs and the reports hold vault and session text: keep them out of the repo.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import program_search  # noqa: E402
import vault_layout as vl  # noqa: E402

EPISODE_ROOTS = (vl.SOURCES_EPISODES + "/", "Episodes/")  # the layout root, and the old one, for a vault not yet migrated
CURATED = (vl.PROJECTS + "/", vl.KNOWLEDGE + "/")
SETTINGS_FAMILIES = ("OBSIDIAN_", "CEREBRO_", "MERIDIAN_MEM_")
CLEARED_FAMILIES = SETTINGS_FAMILIES + ("BRAIN_",)
VAULT_KEYS = ("OBSIDIAN_VAULT_PATH", "MERIDIAN_MEM_VAULT_PATH")
INDEX_KEYS = ("CEREBRO_INDEX_DIR", "MERIDIAN_MEM_INDEX_DIR")
ENV_FILE_KEYS = ("OBSIDIAN_ENV_FILE", "MERIDIAN_MEM_ENV_FILE")  # no config-file values either
BUDGET_KEYS = ("CEREBRO_REFRESH_BUDGET_S", "MERIDIAN_MEM_REFRESH_BUDGET_S")
CAPTURE_HOME_KEYS = ("BRAIN_CAPTURE_HOME", "MERIDIAN_MEM_CAPTURE_HOME")
REFRESH_KEYS = ("CEREBRO_INDEX_REFRESH", "MERIDIAN_MEM_INDEX_REFRESH")
HOOK_TIMEOUT_S = 60
REPEAT_WINDOW = 5


class ReplayError(RuntimeError):
    pass


# ---- small helpers -------------------------------------------------------------------------------------------

def _hook_module():
    """This checkout's recall hook, loaded for its session-rule helpers (the same code the hook runs)."""
    spec = importlib.util.spec_from_file_location("_recall_hook", REPO / "hooks" / "obsidian-recall.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _when(ts: str) -> datetime:
    t = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _read_jsonl(path: Path) -> list:
    rows = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _frontmatter(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as fh:
            head = fh.read(4000)
    except OSError:
        return {}
    if not head.startswith("---"):
        return {}
    out = {}
    for line in head.split("\n---", 1)[0].splitlines()[1:]:
        key, sep, val = line.partition(":")
        if sep:
            out[key.strip().lower()] = val.strip().strip("'\"")
    return out


def _p95(values: list) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return round(s[max(0, math.ceil(0.95 * len(s)) - 1)], 3)


# ---- collect ---------------------------------------------------------------------------------------------------

_NOT_A_PROMPT = ("<", "Caveat:", "[Request interrupted")


def _user_turns(transcript: Path, hook) -> list:
    """(ts, cwd, text, session id) for each real user turn: not meta, not a sidechain, not a tool result."""
    turns = []
    with transcript.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"type":"user"' not in line.replace(" ", ""):
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(e, dict) or e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain"):
                continue
            msg = e.get("message")
            text = hook._turn_text(msg.get("content") if isinstance(msg, dict) else None).strip()
            if not text or text.startswith(_NOT_A_PROMPT) or not e.get("timestamp"):
                continue
            turns.append((e["timestamp"], str(e.get("cwd") or ""), text, str(e.get("sessionId") or "")))
    return turns


def cmd_collect(args) -> int:
    if args.capture_home:
        os.environ.update(dict.fromkeys(CAPTURE_HOME_KEYS, str(args.capture_home)))
    hook = _hook_module()
    rules = hook.load_session_rules()
    if rules.failed:
        raise ReplayError("the session rules file cannot be read or holds a refused rule; fix it first")
    recall_rules = hook.load_recall_exclude()
    if recall_rules.unreadable:
        raise ReplayError("recall-exclude.txt exists but cannot be read; fix it first")
    for line, problem in recall_rules.invalid:
        print(f"recall_replay: recall-exclude line skipped ({problem}): {line}", file=sys.stderr)
    found = []
    sessions = set()
    for transcript in sorted(Path(args.projects).glob("*/*.jsonl")):
        if hook.session_rule(str(transcript), rules) == "excluded":
            continue
        kept = 0
        for ts, cwd, text, sid in _user_turns(transcript, hook):
            prompt = hook.strip_session_text(text, rules)
            if not prompt or recall_rules.cwd_excluded(cwd):
                continue
            sid = sid or transcript.stem
            found.append({"session_id": sid, "ts": ts, "cwd": cwd, "transcript_path": str(transcript),
                          "prompt": prompt})
            kept += 1
        if kept:
            sessions.add(found[-1]["session_id"])
    found.sort(key=lambda r: (_when(r["ts"]), r["session_id"]))
    rows = [{"id": f"p{i:05d}", **r} for i, r in enumerate(found)]
    _write_jsonl(Path(args.out), rows)
    print(f"sessions: {len(sessions)}")
    print(f"prompts: {len(rows)}")
    print(f"written: {args.out}")
    return 0


# ---- run: the env --------------------------------------------------------------------------------------------

def _settings_env(settings: Path) -> dict:
    try:
        env = json.loads(Path(settings).read_text(encoding="utf-8-sig")).get("env") or {}
    except (OSError, ValueError, AttributeError) as e:
        raise ReplayError(f"cannot read the env of {settings}: {e}") from e
    return {k: str(v) for k, v in env.items() if k.startswith(SETTINGS_FAMILIES)}


def _same_path(a: str, b: str) -> bool:
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return False


def build_env(settings: Path, vault: Path, index: Path, capture_home, work: Path):
    """(env, key names): this process's env without the hook's families, plus the live hook's keys, then the
    copy and the index folder. Refuses a vault that is the live one."""
    live = _settings_env(settings)
    for k in VAULT_KEYS:
        for v in (live.get(k), os.environ.get(k)):
            if v and _same_path(v, str(vault)):
                raise ReplayError(f"{vault} is the live vault ({k}); replay only on a copy")
    env = {k: v for k, v in os.environ.items() if not k.startswith(CLEARED_FAMILIES)}
    env.update(live)
    for k in VAULT_KEYS:
        env[k] = str(vault)
    for k in INDEX_KEYS:
        env[k] = str(index)
    for k in ENV_FILE_KEYS:
        env[k] = str(work / "no-config.env")
    if capture_home:
        env.update(dict.fromkeys(CAPTURE_HOME_KEYS, str(capture_home)))
    env["PYTHONIOENCODING"] = "utf-8"
    names = sorted(k for k in env if k.startswith(CLEARED_FAMILIES))
    return env, names


_REFRESH = (
    "import json, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport meridian_index as c\n"
    "print(json.dumps({'enabled': c.enabled(), 'counts': c.refresh(Path(sys.argv[2])) if c.enabled() else None}))\n"
)


def refresh_index(python: str, root: Path, vault: Path, env: dict) -> dict:
    """Bring the index in line with the copy, with no time budget. Returns enabled, counts and seconds."""
    env = {k: v for k, v in env.items() if k not in BUDGET_KEYS}
    t0 = time.perf_counter()
    r = subprocess.run([python, "-c", _REFRESH, str(root / "integrations" / "obsidian-mcp-server"), str(vault)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    secs = round(time.perf_counter() - t0, 3)
    if r.returncode != 0:
        raise ReplayError(f"the index refresh failed: {r.stderr.strip()[-500:]}")
    out = json.loads(r.stdout.strip().splitlines()[-1])
    if out["counts"] and out["counts"].get("left"):
        raise ReplayError(f"the index refresh stopped early: {out['counts']}")
    return {"built": bool(out["enabled"]), "counts": out["counts"], "seconds": secs}


# ---- run: one prompt -------------------------------------------------------------------------------------------

SEEN_DIR = Path(".claude-runs") / "recall-seen"  # the hook's per-session no-repeat ledger


def clear_seen(vault: Path) -> None:
    shutil.rmtree(vault / SEEN_DIR, ignore_errors=True)


def _log_sizes(vault: Path) -> dict:
    return {p: p.stat().st_size for p in (vault / ".claude-runs").glob("recall-*.jsonl")}


def _new_log_entry(vault: Path, before: dict):
    entry = None
    for p, size in _log_sizes(vault).items():
        start = before.get(p, 0)
        if size <= start:
            continue
        with p.open("rb") as fh:
            fh.seek(start)
            for line in fh.read().decode("utf-8", errors="replace").splitlines():
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(e, dict) and "prompt_chars" in e:
                    entry = e
    return entry


def _kind(path: str, cards) -> str:
    # By path alone: right while every Episode lives under an Episode root.
    if path in cards:
        return "card"
    return "episode" if path.startswith(EPISODE_ROOTS) else "note"


def replay_one(python: str, hook: Path, vault: Path, env: dict, p: dict) -> dict:
    payload = {"session_id": p["session_id"], "transcript_path": p["transcript_path"], "cwd": p["cwd"],
               "hook_event_name": "UserPromptSubmit", "prompt": p["prompt"]}
    sizes = _log_sizes(vault)
    t0 = time.perf_counter()
    try:
        r = subprocess.run([python, str(hook)], input=json.dumps(payload), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, timeout=HOOK_TIMEOUT_S)
        stdout, timed_out = r.stdout, False
    except subprocess.TimeoutExpired:
        stdout, timed_out = "", True
    wall = round(time.perf_counter() - t0, 3)
    brief = ""
    if stdout.strip():
        try:
            brief = json.loads(stdout)["hookSpecificOutput"]["additionalContext"]
        except (ValueError, KeyError, TypeError):
            brief = ""
    log = _new_log_entry(vault, sizes) or {}
    cards = log.get("card") or []
    notes = [] if log.get("abstained") else (log.get("notes") or [])
    reason = "timeout" if timed_out else (log.get("reason") or ("silent" if not brief else "unlogged"))
    return {"kind": "prompt", "id": p["id"], "session_id": p["session_id"], "ts": p["ts"],
            "sources": [{"path": n, "kind": _kind(n, cards)} for n in notes],
            "abstained": not brief, "reason": reason, "chars": len(brief), "hint": bool(log.get("hint")),
            "wall_s": wall, "prompt": p["prompt"], "brief": brief}


# ---- run: as-of Episodes ---------------------------------------------------------------------------------------

def _last_turn(transcript: str):
    """The latest timestamp in a transcript, or None when it cannot be read."""
    last = None
    try:
        with Path(transcript).open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    ts = json.loads(line).get("timestamp")
                except (ValueError, AttributeError):
                    continue
                if ts:
                    t = _when(ts)
                    last = t if last is None or t > last else last
    except (OSError, ValueError):
        return None
    return last


def _episode_files(vault: Path) -> list:
    out = []
    for root in EPISODE_ROOTS:
        d = vault / root.rstrip("/")
        if d.is_dir():
            out += [p.relative_to(vault).as_posix() for p in sorted(d.rglob("*.md")) if p.is_file()]
    return out


class AsOf:
    """Holds every Episode out of the copy and puts each in once its session has ended before the prompt."""

    def __init__(self, vault: Path, held: Path, prompts: list, staged_manifest):
        self.vault, self.held = vault, held
        if held.exists() and any(held.iterdir()):
            raise ReplayError(f"{held} is not empty: a stopped as-of run left Episodes there; put them back first")
        ends = {}
        for t in {p["transcript_path"] for p in prompts}:
            last = _last_turn(t)
            sid = next(p["session_id"] for p in prompts if p["transcript_path"] == t)
            if last and (sid not in ends or last > ends[sid]):
                ends[sid] = last
        self.items = []
        self.estimated = 0
        own = _episode_files(vault)
        staged = []
        if staged_manifest:
            for row in _read_jsonl(Path(staged_manifest)):
                rel = str(row["rel"]).replace("\\", "/")
                if not rel.startswith(EPISODE_ROOTS):
                    raise ReplayError(f"staged Episode outside the Episode folders: {rel}")
                if rel in own or (vault / rel).exists():
                    raise ReplayError(f"staged Episode already in the copy: {rel}")
                staged.append((rel, Path(row["path"])))
        for rel, src, origin in [(r, vault / r, "copy") for r in own] + [(r, s, "staged") for r, s in staged]:
            fm = _frontmatter(src)
            sid = fm.get("session", "")
            end = ends.get(sid) or (_last_turn(fm["transcript"]) if fm.get("transcript") else None)
            if end is None:  # no transcript: the file's own time, which is never before the session's end
                end = datetime.fromtimestamp(src.stat().st_mtime, tz=timezone.utc)
                self.estimated += 1
            self.items.append({"rel": rel, "src": src, "origin": origin, "session": sid, "end": end,
                               "present": False})
        for it in self.items:
            if it["origin"] == "copy":
                dst = held / it["rel"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(it["src"]), dst)
                it["src"] = dst

    def advance(self, prompt: dict) -> int:
        """Put in every Episode whose session ended before this prompt. Returns how many were added."""
        when = _when(prompt["ts"])
        added = 0
        for it in self.items:
            if it["present"] or it["session"] == prompt["session_id"] or not it["end"] < when:
                continue
            dst = self.vault / it["rel"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            if it["origin"] == "copy":
                shutil.move(str(it["src"]), dst)
            else:
                shutil.copy2(it["src"], dst)
            it["present"] = True
            added += 1
        return added

    def present(self) -> int:
        return sum(1 for it in self.items if it["present"])

    def restore(self) -> None:
        for it in self.items:
            dst = self.vault / it["rel"]
            if it["origin"] == "copy" and not it["present"]:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(it["src"]), dst)
            elif it["origin"] == "staged" and it["present"] and dst.exists():
                dst.unlink()
        shutil.rmtree(self.held, ignore_errors=True)


def _commit_of(root: Path):
    """The checkout's commit, or None when root is not the top of a git work tree (a copy inside another repo
    would otherwise report that repo's commit)."""
    def git(*a):
        try:
            r = subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True)
        except OSError:
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""
    top = git("rev-parse", "--show-toplevel")
    if not top or not _same_path(top, str(root)):
        return None
    return git("rev-parse", "--short", "HEAD") or None


def cmd_run(args) -> int:
    vault = Path(args.vault)
    if not vault.is_dir():
        raise ReplayError(f"no vault folder at {vault}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    root = Path(args.plugin_root)
    hook = root / "hooks" / "obsidian-recall.py"
    if not hook.is_file():
        raise ReplayError(f"no recall hook at {hook}")
    env, names = build_env(Path(args.settings), vault, Path(args.index), args.capture_home, out.parent)
    clear_seen(vault)
    prompts = _read_jsonl(Path(args.prompts))
    prompts.sort(key=lambda p: (_when(p["ts"]), p["id"]))
    if args.limit:
        prompts = prompts[: args.limit]
    asof = None
    if args.asof:
        asof = AsOf(vault, out.parent / (out.stem + ".held"), prompts, args.add_episodes)
    elif args.add_episodes:
        raise ReplayError("--add-episodes needs --asof")
    try:
        index = {"built": False, "counts": None, "seconds": 0.0}
        if env.get("CEREBRO_INDEX", "").strip() == "1" or env.get("MERIDIAN_MEM_INDEX", "").strip() == "1":
            index = refresh_index(args.python, root, vault, env)
        commit = args.commit or _commit_of(root)
        head = {"kind": "header", "mode": "asof" if asof else "plain", "date": date.today().isoformat(),
                "plugin_root": str(root), "commit": commit, "vault": str(vault), "env_keys": names,
                "prompts": len(prompts), "index": index, "index_dir": str(args.index),
                "prompts_path": str(args.prompts), "python": args.python}
        if asof:
            head["asof"] = {"episodes": len(asof.items), "staged": sum(it["origin"] == "staged" for it in asof.items),
                            "end_from_mtime": asof.estimated}
        rows = [head]
        refresh_total = 0.0
        for i, p in enumerate(prompts):
            extra = {}
            if asof:
                refresh_s = 0.0
                if asof.advance(p) and index["built"]:
                    refresh_s = refresh_index(args.python, root, vault, env)["seconds"]
                refresh_total += refresh_s
                extra = {"episodes_present": asof.present(), "refresh_s": refresh_s}
            rows.append({**replay_one(args.python, hook, vault, env, p), **extra})
            if args.progress and (i + 1) % args.progress == 0:
                print(f"  {i + 1}/{len(prompts)}", file=sys.stderr, flush=True)
    finally:
        if asof:
            asof.restore()
    _write_jsonl(out, rows)
    done = rows[1:]
    print(f"prompts: {len(done)}")
    print(f"injected: {sum(1 for r in done if not r['abstained'])}")
    print(f"silent: {sum(1 for r in done if r['reason'] == 'silent')}")
    print(f"episode prompts: {sum(1 for r in done if any(s['kind'] == 'episode' for s in r['sources']))}")
    print(f"p95 wall s: {_p95([r['wall_s'] for r in done])}")
    print(f"index built: {index['built']} ({index['seconds']} s)")
    if asof:
        print(f"as-of refresh s (not in wall time): {round(refresh_total, 3)}")
    print(f"env keys: {', '.join(names)}")
    print(f"written: {out}")
    return 0


# ---- trace: the ranking behind a run ---------------------------------------------------------------------------

def cmd_trace(args) -> int:
    """Re-run a plain run's prompts in one process of the run's interpreter, and record what the hook ranked."""
    head, rows = _load_run(Path(args.run))
    if head.get("mode") != "plain":
        raise ReplayError(f"{args.run} is an {head.get('mode')} run: trace replays plain runs only")
    index = args.index or head.get("index_dir")
    prompts = args.prompts or head.get("prompts_path")
    if not index or not prompts:
        raise ReplayError(f"{args.run} names no index folder or prompt set: give --index and --prompts")
    vault, out = Path(head["vault"]), Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    env, _ = build_env(Path(args.settings), vault, Path(index), args.capture_home, out.parent)
    env.update(dict.fromkeys(REFRESH_KEYS, "0"))  # the run built the index; the trace only reads it
    python = args.python or head.get("python") or sys.executable
    r = subprocess.run([python, str(Path(__file__).resolve()), "_trace", str(args.run), str(out), str(prompts)],
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise ReplayError(f"the trace failed: {(r.stderr or r.stdout).strip()[-800:]}")
    traced = _read_jsonl(out)[1:]
    print(f"traced: {len(traced)} of {len(rows)}; reproduced: {sum(1 for t in traced if t['reproduced'])}")
    return 0


def _trace_worker(run: Path, out: Path, prompts_path: Path) -> int:
    """In the hook's interpreter and env: each prompt through the hook's main, with its search wrapped."""
    import contextlib
    import io

    head, rows = _load_run(run)
    root, vault = Path(head["plugin_root"]), Path(head["vault"])
    clear_seen(vault)
    sys.path.insert(0, str(root / "integrations" / "obsidian-mcp-server"))
    import vault_ops  # the hook's own copy: main() imports it from the same folder

    spec = importlib.util.spec_from_file_location("_traced_hook", root / "hooks" / "obsidian-recall.py")
    assert spec is not None and spec.loader is not None
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    setattr(hook, "_arm_deadline", lambda *_a, **_k: None)  # one process serves every prompt: no exit timer
    seen: dict = {}
    real_search = vault_ops.search

    def search(query, **kw):
        res = real_search(query, **kw)
        seen["results"] = [str(r.get("path", "")) for r in res]
        seen["idf"] = (kw.get("stats") or {}).get("idf") or {}
        return res

    vault_ops.search = search
    try:
        import meridian_index
        con = meridian_index._connect(vault) if meridian_index.enabled() else None
    except Exception:  # noqa: BLE001 - no index: the trace records no features
        con = None

    docs = {} if con is None else {p: {"weight": w, "title": t, "day": d}
                                   for p, w, t, d in con.execute("SELECT path, weight, title, day FROM docs")}
    by_id = {p["id"]: p for p in _read_jsonl(prompts_path)}
    lines: list = [{"kind": "trace", "run": str(run), "plugin_root": str(root), "vault": str(vault), "docs": docs}]
    for pid, row in rows.items():
        p = by_id.get(pid)
        if p is None:
            continue
        seen.clear()
        sizes = _log_sizes(vault)
        sys.stdin = io.StringIO(json.dumps({"session_id": p["session_id"], "transcript_path": p["transcript_path"],
                                            "cwd": p["cwd"], "hook_event_name": "UserPromptSubmit",
                                            "prompt": p["prompt"]}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                hook.main()
            except Exception:  # noqa: BLE001 - the hook fails closed, as under its own __main__
                pass
        brief = ""
        if buf.getvalue().strip():
            try:
                brief = json.loads(buf.getvalue())["hookSpecificOutput"]["additionalContext"]
            except (ValueError, KeyError, TypeError):
                brief = ""
        log = _new_log_entry(vault, sizes) or {}
        notes = [] if log.get("abstained") else (log.get("notes") or [])
        results = seen.get("results", [])
        card = log.get("card") or []
        lines.append({"id": pid, "reproduced": notes == [s["path"] for s in row["sources"]] and brief == row["brief"],
                      "notes": notes, "brief_sha": _sha(brief), "card": card,
                      "results": [{"path": r, "never": bool(hook._never_inject(vault, r))} for r in results],
                      "idf": seen.get("idf", {})})
    _write_jsonl(out, lines)
    return 0


# ---- compare ---------------------------------------------------------------------------------------------------

def _load_run(path: Path):
    rows = _read_jsonl(path)
    if not rows or rows[0].get("kind") != "header":
        raise ReplayError(f"{path} is not a run output (no header line)")
    return rows[0], {r["id"]: r for r in rows[1:]}


def _moves(manifest) -> dict:
    if not manifest:
        return {}
    data = json.loads(Path(manifest).read_text(encoding="utf-8-sig"))
    return {m["from"]: m["to"] for m in data.get("moves", []) if m.get("kind") != "delete"}


# A wikilink: its target, then its heading or block part and its alias (what a reader sees), kept apart.
WIKILINK = re.compile(r"\[\[([^\[\]|#^\n]*)([#^][^\[\]|\n]*)?(\|[^\[\]\n]*)?\]\]")


def _unlinked(text: str) -> str:
    """The text with every wikilink target dropped: what is left when a link's path or name is not counted."""
    return WIKILINK.sub(lambda m: "[[" + (m.group(2) or "") + (m.group(3) or "") + "]]", text)


def _link_name(target: str) -> str:
    name = PurePosixPath(target.strip()).name
    return (name[:-3] if name.lower().endswith(".md") else name).casefold()


class Notes:
    """The notes of the two vault copies, compared as the layout migration left them: the same note is the same text once link
    targets are dropped, linking to the same notes once the manifest's renames are applied."""

    def __init__(self, before, after, moves: dict):
        self.roots = (Path(before) if before else None, Path(after) if after else None)
        self.renames = {_link_name(a): _link_name(b) for a, b in moves.items() if _link_name(a) != _link_name(b)}
        self.cache: dict = {}

    def sig(self, side: int, rel: str):
        """(sha of the text, sha of the text without link targets, sorted link names) or None."""
        key = (side, rel)
        if key not in self.cache:
            root = self.roots[side]
            try:
                text = (root / rel).read_text(encoding="utf-8-sig") if root else None
            except (OSError, UnicodeDecodeError):
                text = None
            names = sorted(_link_name(m.group(1)) for m in WIKILINK.finditer(text or ""))
            if side == 0:
                names = sorted(self.renames.get(n, n) for n in names)
            self.cache[key] = None if text is None else (
                hashlib.sha256(text.encode()).hexdigest(), hashlib.sha256(_unlinked(text).encode()).hexdigest(), names)
        return self.cache[key]

    def same(self, old: str, new: str) -> bool:
        a, b = self.sig(0, old), self.sig(1, new)
        return a is not None and b is not None and a[1:] == b[1:]

    def relinked(self, old: str, new: str) -> bool:
        """The same note whose text changed only in its link targets."""
        return self.same(old, new) and self.sig(0, old)[0] != self.sig(1, new)[0]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _brief_shape(brief: str, paths) -> str:
    for p in sorted(paths, key=len, reverse=True):
        brief = brief.replace(f"({p})", "()")
    return _unlinked(brief)


SIGNALS = ("card", "index_page", "folder_weight", "title", "freshness", "link_text", "path_length", "corpus")


FEATURES = (("weight", "folder_weight"), ("title", "title"), ("day", "freshness"))


def _reproduces(t, row: dict) -> bool:
    """The trace row saw what the run row holds: the same injected notes and the same brief."""
    return bool(t) and t.get("notes") == [s["path"] for s in row["sources"]] and t.get("brief_sha") == _sha(row["brief"])


def _signals(rows: tuple, traces: tuple, mapped, unmap, notes: Notes):
    """The migration inputs that differ for a prompt, from the two traces; None when a trace does not reproduce its
    run, a note involved is not the same note on both sides, a note the after run added has no reason of its own,
    or no input differs. A reason of its own: the before search returned it or the before card held it, or its own
    weight, title, day or link text changed. Inputs: the card, a never-injected page taking or leaving a search
    slot, a note's weight, title, day or link text, the prompt terms' IDF, and (when the search results are the
    same) the length of the paths the brief names. Which of them moved the brief is a question for a
    counterfactual replay; this only says the change has migration inputs to account for it."""
    (t1, t2), (d1, d2) = (traces[0][1], traces[1][1]), (traces[0][0], traces[1][0])
    if not (_reproduces(t1, rows[0]) and _reproduces(t2, rows[1])):
        return None
    olds = {r["path"] for r in t1["results"] if not r["never"]} | set(t1["notes"]) | set(t1["card"])
    news = {r["path"] for r in t2["results"] if not r["never"]} | set(t2["notes"]) | set(t2["card"])
    pairs = {(p, mapped(p)) for p in olds} | {(unmap(q), q) for q in news}
    if not all(notes.same(o, n) for o, n in pairs):
        return None

    def changed(o, n):
        f1, f2 = d1.get(o), d2.get(n)
        own = [name for key, name in FEATURES if f1 and f2 and f1.get(key) != f2.get(key)]
        return own + ["link_text"] * notes.relinked(o, n)

    seen_before = {mapped(r["path"]) for r in t1["results"]} | {mapped(p) for p in t1["card"]}
    before_notes = {mapped(p) for p in t1["notes"]}
    for q in t2["notes"]:
        if q not in before_notes and q not in seen_before and not changed(unmap(q), q):
            return None  # nothing ranks the added note: not a migration effect
    found = set()
    if [mapped(p) for p in t1["card"]] != t2["card"]:
        found.add("card")
    rb = [(mapped(r["path"]), r["never"]) for r in t1["results"]]
    ra = [(r["path"], r["never"]) for r in t2["results"]]
    if t1["idf"] != t2["idf"]:
        found.add("corpus")
    if any(notes.relinked(o, n) for o, n in pairs):
        found.add("link_text")
    if rb != ra:
        if [(i, p) for i, (p, nv) in enumerate(rb) if nv] != [(i, p) for i, (p, nv) in enumerate(ra) if nv]:
            found.add("index_page")
        for o, n in pairs:
            found.update(changed(o, n))
    elif any(len(o) != len(n) for o, n in pairs if o in t1["notes"] or n in t2["notes"]):
        found.add("path_length")  # the brief names each source by its path, inside the same 800 chars
    return [s for s in SIGNALS if s in found] or None


def _run_metrics(rows: dict) -> dict:
    vals = list(rows.values())
    n = len(vals)
    repeats = 0
    by_session = {}
    for r in sorted(vals, key=lambda r: (_when(r["ts"]), r["id"])):
        hist = by_session.setdefault(r["session_id"], [])
        mine = {s["path"] for s in r["sources"]}
        if any(mine & h for h in hist[-REPEAT_WINDOW:]):
            repeats += 1
        hist.append(mine)
    return {
        "prompts": n,
        "injected": sum(1 for r in vals if not r["abstained"]),
        "abstain_rate_pct": round(100.0 * sum(1 for r in vals if r["abstained"]) / n, 2) if n else 0.0,
        "silent": sum(1 for r in vals if r["reason"] == "silent"),
        "episode_prompts": sum(1 for r in vals if any(s["kind"] == "episode" for s in r["sources"])),
        # Prompts whose brief holds a line of an Episode: the brief names each source by its path.
        "episode_text_prompts": sum(1 for r in vals if any(s["kind"] == "episode" and f"({s['path']})" in r["brief"]
                                                            for s in r["sources"])),
        "max_chars": max((r["chars"] for r in vals), default=0),
        "max_episode_sources": max((sum(s["kind"] == "episode" for s in r["sources"]) for r in vals), default=0),
        "p95_wall_s": _p95([r["wall_s"] for r in vals]),
        "repeats_within_5": repeats,
        "refresh_s_total": round(sum(r.get("refresh_s", 0.0) for r in vals), 3),
    }


def _diff(before: dict, after: dict, moves: dict, notes: Notes, traces=None) -> tuple:
    """Every prompt whose sources or lines changed, sorted: path (a), log, rescore (b) with its signals, or
    unexplained (c). traces: ((header docs, rows) before, (header docs, rows) after), or None."""
    changes = []
    displaced = 0
    folded = {k.casefold(): v for k, v in moves.items()}
    back = {v: k for k, v in moves.items()}

    def mapped(p):
        return moves.get(p) or folded.get(p.casefold()) or p

    for pid in sorted(set(before) | set(after)):
        b = [s["path"] for s in before.get(pid, {}).get("sources", [])]
        a = [s["path"] for s in after.get(pid, {}).get("sources", [])]
        raw_of = {mapped(p): p for p in b}
        bm, am = set(raw_of), set(a)
        if any(p.startswith(CURATED) and p not in am for p in bm):
            displaced += 1
        if (set(b) == am and pid in before and pid in after
                and _brief_shape(before[pid]["brief"], b) == _brief_shape(after[pid]["brief"], a)):
            continue  # the same sources and the same lines (link targets aside)
        removed, added = sorted(bm - am), sorted(am - bm)
        signals = None
        if pid not in before or pid not in after:
            why = "unexplained"  # a prompt only one run replayed
        elif removed and all(raw_of[p].startswith("Logs/") and not raw_of[p].startswith("Logs/inbox/")
                             for p in removed) and set(added) <= {vl.LOG_FILE}:
            why = "log"
        elif (not removed and not added and all(notes.same(p, mapped(p)) for p in b)
              and _brief_shape(before[pid]["brief"], b) == _brief_shape(after[pid]["brief"], a)):
            why = "path"  # (a) the same notes, the same lines; only paths and link targets differ
        else:
            if traces:
                signals = _signals((before[pid], after[pid]), ((traces[0][0], traces[0][1].get(pid)),
                                                               (traces[1][0], traces[1][1].get(pid))),
                                   mapped, lambda q: back.get(q, q), notes)
            why = "rescore" if signals else "unexplained"
        changes.append({"id": pid, "why": why, "signals": signals or [],
                        "removed": [raw_of[p] for p in removed], "added": added})
    return changes, displaced


EXCEPTION_KEYS = ("id", "before", "after", "brief_sha", "cause", "proof")


def _exceptions(path) -> dict:
    """The recorded exceptions by prompt id. Each pins one exact change: its before and after source lists and the
    sha256 of its after brief, with the cause and the proof (the counterfactual and the traces it was read from)."""
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ReplayError(f"cannot read the exceptions {path}: {e}") from e
    out = {}
    for e in data.get("exceptions", []):
        missing = [k for k in EXCEPTION_KEYS if not e.get(k)]
        if missing:
            raise ReplayError(f"{path}: exception {e.get('id', '?')} has no {', '.join(missing)}")
        out[e["id"]] = e
    return out


def _excepted(c: dict, before: dict, after: dict, exceptions: dict) -> bool:
    e = exceptions.get(c["id"])
    return (e is not None and c["why"] == "unexplained" and c["id"] in before and c["id"] in after
            and [s["path"] for s in before[c["id"]]["sources"]] == e["before"]
            and [s["path"] for s in after[c["id"]]["sources"]] == e["after"]
            and _sha(after[c["id"]]["brief"]) == e["brief_sha"])


def cmd_compare(args) -> int:
    hb, before = _load_run(Path(args.before))
    ha, after = _load_run(Path(args.after))
    try:
        tol = json.loads(Path(args.tolerances).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ReplayError(f"cannot read the tolerances {args.tolerances}: {e}") from e
    if bool(args.trace_before) != bool(args.trace_after):
        raise ReplayError("give both --trace-before and --trace-after, or neither")
    traces = None
    if args.trace_before:
        loaded = []
        for path, h in ((args.trace_before, hb), (args.trace_after, ha)):
            t = _read_jsonl(Path(path))
            if not t or t[0].get("kind") != "trace":
                raise ReplayError(f"{path} is not a trace (no trace header)")
            if t[0].get("vault") and h.get("vault") and not _same_path(t[0]["vault"], h["vault"]):
                raise ReplayError(f"{path} traced the vault {t[0]['vault']}, not its run's {h['vault']}")
            loaded.append((t[0].get("docs") or {}, {r["id"]: r for r in t[1:]}))
        traces = tuple(loaded)
    moves = _moves(args.manifest)
    notes = Notes(hb.get("vault"), ha.get("vault"), moves)
    changes, displaced = _diff(before, after, moves, notes, traces)
    exceptions = _exceptions(args.exceptions)
    for c in changes:
        if _excepted(c, before, after, exceptions):
            c["why"], c["signals"] = "excepted", [exceptions[c["id"]]["cause"]]
    categories: dict = {}
    for c in changes:
        categories[c["why"]] = categories.get(c["why"], 0) + 1
    mb, ma = _run_metrics(before), _run_metrics(after)
    n = len(set(before) | set(after))
    unexplained = sum(1 for c in changes if c["why"] == "unexplained")
    excepted = sum(1 for c in changes if c["why"] == "excepted")
    single = {
        "changed": len(changes),
        "explained": len(changes) - unexplained - excepted,
        "unexplained": unexplained,
        "excepted": excepted,
        "displaced_pct": round(100.0 * displaced / n, 2) if n else 0.0,
        "same_day": int(hb.get("date") == ha.get("date")),
    }
    unknown = sorted(set(tol) - set(mb) - set(single))
    if unknown:
        raise ReplayError(f"unknown metric(s) in {args.tolerances}: {', '.join(unknown)}")
    lines = [f"before: {args.before} ({hb.get('date')}, {hb.get('mode')}, {hb.get('commit')})",
             f"after:  {args.after} ({ha.get('date')}, {ha.get('mode')}, {ha.get('commit')})",
             f"prompts: {n}", "",
             f"{'metric':<22}{'before':>12}{'after':>12}  {'tolerance':<16}result"]
    results = {}
    for name in list(mb) + list(single):
        bv, av = (mb[name], ma[name]) if name in mb else ("-", single[name])
        rule = tol.get(name)
        verdict, text = "", "-"
        if rule is not None:
            ok = True
            for k, limit in rule.items():
                if k == "max":
                    ok &= av <= limit
                elif k == "min":
                    ok &= av >= limit
                elif k == "max_delta" and name in mb:
                    ok &= abs(av - bv) <= limit
                else:
                    raise ReplayError(f"{name}: unknown rule {k!r} (max, min, or max_delta on a run metric)")
            verdict = "PASS" if ok else "FAIL"
            results[name] = bool(ok)
            text = ", ".join(f"{k} {v}" for k, v in rule.items())
        lines.append(f"{name:<22}{bv!s:>12}{av!s:>12}  {text:<16}{verdict}")
    failed = [k for k, ok in results.items() if not ok]
    lines += ["", "changed by category: " + (", ".join(f"{k} {v}" for k, v in sorted(categories.items())) or "none")]
    lines += ["", f"result: {len(results) - len(failed)} of {len(results)} tolerances hold"
              + (f"; failing: {', '.join(failed)}" if failed else "")]
    print("\n".join(lines))
    if args.report:
        rep = ["# Recall replay comparison (private: holds vault paths)", "", *[f"    {ln}" for ln in lines], "",
               "## Changed prompts", "",
               "A rescore says the migration's inputs differ, not that they caused the change: confirm a cause by",
               "replaying on a copy with the link rewrites and the index page reverted.", ""]
        for c in changes:
            if c["why"] == "excepted":
                sig = f" ({', '.join(c['signals'])})"
            else:
                sig = f"; signals {', '.join(c['signals'])}" if c["signals"] else ""
            rep.append(f"- {c['id']}: {c['why']}{sig}; removed {c['removed'] or '-'}; added {c['added'] or '-'}")
        if not changes:
            rep.append("None.")
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text("\n".join(rep) + "\n", encoding="utf-8")
    data = {"diff": {"changed": single["changed"], "explained": single["explained"],
                     "unexplained": unexplained, "excepted": excepted, "prompts": n},
            "categories": dict(sorted(categories.items())), "before": mb, "after": ma, "metrics": single,
            "results": results}
    print("JSON: " + json.dumps(data))
    return 1 if failed else 0


# ---- CLI -------------------------------------------------------------------------------------------------------

def _claude_dir() -> Path:
    """Claude Code's profile folder: CLAUDE_CONFIG_DIR when set, else ~/.claude."""
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(cfg) if cfg else Path.home() / ".claude"


def main(argv=None) -> int:
    program_search.pin_program_search()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Replay prompts through the recall hook, and compare two runs.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", help="write the prompt set from the transcripts")
    c.add_argument("--projects", default=str(_claude_dir() / "projects"),
                   help="the transcripts folder (default ~/.claude/projects, or CLAUDE_CONFIG_DIR's)")
    c.add_argument("--capture-home", help="where session-exclude-patterns.txt is (default: the hook's)")
    c.add_argument("--out", default=str(Path("replay-prompts.jsonl")))

    r = sub.add_parser("run", help="replay a prompt set through the recall hook against a vault copy")
    r.add_argument("--vault", required=True, help="a copy of the vault, never the live one")
    r.add_argument("--index", required=True, help="the index folder for this copy")
    r.add_argument("--prompts", default=str(Path("replay-prompts.jsonl")))
    r.add_argument("--out", required=True, help="the run output (JSONL)")
    r.add_argument("--plugin-root", default=str(REPO), help="the checkout whose hook runs (default: this one)")
    r.add_argument("--settings", default=str(_claude_dir() / "settings.json"),
                   help="where the live hook's env is read (default ~/.claude/settings.json, or CLAUDE_CONFIG_DIR's)")
    r.add_argument("--capture-home", help="MERIDIAN_MEM_CAPTURE_HOME for the hook (default: the hook's own)")
    r.add_argument("--python", default=sys.executable, help="the interpreter that runs the hook")
    r.add_argument("--commit", help="the commit a --plugin-root copy was made from (default: the checkout's own)")
    r.add_argument("--asof", action="store_true", help="leak-free: each Episode only once its session ended")
    r.add_argument("--add-episodes", help="JSONL of staged Episodes ({path, rel}), added by the as-of rule")
    r.add_argument("--limit", type=int, default=0, help="replay only the first N prompts")
    r.add_argument("--progress", type=int, default=0, help="print progress every N prompts")

    m = sub.add_parser("compare", help="compare two runs against tolerances.json")
    m.add_argument("before")
    m.add_argument("after")
    m.add_argument("--manifest", help="the layout migration manifest; maps the before run's paths")
    m.add_argument("--tolerances", required=True, help="tolerances.json, written before the runs")
    m.add_argument("--report", help="the private report (markdown) listing every changed prompt")
    m.add_argument("--trace-before", help="the before run's trace: names the inputs that differ behind a rank or "
                                          "line change (rescore: the inputs differ, not that they caused it)")
    m.add_argument("--trace-after", help="the after run's trace")
    m.add_argument("--exceptions", help="exceptions.json: unexplained changes accepted one by one, each pinned to its "
                                        "prompt id, source lists and brief sha256 (category excepted)")

    t = sub.add_parser("trace", help="re-run a plain run's prompts in-process and record the ranking behind them")
    t.add_argument("run", help="a plain run output")
    t.add_argument("--out", required=True, help="the trace (JSONL)")
    t.add_argument("--index", help="the run's index folder (default: the one its header names)")
    t.add_argument("--prompts", help="the run's prompt set (default: the one its header names)")
    t.add_argument("--settings", default=str(_claude_dir() / "settings.json"))
    t.add_argument("--capture-home", help="MERIDIAN_MEM_CAPTURE_HOME for the hook, as the run had it")
    t.add_argument("--python", help="the run's interpreter (default: the one its header names, else this one)")

    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["_trace"]:  # the trace's worker, started by cmd_trace in the run's interpreter and env
        return _trace_worker(Path(argv[1]), Path(argv[2]), Path(argv[3]))
    args = ap.parse_args(argv)
    try:
        return {"collect": cmd_collect, "run": cmd_run, "compare": cmd_compare, "trace": cmd_trace}[args.cmd](args)
    except ReplayError as e:
        print(f"recall_replay: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
