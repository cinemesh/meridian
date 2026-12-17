"""A waiting item made from a capture extract names its Episode turn as its source.

Extract bullets carry `from: ^t<first>-^t<last>`, and the extract's front matter names its Episode.
The nightly deletes an absorbed extract, so an item whose `source:` pointed at the inbox file would point
at nothing. `agent_next.py waiting apply` therefore writes `[[<episode>#^t<first>]]` when both are there,
and keeps `<inbox>/<file>, line <n>` for any other deposit. Every vault here is synthetic.
"""
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "agent_next.py"
sys.path.insert(0, str(REPO / "scripts"))
import agent_next  # noqa: E402

TODAY = "2026-12-05"
INBOX = "Sources/inbox"
EPISODE = "Sources/Episodes/2026-12-01-ab12cd34"
RENEW = "Renew the harbor pump service contract"


def _w(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode("utf-8"))
    return p


def _apply(vault: Path):
    r = subprocess.run([sys.executable, str(SCRIPT), "waiting", "apply", "--vault", str(vault),
                        "--inbox", INBOX, "--human-dir", "Tasks/Human", "--today", TODAY],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def _extract(body: list[str]) -> str:
    return "\n".join([
        "---", "type: extract", "source: brain-capture", "date: 2026-12-01", "tags: [inbox, extract]",
        "ai-first: true", 'session: "ab12cd34-0000"', f'episode: "[[{EPISODE}]]"', "section: 1",
        'sections: "1"', "piece: 1", "pieces: 1", 'turns: "^t1-^t9"', "---", "",
        "## For future agent", "", "Extract.", "", "## Extract 2026-12-01 10:00 (section 1, piece 1 of 1)", "",
        *body, ""])


def _sources(vault: Path) -> list[str]:
    d = vault / "Tasks" / "Human"
    return [str(agent_next.read_front(p.read_text(encoding="utf-8")).get("source"))
            for p in sorted(d.glob("*.md"))]


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "Tasks" / "Human").mkdir(parents=True)
    (v / INBOX).mkdir(parents=True)
    _w(v, "Projects/Harbor Pump.md", "---\ntype: project\nstatus: active\n---\n\n## For future agent\n\nPump.\n")
    return v


def test_parse_takes_the_first_turn_of_the_carrying_bullets_from_line():
    text = _extract([
        "- **[[Harbor Pump]]**: the contract lapses at month end. (stated)",
        "  answers: when does the pump contract lapse",
        "  atoms: -",
        "  from: ^t3-^t5",
        f'  waiting: "{RENEW}"',
        "  reason: blocked",
    ])
    (e,) = agent_next.parse_waiting_lines(text, "x.md")
    assert e["anchor"] == 3


def test_a_from_line_after_the_marker_still_counts_and_belongs_to_its_own_bullet_only():
    text = _extract([
        "- **[[Harbor Pump]]**: one. (stated)",
        f'  waiting: "{RENEW}"',
        "  reason: blocked",
        "  from: ^t7-^t7",
        "- **[[Harbor Pump]]**: two, with no range. (stated)",
        '  waiting: "Sign the pump insurance form"',
        "  reason: blocked",
    ])
    first, second = agent_next.parse_waiting_lines(text, "x.md")
    assert first["anchor"] == 7
    assert second.get("anchor") is None


def test_an_item_from_an_extract_cites_the_episode_turn(vault):
    _w(vault, f"{INBOX}/extract-2026-12-01-ab12cd34-s1-p1.md", _extract([
        "- **[[Harbor Pump]]**: the contract lapses at month end. (stated)",
        "  answers: when does the pump contract lapse",
        "  atoms: -",
        "  from: ^t3-^t5",
        f'  waiting: "{RENEW}"',
        "  reason: blocked",
    ]))
    _apply(vault)
    assert _sources(vault) == [f"[[{EPISODE}#^t3]]"]


def test_a_deposit_with_no_episode_keeps_the_inbox_file_and_line(vault):
    _w(vault, f"{INBOX}/2026-12-01 - saved.md", "\n".join([
        "---", "type: inbox", "date: 2026-12-01", "---", "",
        "- **[[Harbor Pump]]**: the contract lapses at month end. (stated)",
        "  from: ^t3-^t5",
        f'  waiting: "{RENEW}"',
        "  reason: blocked", ""]))
    _apply(vault)
    assert _sources(vault) == [f"{INBOX}/2026-12-01 - saved.md, line 8"]


def test_an_extract_bullet_with_no_from_line_keeps_the_inbox_file_and_line(vault):
    _w(vault, f"{INBOX}/extract-2026-12-01-ab12cd34-s1-p1.md", _extract([
        "- **[[Harbor Pump]]**: the contract lapses at month end. (stated)",
        f'  waiting: "{RENEW}"',
        "  reason: blocked",
    ]))
    _apply(vault)
    (src,) = _sources(vault)
    assert src.startswith(f"{INBOX}/extract-2026-12-01-ab12cd34-s1-p1.md, line ")
