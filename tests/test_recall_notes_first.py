"""Notes first in recall: Episodes cannot push a curated note (Projects/, Knowledge/) out of the brief.

A curated note that clears the gate keeps its place; Episodes take only the source slots such notes leave,
inside MAX_SOURCES and MAX_CHARS. What these tests hold the hook and the index to:
- a curated note wins over three Episodes that match the prompt better on words;
- a backfill of forty Episodes does not lower the note's gate score, which is counted over notes alone;
- an Episode given on one prompt of a session does not keep the note out of the next one;
- an Episode still takes a slot no curated note wants, also with no reserved Episode slots;
- with no Episodes in the vault nothing changes: the gate asks the top note only, recall reads no note below its
  window, the index pool is the same and the line order is the one it was;
- Episodes never move a small vault's notes from the IDF gate to the looser word-overlap gate;
- a curated note stuffed with prompt words, one per line, does not push out notes with stronger lines;
- when only the notes' gate clears, the note that cleared it goes in, whatever its folder.
Every vault is made up per test; the hook runs as a script with the index on.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "hooks" / "obsidian-recall.py"
EPISODES = "Sources/Episodes/"

CURATED = "Knowledge/Vellum Relay.md"
CURATED_FACT = "The vellum relay accepts connections on port 6631 behind the east balancer."
QUESTION = "which port does the vellum relay accept connections on in staging"
# Each Episode says more of the question's words than the note does, so on line score alone it would win.
SESSION_LINES = (
    "USER: in staging the vellum relay connections port moved to 6701 for the green rollout, ticket VR-4.",
    "USER: staging vellum relay now accepts connections on port 6702 while certificates rotate, see VR-9.",
    "USER: for staging the vellum relay connections port is pinned at 6703 until the freeze is over.",
)


def _put(vault: Path, rel: str, text: str) -> None:
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _note(vault: Path, rel: str, body: str, day: str = "2026-11-20") -> None:
    _put(vault, rel, f"---\ntype: concept\ndate: {day}\n---\n\n{body}\n")


def _session(vault: Path, n: int, body: str, age: int = 2) -> str:
    day = (date.today() - timedelta(days=age)).isoformat()
    short = f"{n:08x}"
    rel = f"{EPISODES}{day}-{short}.md"
    _put(vault, rel, f'---\ntype: episode\ndate: {day}\nsession: "{short}-0000-4000-8000-000000000000"\n---\n\n'
                     f"## Session {day} 09:30\n\n{body}\n")
    return rel


def _padded(tmp_path: Path) -> Path:
    """A new vault of 32 notes on other things, so the IDF gate applies."""
    v = tmp_path / "vault"
    for i in range(32):
        _note(v, f"Knowledge/Routine {i}.md", f"routine item {i}: standups, retros and roadmap work for squad {i}")
    return v


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    v = _padded(tmp_path)
    _note(v, CURATED, CURATED_FACT)
    for i, line in enumerate(SESSION_LINES, 1):
        _session(v, i, line + "\nASSISTANT: recorded, the relay change is in the log.")
    return v


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    d = tmp_path / "work" / "plainproject"
    d.mkdir(parents=True)
    return d


def _env(vault: Path, tmp_path: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("OBSIDIAN_", "MERIDIAN_MEM_", "CEREBRO_", "BRAIN_"))}
    env.update({
        "MERIDIAN_MEM_ENV_FILE": str(tmp_path / "missing" / ".env"),
        "MERIDIAN_MEM_VAULT_PATH": str(vault),
        "MERIDIAN_MEM_RECALL_ENABLED": "1",
        "MERIDIAN_MEM_INDEX": "1",
        "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"),
        "MERIDIAN_MEM_EMBED": "0",
        "MERIDIAN_MEM_CAPTURE_HOME": str(tmp_path / "capture-home"),
        "PYTHONIOENCODING": "utf-8",
    })
    env.update(extra)
    return env


def _ask(env: dict, prompt: str, cwd: Path, session_id: str | None = None) -> str:
    payload = {"prompt": prompt, "transcript_path": "", "cwd": str(cwd)}
    if session_id is not None:
        payload["session_id"] = session_id
    proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), env=env, cwd=str(cwd),
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"] if proc.stdout.strip() else ""


def _row(vault: Path) -> dict:
    logs = sorted((vault / ".claude-runs").glob("recall-*.jsonl"))
    return json.loads(logs[-1].read_text(encoding="utf-8").splitlines()[-1])


@pytest.fixture
def index(tmp_path, monkeypatch):
    sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))
    import meridian_index
    import vault_ops

    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.delenv("MERIDIAN_MEM_EPISODE_SLOTS", raising=False)

    def point(v: Path):
        monkeypatch.setenv(vault_ops._VAULT_ENV, str(v))
        return meridian_index

    return point


# ---- curated notes keep their place ----------------------------------------------------------------

def test_the_curated_note_wins_over_three_matching_episodes(vault, tmp_path, workdir):
    out = _ask(_env(vault, tmp_path), QUESTION, workdir)
    assert "6631" in out, out
    assert CURATED in _row(vault)["notes"]


def test_forty_more_episodes_leave_the_notes_gate_score_where_it_was(vault, tmp_path, workdir):
    for i in range(40):
        _session(vault, 100 + i, f"USER: checked the vellum relay port dashboards for squad {i}, the vellum relay "
                                 f"connections queue was idle.\nASSISTANT: nothing to do on relay {i}.",
                 age=3 + i % 20)
    out = _ask(_env(vault, tmp_path), QUESTION, workdir)
    assert "6631" in out, (out, _row(vault))
    assert _row(vault)["gate_idf"] >= 0.92


def test_episodes_that_only_mention_the_words_do_not_sink_the_notes_gate(tmp_path, workdir):
    # No Episode answers here; forty only name the relay in passing. They make the question's words common across
    # the index, and the note's gate, counted over notes, must not drop under the bar for it.
    v = _padded(tmp_path)
    _note(v, CURATED, CURATED_FACT)
    for i in range(40):
        _session(v, 200 + i, f"USER: the vellum relay port and the vellum relay connections were mentioned for squad "
                             f"{i}, no change.\nASSISTANT: fine, the sync moved to {i % 9 + 1} pm.", age=3 + i % 20)
    out = _ask(_env(v, tmp_path), QUESTION, workdir)
    row = _row(v)
    assert "6631" in out, (out, row)
    assert row["gate_idf"] >= 0.92


def test_an_episode_given_earlier_in_the_session_does_not_block_the_note(vault, tmp_path, workdir):
    # The first prompt is answered by the first Episode alone (its ticket); the note has nothing on it.
    env = _env(vault, tmp_path)
    first = _ask(env, "what was ticket VR-4 about in staging for the green rollout", workdir, "s-one")
    assert "VR-4" in first and "6631" not in first, first
    second = _ask(env, QUESTION, workdir, "s-one")
    assert "6631" in second, (second, _row(vault))


def test_an_episode_takes_the_slot_the_notes_leave(tmp_path, workdir):
    v = _padded(tmp_path)
    _note(v, "Knowledge/Quorra Store.md", "The quorra store expires entries after 75 minutes.")
    _session(v, 7, "USER: we grew the quorra store size to 640 MB for the batch import.\n"
                   "ASSISTANT: done, the quorra store now holds 640 MB.")
    out = _ask(_env(v, tmp_path), "quorra store expiry time and quorra store size", workdir)
    assert "75 minutes" in out and "640 MB" in out, out
    assert len([p for p in _row(v)["notes"] if p.startswith(EPISODES)]) == 1


def test_with_no_reserved_slots_an_episode_that_ranked_in_still_counts(tmp_path, workdir):
    # MERIDIAN_MEM_EPISODE_SLOTS counts reserved slots. At 0 none is held back, but an Episode that ranks among
    # the hits on its own score is a source like any other.
    v = _padded(tmp_path)
    _note(v, "Knowledge/Quorra Store.md", "The quorra store expires entries after 75 minutes.")
    _session(v, 7, "USER: we grew the quorra store size to 640 MB for the batch import.\n"
                   "ASSISTANT: done, the quorra store now holds 640 MB.")
    env = _env(v, tmp_path, MERIDIAN_MEM_EPISODE_SLOTS="0")
    out = _ask(env, "quorra store expiry time and quorra store size", workdir)
    assert "75 minutes" in out and "640 MB" in out, out


def test_a_curated_note_full_of_prompt_words_does_not_push_out_stronger_lines(tmp_path, workdir):
    # The padded note has every question word, one to a line: it ranks and gates well, yet none of its lines says
    # anything. Each reference note answers half the question.
    v = _padded(tmp_path)
    _note(v, "Reference/Brindle Retry.md", "The brindle retry limit is 9 attempts per batch.")
    _note(v, "Reference/Brindle Timeout.md", "The brindle timeout is 30 seconds per batch.")
    _note(v, "Knowledge/Brindle Chatter.md", "People mention brindle a lot.\n\nA retry was raised once.\n\n"
                                             "There is a limit somewhere.\n\nThe timeout got discussed.\n\n"
                                             "Seconds were mentioned.")
    out = _ask(_env(v, tmp_path), "brindle retry limit and brindle timeout in seconds", workdir)
    row = _row(v)
    assert "9 attempts" in out and "30 seconds" in out, (out, row)
    assert "Knowledge/Brindle Chatter.md" not in row["notes"], row


def test_when_only_the_notes_gate_clears_the_note_that_cleared_it_is_injected(tmp_path, workdir):
    # The answer sits in a reference note. Forty Episodes repeat its words, so the gate over the whole index fails
    # while the gate over notes clears on that note. A curated note that shares one common word may come along on
    # its line's merit, but never in place of the reference note.
    v = _padded(tmp_path)
    _note(v, "Reference/Saffro Digest.md", "The saffro rollout is staged in building 6 from Tuesday.")
    _note(v, "Knowledge/Weekly Log.md", "Weekly rollout remarks are kept here.")
    for i in range(40):
        _session(v, 500 + i, f"USER: the saffro rollout came up again at sync {i}.\nASSISTANT: noted.",
                 age=3 + i % 20)
    out = _ask(_env(v, tmp_path), "where is the saffro rollout", workdir)
    row = _row(v)
    assert "building 6" in out, (out, row)
    assert "Reference/Saffro Digest.md" in row["notes"], row


def test_episodes_do_not_move_a_small_vaults_notes_to_the_word_overlap_gate(tmp_path, workdir):
    # Three notes alone get the word-overlap gate. Thirty Episodes take the index over the IDF gate's size, and
    # the notes' gate must stay as strict as the index's: every question word is in every note.
    v = tmp_path / "vault"
    for name in ("North", "South", "West"):
        _note(v, f"Knowledge/{name} Worker.md", f"The {name.lower()} worker build state is checked at noon.")
    for i in range(30):
        _session(v, 400 + i, f"USER: worker build state for job {i} looked fine.\nASSISTANT: ok, noted.",
                 age=3 + i % 20)
    out = _ask(_env(v, tmp_path), "what is the worker build state", workdir)
    row = _row(v)
    assert out == "" and row.get("abstained"), (out, row)


# ---- with no Episodes, recall is what it was ---------------------------------------------------------

def test_with_no_episodes_a_lower_note_cannot_open_the_gate_the_top_note_failed(tmp_path, workdir):
    # The top note holds one fairly rare question word and scores under the bar. A lower curated note shares two
    # middling words and would clear on its own, but the gate asks of the top note only.
    v = _padded(tmp_path)
    _note(v, "Knowledge/Morrow.md", "morrow morrow: the morrow lathe stands in shed B.")
    _note(v, "Knowledge/Lathe Diary.md", "the morrow lathe was serviced twice this spring.")
    _note(v, "Projects/Dock Plan.md", "Dock plan: pellam and ruskin boxes ship first, ticket DOCK-41.")
    for i in range(5):
        _note(v, f"Knowledge/Shelf {i}.md",
              f"shelf {i} holds spare fittings for the east yard, the pellam spares among them, by size.")
        _note(v, f"Knowledge/Rack {i}.md",
              f"rack {i} keeps spare fittings for the west yard, the ruskin spares among them, by weight.")
    out = _ask(_env(v, tmp_path), "where is the morrow kept with the pellam and ruskin", workdir)
    row = _row(v)
    assert out == "" and row.get("abstained") and "DOCK-41" not in out, (out, row)


def test_with_no_episodes_recall_reads_no_note_below_its_window(tmp_path, workdir):
    # Six inbox notes fill the window and never reach a prompt. A curated note ranked seventh has a word no other
    # note has and would clear the gate, but recall never looked below the window.
    v = _padded(tmp_path)
    for i in range(6):
        _note(v, f"Sources/inbox/Tolvan Thread {i}.md", f"tolvan release checklist owner, tolvan release checklist "
                                                        f"owner, tolvan release checklist owner for thread {i}.")
    _note(v, "Projects/Tolvan.md", "Tolvan: the brisket sign-off is due on 9 April.")
    out = _ask(_env(v, tmp_path), "tolvan release checklist owner and the brisket", workdir)
    row = _row(v)
    assert out == "" and row.get("abstained"), (out, row)


def test_with_no_episodes_a_stronger_line_keeps_its_place_ahead_of_a_curated_one(tmp_path, workdir):
    # Three notes qualify and two go in. The curated note's line scores lowest, so with no Episodes it waits its
    # turn: lead lines go ahead of Episode lines, not ahead of other notes.
    v = _padded(tmp_path)
    _note(v, "Reference/Ostra Digest.md", "The ostra fan air rate is 55 cubic metres per hour.")
    _note(v, "Reference/Ostra Fan.md", "The ostra fan air rate drops to 20 cubic metres per hour at night.")
    _note(v, "Knowledge/Ostra Care.md", "The ostra fan air filter is changed on Mondays.")
    out = _ask(_env(v, tmp_path), "what is the ostra fan air rate", workdir)
    row = _row(v)
    assert "55 cubic" in out and "20 cubic" in out, (out, row)
    assert "Knowledge/Ostra Care.md" not in row["notes"], row


def test_with_no_episodes_a_tie_between_lines_goes_to_the_better_ranked_note(tmp_path, workdir):
    # Three notes hold one tying line each: a short reference note ranks first, a journal page second, a long
    # curated note third. A tie goes by source order, which must stay rank order when curated sources move to the front.
    v = _padded(tmp_path)
    _note(v, "Journal/Pivot log.md", "The pivot switch sits in cabinet four.\nThe fuse box was closed again after lunch.")
    _note(v, "Reference/Pivot sheet.md", "The pivot switch sits in cabinet five.")
    filler = "\n".join(f"Row {i}: wiring, airflow and power checks for aisle {i}." for i in range(60))
    _note(v, "Projects/Server Room.md", filler + "\nThe pivot switch sits in cabinet six.")
    out = _ask(_env(v, tmp_path), "where does the pivot switch sit", workdir)
    row = _row(v)
    assert "cabinet five" in out, (out, row)
    assert "Projects/Server Room.md" not in row["notes"], row


# ---- the index: notes' IDF and the notes Episodes ranked out ----------------------------------------

def test_the_index_counts_notes_idf_and_returns_the_notes_episodes_ranked_out(tmp_path, index):
    v = _padded(tmp_path)
    plain = "Knowledge/Edge Links.md"  # no question word in its title, so a title match cannot lift it
    _note(v, plain, CURATED_FACT)
    mi = index(v)
    alone: dict = {}
    mi.search(v, QUESTION, limit=6, semantic=False, stats=alone)
    for i in range(40):
        _session(v, 300 + i, f"USER: vellum relay accepts connections, vellum relay port, staging vellum relay, {i}.")
    crowded: dict = {}
    hits = mi.search(v, QUESTION, limit=6, semantic=False, stats=crowded, notes_below=6)
    assert crowded["note_N"] == alone["N"] == 33 and crowded["N"] == 73
    assert crowded["note_idf"] == alone["idf"]
    assert crowded["idf"]["vellum"] < alone["idf"]["vellum"]
    top = [h["path"] for h in hits[:6]]
    assert plain not in top and all(p.startswith(EPISODES) for p in top)
    assert plain in [h["path"] for h in hits[6:]]
    assert [h["path"] for h in mi.search(v, QUESTION, limit=6, semantic=False)] == top


def test_with_no_episodes_asking_for_notes_below_leaves_the_ranking_alone(tmp_path, index):
    # A current-intent question lifts fresh notes. With no Episode in the index, notes_below must not widen the
    # pool the freshness rerank sees, or a fresh note ranked 23rd jumps to the top.
    v = tmp_path / "vault"
    for i in range(22):
        _note(v, f"Knowledge/Old Tally {i}.md", f"tally total {i}: the tally total and the tally total.",
              day=f"2023-02-{i + 1:02d}")
    _note(v, "Projects/Fresh Tally.md", "Fresh: the books were closed, the tally was checked by the team, the "
                                        "returns were filed and the next audit is set for autumn.",
          day=date.today().isoformat())
    mi = index(v)
    question = "what is the tally total now"
    plain: dict = {}
    below: dict = {}
    mi.search(v, question, limit=6, semantic=False, stats=plain)
    mi.search(v, question, limit=6, semantic=False, stats=below, notes_below=6)
    assert below["pre_partition_ranking"] == plain["pre_partition_ranking"]
