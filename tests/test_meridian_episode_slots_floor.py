"""A reserved episode slot needs a score floor.

A trial built a daily user's vault plus months of sessions (400 notes, 600 episodes of 40 KB) and asked
"how do we deploy kestrel to production": with 3 reserved slots, Kestrel monitoring and Kestrel incidents (each
about the subject) were replaced by two long sessions whose only mention was "also the kestrel thing,
whatever". Rules under test:
- an episode takes a reserved slot only when its keyword score is at least MERIDIAN_MEM_SLOT_FLOOR of the best keyword
  score in the top N, so a passing mention deep in a long session never displaces a note about the subject;
- an episode that matches well still gets its slot (the LoCoMo gain of the slots stays).
"""
import random
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))

WORDS = ("alpha budget cluster deploy editor fixture gateway harbor invoice journal kernel ledger meeting "
         "network office pipeline query release schema ticket upgrade vendor widget yaml zone script backup "
         "calendar dashboard export feature graph hook index lambda module notebook outline plugin review "
         "search template update vault window layout parser").split()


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
    monkeypatch.delenv("MERIDIAN_MEM_SLOT_FLOOR", raising=False)
    return m, v


def _write(root, rel, fm, body):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("---\n" + fm + "\n---\n\n" + body + "\n", encoding="utf-8")


def _home_like(v, n_notes=150, n_eps=200, ep_chars=8000, strong_episode=False):
    rnd = random.Random(7)

    def para(n):
        return " ".join(rnd.choice(WORDS) for _ in range(n)) + "."

    for i in range(n_notes):
        _write(v, f"Knowledge/Topic {i}.md", f"type: concept\ndate: 2026-0{1 + i % 9}-1{i % 9}",
               "\n\n".join(para(60) for _ in range(6)))
    _write(v, "Projects/Kestrel.md", "type: project\ndate: 2026-11-20",
           "Kestrel is the deploy service. Kestrel deploy runs from the release pipeline; the kestrel runner is "
           "kestrel-02. Kestrel rollback: run the rollback job.\n\n" + para(40))
    _write(v, "Knowledge/Kestrel deploy runbook.md", "type: concept\ndate: 2026-11-21",
           "Kestrel deploy runbook. To deploy kestrel: tag the release, the kestrel pipeline deploys to staging, "
           "then a manual approval promotes the kestrel deploy to production.\n\n" + para(40))
    _write(v, "Knowledge/Kestrel incidents.md", "type: concept\ndate: 2026-11-22",
           "Kestrel deploy incidents: the 2026-10 kestrel outage came from a failed deploy migration.\n\n" + para(40))
    _write(v, "Knowledge/Kestrel monitoring.md", "type: concept\ndate: 2026-11-23",
           "Kestrel deploy monitoring: the kestrel dashboard shows deploy health and alerts.\n\n" + para(40))
    for i in range(n_eps):
        day = f"2026-{1 + (i // 60) % 11:02d}-{1 + i % 28:02d}"
        turns = []
        while sum(len(t) for t in turns) < ep_chars:
            turns.append("USER: " + para(25))
            turns.append("ASSISTANT: " + para(70))
        if i % 40 == 0:
            turns.insert(len(turns) // 2, "USER: also the kestrel thing, whatever")
        if strong_episode and i == 7:
            turns.insert(2, "USER: we deploy kestrel to production with the kestrel promote job; kestrel production "
                            "deploys need the kestrel freeze calendar checked first")
        _write(v, f"Episodes/{day}-{i:08x}.md", f"type: episode\ndate: {day}\nsession: \"{i:08x}aaaa\"",
               f"## Session {day} 10:00\n\n" + "\n\n".join(turns))


KESTREL_NOTES = {"Projects/Kestrel.md", "Knowledge/Kestrel deploy runbook.md", "Knowledge/Kestrel incidents.md",
                 "Knowledge/Kestrel monitoring.md"}


def test_a_passing_mention_never_takes_a_slot_from_a_note_about_the_subject(ci):
    m, v = ci
    _home_like(v)
    hits = m.search(v, "how do we deploy kestrel to production", limit=5, semantic=False)
    top = {h["path"] for h in hits}
    assert KESTREL_NOTES <= top, [h["path"] for h in hits]


def test_the_floor_is_what_keeps_them_out(ci, monkeypatch):
    m, v = ci
    _home_like(v)
    monkeypatch.setenv("MERIDIAN_MEM_SLOT_FLOOR", "0")  # no floor: any episode in the candidates takes a slot
    hits = m.search(v, "how do we deploy kestrel to production", limit=5, semantic=False)
    assert not KESTREL_NOTES <= {h["path"] for h in hits}


def test_an_episode_that_matches_well_still_gets_its_slot(ci):
    m, v = ci
    _home_like(v, strong_episode=True)
    hits = m.search(v, "how do we deploy kestrel to production", limit=5, semantic=False)
    assert any(h["path"].startswith("Episodes/") and h["path"].endswith("00000007.md") for h in hits), \
        [h["path"] for h in hits]


def test_reserve_episode_slots_unit():
    import meridian_index as m
    hits = [{"path": f"n{i}", "kind": "note"} for i in range(5)] + [
        {"path": "e-weak", "kind": "episode"}, {"path": "e-strong", "kind": "episode"}]
    strength = {"n0": 10.0, "n1": 9.0, "n2": 8.0, "n3": 7.0, "n4": 6.0, "e-weak": 1.0, "e-strong": 6.5}
    out = m.reserve_episode_slots(hits, 5, 3, strength=strength, floor=0.3)
    assert [h["path"] for h in out] == ["n0", "n1", "n2", "n3", "e-strong"]
    out0 = m.reserve_episode_slots(hits, 5, 3, strength=strength, floor=0.0)
    assert [h["path"] for h in out0] == ["n0", "n1", "n2", "e-weak", "e-strong"]
