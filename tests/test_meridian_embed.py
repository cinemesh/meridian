"""Local embeddings in the local index - bge-small-en-v1.5 through fastembed (ONNX), search only.

The unit tests use a stand-in embedder (a tiny synonym table), so they need neither fastembed nor the
model. The last test runs the real model and is skipped when fastembed or the model is not installed.
"""
import math
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))

np = pytest.importorskip("numpy")

SYN = {"automobile": "car", "vehicle": "car", "car": "car", "physician": "doctor", "doctor": "doctor",
       "medic": "doctor", "lake": "water", "ocean": "water"}
AXES = ["car", "doctor", "water"]


class FakeEmbedder:
    """Bag of concepts: each known word adds to its concept's axis; other words count for nothing."""
    calls = 0

    def embed(self, texts, batch_size=64):
        FakeEmbedder.calls += 1
        for t in texts:
            v = [0.0] * len(AXES)
            for w in t.lower().replace(".", " ").split():
                c = SYN.get(w)
                if c:
                    v[AXES.index(c)] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            yield np.array([x / n for x in v], dtype=np.float32)


class Boom:
    def embed(self, texts, batch_size=64):
        raise AssertionError("the embedder must not be called")


@pytest.fixture()
def mods(tmp_path, monkeypatch):
    import meridian_embed as ce
    import meridian_index as ci
    import vault_ops as vo
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vo._VAULT_ENV, str(v))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    monkeypatch.delenv("MERIDIAN_MEM_EMBED", raising=False)
    monkeypatch.setattr(ce, "get_embedder", lambda: FakeEmbedder())
    ce._MATRIX_CACHE.clear()
    return ce, ci, vo, v


def note(v, rel, body, day="2026-11-20"):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: concept\ndate: {day}\n---\n\n{body}\n", encoding="utf-8")
    return p


def episode(v, day, sid, body):
    p = v / "Episodes" / f"{day}-{sid[:8]}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: {day}\nsession: "{sid}"\n---\n\n{body}\n', encoding="utf-8")
    return p


def paths(hits):
    return [h["path"] for h in hits]


def test_vectors_find_a_paraphrase_the_words_miss(mods):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Garage.md", "The car needs new tyres before winter.")
    note(v, "Knowledge/Clinic.md", "The doctor moved the appointment.")
    assert vo.search("automobile tyres", limit=3, semantic=False)[0]["path"] == "Knowledge/Garage.md"  # shared word
    assert vo.search("automobile", limit=3, semantic=False) == []  # no shared word: lexical finds nothing
    assert paths(vo.search("automobile", limit=1)) == ["Knowledge/Garage.md"]
    assert paths(vo.search("physician", limit=1)) == ["Knowledge/Clinic.md"]


def test_recall_never_calls_the_embedder(mods, monkeypatch):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Garage.md", "The car needs new tyres.")
    monkeypatch.setattr(ce, "get_embedder", lambda: Boom())
    stats = {}
    hits = vo.search("car tyres", limit=3, semantic=False, stats=stats, episodes=False)
    assert paths(hits) == ["Knowledge/Garage.md"]


def test_embed_off_means_lexical_only(mods, monkeypatch):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Garage.md", "The car needs new tyres.")
    monkeypatch.setenv("MERIDIAN_MEM_EMBED", "0")
    monkeypatch.setattr(ce, "get_embedder", lambda: Boom())
    assert vo.search("automobile", limit=3) == []


def test_no_fastembed_falls_back_to_lexical(mods, monkeypatch):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Garage.md", "The car needs new tyres.")
    monkeypatch.setattr(ce, "get_embedder", lambda: None)  # what it returns when fastembed is missing
    assert vo.search("automobile", limit=3) == []
    assert paths(vo.search("car", limit=3)) == ["Knowledge/Garage.md"]


def test_vectors_follow_edits(mods):
    ce, ci, vo, v = mods
    p = note(v, "Knowledge/Moving.md", "The car is parked outside.")
    assert paths(vo.search("automobile", limit=1)) == ["Knowledge/Moving.md"]
    p.write_text("---\ntype: concept\n---\n\nThe lake is cold.\n", encoding="utf-8")
    os.utime(p, None)
    assert vo.search("automobile", limit=1) == []  # the old vector is gone (no similarity left)
    assert paths(vo.search("ocean", limit=1)) == ["Knowledge/Moving.md"]


def test_only_new_chunks_are_embedded(mods):
    ce, ci, vo, v = mods
    for i in range(5):
        note(v, f"Knowledge/N{i}.md", f"The car number {i}.")
    vo.search("automobile", limit=1)
    n1 = ce.vector_count(v)
    FakeEmbedder.calls = 0
    vo.search("automobile", limit=1)
    assert FakeEmbedder.calls == 1  # the query only, no chunk re-embedded
    assert ce.vector_count(v) == n1 == ci.doc_count(v)


def test_notes_rank_above_episodes_on_an_equal_meaning_match(mods):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Garage.md", "The car is red.", day="2026-11-01")
    episode(v, "2026-11-25", "aaaaaaaa-1", "USER: The car is red.")
    assert paths(vo.search("automobile", limit=2)) == ["Knowledge/Garage.md", "Episodes/2026-11-25-aaaaaaaa.md"]


def test_a_model_change_rebuilds_the_vectors(mods, monkeypatch):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Garage.md", "The car is red.")
    vo.search("automobile", limit=1)
    monkeypatch.setattr(ce, "MODEL_NAME", "other/model")
    FakeEmbedder.calls = 0
    vo.search("automobile", limit=1)
    assert FakeEmbedder.calls == 2  # the chunks again, then the query


def test_default_model_dir_is_local_appdata(monkeypatch, tmp_path):
    import meridian_embed as ce
    monkeypatch.delenv("MERIDIAN_MEM_MODEL_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "lad"))
    assert ce.model_dir() == tmp_path / "lad" / "meridian-memory" / "models"


def _real_model_ready():
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False
    import meridian_embed as ce
    return any(ce.model_dir().glob("models--*bge-small-en-v1.5*"))


@pytest.mark.skipif(not _real_model_ready(), reason="fastembed or the bge-small model is not installed")
def test_real_model_matches_a_paraphrase(tmp_path, monkeypatch):
    import meridian_embed as ce
    import vault_ops as vo
    v = tmp_path / "vault"
    v.mkdir()
    monkeypatch.setenv(vo._VAULT_ENV, str(v))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    monkeypatch.delenv("MERIDIAN_MEM_EMBED", raising=False)
    ce._MATRIX_CACHE.clear()
    note(v, "Knowledge/Pottery.md", "Melanie signed up for a ceramics class at the community centre.")
    note(v, "Knowledge/Running.md", "Caroline ran a charity race for mental health.")
    note(v, "Knowledge/Garden.md", "The tomatoes in the garden need watering every day.")
    hits = vo.search("which clay workshop did she join", limit=1)
    assert paths(hits) == ["Knowledge/Pottery.md"]
    assert len(next(iter(ce.get_embedder().embed(["x"])))) == 384


def test_a_hit_found_by_meaning_carries_the_chunk_that_matched(mods):
    # The passage is the best cosine chunk, not the document's first chunk.
    ce, ci, vo, v = mods
    turns = [f"Melanie: filler turn {i} about nothing much at all, really nothing" for i in range(120)]
    turns[100] = "Caroline: the physician said rest"
    episode(v, "2026-11-20", "bbbbbbbb-2", "\n".join(turns))
    hit = vo.search("doctor", limit=1)[0]
    assert hit["kind"] == "episode"
    assert "the physician said rest" in hit["passage"]
    assert "filler turn 0 " not in hit["passage"]


# --- the note weights must not swamp similarity ---------------------------------------------
# The weights (entity, journal, raw, date) were made for BM25, whose scores spread
# widely. Cosine scores sit in a narrow band, so a weight multiplied onto them decided the ranking
# alone: every query ranked the entity notes first on the vector side. The vector side now ranks on
# the cosine and a weak power of the weight (below); the full weight breaks equal keys.


def typed(v, rel, kind, body, day="2026-11-20"):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: {kind}\ndate: {day}\n---\n\n{body}\n", encoding="utf-8")
    return p


def test_a_closer_journal_page_outranks_a_weaker_entity_match(mods, monkeypatch):
    ce, ci, vo, v = mods
    monkeypatch.setattr(vo, "_SEARCH_ENTITY_BOOST", 1.5)
    monkeypatch.setattr(vo, "_SEARCH_LOG_WEIGHT", 0.5)
    # Cosine to "automobile": the journal page 1.0, the entity note 0.71. With weights as far apart as
    # 1.5 and 0.5 the entity note would win on the product, 1.06 against 0.5.
    typed(v, "Entities/Fleet.md", "entity", "The car and the doctor.")
    typed(v, "Logs/Drive.md", "log", "The car.")
    assert paths(vo.search("automobile", limit=2)) == ["Logs/Drive.md", "Entities/Fleet.md"]


def test_a_date_named_in_the_query_does_not_beat_a_closer_match(mods):
    ce, ci, vo, v = mods
    note(v, "Knowledge/Close.md", "The car.", day="2026-10-01")
    note(v, "Knowledge/Dated.md", "The car and the doctor.", day="2026-11-20")
    assert paths(vo.search("automobile 2026-11-20", limit=2))[0] == "Knowledge/Close.md"


def test_the_vector_side_ranks_on_cosine_and_breaks_ties_by_weight(mods):
    ce, ci, vo, v = mods
    typed(v, "Logs/Low.md", "log", "The car and the doctor.")
    typed(v, "Entities/High.md", "entity", "The car and the doctor.")
    typed(v, "Knowledge/Best.md", "concept", "The car.")
    con = ci._connect(v)
    try:
        ci.refresh(v, con)
        docs = {r[0]: {"path": r[0], "kind": r[1], "date": r[2], "weight": r[3]}
                for r in con.execute("SELECT path, kind, day, weight FROM docs")}
        scores = {}
        ranked = ce.fuse(con, v, "automobile", [], docs, "", set(), scores_out=scores)
    finally:
        con.close()
    assert ranked == ["Knowledge/Best.md", "Entities/High.md", "Logs/Low.md"]


# --- the vector side ranks on cosine x weight**A, A = 0.25 ------------------------------
# In a sweep over one LoCoMo conversation, A = 0 lost the evidence for about 5 questions; A = 1 lets a weight
# decide the ranking alone; A = 0.25 keeps most of the gain and the evidence.


def _vector_order(mods, monkeypatch, a):
    ce, ci, vo, v = mods
    monkeypatch.setattr(ce, "VECTOR_WEIGHT_EXPONENT", a)
    con = ci._connect(v)
    try:
        ci.refresh(v, con)
        docs = {r[0]: {"path": r[0], "kind": r[1], "date": r[2], "weight": r[3]}
                for r in con.execute("SELECT path, kind, day, weight FROM docs")}
        return ce.fuse(con, v, "automobile", [], docs, "", set())
    finally:
        con.close()


def test_the_weight_exponent_is_a_quarter():
    import meridian_embed as ce
    assert ce.VECTOR_WEIGHT_EXPONENT == 0.25


def test_the_exponent_sets_how_far_a_weight_moves_a_cosine(mods, monkeypatch):
    ce, ci, vo, v = mods
    monkeypatch.setattr(vo, "_SEARCH_ENTITY_BOOST", 1.5)
    monkeypatch.setattr(vo, "_SEARCH_LOG_WEIGHT", 0.75)
    # Cosine to "automobile" x weight: Log 1.0 x 0.75, Concept 0.970 x 1.0, Entity 0.707 x 1.5.
    # Key cosine x weight**a: a=0 1.0 / 0.970 / 0.707, a=0.25 0.931 / 0.970 / 0.783,
    # a=1 0.75 / 0.970 / 1.06.
    typed(v, "Logs/Log.md", "log", "The car.")
    typed(v, "Knowledge/Concept.md", "concept", "The car car car car doctor.")
    typed(v, "Entities/Entity.md", "entity", "The car and the doctor.")
    assert _vector_order(mods, monkeypatch, 0.0) == [
        "Logs/Log.md", "Knowledge/Concept.md", "Entities/Entity.md"]
    assert _vector_order(mods, monkeypatch, 0.25) == [
        "Knowledge/Concept.md", "Logs/Log.md", "Entities/Entity.md"]
    assert _vector_order(mods, monkeypatch, 1.0) == [
        "Entities/Entity.md", "Knowledge/Concept.md", "Logs/Log.md"]


@pytest.mark.parametrize("low_name,high_name", [("A/Low", "B/High"), ("B/Low", "A/High")])
def test_equal_keys_break_by_the_full_weight(mods, monkeypatch, low_name, high_name):
    ce, ci, vo, v = mods
    # Exponent 0 makes the keys equal (same text, same cosine), so only the tie-break orders them.
    typed(v, f"{low_name}.md", "log", "The car and the doctor.")
    typed(v, f"{high_name}.md", "entity", "The car and the doctor.")
    assert _vector_order(mods, monkeypatch, 0.0) == [f"{high_name}.md", f"{low_name}.md"]


def test_a_negative_episode_weight_does_not_break_search(mods, monkeypatch):
    ce, ci, vo, v = mods
    monkeypatch.setattr(ci, "EPISODE_WEIGHT", -1.0)
    episode(v, "2026-11-20", "abcdef123456", "The car.")
    note(v, "Knowledge/Other.md", "The car and the doctor.")
    # A negative base to the 0.25 power is complex: the weight is clamped to 0, the episode ranks last.
    assert _vector_order(mods, monkeypatch, 0.25) == ["Knowledge/Other.md", "Episodes/2026-11-20-abcdef12.md"]


# --- a search never waits for a long embedding backfill ------------------------------------


class Clock:
    """A clock that moves only when told to: the budget test never depends on the machine's speed."""

    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


class SlowEmbedder(FakeEmbedder):
    """The stand-in embedder, costing `per_text` seconds of the fake clock a text (as a CPU model does)."""
    per_text = 0.02
    texts = 0

    def __init__(self, clock):
        self.clock = clock

    def embed(self, texts, batch_size=64):
        texts = list(texts)
        SlowEmbedder.texts += len(texts)
        self.clock.t += self.per_text * len(texts)
        yield from super().embed(texts, batch_size)


def test_a_search_embeds_only_within_its_budget_and_keeps_what_it_did(mods, monkeypatch):
    from types import SimpleNamespace
    ce, ci, vo, v = mods
    for i in range(120):
        note(v, f"Knowledge/N{i:03}.md", f"The car number {i}.")
    clock = Clock()
    monkeypatch.setattr(ce, "time", SimpleNamespace(monotonic=clock.monotonic))
    monkeypatch.setattr(ce, "get_embedder", lambda: SlowEmbedder(clock))
    monkeypatch.setattr(ce, "EMBED_BUDGET_S", 0.4)
    assert ce.EMBED_GROUP == 16
    # A group of 16 costs 0.32 s: the first group starts at 0 s, the second at 0.32 s (under the
    # budget), and no third starts at 0.64 s. Unbudgeted, all 120 would cost 2.4 s.
    first = vo.search("automobile", limit=3)
    assert ce.vector_count(v) == 32
    assert first, "a search with part of the vectors still answers"
    # Each next search carries on from there, 32 more each time, and the backfill ends.
    counts = []
    for _ in range(3):
        vo.search("automobile", limit=3)
        counts.append(ce.vector_count(v))
    assert counts == [64, 96, 120], counts
    vo.search("automobile", limit=3)
    assert ce.vector_count(v) == 120


def test_ensure_vectors_without_a_budget_embeds_everything(mods):
    ce, ci, vo, v = mods
    for i in range(40):
        note(v, f"Knowledge/N{i:03}.md", f"The car number {i}.")
    con = ci._connect(v)
    try:
        ci.refresh(v, con)
        assert ce.ensure_vectors(con, FakeEmbedder(), budget_s=None) == 40
    finally:
        con.close()
    assert ce.vector_count(v) == 40


def test_the_recall_hook_still_asks_for_no_vectors():
    # The hook's one search call passes semantic=False, so it never embeds or loads a model.
    hook = (REPO / "hooks" / "obsidian-recall.py").read_text(encoding="utf-8")
    calls = [line for line in hook.splitlines() if "vault_ops.search(" in line]
    assert calls and all("semantic=False" in c for c in calls), calls
