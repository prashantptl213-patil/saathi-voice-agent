"""Scoring helpers for scripts/eval/eval_stt.py (WER/CER with Hinglish-aware normalization)."""
from __future__ import annotations

import re

from backend.core.text import DEVANAGARI, normalize_transcript

# Collapse common romanization variants so "achha"/"accha", "mein"/"me", "paani"/"pani" match.
_FOLD = [
    (r"aa", "a"), (r"ee", "i"), (r"ii", "i"), (r"oo", "u"), (r"uu", "u"), (r"w", "v"), (r"z", "j"),
    (r"ph", "f"), (r"q", "k"), (r"chh", "ch"), (r"sh", "s"), (r"([bcdfghjklmnpqrstvxy])h", r"\1"),
    (r"(.)\1+", r"\1"), (r"ein\b", "e"), (r"ain\b", "ai"), (r"an\b", "a"),
]
_DEVA_FOLD = [("़", ""), ("ं", "न"), ("ँ", "न"), ("ी", "ि"), ("ू", "ु")]


def norm_words(text: str, fold: bool = True) -> list[str]:
    t = normalize_transcript(text).lower()
    t = re.sub(r"[^\w\sऀ-ॿ']", " ", t).replace("'", "")
    words = t.split()
    if not fold:
        return words
    out = []
    for w in words:
        if DEVANAGARI.search(w):
            for a, b in _DEVA_FOLD:
                w = w.replace(a, b)
        else:
            for a, b in _FOLD:
                w = re.sub(a, b, w)
        out.append(w)
    return out


def edit_distance(a: list, b: list) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def pick_reference(item: dict, hyp: str) -> str:
    """Score Devanagari output against the Devanagari reference, romanized against romanized."""
    if item.get("ref_deva") and DEVANAGARI.search(hyp or ""):
        return item["ref_deva"]
    return item["ref"]


def wer_cer(ref: str, hyp: str) -> tuple[int, int, int, int]:
    """Returns (word_errors, ref_words, char_errors, ref_chars)."""
    rw, hw = norm_words(ref), norm_words(hyp)
    rc, hc = list("".join(rw)), list("".join(hw))
    return edit_distance(rw, hw), max(1, len(rw)), edit_distance(rc, hc), max(1, len(rc))
