"""Arabic text helpers used by the rule engine and the wake-word matcher.

Pure standard library: no Windows imports, so everything here can be unit
tested on any machine.

The normalisation is deliberately lossy (ة -> ه, أ -> ا, ى -> ي ...). That is
what makes "يا عبّاس" and "يا عباس" and "ياعباس" match the same thing. Keep the
*original* text around when something has to be typed or spoken back.
"""

from __future__ import annotations

import re

__all__ = [
    "normalize",
    "normalize_token",
    "strip_diacritics",
    "to_ascii_digits",
    "parse_quantity",
    "words",
    "contains_any",
]

_DIACRITICS = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_TATWEEL = "\u0640"

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_PUNCT = re.compile(
    r"[!-/:-@\[-`{-~"
    r"\u060c\u061b\u061f\u066a-\u066d\u06d4"
    r"\u2018\u2019\u201c\u201d\u2013\u2014\u2026\u00ab\u00bb]+"
)

_LETTERS = {
    "\u0623": "\u0627",  # أ
    "\u0625": "\u0627",  # إ
    "\u0622": "\u0627",  # آ
    "\u0671": "\u0627",  # ٱ
    "\u0649": "\u064a",  # ى
    "\u0626": "\u064a",  # ئ
    "\u0624": "\u0648",  # ؤ
    "\u0629": "\u0647",  # ة
    "\ufefb": "\u0644\u0627",
    "\ufef7": "\u0644\u0627",
    "\ufef5": "\u0644\u0627",
}

# --- number words -------------------------------------------------------
ONES = {
    "صفر": 0, "واحد": 1, "واحده": 1, "واحدة": 1,
    "اتنين": 2, "اثنين": 2, "تنين": 2, "اثنتين": 2,
    "تلاته": 3, "ثلاثه": 3, "تلات": 3,
    "اربعه": 4, "اربع": 4,
    "خمسه": 5, "خمس": 5,
    "سته": 6, "ست": 6,
    "سبعه": 7, "سبع": 7,
    "تمانيه": 8, "ثمانيه": 8, "تمان": 8,
    "تسعه": 9, "تسع": 9,
    "عشره": 10, "عشر": 10,
    "حداشر": 11, "احداشر": 11, "حدعشر": 11,
    "اتناشر": 12, "اتنعشر": 12,
    "تلتاشر": 13, "تلاتاشر": 13,
    "اربعتاشر": 14, "اربعطاشر": 14,
    "خمستاشر": 15, "خمسطاشر": 15,
    "ستاشر": 16, "سطاشر": 16,
    "سبعتاشر": 17, "سبعطاشر": 17,
    "تمنتاشر": 18, "تمنطاشر": 18,
    "تسعتاشر": 19, "تسعطاشر": 19,
}
TENS = {
    "عشرين": 20, "عشرون": 20,
    "تلاتين": 30, "ثلاثين": 30, "تلاتيين": 30,
    "اربعين": 40, "خمسين": 50,
    "ستين": 60, "سبعين": 70,
    "تمانين": 80, "ثمانين": 80, "تمنين": 80,
    "تسعين": 90,
}
HUNDREDS = {
    "ميه": 100, "مئه": 100, "مايه": 100, "ميه": 100,
    "ميتين": 200, "مئتين": 200,
    "تلتميه": 300, "ثلاثميه": 300,
    "ربعميه": 400, "اربعميه": 400,
    "خمسميه": 500, "خمسمئه": 500,
    "ستميه": 600, "ستمئه": 600,
    "سبعميه": 700, "سبعمئه": 700,
    "تمنميه": 800, "ثمانميه": 800,
    "تسعميه": 900, "تسعمئه": 900,
}
FRACTIONS = {"نص": 0.5, "نصف": 0.5, "ربع": 0.25, "تلات تربع": 0.75}


def strip_diacritics(text: str) -> str:
    """Remove Arabic diacritics and the joining tatweel."""
    return _DIACRITICS.sub("", text).replace(_TATWEEL, "")


def to_ascii_digits(text: str) -> str:
    """Convert Arabic-Indic digits (٠١٢ and ۰۱۲) to ASCII digits."""
    return text.translate(_ARABIC_DIGITS)


def normalize_token(token: str) -> str:
    """Normalise a single whitespace-delimited token."""
    t = to_ascii_digits(strip_diacritics(token)).lower()
    t = "".join(_LETTERS.get(ch, ch) for ch in t)
    t = _PUNCT.sub("", t)
    return t


def normalize(text: str) -> str:
    """Normalise a whole utterance for keyword matching.

    Word order is preserved and words are only dropped when they were pure
    punctuation, so ``len(normalize(x).split())`` stays close to
    ``len(x.split())`` - the NLU layer relies on that to slice arguments out of
    the original text.
    """
    parts = [normalize_token(tok) for tok in text.split()]
    return " ".join(p for p in parts if p)


def words(text: str) -> list[str]:
    return normalize(text).split()


def contains_any(text: str, needles: tuple[str, ...] | list[str]) -> bool:
    norm = " " + normalize(text) + " "
    return any((" " + normalize(n) + " ") in norm for n in needles)


def _joined_number(tokens: list[str], index: int) -> tuple[int | None, int]:
    """Read "و<tens/ones>" that follows a number word ("خمسه وعشرين")."""
    if index >= len(tokens):
        return None, index
    token = tokens[index]
    if token == "و" and index + 1 < len(tokens):
        following = tokens[index + 1]
        if following in TENS:
            return TENS[following], index + 2
        if following in ONES:
            return ONES[following], index + 2
        return None, index
    if token.startswith("و") and len(token) > 1:
        following = token[1:]
        if following in TENS:
            return TENS[following], index + 1
        if following in ONES:
            return ONES[following], index + 1
    return None, index


def _number_at(tokens: list[str], index: int):
    """Return (value, next_index) for a number word starting at ``index``."""
    tok = tokens[index]
    if tok in HUNDREDS:
        value = HUNDREDS[tok]
        extra, nxt = _joined_number(tokens, index + 1)
        return (value + extra if extra is not None else value), nxt
    if tok in ONES:
        value = ONES[tok]
        extra, nxt = _joined_number(tokens, index + 1)
        if extra is not None and (extra >= 20 or value >= 20):
            return value + extra, nxt
        return value, index + 1
    if tok in TENS:
        return TENS[tok], index + 1
    return None, index


def parse_quantity(text: str) -> float | None:
    """Find the first quantity in ``text``.

    Understands ASCII digits (and Arabic-Indic ones), Egyptian Arabic number
    words ("خمسه وعشرين") and the fractions "نص"/"ربع".
    """
    norm = normalize(text)
    if not norm:
        return None
    digits = re.search(r"(\d+(?:[.,]\d+)?)", norm)
    if digits:
        return float(digits.group(1).replace(",", "."))
    tokens = norm.split()
    for i, tok in enumerate(tokens):
        if tok in FRACTIONS:
            return FRACTIONS[tok]
        value, nxt = _number_at(tokens, i)
        if value is not None:
            # "تلات تربع" (three quarters) is two words
            if i + 1 < len(tokens) and tokens[i + 1] == "تربع" and value == 3:
                return 0.75
            return float(value)
    return None
