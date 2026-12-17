"""Episodes compete on their own score, and a hit carries its matching passage.

In a trial, over 231 LoCoMo questions only 6 of 1,155 hits were episodes, because an episode's
score was multiplied by 0.8 and an age factor, and any newer note citing its session was moved above it.
Rules under test:
- no blanket demotion: an episode's score is its own (BM25, or BM25 + vectors fused), whatever its age;
- the only tie-break toward a consolidated note is when the note carries the same evidence (every query
  term the episode's passage matches) and scores within a tie band of it;
- the top N can hold episodes: MERIDIAN_MEM_EPISODE_SLOTS reserves the last slots for the best matching
  episodes when the ranking left them out;
- each hit carries `passage`: its best chunk (or two), not the whole document.
"""
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))


@pytest.fixture()
def ci(tmp_path, monkeypatch):
    import meridian_index as m
    import vault_ops as vo
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vo._VAULT_ENV, str(v))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.delenv("MERIDIAN_MEM_EPISODE_SLOTS", raising=False)
    return m, v


def note(v, rel, body, day="2026-11-20", extra=""):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: concept\ndate: {day}\n{extra}---\n\n{body}\n", encoding="utf-8")
    return p


def episode(v, day, sid, body):
    p = v / "Episodes" / f"{day}-{sid[:8]}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: {day}\nsession: "{sid}"\n---\n\n## Session {day}\n\n{body}\n',
                 encoding="utf-8")
    return p


def paths(hits):
    return [h["path"] for h in hits]


# ---- no blanket demotion ------------------------------------------------------------------------

def test_an_old_episode_is_not_demoted_by_its_age(ci):
    m, v = ci
    # The episode holds every word asked; the note lacks one. The episode is two years older than the
    # newest episode. Before: x0.8 x0.5 (age floor) put the note first.
    episode(v, "2024-11-01", "aaaaaaaa-1", "Caroline: the pottery class with Ziggy fired the kiln on Tuesday")
    episode(v, "2026-11-25", "bbbbbbbb-2", "Melanie: we went camping by the lake")
    note(v, "Knowledge/Class notes.md", "Caroline: the pottery class with Ziggy was on Tuesday")
    for i in range(6):
        note(v, f"Knowledge/F{i}.md", f"filler note {i} about the weekend")
    assert paths(m.search(v, "pottery Ziggy kiln", limit=3))[0] == "Episodes/2024-11-01-aaaaaaaa.md"


def test_episode_weight_defaults_to_one(ci):
    m, _ = ci
    assert m.EPISODE_WEIGHT == 1.0


def test_episode_slots_default_to_the_measured_three(ci):
    m, _ = ci
    assert m.EPISODE_SLOTS == 3 and m.episode_slots() == 3


# ---- the tie-break toward a note: only on the same evidence -------------------------------------

def test_a_note_with_the_same_evidence_wins_the_tie(ci):
    m, v = ci
    text = "The gateway port for the staging cluster is 8443."
    note(v, "Knowledge/Gateway.md", text, day="2026-11-01")
    episode(v, "2026-11-25", "cccccccc-3", "USER: " + text)
    assert paths(m.search(v, "gateway port staging cluster", limit=5)) == [
        "Knowledge/Gateway.md", "Episodes/2026-11-25-cccccccc.md"]


def test_a_citing_note_without_the_evidence_does_not_jump_the_episode(ci):
    m, v = ci
    # Before: any newer note that cites the session was moved above its episode, whatever it said.
    episode(v, "2026-11-20", "dddddddd-4", "Caroline: the adoption agency interview is on 12 June, agency Brightpath")
    note(v, "Knowledge/Sessions/Summary.md", "Talked about adoption plans (source: session dddddddd).",
         day="2026-11-21")
    hits = paths(m.search(v, "adoption agency Brightpath interview", limit=5))
    assert hits[0] == "Episodes/2026-11-20-dddddddd.md"


def test_evidence_tiebreak_property(ci):
    # Over random rankings: after the tie-break, no note sits below an episode it ties with on the same
    # evidence, and nothing else moves relative to the input order.
    m, _ = ci
    rnd = random.Random(7)
    terms = ["a", "b", "c", "d"]
    for _ in range(300):
        hits = []
        for i in range(rnd.randint(2, 8)):
            kind = rnd.choice(["note", "episode"])
            hits.append({"path": f"{kind}{i}.md", "kind": kind})
        scores = {h["path"]: rnd.uniform(0.5, 1.0) for h in hits}
        hits.sort(key=lambda h: scores[h["path"]], reverse=True)
        matched = {h["path"]: set(rnd.sample(terms, rnd.randint(1, 4))) for h in hits}
        out = m.evidence_tiebreak(hits, scores, matched)
        assert sorted(paths(out)) == sorted(paths(hits))
        for i, e in enumerate(out):
            if e["kind"] != "episode":
                continue
            for n in out[i + 1:]:
                if n["kind"] == "note" and matched[n["path"]] >= matched[e["path"]]:
                    assert scores[n["path"]] < m.TIE_BAND * scores[e["path"]], (paths(out), scores, matched)


# ---- episode slots ----------------------------------------------------------------------------------

def _crowded(v):
    for i in range(7):
        note(v, f"Knowledge/N{i}.md", f"kayak kayak kayak river trip number {i}")
    episode(v, "2026-11-20", "eeeeeeee-5", "Melanie: " + "filler talk about the weekend " * 30 + " one kayak")


def test_without_slots_a_weak_episode_can_fall_out(ci, monkeypatch):
    m, v = ci
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_SLOTS", "0")
    _crowded(v)
    assert all(h["kind"] == "note" for h in m.search(v, "kayak", limit=5))


def test_a_reserved_slot_keeps_the_best_episode_in_the_top_n(ci, monkeypatch):
    m, v = ci
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_SLOTS", "1")
    # The slot mechanism alone: this episode's one passing "kayak" is below the score floor
    # (tests/test_meridian_episode_slots_floor.py), so the floor is off here.
    monkeypatch.setenv("MERIDIAN_MEM_SLOT_FLOOR", "0")
    _crowded(v)
    hits = m.search(v, "kayak", limit=5)
    assert len(hits) == 5
    assert hits[-1]["path"] == "Episodes/2026-11-20-eeeeeeee.md"
    assert [h["kind"] for h in hits[:4]] == ["note"] * 4


def test_slots_never_fill_a_tiny_limit(ci, monkeypatch):
    m, v = ci
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_SLOTS", "1")
    _crowded(v)
    assert m.search(v, "kayak", limit=1)[0]["kind"] == "note"


def test_slots_only_take_an_episode_that_matched(ci, monkeypatch):
    m, v = ci
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_SLOTS", "2")
    for i in range(6):
        note(v, f"Knowledge/N{i}.md", f"kayak river trip number {i}")
    episode(v, "2026-11-20", "ffffffff-6", "Melanie: nothing about boats at all")
    assert all(h["kind"] == "note" for h in m.search(v, "kayak", limit=5))


# ---- the passage --------------------------------------------------------------------------------

def test_an_episode_hit_carries_its_matching_passage_not_the_whole_session(ci):
    m, v = ci
    turns = [f"Melanie: filler turn {i} about nothing much at all, really nothing" for i in range(300)]
    turns[217] = "Caroline: my grandmother gave me the turquoise necklace from Sweden"
    episode(v, "2026-11-20", "gggggggg-7", "\n".join(turns))
    hit = m.search(v, "turquoise necklace grandmother", limit=3)[0]
    assert hit["kind"] == "episode"
    assert "turquoise necklace from Sweden" in hit["passage"]
    assert len(hit["passage"]) <= 2 * m.CHUNK_CHARS + 10
    assert "filler turn 0 " not in hit["passage"]


def test_a_passage_can_join_two_matching_chunks_in_document_order(ci):
    m, v = ci
    turns = [f"Melanie: filler turn {i} about nothing much at all, really nothing" for i in range(200)]
    turns[20] = "Caroline: the violin recital is in the spring"
    turns[180] = "Caroline: the violin recital moved to Saturday"
    episode(v, "2026-11-20", "hhhhhhhh-8", "\n".join(turns))
    p = m.search(v, "violin recital", limit=1)[0]["passage"]
    assert p.index("in the spring") < p.index("moved to Saturday")


def test_a_note_hit_carries_a_passage_too(ci):
    m, v = ci
    note(v, "People/Caroline.md", "# Caroline\n\n" + "\n\n".join(f"Paragraph {i} about her week." for i in range(80))
         + "\n\nShe adopted a beagle named Oscar in August.")
    hit = m.search(v, "beagle Oscar", limit=1)[0]
    assert "beagle named Oscar" in hit["passage"]


def test_search_through_vault_ops_returns_the_passage(ci, monkeypatch):
    m, v = ci
    import vault_ops as vo
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    episode(v, "2026-11-20", "iiiiiiii-9", "Caroline: the walrus codename came from the whiteboard")
    hit = vo.search("walrus codename", limit=3)[0]
    assert "walrus codename came from the whiteboard" in hit["passage"]


# ---- property: no demotion by kind or age -----------------------------------------------------------

@pytest.mark.parametrize("seed", range(10))
def test_an_old_episode_holding_more_of_the_evidence_leads(tmp_path, monkeypatch, seed):
    # The same body as a note and as an old episode, the note missing a word the query asks for: the
    # episode, holding more of the evidence, is ranked first whatever its age.
    import meridian_index as m
    rnd = random.Random(seed)
    v = tmp_path / f"v{seed}"
    v.mkdir()
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / f"i{seed}"))
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.setenv("MERIDIAN_MEM_EPISODE_SLOTS", "0")
    words = "apple river stone cloud ember lantern maple quartz falcon harbor".split()
    body = " ".join(rnd.choice(words) for _ in range(20))
    age = rnd.randint(400, 1500)
    episode(v, (date(2026, 11, 25) - timedelta(days=age)).isoformat(), f"{seed:08x}-old", f"USER: {body} zyxq wvut")
    episode(v, "2026-11-25", f"{seed + 100:08x}-new", "USER: unrelated chatter about lunch")
    note(v, "Knowledge/Same.md", f"USER: {body} zyxq")
    for i in range(6):
        note(v, f"Knowledge/F{i}.md", f"filler note {i} about the weekend")
    q = f"{rnd.choice(body.split())} zyxq wvut"
    assert paths(m.search(v, q, limit=3))[0].startswith("Episodes/")
