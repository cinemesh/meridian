"""SessionStart loader: tell a new session where the plugin lives and, inside the vault, its rules.

Claude Code runs hooks/load_vault_context.sh on SessionStart, which runs this file with the
hook's JSON on stdin ({session_id, transcript_path, cwd, source}). The answer is one
SessionStart hookSpecificOutput whose additionalContext is built by build_context():

- always the skill root line, so commands can fill in SKILL_ROOT;
- when cwd is the vault or under it, a vault header (root and the main folders), the vault's
  _CLAUDE.md in full or a pointer to it, and one line per room that carries an abstract.

The block never exceeds CAP_BYTES of UTF-8. Parts are ranked; room lines go first (last room
first), then the manual turns into its pointer. Any failure prints the skill root line alone.
Exit status is always 0.

Compaction pointer. When the hook's source is "compact", the session has just been
compacted and the model keeps only a summary of its early turns. Before building the block the
hook runs the installed capture script once, for this session's transcript, so the word-for-word
Episode is written up to this point; capture does the writing and applies every exclusion. If that
call wrote or confirmed the Episode and exactly one Episode file carries the session's id8, the
block gains one short line naming the file, and the cap never cuts it. Any other source, no vault,
no transcript, a capture child, no powershell, no installed capture copy, a failed or slow call
(CAPTURE_LIMIT_S; at the limit the PowerShell process tree is killed and the lock it left is
removed) or an excluded session: no call or no line, never an error.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

CAP_BYTES = 9500
MANUAL_NAME = "_CLAUDE.md"
ROOM_LINE_MAX = 240
FRONTMATTER_MAX = 8192

CAPTURE_LIMIT_S = 20
RETRY_PAUSE_S = 2.0
KILL_MARGIN_S = 1.0
# A record's "step" says which part of capture wrote it. Only these carry the Episode's state; the
# extract step writes its own record for the same session and trigger.
EPISODE_STEPS = ("", "capture", "episode")
POINTER_MAX_BYTES = 200
CAPTURE_SCRIPT = "brain-capture.ps1"
CAPTURE_TRIGGER = "compact"
LOCKED = "skipped:locked"
# Either name set to 1 marks a capture child (a guard, so either is enough; an older parent sets the old one).
CHILD_FLAGS = ("MERIDIAN_MEM_CAPTURE_CHILD", "BRAIN_CAPTURE_CHILD")

# Part ranks. KEEP parts are never cut; higher numbers are cut first.
KEEP = 0
MANUAL = 1
ROOMS = 2

_DRIVE_FORMS = (
    re.compile(r"^/cygdrive/([a-z])(/.*)?$"),
    re.compile(r"^/mnt/([a-z])(/.*)?$"),
    re.compile(r"^/([a-z])(/.*)?$"),
)


class Part:
    """One piece of the block: its rank, its text, and what it shrinks to (None: dropped)."""

    def __init__(self, rank: int, text: str, fallback: str | None = None):
        self.rank = rank
        self.text = text
        self.fallback = fallback


def skill_root() -> Path:
    """CLAUDE_PLUGIN_ROOT when Claude Code sets it, else the folder above hooks/."""
    given = os.environ.get("CLAUDE_PLUGIN_ROOT", "").strip()
    if given:
        return Path(given)
    return Path(__file__).resolve().parent.parent


def skill_root_line(root: Path) -> str:
    return f"**Skill root**: {root.as_posix()}"


def _settings(root: Path):
    """meridian_env and vault_layout from the plugin's scripts/ folder."""
    scripts = str(root / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import meridian_env
    import vault_layout

    return meridian_env, vault_layout


def same_place_key(path: str) -> str:
    """A path in one spelling: forward slashes, lower case, drive form, no trailing slash."""
    text = path.strip().replace("\\", "/").lower()
    for form in _DRIVE_FORMS:
        hit = form.match(text)
        if hit:
            text = f"{hit.group(1)}:{hit.group(2) or '/'}"
            break
    while "//" in text[1:]:
        text = text[0] + text[1:].replace("//", "/")
    return text.rstrip("/")


def inside(cwd: str, vault: str) -> bool:
    """True when cwd is the vault or a folder under it (case and slashes ignored)."""
    if not cwd or not vault:
        return False
    here, root = same_place_key(cwd), same_place_key(vault)
    return bool(root) and (here == root or here.startswith(root + "/"))


def vault_header(vault: Path, layout) -> str:
    folders = [
        layout.PROJECTS,
        layout.KNOWLEDGE,
        layout.JOURNAL,
        layout.TASKS,
        layout.SOURCES_INBOX,
        layout.SOURCES_LIBRARY,
    ]
    shown = ", ".join(f"{name}/" for name in folders) + f", {layout.LOG_FILE}"
    return "\n".join([
        f"**Vault**: {vault.as_posix()} (this session runs inside it)",
        f"Main paths, relative to the vault: {shown}",
    ])


def manual_pointer(vault: Path, size: int, why: str = "it does not fit the session-start budget") -> str:
    root = vault.as_posix()
    return (
        f"The vault rules file {root}/{MANUAL_NAME} ({size} bytes) is not loaded here: {why}. "
        f"Read it before writing to the vault, or have every session "
        f"load it by adding the line `@../{MANUAL_NAME}` to {root}/.claude/CLAUDE.md."
    )


def manual_part(vault: Path) -> Part | None:
    path = vault / MANUAL_NAME
    try:
        body = path.read_text(encoding="utf-8-sig")
    except UnicodeError:
        try:
            size = path.stat().st_size
        except OSError:
            return None
        pointer = manual_pointer(vault, size, why="it is not UTF-8 text")
        return Part(MANUAL, pointer, fallback=pointer)
    except OSError:
        return None
    size = len(body.encode("utf-8"))
    whole = f"Vault rules ({MANUAL_NAME}, loaded in full):\n\n{body.strip()}"
    return Part(MANUAL, whole, fallback=manual_pointer(vault, size))


def _frontmatter_value(text: str, key: str) -> str:
    """A top-level scalar from a note's leading YAML block; folded and literal blocks joined."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return ""
        if not line.startswith(f"{key}:"):
            continue
        value = line[len(key) + 1:].strip()
        if value[:1] in (">", "|"):
            pieces = []
            for more in lines[i + 1:]:
                if more.strip() == "---" or (more and not more[0].isspace()):
                    break
                pieces.append(more.strip())
            value = " ".join(p for p in pieces if p)
        if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        return value.strip()
    return ""


def _linked(folder: Path) -> bool:
    """A symlink or a Windows junction: a room is read only where it really sits in the vault."""
    if folder.is_symlink():
        return True
    try:
        return getattr(os.lstat(folder), "st_reparse_tag", 0) == 0xA0000003  # a junction
    except OSError:
        return True


def room_parts(vault: Path, episodes_name: str) -> list[Part]:
    """One line per top-level room whose <Room>/<Room>.md has an abstract, in name order."""
    parts = []
    try:
        rooms = sorted(p for p in vault.iterdir() if p.is_dir() and not _linked(p))
    except OSError:
        return parts
    for room in rooms:
        if room.name.startswith((".", "_")) or room.name.casefold() == episodes_name.casefold():
            continue
        note = room / f"{room.name}.md"
        try:
            with note.open(encoding="utf-8-sig", errors="replace") as fh:
                head = fh.read(FRONTMATTER_MAX)
        except OSError:
            continue
        abstract = " ".join(_frontmatter_value(head, "abstract").split())
        if not abstract:
            continue
        line = f"Room {room.name}/: {abstract}"
        if len(line) > ROOM_LINE_MAX:
            line = line[: ROOM_LINE_MAX - 3].rstrip() + "..."
        parts.append(Part(ROOMS, line))
    return parts


def _size(parts: list[Part]) -> int:
    return len(render(parts).encode("utf-8"))


def render(parts: list[Part]) -> str:
    """Parts split by a blank line, except that room lines follow one another directly."""
    out = ""
    previous = None
    for part in parts:
        if not part.text:
            continue
        if out:
            together = previous is not None and previous.rank == ROOMS == part.rank
            out += "\n" if together else "\n\n"
        out += part.text
        previous = part
    return out


def apply_cap(parts: list[Part], cap: int = CAP_BYTES) -> list[Part]:
    """Cut parts until the block fits: highest rank first, and within a rank the last part first.

    A part with a fallback shrinks to it; one without is dropped. Once the block fits, dropped
    parts come back in their order while there is still room for them.
    """
    state = ["full"] * len(parts)

    def current() -> list[Part]:
        out = []
        for part, how in zip(parts, state):
            if how == "full":
                out.append(part)
            elif how == "short":
                out.append(Part(KEEP, part.fallback or ""))
        return out

    order = sorted(
        (i for i, p in enumerate(parts) if p.rank > KEEP),
        key=lambda i: (parts[i].rank, i),
        reverse=True,
    )
    for i in order:
        if _size(current()) <= cap:
            break
        state[i] = "short" if parts[i].fallback is not None else "gone"
    for i, how in enumerate(state):
        if how == "gone":
            state[i] = "full"
            if _size(current()) > cap:
                state[i] = "gone"
    return current()


def gather(payload: dict) -> list[Part]:
    """The (rank, text) parts for this session, before the cap."""
    root = skill_root()
    parts = [Part(KEEP, skill_root_line(root))]
    meridian_env, layout = _settings(root)
    vault_text = meridian_env.vault_path()
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    if not vault_text or not inside(cwd or "", vault_text):
        return parts
    vault = Path(vault_text)
    if not vault.is_dir():
        return parts
    parts.append(Part(KEEP, vault_header(vault, layout)))
    manual = manual_part(vault)
    if manual is not None:
        parts.append(manual)
    parts.extend(room_parts(vault, Path(layout.SOURCES_EPISODES).name))
    return parts


def _log(message: str) -> None:
    """One line on stderr; a hook that cannot say what went wrong must still never raise."""
    try:
        line = " ".join(str(message).split())
        sys.stderr.write(f"load_vault_context: {line}\n")
        sys.stderr.flush()
    except Exception:
        pass


def capture_home() -> Path:
    """Where the installed capture copy lives, as capture resolves it (Get-CapHome's twin)."""
    meridian_env, _ = _settings(skill_root())
    return meridian_env.capture_home()


def find_powershell() -> str | None:
    meridian_env, _ = _settings(skill_root())
    import program_search  # beside meridian_env, whose folder _settings put on sys.path
    return program_search.find_program("powershell", vault=meridian_env.vault_path())


def capture_child() -> bool:
    """True inside a capture's own child session: it must never start another capture."""
    return any(os.environ.get(name, "").strip() == "1" for name in CHILD_FLAGS)


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _compact_records(log: Path, offset: int, session: str) -> list[dict]:
    """The "compact" records for `session` appended after byte `offset`, oldest first, any step."""
    try:
        with log.open("rb") as fh:
            if _file_size(log) < offset:
                offset = 0
            fh.seek(offset)
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    found = []
    for row in tail.splitlines():
        try:
            rec = json.loads(row)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("session") == session and rec.get("trigger") == CAPTURE_TRIGGER:
            found.append(rec)
    return found


def _outcome_since(log: Path, offset: int, session: str) -> str:
    """The outcome of the newest "compact" Episode record for `session` appended after byte `offset`.

    Only records of the Episode step count: one whose `step` is anything else (the extract step writes the
    extract's record for the same session and trigger) is skipped, so a failed extract never hides
    a written Episode. A record's `episode` field, when it has one, is the state of the Episode and
    is returned in place of `outcome`: the pointer promises the Episode, not the summary a run may
    also make. "" when no such record exists.
    """
    found = ""
    for rec in _compact_records(log, offset, session):
        if str(rec.get("step") or "") in EPISODE_STEPS:
            found = str(rec.get("episode") or rec.get("outcome") or "")
    return found


def _kill_tree(proc: subprocess.Popen) -> None:
    """End `proc` and every process it started, then wait for it. Never raises."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
        proc.wait(timeout=5)
    except Exception:
        pass


def _release_lock(session: str, since: float, log: Path, offset: int) -> None:
    """Remove the session's capture lock if the capture we just killed left it behind.

    The lock is a bare file with no owner in it, and a killed capture never removes its own (it
    would hold the session for 15 minutes). It is removed only when the lock is newer than this
    call and the run log has no record of this call's capture: capture logs after it releases its
    lock, so any record means the lock region was already left and a lock now is someone else's.
    """
    if _compact_records(log, offset, session):
        return
    lock = capture_home() / "locks" / f"{session}.lock"
    try:
        if lock.stat().st_mtime >= since - 0.05:
            lock.unlink()
    except OSError:
        pass


def run_capture(transcript: str, vault: str, timeout: float) -> str:
    """Run the installed capture for one transcript and return what its run log says it did.

    Capture's -Worker mode discards its outcome and exits 0, so the outcome is read from the
    newest Episode-step runs.jsonl record for this session with trigger "compact" written during
    the call. "" means no record. A non-zero exit raises. At `timeout` seconds the whole PowerShell
    process tree is killed, the capture lock it left (if it never logged its run) is removed, and
    TimeoutExpired is raised, so nothing outlives the hook.
    """
    exe = find_powershell()
    if not exe:
        raise FileNotFoundError("powershell")
    home = capture_home()
    log = home / "runs.jsonl"
    session = Path(transcript).stem
    offset = _file_size(log)
    command = [
        exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(home / CAPTURE_SCRIPT),
        "-Worker", transcript, "-Trigger", CAPTURE_TRIGGER, "-Vault", vault,
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    began = time.time()
    proc = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags, start_new_session=os.name != "nt",
    )
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        _release_lock(session, began, log, offset)
        raise
    if code != 0:
        raise RuntimeError(f"capture exited {code}")
    return _outcome_since(log, offset, session)


def _attempt(transcript: str, vault: str, seconds: float) -> str | None:
    """One run_capture call, ended by `seconds` even if it ignores them; None when it failed.

    run_capture is given KILL_MARGIN_S less, so that its own kill of the process tree comes first
    and the join here is only the backstop for a call that does not honour its allowance.
    """
    box: dict = {}
    allowance = max(0.1, seconds - KILL_MARGIN_S)

    def work() -> None:
        try:
            box["outcome"] = run_capture(transcript, vault, allowance)
        except BaseException as exc:  # a stub or a timeout: logged below, never raised
            box["error"] = exc

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        _log(f"compaction capture did not finish within {CAPTURE_LIMIT_S} s")
        return None
    if "error" in box:
        exc = box["error"]
        if isinstance(exc, subprocess.TimeoutExpired):
            _log(f"compaction capture did not finish within {CAPTURE_LIMIT_S} s and was stopped")
        else:
            _log(f"compaction capture failed: {type(exc).__name__}: {exc}")
        return None
    return str(box.get("outcome") or "")


def episode_confirmed(outcome: str | None) -> bool:
    """True when the capture call wrote or confirmed the Episode: it reported, and not a skip."""
    text = (outcome or "").strip().lower()
    return bool(text) and not text.startswith(("skipped", "failed"))


def capture_for_compaction(transcript: str, vault: str) -> bool:
    """Run capture, retry once when the session's lock is held, all inside CAPTURE_LIMIT_S."""
    deadline = time.monotonic() + CAPTURE_LIMIT_S
    outcome = _attempt(transcript, vault, CAPTURE_LIMIT_S)
    if outcome == LOCKED:
        pause = min(RETRY_PAUSE_S, max(0.0, deadline - time.monotonic()))
        if pause:
            time.sleep(pause)
        left = deadline - time.monotonic()
        if left > 2 * KILL_MARGIN_S:
            outcome = _attempt(transcript, vault, left)
    return episode_confirmed(outcome)


def find_episode(vault: Path, layout, session_id: str) -> str | None:
    """The vault-relative path of the one Episode file for this session's id8, else None."""
    id8 = session_id[:8]
    if not id8:
        return None
    named = re.compile(rf"^\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(id8)}\.md$")
    folder = vault / layout.SOURCES_EPISODES
    try:
        hits = sorted(p.name for p in folder.iterdir() if named.match(p.name) and p.is_file())
    except OSError:
        return None
    if len(hits) != 1:
        return None
    return f"{layout.SOURCES_EPISODES}/{hits[0]}"


def pointer_text(relative: str) -> str:
    return f"The full session up to this compaction, word for word, is in [[{relative}]]."


def compaction_pointer(payload: dict) -> str:
    """The one pointer line for a compaction, or "" (see the module note). Never raises."""
    try:
        if payload.get("source") != "compact":
            return ""
        meridian_env, layout = _settings(skill_root())
        vault_text = meridian_env.vault_path()
        transcript = payload.get("transcript_path")
        if not vault_text or not Path(vault_text).is_dir():
            return ""
        if not isinstance(transcript, str) or not transcript.strip():
            return ""
        if not Path(transcript).is_file() or capture_child():
            return ""
        if not find_powershell() or not (capture_home() / CAPTURE_SCRIPT).is_file():
            return ""
        if not capture_for_compaction(transcript, vault_text):
            return ""
        given = payload.get("session_id")
        session = given if isinstance(given, str) and given.strip() else Path(transcript).stem
        relative = find_episode(Path(vault_text), layout, session)
        if relative is None:
            return ""
        line = pointer_text(relative)
        return line if len(line.encode("utf-8")) < POINTER_MAX_BYTES else ""
    except Exception as exc:
        _log(f"compaction pointer skipped: {type(exc).__name__}: {exc}")
        return ""


def build_context(payload: dict) -> str:
    """The additionalContext text for one SessionStart; the cap is applied last."""
    pointer = compaction_pointer(payload)
    parts = gather(payload)
    if pointer:
        parts.append(Part(KEEP, pointer))
    return render(apply_cap(parts))


def _emit(text: str) -> None:
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    sys.stdout.write(json.dumps(out))
    sys.stdout.flush()


def main() -> int:
    try:
        meridian_env, _ = _settings(skill_root())
        import program_search
        program_search.pin_program_search(meridian_env.vault_path())
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        text = build_context(payload)
    except Exception:
        try:
            text = skill_root_line(skill_root())
        except Exception:
            return 0
    try:
        _emit(text)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
