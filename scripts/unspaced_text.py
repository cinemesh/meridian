"""Writing that does not set every word apart with a space, and how search cuts it into terms.

Chinese and Japanese have no spaces, Korean joins particles to its words, and Thai, Lao, Khmer, Burmese and their
neighbours put a space only between phrases. Cutting at spaces gives no usable term there, and finding the words
needs a dictionary per language. So search takes overlapping pieces of a run instead: two characters where one
character is about a syllable or a word, three where it is a letter or a vowel sign. The scan, recall, the index
and the excerpt all cut here. Unicode blocks by their own names, without punctuation and digits. Standard library
only: the hooks import this.
"""

from __future__ import annotations

import re
from typing import List

IN_PAIRS = {
    "ideographic iteration mark, closing mark and zero": (0x3005, 0x3007),
    "Hiragana": (0x3041, 0x309F),
    "Katakana": (0x30A1, 0x30FF),
    "Katakana Phonetic Extensions": (0x31F0, 0x31FF),
    "Halfwidth Katakana": (0xFF66, 0xFF9F),
    "CJK Unified Ideographs Extension A": (0x3400, 0x4DBF),
    "CJK Unified Ideographs": (0x4E00, 0x9FFF),
    "CJK Compatibility Ideographs": (0xF900, 0xFAFF),
    "ideographs beyond the basic plane": (0x20000, 0x3FFFD),
    "Hangul Syllables": (0xAC00, 0xD7A3),
}
IN_THREES = {
    "Thai": (0x0E01, 0x0E3A),
    "Thai vowels, tones and marks": (0x0E40, 0x0E4E),
    "Lao": (0x0E81, 0x0ECE),
    "Lao letters for Khmu": (0x0EDC, 0x0EDF),
    "Tibetan letters and signs": (0x0F40, 0x0FBC),
    "Myanmar": (0x1000, 0x103F),
    "Myanmar letters of other languages": (0x1050, 0x108F),
    "Khmer": (0x1780, 0x17D3),
    "Tai Le": (0x1950, 0x1974),
    "New Tai Lue": (0x1980, 0x19C9),
    "Tai Tham": (0x1A20, 0x1A7C),
    "Balinese": (0x1B00, 0x1B4C),
    "Javanese": (0xA980, 0xA9C0),
    "Tai Viet": (0xAA80, 0xAADD),
}


def _class(blocks: dict) -> str:
    return "".join(f"{chr(first)}-{chr(last)}" for first, last in blocks.values())


CJK_RE = re.compile(f"[{_class(IN_PAIRS)}]")
CHAR_RE = re.compile(f"[{_class(IN_PAIRS)}{_class(IN_THREES)}]")
RUN_RE = re.compile(f"[{_class(IN_PAIRS)}]+|[{_class(IN_THREES)}]+")
_WORD_RE = re.compile(r"\w+")


def _size(run: str) -> int:
    return 2 if CJK_RE.match(run) else 3


def pieces(run: str) -> List[str]:
    """The overlapping pieces of one run; a run shorter than a piece stands for itself."""
    size = _size(run)
    return [run[k:k + size] for k in range(max(1, len(run) - size + 1))]


def without_runs(text: str) -> str:
    """`text` with a space for each run: what is left can be cut at spaces, an English word written against one too."""
    return RUN_RE.sub(" ", text)


def index_token(piece: str) -> str:
    """One plain token for a piece, six digits a character: no tokenizer splits, folds or stems it, and the token of
    a shorter piece is the beginning of a longer one's, so a lone character is found as a prefix."""
    return "q" + "".join(f"{ord(c):06d}" for c in piece)


def index_words(text: str) -> str:
    """What a word index needs beside `text` itself: a token for the piece at every place of every run, and the
    words written against a run. Empty for text that has no run."""
    out: List[str] = []
    for run in RUN_RE.findall(text):
        size = _size(run)
        out += [index_token(run[k:k + size]) for k in range(len(run))]
    for word in _WORD_RE.findall(text) if out else ():
        if CHAR_RE.search(word):
            out += without_runs(word).split()
    return " ".join(out)
