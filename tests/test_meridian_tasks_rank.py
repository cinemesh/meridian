"""Tasks/ notes must not crowd recall results (in a trial, 49% of the top-5 slots were task stubs).

A recall question ("what did Gina say about ...") lets at most one Tasks/ note keep a place, and only
in the first two (the cap); every other Tasks/ note goes after every other match; a
question about tasks
("open tasks for Gina", "Gina's to-dos") ranks them exactly as before. Archived inbox sessions under
Knowledge/Sessions/ are ordinary notes and are found by their detail.
"""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))


@pytest.fixture()
def vault_ops():
    import vault_ops as vo
    return vo


@pytest.fixture()
def vault(tmp_path, monkeypatch, vault_ops):
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vault_ops._VAULT_ENV, str(v))
    return v


def _write(vault, rel, fm, body):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\n{fm}\n---\n\n## For future agent\n\n{body}\n", encoding="utf-8")


def _pilot_vault(vault):
    # Shape of a trial vault: two long People notes, one project note, short task stubs
    # whose titles carry both names, and the archived capture session that kept the detail.
    filler = "Talked about the studio, the store, dance classes and plans for the summer. " * 40
    _write(vault, "People/Gina.md", "type: person\ndate: 2023-06-20",
           "Gina runs an online clothing store. " + filler)
    _write(vault, "People/Jon.md", "type: person\ndate: 2023-06-20",
           "Jon is opening a dance studio. " + filler)
    _write(vault, "Projects/Jon's dance studio.md", "type: project\ndate: 2023-06-20",
           "2023-04-25 Jon had low confidence about the business; Gina advised remembering why he "
           "started and leaning on support. " + filler)
    for title in ("Gina send Jon fashion styling video", "Gina attend May 2023 dance event",
                  "Gina run studio social media", "Jon and Gina business plan review"):
        _write(vault, f"Tasks/Agent/{title}.md",
               "type: task\nowner: agent\nstatus: open\ndate: 2023-06-20", f"{title}. Gina, Jon.")
    _write(vault, "Knowledge/Sessions/2023-04-25 - Session conv30s7.md",
           "type: session\ndate: 2023-04-25\ntags: [session, auto-capture]",
           "- **[[Gina]]**: stays confident in her business by reminding herself of her successes "
           "and progress, leaning on her support system and focusing on why she started. (stated)\n"
           "  answers: How does Gina stay confident in her business?\n"
           "  atoms: successes and progress | support system")


RECALL = "How does Gina stay confident in her business with Jon?"


def _tasks_in(hits, n):
    paths = [h if isinstance(h, str) else h["path"] for h in hits[:n]]
    return [p for p in paths if p.startswith("Tasks/")]


def test_fixture_discriminates_tasks_crowd_without_the_fade(vault, vault_ops, monkeypatch):
    # With the old ranking the task stubs take top-5 slots: the test below means something.
    _pilot_vault(vault)
    monkeypatch.setattr(vault_ops, "_SEARCH_TASKS_LAST", False, raising=False)
    hits = vault_ops.search(RECALL, limit=5, semantic=False)
    assert len(_tasks_in(hits, 5)) >= 2, hits


def test_recall_query_keeps_at_most_one_task_in_the_top(vault, vault_ops):
    _pilot_vault(vault)
    paths = [h["path"] for h in vault_ops.search(RECALL, limit=5, semantic=False)]
    # The cap: the best stub keeps its place in the first two; the three other stubs that out-score the
    # notes all go behind them, out of the top 5.
    assert paths == ["Knowledge/Sessions/2023-04-25 - Session conv30s7.md",
                     "Tasks/Agent/Jon and Gina business plan review.md",
                     "Projects/Jon's dance studio.md", "People/Jon.md", "People/Gina.md"], paths


def test_a_title_matching_stub_keeps_its_first_place_under_the_cap(vault, vault_ops):
    # Scratch-vault trial: a stub titled with three of the query's words outranked
    # the archived session at a 0.25 weight, and strict Tasks-last put it last. The cap
    # lets one stub keep a top-2 place: the accepted cost, measured as a net gain on real prompts.
    _write(vault, "People/Melanie.md", "type: person\ndate: 2023-07-20", "Melanie: kids, pottery, beach trip July.")
    _write(vault, "Tasks/Agent/Melanie beach trip with kids.md", "type: task\nstatus: open",
           "Melanie beach trip with kids.")
    _write(vault, "Knowledge/Sessions/2023-07-20 - Session trial000.md", "type: session\ndate: 2023-07-20",
           "- **[[Melanie]]**: went to the beach with her kids, which she does only once or twice a year.")
    paths = [h["path"] for h in vault_ops.search("How often does Melanie go to the beach with her kids?",
                                                 limit=3, semantic=False)]
    assert paths == ["Tasks/Agent/Melanie beach trip with kids.md", "People/Melanie.md",
                     "Knowledge/Sessions/2023-07-20 - Session trial000.md"], paths


def test_tasks_still_found_when_nothing_else_matches(vault, vault_ops):
    # Last, not excluded: a task still fills a slot no other note claims.
    _pilot_vault(vault)
    hits = vault_ops.search("fashion styling video", limit=5, semantic=False)
    assert hits and hits[0]["path"] == "Tasks/Agent/Gina send Jon fashion styling video.md", hits


@pytest.mark.parametrize("q", ["open tasks for Gina and Jon", "Gina's to-dos", "what todo items does Gina have",
                               "Gina task list", "overdue items for Gina"])
def test_task_queries_rank_tasks_as_before(vault, vault_ops, monkeypatch, q):
    _pilot_vault(vault)
    now = [h["path"] for h in vault_ops.search(q, limit=5, semantic=False)]
    monkeypatch.setattr(vault_ops, "_SEARCH_TASKS_LAST", False, raising=False)
    before = [h["path"] for h in vault_ops.search(q, limit=5, semantic=False)]
    assert now == before
    assert _tasks_in(now, 5), now


def test_task_intent_words(vault_ops):
    for q in ("open tasks", "my to-dos", "todo list", "a task for Jon", "what is overdue"):
        assert vault_ops._task_intent(q), q
    for q in ("What does Jon plan to do at the grand opening?", "How does Gina stay confident?",
              "what did we decide about the store"):
        assert not vault_ops._task_intent(q), q


# --- Tasks-last only reorders; it never turns a silence into an injection.

_COMMON = "alpha beta gamma delta epsilon theta iota kappa lambda omega"


def _gate_vault(vault):
    """A task stub whose title is the whole prompt wins on score but matches only terms nearly every
    note holds (gate IDF well under 0.92). Behind it sits a long log note holding one vault-unique
    word (gate IDF 1.0). Without Tasks-last the stub is #1 and the hook abstains; with it, the log
    note moves to the front and would clear the gate on its own."""
    for i in range(29):
        _write(vault, f"Knowledge/Filler {i}.md", "type: concept", _COMMON + " notes about things.")
    for i in range(10):
        _write(vault, f"Knowledge/Plain {i}.md", "type: concept", "unrelated text about other matters.")
    _write(vault, f"Tasks/Agent/{_COMMON} review.md", "type: task\nstatus: open", _COMMON)
    _write(vault, "Dev Logs/Zebra.md", "type: log", "zebra is mentioned here once. " + "padding words " * 1500)
    return _COMMON + " zebra"


def _two_stub_vault(vault):
    """Two task stubs that out-score the one note holding the word, so the cap has one to move."""
    for i in range(20):
        _write(vault, f"Knowledge/Filler {i}.md", "type: concept", f"notes about things {i}.")
    _write(vault, "Tasks/Agent/Quokka review.md", "type: task\nstatus: open", "quokka quokka review")
    _write(vault, "Tasks/Agent/Quokka review notes.md", "type: task\nstatus: open", "quokka review notes")
    _write(vault, "Knowledge/Quokka trip.md", "type: concept", "the quokka came up once. " + "padding words " * 200)
    return "quokka review"


def _the_cap_was_applied(hits, stats):
    pre = stats["pre_partition_ranking"]
    paths = [h["path"] for h in hits]
    assert [p.startswith("Tasks/") for p in pre[:3]] == [True, True, False], pre  # both stubs ahead
    assert stats["pre_partition_top"] == pre[0]
    assert paths == [pre[0], "Knowledge/Quokka trip.md", pre[1]], paths  # the second stub goes last


def test_search_records_the_pre_partition_ranking(vault, vault_ops):
    q = _two_stub_vault(vault)
    stats = {}
    _the_cap_was_applied(vault_ops.search(q, limit=4, semantic=False, stats=stats), stats)


def test_a_stub_kept_by_the_cap_is_the_gate_note_too(vault, vault_ops):
    q = _gate_vault(vault)
    stats = {}
    hits = vault_ops.search(q, limit=4, semantic=False, stats=stats)
    assert hits[0]["path"].startswith("Tasks/") and stats["pre_partition_top"] == hits[0]["path"]


def test_task_query_pre_partition_top_equals_final_top(vault, vault_ops):
    _pilot_vault(vault)
    stats = {}
    hits = vault_ops.search("open tasks for Gina and Jon", limit=5, semantic=False, stats=stats)
    assert stats["pre_partition_top"] == hits[0]["path"]


def _hook(vault, prompt, tasks_last):
    import os
    import subprocess
    env = dict(os.environ, MERIDIAN_MEM_VAULT_PATH=str(vault), MERIDIAN_MEM_RECALL_ENABLED="1",
               MERIDIAN_MEM_SEARCH_TASKS_LAST="1" if tasks_last else "0")
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt}), env=env, capture_output=True, text=True,
                       encoding="utf-8")
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def test_tasks_last_never_turns_a_silence_into_an_injection(vault):
    q = _gate_vault(vault)
    assert _hook(vault, q, tasks_last=False) == "", "fixture: home abstains (weak top hit)"
    assert _hook(vault, q, tasks_last=True) == "", "Tasks-last must not inject where home was silent"


# --- The gate order is the one from before Tasks-last.

def _faded_top_vault(vault):
    """No Tasks/ notes at all. A superseded note holds two vault-unique words, and weak notes share only the
    common ones. It fades, but the only note that has the words still comes first."""
    for i in range(40):
        extra = " planning roster" if i % 2 == 0 else ""
        _write(vault, f"Knowledge/Filler {i:02d}.md", "type: concept", "notes about things." + extra)
    _write(vault, "Knowledge/Old zorblax.md", "type: concept\nsuperseded_by: [[New thing]]",
           "zorblax quintessor design. " + "padding words " * 40)
    return "zorblax quintessor planning roster"


def test_the_gate_reads_the_order_of_the_hits(vault, vault_ops):
    q = _faded_top_vault(vault)
    stats = {}
    hits = vault_ops.search(q, limit=4, semantic=False, stats=stats)
    assert hits[0]["path"] == "Knowledge/Old zorblax.md"
    assert stats["pre_partition_ranking"] == [h["path"] for h in hits]
    assert stats["pre_partition_top"] == hits[0]["path"]


def test_no_tasks_notes_means_no_new_injection(vault):
    q = _faded_top_vault(vault)
    assert _hook(vault, q, tasks_last=False) == "", "fixture: home/archive abstain"
    assert _hook(vault, q, tasks_last=True) == "", "recall must not inject where there is no Tasks/ note to move"


# --- The gate reads the same hits the Tasks-last-off search gives the hook (scored[:limit]).

def _current_intent_vault(vault):
    """No Tasks/ notes. Seven old, non-superseded project notes fill the lexical top 6+; a fresh
    note holding two vault-unique words is long. A gate that looked at more hits than the hook is given could
    pass on a note the hook never sees."""
    def note(fm, body):
        return "---\n" + "\n".join(f"{k}: {v}" for k, v in fm.items()) + "\n---\n\n" + body + "\n"
    for i in range(40):
        extra = " planning roster" if i % 2 == 0 else ""
        p = vault / "Knowledge" / f"Filler {i:02d}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(note({"type": "concept", "date": "2026-11-01"}, "notes about things." + extra),
                     encoding="utf-8")
    for i in range(7):
        p = vault / "Projects" / f"Planning roster {i}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(note({"type": "tool", "status": "active", "date": "2024-01-01"},
                          "planning roster notes. " * 3), encoding="utf-8")
    p = vault / "Knowledge" / "Design notes.md"
    p.write_text(note({"type": "log", "date": "2026-11-20"},
                      "zorblax quintessor design. " + "padding words " * 400), encoding="utf-8")
    return "zorblax quintessor planning roster now"


def test_current_intent_no_tasks_notes_means_no_new_injection(vault):
    q = _current_intent_vault(vault)
    assert _hook(vault, q, tasks_last=False) == "", "fixture: home/archive abstain"
    assert _hook(vault, q, tasks_last=True) == "", "the gate must read the hits the hook gets"


# --- The same invariants on the local index, which is what runs live (MERIDIAN_MEM_INDEX=1 in settings).
# The fixtures above were built for the old scan and pin it (tests/conftest.py clears MERIDIAN_MEM_INDEX); on the index
# some of them rank differently (FTS5 BM25), so the index gets its own checks of the two promises.

@pytest.fixture()
def index_on(monkeypatch, tmp_path):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))


def test_index_search_records_the_pre_partition_ranking(vault, vault_ops, index_on):
    q = _two_stub_vault(vault)
    stats = {}
    _the_cap_was_applied(vault_ops.search(q, limit=4, semantic=False, stats=stats), stats)


# --- the cap itself, on every task / non-task pattern up to length 8.

def _cap_by_definition(flags):
    """The cap by its definition: keep the first task note when it is among the first 2; then the
    kept notes in order, then the other task notes in order."""
    first = next((k for k, t in enumerate(flags) if t), None)
    kept = [k for k, t in enumerate(flags) if not t or (k == first and first < 2)]
    return kept + [k for k in range(len(flags)) if k not in kept]


def test_the_cap_on_every_pattern(vault_ops):
    import itertools

    for n in range(9):
        for flags in itertools.product((False, True), repeat=n):
            hits = [{"path": f"{'Tasks/Agent' if t else 'Knowledge'}/n{k}.md"} for k, t in enumerate(flags)]
            given = [dict(h) for h in hits]
            out = vault_ops._tasks_last(hits)
            assert out == [hits[k] for k in _cap_by_definition(flags)], flags
            assert vault_ops._tasks_last(out) == out and hits == given  # idempotent, input untouched


def test_log_weight_default(vault_ops):
    assert vault_ops._SEARCH_LOG_WEIGHT == 1.0


@pytest.mark.parametrize("fixture", [_gate_vault, _faded_top_vault, _current_intent_vault])
def test_index_tasks_last_never_changes_what_recall_injects(vault, index_on, fixture):
    q = fixture(vault)
    assert _hook(vault, q, tasks_last=True) == _hook(vault, q, tasks_last=False)
