"""scripts/ingest/ledger.py: the ingest ledger with part lists."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ingest import ledger as L
from scripts.ingest.ledger import LedgerError

DOMAIN = "Color Grading"
REPO = Path(__file__).resolve().parents[1]


def h(tag: str) -> str:
    return "sha256:" + hashlib.sha256(tag.encode()).hexdigest()


def parts5(tag="a"):
    """Five parts, 3 passages each, numbered across the source."""
    out = []
    for i in range(5):
        out.append({"path": f"{i // 2 + 1:02d}-ch/{i % 2 + 1:02d}-sec.md",
                    "part-hash": h(f"{tag}{i}"), "first": i * 3 + 1, "last": i * 3 + 3})
    return out


@pytest.fixture
def vault(tmp_path):
    base = tmp_path / "vault"
    for sub in ("Knowledge/Color Grading", "Sources/Library", ".claude-runs"):
        (base / sub).mkdir(parents=True)
    (base / "log.md").write_text("# log\n", encoding="utf-8")
    return base


def register(vault, source="book", parts=None, content="c1"):
    parts = parts or parts5()
    L.register_source(vault, DOMAIN, source, h(content), parts, passages=parts[-1]["last"])
    return parts


def ledger_file(vault) -> Path:
    return vault / ".claude-runs" / "ingest" / f"{DOMAIN}.jsonl"


def paths(state_parts):
    return [p["path"] for p in state_parts]


# --- resume ----------------------------------------------------------------

def test_new_source_has_every_part_pending_in_order(vault):
    parts = register(vault)
    pend = L.pending_parts(vault, DOMAIN, "book")
    assert paths(pend) == [p["path"] for p in parts]


def test_killed_after_extract_2_of_5_resumes_at_3(vault):
    parts = register(vault)
    for p in parts[:2]:
        L.record_extract(vault, DOMAIN, "book", p["path"], p["part-hash"])
    # a fresh process sees only the file
    pend = L.pending_parts(vault, DOMAIN, "book")
    assert paths(pend) == [p["path"] for p in parts[2:]]
    assert pend[0]["first"] == 7


def test_a_changed_part_re_extracts_only_that_part(vault):
    parts = register(vault)
    for p in parts:
        L.record_extract(vault, DOMAIN, "book", p["path"], p["part-hash"])
    L.record_fold(vault, DOMAIN, "book", h("c1"))
    assert L.pending_parts(vault, DOMAIN, "book") == []
    changed = [dict(p) for p in parts]
    changed[1]["part-hash"] = h("changed")
    L.register_source(vault, DOMAIN, "book", h("c2"), changed, passages=15)
    assert paths(L.pending_parts(vault, DOMAIN, "book")) == [parts[1]["path"]]
    assert L.load(vault, DOMAIN)["book"]["folded"] is False


def test_registering_the_same_source_again_adds_nothing(vault):
    parts = register(vault)
    before = ledger_file(vault).read_bytes()
    register(vault, parts=parts)
    assert ledger_file(vault).read_bytes() == before


def test_torn_last_line_is_ignored_and_not_glued_to(vault):
    parts = register(vault)
    L.record_extract(vault, DOMAIN, "book", parts[0]["path"], parts[0]["part-hash"])
    with ledger_file(vault).open("ab") as fh:
        fh.write(b'{"k":"extract","source":"bo')  # killed mid-write
    assert paths(L.pending_parts(vault, DOMAIN, "book")) == paths(parts[1:])
    L.record_extract(vault, DOMAIN, "book", parts[1]["path"], parts[1]["part-hash"])
    assert paths(L.pending_parts(vault, DOMAIN, "book")) == paths(parts[2:])


def test_an_unterminated_complete_record_is_ignored_on_read_and_append(vault):
    """Read and append agree: a last line without its newline is torn, even if it parses."""
    parts = register(vault)
    rec = L._line({"v": 1, "k": "extract", "source": "book", "part": parts[0]["path"],
                   "part-hash": parts[0]["part-hash"]})
    with ledger_file(vault).open("ab") as fh:
        fh.write(rec.rstrip(b"\n"))  # complete JSON, no newline
    assert paths(L.pending_parts(vault, DOMAIN, "book")) == paths(parts)  # not counted on read
    L.record_extract(vault, DOMAIN, "book", parts[1]["path"], parts[1]["part-hash"])
    assert paths(L.pending_parts(vault, DOMAIN, "book")) == paths(parts[:1] + parts[2:])


def test_an_unterminated_source_record_is_not_registered(vault):
    parts = parts5()
    rec = L._line({"v": 1, "k": "source", "source": "book", "content-hash": h("c1"),
                   "passages": 15, "parts": parts})
    ledger_file(vault).parent.mkdir(parents=True)
    ledger_file(vault).write_bytes(rec.rstrip(b"\n"))
    assert "book" not in L.load(vault, DOMAIN)


def test_a_corrupt_middle_line_is_an_error(vault):
    register(vault)
    f = ledger_file(vault)
    f.write_bytes(b"not json\n" + f.read_bytes())
    with pytest.raises(LedgerError, match="line 1"):
        L.load(vault, DOMAIN)


# --- fold and refetch -------------------------------------------------------

def test_fold_needs_every_part_extracted(vault):
    parts = register(vault)
    L.record_extract(vault, DOMAIN, "book", parts[0]["path"], parts[0]["part-hash"])
    with pytest.raises(LedgerError, match="pending"):
        L.record_fold(vault, DOMAIN, "book", h("c1"))


def test_fold_with_a_stale_content_hash_is_refused(vault):
    parts = register(vault)
    for p in parts:
        L.record_extract(vault, DOMAIN, "book", p["path"], p["part-hash"])
    with pytest.raises(LedgerError, match="content-hash"):
        L.record_fold(vault, DOMAIN, "book", h("other"))


def test_extract_for_a_stale_part_hash_is_refused(vault):
    parts = register(vault)
    with pytest.raises(LedgerError, match="part-hash"):
        L.record_extract(vault, DOMAIN, "book", parts[0]["path"], h("stale"))
    with pytest.raises(LedgerError, match="unknown part"):
        L.record_extract(vault, DOMAIN, "book", "09-x/09-y.md", h("a0"))
    with pytest.raises(LedgerError, match="unknown source"):
        L.record_extract(vault, DOMAIN, "nope", parts[0]["path"], parts[0]["part-hash"])


def test_refetch_mark_stays_until_the_source_is_registered_again(vault):
    parts = register(vault)
    L.mark_refetch(vault, DOMAIN, "book")
    assert L.load(vault, DOMAIN)["book"]["refetch"] is True
    assert L.pending_parts(vault, DOMAIN, "book") == []  # nothing to extract until re-fetched
    L.register_source(vault, DOMAIN, "book", h("c1"), parts, passages=15)
    assert L.load(vault, DOMAIN)["book"]["refetch"] is False
    assert len(L.pending_parts(vault, DOMAIN, "book")) == 5


# --- validation -------------------------------------------------------------

@pytest.mark.parametrize("mutate, match", [
    (lambda ps: ps[1].update(first=5), "contiguous"),            # overlap
    (lambda ps: ps[1].update(first=6, last=6), "contiguous"),    # gap
    (lambda ps: ps[0].update(first=2), "start at 1"),
    (lambda ps: ps[2].update(last=2), "first <= last"),
    (lambda ps: ps[0].update({"part-hash": "sha256:xyz"}), "hash"),
    (lambda ps: ps[0].update(path="../x.md"), "part path"),
    (lambda ps: ps[0].update(path="/abs.md"), "part path"),
    (lambda ps: ps[0].update(path="C:/x.md"), "part path"),
    (lambda ps: ps[0].update(path="a/b/c.md"), "part path"),     # three levels
    (lambda ps: ps[0].update(path="a\\b.md"), "part path"),
    (lambda ps: ps[0].update(path="01-ch/x.txt"), "part path"),
    (lambda ps: ps.append(dict(ps[0])), "duplicate"),
])
def test_register_refuses_bad_part_lists(vault, mutate, match):
    parts = parts5()
    mutate(parts)
    with pytest.raises(LedgerError, match=match):
        L.register_source(vault, DOMAIN, "book", h("c1"), parts, passages=15)
    assert not ledger_file(vault).exists()


def test_register_refuses_a_total_that_disagrees(vault):
    with pytest.raises(LedgerError, match="passages"):
        L.register_source(vault, DOMAIN, "book", h("c1"), parts5(), passages=14)


def test_register_refuses_an_empty_part_list_and_bad_content_hash(vault):
    with pytest.raises(LedgerError):
        L.register_source(vault, DOMAIN, "book", h("c1"), [], passages=0)
    with pytest.raises(LedgerError, match="hash"):
        L.register_source(vault, DOMAIN, "book", "md5:1", parts5(), passages=15)


@pytest.mark.parametrize("bad", ["", "..", "a/b", "a\\b", "x.", ".x", "Bad$", "a b"])
def test_bad_source_names_are_refused(vault, bad):
    with pytest.raises(LedgerError, match="source"):
        L.register_source(vault, DOMAIN, bad, h("c1"), parts5(), passages=15)


@pytest.mark.parametrize("bad", ["", "..", "a/b", "a\\b", "Bad$Domain", "x:y", "../x"])
def test_bad_domain_names_are_refused(vault, bad):
    with pytest.raises(LedgerError, match="domain"):
        L.register_source(vault, bad, "book", h("c1"), parts5(), passages=15)
    assert not (vault / ".claude-runs" / "ingest").exists()


# --- where it writes --------------------------------------------------------

def _tree(root: Path):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def test_only_the_ledger_file_is_written(vault):
    before = set(_tree(vault))
    parts = register(vault)
    L.record_extract(vault, DOMAIN, "book", parts[0]["path"], parts[0]["part-hash"])
    L.mark_refetch(vault, DOMAIN, "book")
    L.compact(vault, DOMAIN)
    new = set(_tree(vault)) - before
    assert new == {str(Path(".claude-runs", "ingest")),
                   str(Path(".claude-runs", "ingest", f"{DOMAIN}.jsonl"))}


def test_ledger_is_outside_the_inbox_and_sources(vault):
    from scripts.vault_layout import SOURCES_INBOX
    rel = L.ledger_path(vault, DOMAIN).relative_to(vault.resolve()).as_posix()
    assert not rel.startswith(SOURCES_INBOX)
    assert rel == f".claude-runs/ingest/{DOMAIN}.jsonl"


def _junction(link: Path, target: Path) -> None:
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                              capture_output=True, text=True)
        if made.returncode != 0:
            pytest.skip("cannot create a junction here")
    else:
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            pytest.skip("cannot create a symlink here")


def test_a_linked_ingest_folder_is_refused(vault, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _junction(vault / ".claude-runs" / "ingest", outside)
    with pytest.raises(LedgerError, match="link"):
        register(vault)
    assert list(outside.iterdir()) == []


def test_module_imports_nothing_from_vault_ops_or_server():
    text = (REPO / "scripts" / "ingest" / "ledger.py").read_text(encoding="utf-8")
    imports = [ln for ln in text.splitlines() if ln.startswith(("import ", "from "))]
    assert imports and not any("vault_ops" in ln or "server" in ln for ln in imports)


# --- rebuild ----------------------------------------------------------------

def make_library(vault, source="book", n=5, tag="a", flat=False, domain="manuals"):
    """Write a source the way fetch lays it out: source.md plus part files."""
    root = vault / "Sources" / "Library" / domain / source
    root.mkdir(parents=True, exist_ok=True)
    links = []
    if flat:
        body = "\n".join(f"Passage {i}. ^p{i}" for i in range(1, 7))
        (root / "source.md").write_text(
            f'---\ntype: source\ncontent-hash: "{h(tag + "-all")}"\npassages: 6\n---\n{body}\n',
            encoding="utf-8")
        return root
    n_id = 0
    for i in range(n):
        rel = f"{i // 2 + 1:02d}-ch/{i % 2 + 1:02d}-sec"
        (root / rel).parent.mkdir(exist_ok=True)
        lines = []
        for _ in range(3):
            n_id += 1
            lines.append(f"Text. ^p{n_id}")
        (root / f"{rel}.md").write_text(
            f"---\npart-hash: {h(tag + str(i))}\n---\n" + "\n".join(lines) + "\n",
            encoding="utf-8")
        links.append(f"- [[Sources/Library/{domain}/{source}/{rel}]]")
    (root / "source.md").write_text(
        f'---\ntype: source\ncontent-hash: "{h(tag + "-all")}"\npassages: {n_id}\nparts: {n}\n---\n'
        "# Book\n\n## Outline\n" + "\n".join(links) + "\n", encoding="utf-8")
    return root


def add_log(vault, domain, source):
    with (vault / "log.md").open("a", encoding="utf-8") as fh:
        fh.write(f"## [2026-12-06] library | {domain} | {source} | +3 pages, 1 updated\n")


def test_rebuild_does_not_count_a_failed_fold_as_folded(vault):
    make_library(vault)
    L.rebuild(vault, "manuals")
    state0 = L.load(vault, "manuals")
    for p in state0["book"]["parts"]:
        L.record_extract(vault, "manuals", "book", p["path"],
                         p["part-hash"])
    L.ledger_path(vault, "manuals").unlink()
    with (vault / "log.md").open("a", encoding="utf-8") as fh:
        fh.write("## [2026-12-06] library | manuals | book | FAILED scope\n")
    L.rebuild(vault, "manuals")
    assert L.load(vault, "manuals")["book"]["folded"] is False


def test_rebuild_gives_the_same_ledger_after_a_full_run(vault):
    make_library(vault)
    L.rebuild(vault, "manuals")  # the ledger as fetch would have registered it
    state0 = L.load(vault, "manuals")
    for p in state0["book"]["parts"]:
        L.record_extract(vault, "manuals", "book", p["path"], p["part-hash"])
    L.record_fold(vault, "manuals", "book", state0["book"]["content-hash"])
    add_log(vault, "manuals", "book")
    L.compact(vault, "manuals")
    original = L.ledger_path(vault, "manuals").read_bytes()
    state_before = L.load(vault, "manuals")

    L.ledger_path(vault, "manuals").unlink()
    res = L.rebuild(vault, "manuals")
    assert res["problems"] == []
    assert L.ledger_path(vault, "manuals").read_bytes() == original
    assert L.load(vault, "manuals") == state_before
    assert state_before["book"]["folded"] is True


def test_rebuild_keeps_in_flight_extracts_from_the_extract_files(vault):
    make_library(vault)
    L.rebuild(vault, "manuals")
    parts = L.load(vault, "manuals")["book"]["parts"]
    ex = vault / ".claude-runs" / "ingest" / "manuals" / "extracts" / "book"
    ex.mkdir(parents=True)
    for p in parts[:2]:
        (ex / L.extract_name(p["path"], p["part-hash"])).write_text("claims", encoding="utf-8")
    L.ledger_path(vault, "manuals").unlink()
    L.rebuild(vault, "manuals")
    assert paths(L.pending_parts(vault, "manuals", "book")) == paths(parts[2:])


def test_rebuild_after_a_part_changed_marks_only_that_part_pending(vault):
    make_library(vault)
    L.rebuild(vault, "manuals")
    for p in L.load(vault, "manuals")["book"]["parts"]:
        L.record_extract(vault, "manuals", "book", p["path"], p["part-hash"])
    root = vault / "Sources" / "Library" / "manuals" / "book"
    part = root / "01-ch" / "02-sec.md"
    part.write_text(part.read_text(encoding="utf-8").replace(h("a1"), h("changed part")),
                    encoding="utf-8")
    src = root / "source.md"
    src.write_text(src.read_text(encoding="utf-8").replace(h("a-all"), h("a-all2")),
                   encoding="utf-8")
    res = L.rebuild(vault, "manuals")  # an existing ledger's valid extract records are kept
    assert res["problems"] == []
    assert paths(L.pending_parts(vault, "manuals", "book")) == ["01-ch/02-sec.md"]


def test_rebuild_flat_source_is_one_part(vault):
    make_library(vault, source="vid", flat=True)
    L.rebuild(vault, "manuals")
    st = L.load(vault, "manuals")["vid"]
    assert [(p["path"], p["first"], p["last"]) for p in st["parts"]] == [("source.md", 1, 6)]
    assert st["parts"][0]["part-hash"] == st["content-hash"]
    assert st["passages"] == 6


def test_rebuild_reports_a_broken_source_and_keeps_the_rest(vault):
    make_library(vault, source="good")
    bad = make_library(vault, source="bad")
    gap = bad / "01-ch" / "02-sec.md"
    gap.write_text(gap.read_text(encoding="utf-8").replace("^p6", "^p60"), encoding="utf-8")
    res = L.rebuild(vault, "manuals")
    assert set(L.load(vault, "manuals")) == {"good"}
    assert len(res["problems"]) == 1 and "bad" in res["problems"][0]


def test_rebuild_reports_a_missing_part_file(vault):
    root = make_library(vault)
    (root / "02-ch" / "01-sec.md").unlink()
    res = L.rebuild(vault, "manuals")
    assert any("missing" in p for p in res["problems"])


def test_rebuild_keeps_refetch_marks(vault):
    make_library(vault)
    L.rebuild(vault, "manuals")
    L.mark_refetch(vault, "manuals", "book")
    L.rebuild(vault, "manuals")
    assert L.load(vault, "manuals")["book"]["refetch"] is True


def test_rebuild_writes_nothing_under_sources(vault):
    make_library(vault)
    snap = {p: p.read_bytes() for p in (vault / "Sources").rglob("*") if p.is_file()}
    L.rebuild(vault, "manuals")
    assert {p: p.read_bytes() for p in (vault / "Sources").rglob("*") if p.is_file()} == snap


# --- command line -----------------------------------------------------------

def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "scripts.ingest.ledger", *args],
                          capture_output=True, text=True, cwd=REPO)


def test_cli_rebuild_pending_and_show(vault):
    make_library(vault)
    out = run_cli("rebuild", "--vault", str(vault), "--domain", "manuals")
    assert out.returncode == 0, out.stderr
    pend = run_cli("pending", "--vault", str(vault), "--domain", "manuals", "--source", "book")
    assert pend.returncode == 0
    assert pend.stdout.split() == ["01-ch/01-sec.md", "01-ch/02-sec.md", "02-ch/01-sec.md",
                                   "02-ch/02-sec.md", "03-ch/01-sec.md"]
    show = run_cli("show", "--vault", str(vault), "--domain", "manuals")
    assert json.loads(show.stdout)["book"]["passages"] == 15


def test_cli_refuses_a_bad_domain(vault):
    out = run_cli("rebuild", "--vault", str(vault), "--domain", "../x")
    assert out.returncode == 2
    assert "domain" in out.stderr


# --- Only the ## Outline section of source.md names part files ----------------

def test_rebuild_ignores_a_wikilink_in_a_flat_source_body(vault):
    root = make_library(vault, source="vid", flat=True)
    src = root / "source.md"
    forged = "Pasted: [[Sources/Library/manuals/vid/99-evil/01-x|see here]]\n"
    src.write_text(src.read_text(encoding="utf-8") + forged, encoding="utf-8")
    res = L.rebuild(vault, "manuals")
    assert res["problems"] == []
    assert [p["path"] for p in L.load(vault, "manuals")["vid"]["parts"]] == ["source.md"]


def test_rebuild_reads_tree_parts_only_from_the_outline(vault):
    root = make_library(vault)
    src = root / "source.md"
    text = src.read_text(encoding="utf-8")
    forged = "[[Sources/Library/manuals/book/99-evil/01-x|z]]"
    text = text.replace("# Book\n", f"# Book {forged}\n\nIntro {forged}\n")
    text += f"\n## Notes\n\n- {forged}\n"
    src.write_text(text, encoding="utf-8")
    res = L.rebuild(vault, "manuals")
    assert res["problems"] == []
    assert len(L.load(vault, "manuals")["book"]["parts"]) == 5


def test_rebuild_ignores_an_outline_heading_in_a_flat_source_body(vault):
    root = make_library(vault, source="vid", flat=True)
    src = root / "source.md"
    forged = "\n## Outline\n\n- [[Sources/Library/manuals/vid/99-evil/01-x|z]]\n"
    src.write_text(src.read_text(encoding="utf-8") + forged, encoding="utf-8")
    res = L.rebuild(vault, "manuals")
    assert res["problems"] == []
    assert [p["path"] for p in L.load(vault, "manuals")["vid"]["parts"]] == ["source.md"]


def test_rebuild_refuses_an_outline_that_disagrees_with_parts(vault):
    root = make_library(vault)
    src = root / "source.md"
    src.write_text(src.read_text(encoding="utf-8").replace("parts: 5", "parts: 4"), "utf-8")
    res = L.rebuild(vault, "manuals")
    assert len(res["problems"]) == 1 and "parts" in res["problems"][0]
