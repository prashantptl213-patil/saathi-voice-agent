"""Wake word: "Hey Saathi".

No extra model: in wake-word mode the browser's voice detector (Silero VAD) still cuts speech into phrases, and the
server's normal speech-to-text transcribes each one. A phrase only becomes a turn when it starts (or ends) with the
assistant's name; everything else is dropped without being saved or shown. That works for any name, in Hindi and
English, and runs on CPU.

    split_wake("Hey Saathi, what's the weather?")  -> "what's the weather?"
    split_wake("साथी, टाइमर लगाओ")                  -> "टाइमर लगाओ"
    split_wake("what's the time, Saathi?")           -> "what's the time?"
    split_wake("hey saathi")                         -> ""      (just the name: wait for the request)
    split_wake("pass the salt")                      -> None    (not for Saathi)
"""
from __future__ import annotations

import re

from backend.core.config import settings

# how speech-to-text tends to write "Saathi" (English and Hinglish engines, Devanagari)
_SAATHI = r"sa{1,2}r?a?t{1,2}h?(?:i|ee|y|ie|hi)|सा?र?्?थ[ीि]|सा?ती"
_GREET = re.compile(r"^(?:hey|hi|hello|helo|ok|okay|oh|o|ae|ay|aye|eh|arre|are|arey|arey|suno|sun|listen|"
                    r"हे|ए|अरे|ओ|सुनो|हाय|हेलो|ओके)$", re.I)
_FILLER = re.compile(r"^(?:um+|uh+|hmm+|so|and|अ+|उम+)$", re.I)
_TOKEN = re.compile(r"[^\s,.!?।:;\-—\"']+")
_TRIM = " \t,.!?।:;-—\"'"


def _name_re() -> re.Pattern:
    name = (settings.assistant_name or "Saathi").strip().lower()
    alts = [_SAATHI]
    if name and not re.fullmatch(_SAATHI, name, re.I):
        alts.append(re.escape(name))
    return re.compile(rf"^(?:{'|'.join(alts)})$", re.I)


def split_wake(text: str) -> str | None:
    """The request after (or before) the wake word, "" if there is only the wake word, None if it isn't there."""
    text = (text or "").strip()
    if not text:
        return None
    name = _name_re()
    toks = list(_TOKEN.finditer(text))
    # at the start: [fillers] [greeting] NAME ...
    for i, t in enumerate(toks[:4]):
        w = t.group()
        if name.match(w):
            if all(_GREET.match(p.group()) or _FILLER.match(p.group()) for p in toks[:i]):
                rest = text[t.end():].lstrip(_TRIM).strip()
                return rest if rest.strip(_TRIM) else ""
            break
        if not (_GREET.match(w) or _FILLER.match(w)):
            break
    # at the end: "... , Saathi?"
    if len(toks) >= 2 and name.match(toks[-1].group()):
        before = text[:toks[-1].start()].rstrip(_TRIM)
        j = len(toks) - 2
        while j >= 0 and _GREET.match(toks[j].group()) and toks[j].end() >= len(before):  # "..., hey Saathi"
            before = text[:toks[j].start()].rstrip(_TRIM)
            j -= 1
        tail = text[toks[-1].end():].strip()
        return (before + (tail if tail in ("?", "!", ".", "।") else "")).strip()
    return None
