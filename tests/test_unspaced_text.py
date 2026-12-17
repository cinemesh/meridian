"""Text whose words are not set apart by spaces (Chinese, Japanese, Thai and others, alone or mixed with English):
the excerpt, the plain scan, the index and the recall hook. Every sentence is made up.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unicodedata

import pytest
from _vault import REPO, note, paths

# language -> (a sentence of the note that answers, a question that shares words with it, another note,
#              filler without a space)
TEXTS = {
    "Chinese": ("预算审批流程需要财务部门经理签字", "预算审批流程需要谁签字才可以提交", "服务器端口是八千零八十", "并且保留全部记录"),
    "Japanese": ("予算の承認には経理部長の署名が必要です", "予算の承認には誰の署名が必要ですか", "サーバーのポートは八千番です", "記録はすべて保管する"),
    "Korean": ("예산 승인에는 재무팀장의 서명이 필요합니다", "예산 승인에는 누구의 서명이 필요합니까", "서버 포트는 팔천 번입니다", "모든기록을보관한다"),
    "Thai": ("งบประมาณโครงการต้องให้ผู้จัดการฝ่ายการเงินลงนามก่อน", "งบประมาณโครงการใครต้องลงนามก่อน", "เครื่องแม่ข่ายใช้พอร์ตแปดพัน",
             "เก็บเอกสารไว้ทุกฉบับ"),
    "Lao": ("ງົບປະມານໂຄງການຕ້ອງໃຫ້ຜູ້ຈັດການເຊັນກ່ອນ", "ງົບປະມານໂຄງການໃຜຕ້ອງເຊັນກ່ອນ", "ເຄື່ອງແມ່ຂ່າຍໃຊ້ພອດແປດພັນ", "ເກັບເອກະສານໄວ້"),
    "Khmer": ("ថវិកាគម្រោងត្រូវមានហត្ថលេខាប្រធានហិរញ្ញវត្ថុ", "ថវិកាគម្រោងត្រូវមានហត្ថលេខាអ្នកណា", "ម៉ាស៊ីនមេប្រើច្រកប្រាំបីពាន់", "រក្សាទុកឯកសារ"),
    "Burmese": ("စီမံကိန်းဘတ်ဂျက်ကိုဘဏ္ဍာရေးမန်နေဂျာလက်မှတ်ထိုးရမည်", "စီမံကိန်းဘတ်ဂျက်ကိုဘယ်သူလက်မှတ်ထိုးရမလဲ", "ဆာဗာသည်ဆိပ်ကမ်းရှစ်ထောင်သုံးသည်",
                "မှတ်တမ်းအားလုံးသိမ်းပါ"),
    "Chinese and English": ("Acme项目的预算由Dana审批后提交总部", "Acme项目的预算由谁审批", "服务器Kestrel的端口是八千", "并且保留全部记录"),
    "Japanese and English": ("AcmeプロジェクトのKPIは毎週Danaが確認する", "AcmeプロジェクトのKPIは誰が確認するのか", "サーバーKestrelの再起動は深夜", "記録はすべて保管する"),
}
LANGUAGES = list(TEXTS)


@pytest.fixture(params=["scan", "index"])
def mode(request, monkeypatch, tmp_path):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1" if request.param == "index" else "0")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
    return request.param


def _cut_cleanly(got: str) -> bool:
    """No accent, vowel sign or tone mark stands at the front without the letter it belongs to."""
    return not got or not unicodedata.category(got[0]).startswith("M")


# ---- the excerpt -----------------------------------------------------------------------------------

@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("shape", ["- {fact}{filler}", "# {filler}\n\n{fact}{filler}", "{filler}{fact}{filler}", "Acme {filler}{fact}{filler}"])
def test_an_excerpt_is_full_and_holds_the_words(engine, language, shape):
    vo, _ = engine
    fact, _, _, filler = TEXTS[language]
    text = shape.format(fact=fact, filler=filler * 60)
    terms = vo.search_terms(fact)
    got = vo._excerpt(text, terms)
    assert vo._EXCERPT_CHARS - vo._WORD_REACH <= len(got) <= vo._EXCERPT_CHARS, got
    assert fact in got and _cut_cleanly(got), got


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_excerpt_never_starts_or_ends_inside_a_letter(engine, language):
    vo, _ = engine
    fact, _, _, filler = TEXTS[language]
    for shift in range(12):
        text = filler * 40 + filler[:shift] + fact + filler * 40
        got = vo._excerpt(text, vo.search_terms(fact))
        assert _cut_cleanly(got) and fact in got
        after = text[text.index(got) + len(got):]
        assert _cut_cleanly(after), (got[-5:], after[:5])


@pytest.mark.parametrize("word", ["a" * 900, "https://example.com/" + "path-segment/" * 70])
def test_one_very_long_word_does_not_empty_the_excerpt(engine, word):
    vo, _ = engine
    for text in (f"- {word}", f"see {word} kestrel", f"kestrel {word}", f"{word[:500]}/kestrel/{word[500:]}"):
        got = vo._excerpt(text, ["kestrel"])
        assert len(got) >= min(len(text), vo._EXCERPT_CHARS) - vo._WORD_REACH - vo._EXCERPT_LEAD, (text[:20], got)
        assert "kestrel" in got or "kestrel" not in text
        assert len(got) <= vo._EXCERPT_CHARS


def test_every_word_counted_for_the_place_is_shown(engine):
    vo, _ = engine
    far = "The crane " + "stands idle by the water " * 7 + "with its hook down."
    for pad in range(0, 60, 7):
        text = "lead words " * 30 + "x" * pad + " " + far + " tail words" * 40
        got = vo._excerpt(text, ["crane", "hook"])
        assert "crane" in got and ("hook" in got or far.index("hook") > vo._EXCERPT_CHARS - vo._EXCERPT_LEAD - vo._WORD_REACH)


def test_a_letter_that_grows_in_lower_case_does_not_shift_the_place(engine):
    vo, _ = engine
    text = "İstanbul İzmir " * 200 + "kestrel valve"
    assert "kestrel" in vo._excerpt(text, ["kestrel"])


# ---- the terms -------------------------------------------------------------------------------------

def test_ideographs_go_in_pairs_and_thai_in_threes(engine):
    terms = engine[0].search_terms
    assert terms("预算审批") == ["预算", "算审", "审批"]
    assert terms("พอร์ต") == ["พอร", "อร์", "ร์ต"]
    assert terms("茶") == ["茶"] and terms("Acme项目") == ["acme", "项目"]


def test_the_hook_and_the_engine_share_one_script_table():
    import unspaced_text

    assert all(unspaced_text.CHAR_RE.search(c) for c in "あア漢㐀한ｱ豈々กກကកབ")
    assert not any(unspaced_text.CHAR_RE.search(c) for c in "aéЖ、！Ａע9")
    assert unspaced_text.CJK_RE.search("漢") and not unspaced_text.CJK_RE.search("ก")


# ---- search ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("language", LANGUAGES)
def test_search_finds_the_note_and_shows_the_place(engine, mode, language):
    vo, v = engine
    fact, question, other, filler = TEXTS[language]
    note(v, "Knowledge/Budget.md", f"- {filler * 60}{fact}{filler * 60}")
    note(v, "Knowledge/Server.md", other)
    hits = vo.search(question, semantic=False)
    assert hits and hits[0]["path"] == "Knowledge/Budget.md"
    shown = set(vo.search_terms(hits[0]["snippet"]))
    assert len(shown & set(vo.search_terms(question))) >= 3, hits[0]["snippet"]


def test_a_title_and_a_lone_character_are_found_too(engine, mode):
    vo, v = engine
    note(v, "Knowledge/绿茶.md", "Two spoons, eighty degrees.")
    note(v, "Knowledge/Other.md", "Nothing about it.")
    assert paths(vo.search("绿茶", semantic=False)) == ["Knowledge/绿茶.md"]
    note(v, "Knowledge/Drinks.md", "我们喝绿茶")
    assert "Knowledge/Drinks.md" in paths(vo.search("茶", semantic=False))
    assert "Knowledge/Drinks.md" in paths(vo.search("喝", semantic=False))


def test_an_english_word_written_against_other_script_is_found(engine, mode):
    vo, v = engine
    note(v, "Knowledge/Budget.md", "预算由Kestrel团队审批")
    note(v, "Knowledge/Other.md", "Nothing about it.")
    assert paths(vo.search("kestrel", semantic=False)) == ["Knowledge/Budget.md"]


def test_a_question_that_shares_no_piece_finds_nothing(engine, mode):
    vo, v = engine
    note(v, "Knowledge/Server.md", "服务器端口是八千零八十")
    assert vo.search("预算审批", semantic=False) == []


def test_notes_without_such_text_rank_as_if_the_column_were_not_there(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("MERIDIAN_MEM_INDEX", "1")
    monkeypatch.setenv("MERIDIAN_MEM_INDEX_DIR", str(tmp_path / "idx"))
    import meridian_index as mi

    vo, v = engine
    for i in range(5):
        note(v, f"Knowledge/Crane {i}.md", "The crane hook limit. " * (i + 1))
    vo.search("crane", semantic=False)
    con = mi._connect(v)
    try:
        assert {row[0] for row in con.execute("SELECT unspaced FROM chunks")} == {""}
    finally:
        con.close()


# ---- recall ----------------------------------------------------------------------------------------

def _recall(vault, prompt, tmp_path, index: str) -> str:
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1", "MERIDIAN_MEM_INDEX": index,
           "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_EMBED": "0", "PYTHONIOENCODING": "utf-8",
           "MERIDIAN_MEM_RECALL_DEADLINE_S": "30"}
    done = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")], env=env, timeout=60,
                          input=json.dumps({"prompt": prompt, "transcript_path": ""}), capture_output=True, text=True,
                          encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] if done.stdout.strip() else ""


@pytest.mark.parametrize("index", ["0", "1"])
@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("notes", [2, 40])
def test_recall_adds_the_note_that_answers(tmp_path, language, index, notes):
    v = tmp_path / "vault"
    fact, question, other, filler = TEXTS[language]
    note(v, "Knowledge/a.md", f"- {fact}，{filler * 60}", type="knowledge")
    note(v, "Knowledge/b.md", other, type="knowledge")
    for i in range(notes - 2):  # from 30 notes up, recall weighs the words instead of counting them
        note(v, f"Knowledge/Routine {i}.md", f"routine item {i}: standups and roadmap work", type="knowledge")
    got = _recall(v, question, tmp_path, index)
    assert "Knowledge/a.md" in got and fact[:8] in got, got
    assert "Knowledge/b.md" not in got
