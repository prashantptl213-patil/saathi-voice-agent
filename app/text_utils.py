"""Text helpers for a voice pipeline: sentence chunking, language/script detection,
transcript normalization, hotword correction and speech cleanup."""
from __future__ import annotations

import difflib
import re

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"\S+")
_ALPHA_WORD = re.compile(r"[A-Za-z']+|[ऀ-ॿ]+")

# Sentence end: . ! ? (not inside numbers like 3.5), Hindi danda । ॥, or newline.
_SENT_END = re.compile(r"(?<!\d)[.!?](?=\s|$)|[।॥]|\n")
_SOFT_BREAK = re.compile(r"[,;:—–](?=\s)")

_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\U0000FE0F\U0000200D]+"
)
_URL = re.compile(r"https?://\S+|www\.\S+")

# Frequent romanized-Hindi words that are (almost) never English. Used to tell Hinglish
# from English in Latin-script text.
HINGLISH_MARKERS = frozenset("""
hai hain hoon hun ho tha thi kya kyaa kyu kyun kyon ka ki ke ko mein mai mujhe mujhko
mera meri mere tera teri tere tum tumhara aap aapka aapki apna apni hum hamara humara nahi nahin
nhi mat kal aaj abhi kab kahan kaha kaun kitna kitni kitne kaise kaisa kaisi kuch kuchh bahut
bohot accha acha achha theek thik haan haa ji yaar bhai batao bata bataiye bolo karo karna kardo
kar diya dena dijiye lagao laga raha rahi rahe hoga hogi honge sakta sakti chahiye wala wali
wale yeh ye woh wo voh se par pe bhi toh sab saare baje baarish barish mausam garmi thand subah
shaam raat din ghanta ghante minat ek chaar paanch gaana suno sunao dekho chalo
jaldi phir fir aur lekin magar kyunki agar matlab samajh pata lena lo dekhna milega
""".split())

# Common English words (incl. assistant vocabulary). Used to judge whether Parakeet's output
# is real English or a phonetic guess at Hindi speech.
_EN_COMMON = frozenset("""
a an the is are was were be been am i me my you your we our it its this that these those he she
they them his her what whats what's who where when why how which can could would should will do
does did not no yes to of in on at for from with by about and or but if then so just please tell
give show set remind reminder me note notes save add list read search find play stop open check
weather rain temperature today tomorrow tonight now time date day week score match cricket ipl
news latest live minutes minute hours hour later morning evening night in my documents document
file files rent call mom dad water drink meeting email message hello hi hey thanks thank okay ok
good great like want need get go going have has had there here more less much many some any all
up down out new old next last first one two three four five ten twenty hundred weather's it's
i'm don't can't won't is it
""".split())

_HI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def is_hindi(text: str) -> bool:
    """True when the text is mostly Devanagari (so it should use the Hindi voice)."""
    dev = len(DEVANAGARI.findall(text))
    lat = len(LATIN.findall(text))
    if dev == 0:
        return False
    return dev >= lat * 0.5


def hinglish_score(text: str) -> float:
    """Fraction of Latin words that are typical romanized-Hindi words."""
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", text)]
    if not words:
        return 0.0
    return sum(w in HINGLISH_MARKERS for w in words) / len(words)


def english_score(text: str) -> float:
    words = [w.lower() for w in re.findall(r"[A-Za-z']+", text)]
    if not words:
        return 0.0
    return sum(w in _EN_COMMON for w in words) / len(words)


def detect_lang(text: str) -> str:
    """'hi' for Devanagari or romanized Hindi/Hinglish, else 'en'."""
    if is_hindi(text):
        return "hi"
    words = re.findall(r"[A-Za-z]+", text)
    if not words:
        return "hi" if DEVANAGARI.search(text) else "en"
    hits = sum(w.lower() in HINGLISH_MARKERS for w in words)
    if hits >= 2 or (hits and len(words) <= 3) or hits / len(words) >= 0.2:
        return "hi"
    return "en"


def is_romanized_hindi(text: str) -> bool:
    """Hindi written in Latin letters (what we must NOT send to the Hindi voice)."""
    return not DEVANAGARI.search(text) and detect_lang(text) == "hi"


def clean_for_speech(text: str) -> str:
    """Strip markdown/emoji/URLs so TTS does not read symbols out loud."""
    t = _URL.sub(" link ", text)
    t = _EMOJI.sub(" ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)  # markdown links -> label
    t = re.sub(r"`{1,3}[^`]*`{1,3}", lambda m: m.group(0).strip("`"), t)
    t = re.sub(r"[*_#>|~`]+", " ", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"^\s*\d+[.)]\s+", "", t, flags=re.M)
    t = t.replace("°C", " degree Celsius").replace("°", " degree")
    t = t.replace("&", " and ") if not is_hindi(t) else t.replace("&", " और ")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


# ---------------------------------------------------------------------------
# streaming sentence chunker
# ---------------------------------------------------------------------------
class SentenceChunker:
    """Accumulates streamed LLM text and emits speakable chunks ASAP.

    First chunk (so audio starts quickly), in order of preference:
      * a sentence end after 3..``first_sent_max_words`` words (a 1-2 word sentence like "Hello!" is
        merged with the next one: Supertonic sounds flat on very short inputs), or
      * a comma/semicolon after at least ``first_min_words`` (and at most 12) words, or
      * a hard cut after ``first_max_words`` complete words.
    Later chunks prefer full sentences and break at a comma only when very long.
    ``first_min`` (characters) is accepted for backwards compatibility and ignored.
    """

    def __init__(self, first_min: int | None = None, soft_max: int = 180, *,
                 first_min_words: int = 4, first_max_words: int = 10, first_sent_max_words: int = 18,
                 first_sent_min_words: int = 3):
        self.buf = ""
        self.first = True
        self.soft_max = soft_max
        self.first_min_words = first_min_words
        self.first_max_words = max(first_min_words, first_max_words)
        self.first_sent_max_words = first_sent_max_words
        self.first_sent_min_words = first_sent_min_words

    @staticmethod
    def _nwords(s: str) -> int:
        return len(_WORD.findall(s))

    def _first_cut(self) -> int | None:
        buf = self.buf
        cands = [(m.end(), True) for m in _SENT_END.finditer(buf)]
        cands += [(m.end(), False) for m in _SOFT_BREAK.finditer(buf)]
        for end, is_sentence in sorted(cands):
            n = self._nwords(buf[:end])
            if is_sentence and self.first_sent_min_words <= n <= self.first_sent_max_words:
                return end
            if not is_sentence and self.first_min_words <= n <= 12:
                return end
            if n > self.first_sent_max_words:
                break
        complete = [m for m in _WORD.finditer(buf) if m.end() < len(buf)]
        if len(complete) >= self.first_max_words:
            return complete[self.first_max_words - 1].end()
        return None

    def _emit(self, cut: int, out: list[str]) -> None:
        piece = self.buf[:cut].strip()
        self.buf = self.buf[cut:]
        if piece:
            out.append(piece)
            self.first = False

    def push(self, delta: str) -> list[str]:
        self.buf += delta
        out: list[str] = []
        while self.buf.strip():
            if self.first:
                cut = self._first_cut()
                if cut is None:
                    break
                self._emit(cut, out)
                continue
            m = _SENT_END.search(self.buf)
            if m:
                self._emit(m.end(), out)
                continue
            if len(self.buf) >= self.soft_max:
                soft = None
                for sm in _SOFT_BREAK.finditer(self.buf):
                    if sm.end() >= 20:
                        soft = sm
                        break
                if soft is not None:
                    self._emit(soft.end(), out)
                    continue
                if len(self.buf) > self.soft_max * 1.5:
                    sp = self.buf.rfind(" ", 0, self.soft_max)
                    if sp > 0:
                        self._emit(sp, out)
                        continue
            break
        return out

    def flush(self) -> list[str]:
        rest = self.buf.strip()
        self.buf = ""
        return [rest] if rest else []


# ---------------------------------------------------------------------------
# transcript hygiene
# ---------------------------------------------------------------------------
# Whisper tends to hallucinate these on silence / noise.
_HALLUCINATIONS = {
    "", "you", "thank you", "thank you.", "thanks", "thanks for watching", "thanks for watching!",
    "thank you for watching", "thank you for watching.", "please subscribe", "subscribe",
    "like and subscribe", "see you next time", "bye", "bye.", "bye bye", ".", "music", "[music]",
    "(music)", "applause", "[applause]", "silence", "[silence]", "subtitles by the amara.org community",
    "shukriya", "dhanyavaad", "dhanyawad", "please like and subscribe",
}
_HALLUCINATION_SUBSTR = ("amara.org", "subtitles by", "transcribed by", "www.", "thanks for watching")


def is_garbage_transcript(text: str) -> bool:
    t = text.strip().lower()
    t_simple = re.sub(r"[^\w\s']", "", t).strip()
    if t in _HALLUCINATIONS or t_simple in _HALLUCINATIONS:
        return True
    if len(re.sub(r"\W", "", t)) < 2:
        return True
    if any(s in t for s in _HALLUCINATION_SUBSTR):
        return True
    words = t_simple.split()
    if len(words) >= 6 and len(set(words)) / len(words) < 0.3:  # "haan haan haan haan haan haan"
        return True
    return False


_EN_NUM = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "half": None,
}
_HI_NUM = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "baarah": 12, "pandrah": 15,
    "bees": 20, "tees": 30, "chalis": 40, "chaalis": 40, "pachas": 50, "pachaas": 50,
}
_UNITS = (r"(?:minutes?|mins?|hours?|hrs?|seconds?|secs?|days?|weeks?|months?|years?|o'clock|"
          r"baje|minat|minute|ghante|ghanta|din|hafte|mahine|saal|degree|degrees|overs?|runs?|wickets?)")
_EN_NUM_RE = re.compile(
    r"\b((?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)[\s-](?:one|two|three|four|five|six|"
    r"seven|eight|nine)|" + "|".join(k for k in _EN_NUM if _EN_NUM[k] is not None) + r")\s+(?=" + _UNITS + r"\b)",
    re.I,
)
_HI_NUM_RE = re.compile(r"\b(" + "|".join(_HI_NUM) + r")\s+(?=" + _UNITS + r"\b)", re.I)


def _en_words_to_int(s: str) -> int:
    parts = re.split(r"[\s-]+", s.lower())
    return sum(_EN_NUM[p] or 0 for p in parts)


def normalize_transcript(text: str) -> str:
    """Light cleanup before the LLM: whitespace, casing, spelled numbers before units
    ("ten minutes" -> "10 minutes", "das minute" -> "10 minute"), Devanagari digits."""
    t = re.sub(r"\s+", " ", text).strip()
    if not t:
        return t
    t = t.translate(_HI_DIGITS)
    t = _EN_NUM_RE.sub(lambda m: f"{_en_words_to_int(m.group(1))} ", t)
    t = _HI_NUM_RE.sub(lambda m: f"{_HI_NUM[m.group(1).lower()]} ", t)
    t = re.sub(r"\bi\b", "I", t) if detect_lang(t) == "en" else t
    if t[0].isalpha() and t[0].islower():
        t = t[0].upper() + t[1:]
    return t


def apply_hotwords(text: str, hotwords: list[str], cutoff: float = 0.82) -> str:
    """Snap near-miss words to the custom vocabulary ("Sathi" -> "Saathi", "Banglore" -> "Bangalore")."""
    single = [h for h in hotwords if h and " " not in h]
    if not single or not text:
        return text
    lowers = {h.lower(): h for h in single}

    def fix(m: re.Match) -> str:
        w = m.group(0)
        lw = w.lower()
        if lw in lowers:
            return lowers[lw]
        if len(lw) < 4 or lw in _EN_COMMON or lw in HINGLISH_MARKERS:
            return w
        best = difflib.get_close_matches(lw, list(lowers), n=1, cutoff=cutoff)
        return lowers[best[0]] if best else w

    return re.sub(r"[A-Za-z]+", fix, text)
