"""The vault's MCP server: search, read and edit the Obsidian vault from a Claude session.

The plugin starts it over stdio (see .claude-plugin/plugin.json, server `vault`). Every tool is a thin
wrapper: it checks its arguments, calls one function of the engine (vault_ops.py) or of the folder
walker (vault_nav.py), and returns that answer as a JSON string. A refusal, a missing vault or a bad
argument comes back as {"error": "..."}; no exception reaches the client.

Writes go through the ingest guard, scripts/ingest/guard.py (actor mcp), imported from the plugin
root. If it cannot be imported, the five write tools refuse and the read tools still work. The guard
is never copied into this folder.

The three ingest tools run the ingest CLI (scripts/ingest/ingest.py) as a child process under the
plugin's own project environment: this server runs without the pipeline's dependencies, and its
guard actor may not write the library or the run folder. ingest_plan is the dry run, ingest_apply
starts a plan in the background, ingest_status reads its result. A local input is checked with
scripts/ingest/local_path.py before this server touches it (no UNC, device or relative path, no
link to a share), and a plan file is read as text: its vault is compared, never opened.

Annotations are read by FastMCP when the module loads, so this file must not defer them.
"""

import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_HERE = Path(__file__).resolve().parent
_PLUGIN_ROOT = _HERE.parent.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.append(str(_PLUGIN_ROOT))

import vault_nav  # noqa: E402
import vault_ops  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

GUARD_MODULE = "scripts.ingest.guard"
try:
    GUARD = importlib.import_module(GUARD_MODULE)
    GUARD_ERROR = ""
except Exception as exc:  # noqa: BLE001 - whatever stops the import, writes stay off
    GUARD = None
    GUARD_ERROR = (f"refused: writes are off because the write guard ({GUARD_MODULE}) could not be "
                   f"imported: {type(exc).__name__}: {exc}")

mcp = FastMCP(
    "vault",
    instructions=("Search, read and edit the user's Obsidian vault. Paths are vault-relative. Start "
                  "with obsidian_search, or brain_ls / brain_overview to see how a folder is laid out."),
)

_READS = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
_WRITES = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
_FETCHES = ToolAnnotations(readOnlyHint=True, openWorldHint=True)  # reads the web, writes no note

INGEST_MODULE = "scripts.ingest.ingest"
INGEST_TIMEOUT_S = 600
LOCAL_PATH_MODULE = "scripts.ingest.local_path"
_TOKEN = re.compile(r"[0-9a-f]{32}")


class _BadArgument(ValueError):
    pass


def _reply(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
    """Run one engine call and turn whatever it does into a JSON answer."""
    try:
        return _reply(fn(*args, **kwargs))
    except (ValueError, RuntimeError) as exc:
        return _reply({"error": str(exc)})
    except Exception as exc:  # noqa: BLE001 - the client gets an error, never a traceback
        return _reply({"error": f"{type(exc).__name__}: {exc}"})


def _write(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
    if GUARD_ERROR:
        return _reply({"error": GUARD_ERROR})
    return _call(fn, *args, **kwargs)


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _BadArgument(f"{name} must be non-empty text")
    return value


def _maybe_text(name: str, value: Any) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _BadArgument(f"{name} must be text")
    return value


def _strings(name: str, value: Any) -> Optional[List[str]]:
    if value is None:
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _BadArgument(f"{name} must be a list of text values")
    return value


def _whole(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        try:
            return int(value)
        except (TypeError, ValueError):
            raise _BadArgument(f"{name} must be a whole number") from None
    return value


# ---- reading -------------------------------------------------------------------------------------

@mcp.tool(annotations=_READS)
def obsidian_search(
    query: str,
    limit: int = 6,
    scope: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
) -> str:
    """Find vault notes for a query, best first. Each hit has path, title, snippet and kind (note,
    folder for a folder note, or episode with the index on). `scope` keeps hits under the listed
    vault folders; `tags` keeps notes whose frontmatter satisfies every `key=value` (a list field must
    hold the value) or bare `key` (present)."""
    def run() -> Dict[str, Any]:
        q = _text("query", query)
        hits = vault_ops.search(q, limit=_whole("limit", limit), scope=_strings("scope", scope),
                                tags=_strings("tags", tags))
        return {"query": q, "count": len(hits), "results": hits}
    return _call(run)


@mcp.tool(annotations=_READS)
def obsidian_read_note(
    path: str,
    offset: int = 0,
    limit: int = 20000,
) -> str:
    """Read a note's text by its vault-relative path, `limit` characters from `offset`. When
    `truncated` is true, call again with `next_offset`."""
    return _call(lambda: vault_ops.read_note(_text("path", path), offset=_whole("offset", offset),
                                             limit=_whole("limit", limit)))


@mcp.tool(annotations=_READS)
def obsidian_validate_note(
    path: str,
) -> str:
    """Check a note: closed frontmatter with a type, and every wikilink resolving in the vault."""
    return _call(lambda: vault_ops.validate_note(_text("path", path)))


@mcp.tool(annotations=_READS)
def obsidian_backlinks(
    target: str,
) -> str:
    """The notes that link to `target`, given as a note name or a vault-relative path."""
    return _call(lambda: vault_ops.backlinks(_text("target", target)))


@mcp.tool(annotations=_READS)
def obsidian_vault_health(
) -> str:
    """Vault counts with samples: orphan notes, links to notes that do not exist, notes without
    frontmatter."""
    return _call(vault_ops.vault_health)


@mcp.tool(annotations=_READS)
def obsidian_list_skills(
) -> str:
    """The plugin's commands, each with its name and one-line description."""
    return _call(lambda: {"skills": vault_ops.list_skills()})


@mcp.tool(annotations=_READS)
def obsidian_get_skill(
    name: str,
) -> str:
    """One command's full instructions, by name (for example find)."""
    return _call(lambda: vault_ops.get_skill(_text("name", name)))


# ---- walking the folder tree ---------------------------------------------------------------------

@mcp.tool(annotations=_READS)
def brain_ls(
    path: str = "",
    limit: int = 200,
) -> str:
    """The direct children of a vault folder ("" is the top): folders first, then notes, by name.
    Each has name, path, kind and summary; a folder also gives its note count. Inside
    Sources/Episodes only a count is given."""
    return _call(lambda: vault_nav.list_folder(_maybe_text("path", path) or "",
                                               limit=_whole("limit", limit)))


@mcp.tool(annotations=_READS)
def brain_tree(
    path: str = "",
    depth: int = 3,
    limit: int = 200,
) -> str:
    """Names and kinds under a vault folder, breadth first, at most 3 levels deep and `limit` nodes;
    `truncated` says the walk stopped early."""
    return _call(lambda: vault_nav.tree(_maybe_text("path", path) or "",
                                        depth=_whole("depth", depth), limit=_whole("limit", limit)))


@mcp.tool(annotations=_READS)
def brain_overview(
    path: str,
) -> str:
    """A folder at a glance: the abstract and map from its folder note (<Folder>/<Folder>.md), or,
    with no folder note, an empty abstract and a map built from its children."""
    return _call(lambda: vault_nav.overview(_maybe_text("path", path) or ""))


# ---- writing -------------------------------------------------------------------------------------

@mcp.tool(annotations=_WRITES)
def obsidian_save_note(
    title: str,
    content: str,
    type: str = "note",
    tags: Optional[List[str]] = None,
    path: Optional[str] = None,
    summary: Optional[str] = None,
) -> str:
    """Create a new note with AI-first frontmatter (type, date, tags, ai-first, summary). Without
    `path` it lands, dated, in the capture inbox. An existing note is never overwritten."""
    return _write(lambda: vault_ops.save_note(
        _text("title", title), _maybe_text("content", content) or "",
        note_type=_text("type", type), tags=_strings("tags", tags),
        path=_maybe_text("path", path), summary=_maybe_text("summary", summary)))


@mcp.tool(annotations=_WRITES)
def obsidian_capture(
    text: str,
    tags: Optional[List[str]] = None,
) -> str:
    """Drop a quick idea into the capture inbox as its own small note."""
    return _write(lambda: vault_ops.capture_idea(_text("text", text), tags=_strings("tags", tags)))


@mcp.tool(annotations=_WRITES)
def obsidian_update_note(
    path: str,
    append: Optional[str] = None,
    heading: Optional[str] = None,
    set_fields: Optional[Dict[str, Any]] = None,
) -> str:
    """Edit an existing note: set single-value frontmatter fields and/or append text, under
    `heading` when given. List fields such as tags are left alone; nothing else changes."""
    def run() -> Dict[str, Any]:
        if set_fields is not None and not isinstance(set_fields, dict):
            raise _BadArgument("set_fields must be an object of field names and values")
        return vault_ops.update_note(_text("path", path), append=_maybe_text("append", append),
                                     heading=_maybe_text("heading", heading), set_fields=set_fields)
    return _write(run)


@mcp.tool(annotations=_WRITES)
def obsidian_replace_text(
    path: str,
    old_text: str,
    new_text: str,
) -> str:
    """Replace one exact passage of a note. Refused unless `old_text` occurs exactly once."""
    return _write(lambda: vault_ops.replace_text(_text("path", path), _text("old_text", old_text),
                                                 _maybe_text("new_text", new_text) or ""))


@mcp.tool(annotations=_WRITES)
def obsidian_move_note(
    source: str,
    destination: str,
) -> str:
    """Move or rename a note inside the vault. Never overwrites; links to the old path are not
    rewritten."""
    return _write(lambda: vault_ops.move_note(_text("source", source), _text("destination", destination)))


# ---- ingest (the CLI as a child process) ---------------------------------------------------------

def _ingest_run(argv: List[str], text: Optional[str] = None) -> subprocess.CompletedProcess:
    """Run the ingest CLI; the tests replace this."""
    return subprocess.run(argv, input=text, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=INGEST_TIMEOUT_S)


def _ingest(args: List[str], text: Optional[str] = None) -> Dict[str, Any]:
    argv = ["uv", "run", "--directory", str(_PLUGIN_ROOT), "python", "-m", INGEST_MODULE, *args]
    try:
        done = _ingest_run(argv, text)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"the ingest CLI did not answer within {INGEST_TIMEOUT_S} s") from None
    try:
        out = json.loads(done.stdout)
    except (TypeError, ValueError):
        tail = (done.stderr or done.stdout or "").strip()[-500:]
        raise RuntimeError(f"the ingest CLI gave no JSON (exit {done.returncode}): {tail}") from None
    if not isinstance(out, dict):
        raise RuntimeError("the ingest CLI gave JSON that is not an object")
    return out


def _token(value: Any) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise _BadArgument("token must be the plan token: 32 lowercase hex characters")
    return value


def _ingest_runs() -> Path:
    return vault_ops.meridian_env.data_dir("ingest-runs")


def _same_path(text: Any, b: Path) -> bool:
    """A plan file's vault against this vault, as text: the plan's value is never opened."""
    return isinstance(text, str) and os.path.normcase(text) == os.path.normcase(str(b))


def _local_input(item: str) -> str:
    """item when it is a local path an ingest may open (local_path.check), before any other look
    at it; the CLI checks it again."""
    lp = importlib.import_module(LOCAL_PATH_MODULE)
    try:
        lp.check(item, "input")
    except lp.LocalPathError as exc:
        raise _BadArgument(str(exc)) from None
    return item


def _cap(name: str, value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _BadArgument(f"{name} must be a positive whole number of tokens")
    return value


@mcp.tool(annotations=_FETCHES)
def ingest_plan(
    domain: str,
    inputs: Optional[List[str]] = None,
    knowledge: Optional[str] = None,
    title: Optional[str] = None,
    text: Optional[str] = None,
    max_sonnet: Optional[int] = None,
    max_opus: Optional[int] = None,
) -> str:
    """Plan an ingest without writing to the vault: fetch each input (an http(s) URL, a document
    or a folder of documents outside the vault, given as an absolute drive path, or pasted `text`
    with its `title`) into a scratch copy, and return the cost estimate, the private documents,
    the refusals and the plan `token`. `domain` is the library slug (color-grading); `knowledge`
    the Knowledge folder (default: the domain's words capitalised). `max_sonnet` and `max_opus`
    raise a model's token cap per batch (default 2,000,000 each); the plan keeps them for
    ingest_apply. Show the estimate to the owner before ingest_apply."""
    def run() -> Dict[str, Any]:
        vault = vault_ops.resolve_vault().resolve()
        items = _strings("inputs", inputs) or []
        args = ["--vault", str(vault), "--domain", _text("domain", domain),
                "--runs", str(_ingest_runs())]
        if knowledge is not None:
            args += ["--knowledge", _text("knowledge", knowledge)]
        for flag, name, value in (("--max-sonnet", "max_sonnet", max_sonnet),
                                  ("--max-opus", "max_opus", max_opus)):
            cap = _cap(name, value)
            if cap is not None:
                args += [flag, str(cap)]
        local = [i for i in items if not i.lower().startswith(("http://", "https://"))]
        for item in local:  # every local input is checked before any of them is opened
            _local_input(item)
        for item in items:
            if item not in local:
                args += ["--url", item]
            elif Path(item).is_dir():
                args += ["--folder", item]
            else:
                args += ["--file", item]
        body = _maybe_text("text", text)
        if body is not None:
            args += ["--stdin", "--title", _text("title", title)]
        if not items and body is None:
            raise _BadArgument("give inputs or text")
        return _ingest([*args, "--dry-run", "--json"], body)
    return _call(run)


@mcp.tool(annotations=_WRITES)
def ingest_apply(
    token: str,
    private_ok: bool = False,
) -> str:
    """Apply a plan from ingest_plan, in the background, only after the owner said yes to its
    estimate. Pass `private_ok` true only when the owner agreed that the claims of the plan's
    private documents will be committed to the vault repo. Returns the run's `pid` and the
    `result` file ingest_status reads."""
    def run() -> Dict[str, Any]:
        t = _token(token)
        if not isinstance(private_ok, bool):
            raise _BadArgument("private_ok must be true or false")
        vault = vault_ops.resolve_vault().resolve()
        runs = _ingest_runs()
        path = runs / "plans" / f"{t}.json"
        if not path.is_file():
            raise _BadArgument("unknown, used or expired plan token: run ingest_plan again")
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raise _BadArgument("the plan file is damaged: run ingest_plan again") from None
        if not isinstance(plan, dict) or plan.get("token") != t or not all(
                isinstance(plan.get(k), str) for k in ("vault", "domain", "knowledge")) \
                or not isinstance(plan.get("private", []), list):
            raise _BadArgument("the plan file is damaged: run ingest_plan again")
        if not _same_path(plan["vault"], vault):
            raise _BadArgument("this plan is for another vault")
        if plan.get("private") and not private_ok:
            raise _BadArgument(f"the plan holds private documents ({', '.join(plan['private'])}): "
                               "ask the owner, then pass private_ok=true")
        knowledge = plan["knowledge"]
        GUARD.check_write(vault, f"Knowledge/{knowledge}/x.md", "fold")
        args = ["--vault", str(vault), "--domain", plan["domain"], "--knowledge", knowledge,
                "--runs", str(runs), "--plan", t, "--background", "--json"]
        if private_ok:
            args.append("--private-ok")
        out = _ingest(args)
        return {"pid": out["pid"], "result": out["result"]} if "pid" in out else out
    return _write(run)


@mcp.tool(annotations=_READS)
def ingest_status(
    token: str,
) -> str:
    """The result of an ingest started by ingest_apply, or {"status": "running"} while it runs."""
    return _call(lambda: _ingest(["--status", _token(token), "--runs", str(_ingest_runs())]))


if __name__ == "__main__":
    # In scripts/, which vault_ops puts on sys.path.
    importlib.import_module("program_search").pin_program_search(vault_ops.meridian_env.vault_path())
    mcp.run()
