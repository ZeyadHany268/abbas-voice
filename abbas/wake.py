"""Wake-word detection.

How it works: a cheap energy VAD cuts the microphone stream into short
utterances, a *tiny* Whisper model transcribes each one, and this module
decides whether that transcript was the wake word.

The rule that keeps ordinary conversation from waking the assistant: the name
has to stand alone ("عباس" and nothing else), or be the first word with a
command verb right after it ("عباس افتح يوتيوب"). Anywhere else in a sentence
the name is ignored, so "رحت مع عباس امبارح" never triggers.

Everything here is pure Python so it can be tested without a microphone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .text_ar import normalize, normalize_token

# Every phrase that wakes the assistant. Add or remove them with
#   --set wake.phrases=عباس|يا عباس|فوق يا عباس|بت يا بوسي
DEFAULT_PHRASES: tuple[str, ...] = ("عباس", "يا عباس", "فوق يا عباس", "بت يا بوسي")

# Spelling variants that Whisper realistically produces for "عباس".
DEFAULT_NAME_FORMS: tuple[str, ...] = (
    "عباس",
    "عباص",
    "عباسه",
    "عباسي",
    "اباس",
    "اباص",
    # what the tiny model actually produced when tested on real Arabic audio
    "ابس",
    "ابص",
    "عبص",
    "عبس",
    "abbas",
    "abbass",
    "abas",
    "abbase",
    "abbasi",
)

# Noise words that can precede the name in speech ("يا عباس", "امم عباس").
# Greetings live here too, because people say "صباح الخير يا عباس افتح
# يوتيوب" and the name comes fourth. Only these may precede the name; anything
# else means the name is part of a sentence and must be ignored.
LEADING_FILLERS: tuple[str, ...] = (
    "يا", "هيا", "هي", "امم", "همم", "ام", "طب", "ايه", "ايوة", "ايووه",
    "صباح", "الخير", "مساء", "النور", "صباحو", "مساءو",
    "ازيك", "ازيكو", "اخبارك", "اهلا", "مرحبا", "هلا", "هاي", "السلام", "عليكم",
)

# First words that mean "a command follows". Kept in sync with abbas.nlu.
COMMAND_TRIGGERS: tuple[str, ...] = (
    "افتح", "فتح", "شغل", "ابدا", "start", "open", "روح", "ادخل", "خدني", "يلا",
    "ابحث", "دور", "سيرش", "فتش", "search", "اكتب", "اكتبلي", "type",
    "نبهني", "فكرني", "ذكرني", "نبه", "مؤقت", "عد", "بعد", "timer", "remind",
    "نفذ", "نفذلي", "رن", "execute", "run",
    "علي", "زود", "ارفع", "كبر", "وطي", "نزل", "اخفض", "قلل", "اكتم", "كتم",
    "الغي", "فك", "خلي", "خليلي", "اضبط", "حط", "set",
    "صور", "سكرين", "screenshot", "خد", "هات", "فوتو", "photo",
    "امسح", "احذف", "delete", "remove",
    "اقفل", "اطفي", "ريستارت", "ريستار", "restart", "shutdown",
    "الساعه", "الوقت", "التاريخ", "بلاي", "بوز", "وقف", "play", "pause",
    "اسكت", "نام", "خلصنا", "كفايه", "سلام", "مساعده", "help", "تاني", "كرر",
    "ازيك", "عامل", "صباح", "مساء", "هاي", "اهلا", "الاوامر", "انت",
    # commands that start with a verb we have not listed yet
    "اعمل", "افتحلي", "شغلي", "اكتبلي", "وريني", "قولي", "ساعدني", "اشرح", "فسر",
    # questions people actually ask out loud
    "ايه", "ليه", "فين", "امتي", "ازاي", "مين", "كام", "هل", "ممكن", "عايز",
)


@dataclass
class WakeMatch:
    matched: bool
    command: str = ""
    name: str = ""
    reason: str = ""


def _pairs(text: str) -> list[tuple[str, str]]:
    pairs = []
    for word in text.split():
        norm = normalize_token(word)
        if norm:
            pairs.append((word, norm))
    return pairs


# The name has to be the first word that is not a filler or a greeting.
# Greetings are recognised approximately, because "صباح الخير" comes back as
# "صلاح الخير" often enough to matter.
NAME_SEARCH_TOKENS = 1


def _edit_distance(a: str, b: str, limit: int = 2) -> int:
    """Levenshtein distance, stopping early once it is over ``limit``."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        if min(current) > limit:
            return limit + 1
        previous = current
    return previous[-1]


def _is_filler(token: str) -> bool:
    """A filler, allowing one misheard letter in the longer ones.

    Whisper writes "صباح الخير" as "صلاح الخير" often enough that an exact list
    of greetings is not enough. Short fillers stay exact: "ام" and "هم" are one
    letter apart and mean different things.
    """
    if token in LEADING_FILLERS:
        return True
    if len(token) < 4:
        return False
    return any(_edit_distance(token, filler, limit=1) <= 1 for filler in LEADING_FILLERS if len(filler) >= 4)


def _phrase_tokens(phrase: str) -> list[str]:
    return [normalize_token(word) for word in str(phrase).split() if normalize_token(word)]


def _token_matches(spoken: str, wanted: str, name_forms: tuple[str, ...]) -> bool:
    """Did he say this word of the phrase?

    The name gets two letters of slack because the model never spells it the
    same way twice. Other words in a phrase get one, and only when they are
    long enough for one edit to be a typo rather than a different word.
    """
    if spoken == wanted:
        return True
    if wanted in name_forms or _is_name(wanted, name_forms):
        return _is_name(spoken, name_forms)
    if len(wanted) >= 4 and len(spoken) >= 4:
        return _edit_distance(spoken, wanted, limit=1) <= 1
    return False


def _is_name(token: str, name_forms: tuple[str, ...]) -> bool:
    """Exact spelling first, then a near miss.

    Whisper writes this name differently almost every time - عبست, عباص, ابس -
    and a fixed list can never be complete. A four letter name that starts with
    عب or اب and is two edits away is the same word in practice.
    """
    if token in name_forms:
        return True
    if len(token) < 3 or len(token) > 6:
        return False
    if not token.startswith(("عب", "اب", "عا")):
        return False
    return any(_edit_distance(token, form) <= 2 for form in name_forms if len(form) >= 3)


def match(
    text: str,
    name_forms: tuple[str, ...] = DEFAULT_NAME_FORMS,
    command_triggers: tuple[str, ...] = COMMAND_TRIGGERS,
    allow_name_alone: bool = True,
    name_search_tokens: int = NAME_SEARCH_TOKENS,
    phrases: tuple[str, ...] | list[str] | None = None,
) -> WakeMatch:
    """Decide whether ``text`` addresses the assistant, and what follows."""
    if not text or not text.strip():
        return WakeMatch(False, reason="empty")

    pairs = _pairs(text)
    if not pairs:
        return WakeMatch(False, reason="empty")

    forms = tuple(normalize(f) for f in name_forms)
    triggers = tuple(normalize(t) for t in command_triggers)

    index = 0
    while index < len(pairs) and _is_filler(pairs[index][1]):
        index += 1
    if index >= len(pairs):
        return WakeMatch(False, reason="fillers only")

    starts = [index] if index == 0 else [index, 0]
    for start in starts:
      for phrase in phrases or DEFAULT_PHRASES:
        wanted = _phrase_tokens(phrase)
        if not wanted or start + len(wanted) > len(pairs):
            continue
        if not all(
            _token_matches(pairs[start + offset][1], wanted[offset], forms)
            for offset in range(len(wanted))
        ):
            continue
        name = " ".join(wanted)
        remainder = pairs[start + len(wanted) :]
        if not remainder:
            if allow_name_alone:
                return WakeMatch(True, command="", name=name, reason="name alone")
            return WakeMatch(False, reason="name alone not allowed")

        first_next = remainder[0][1]
        follows_command = any(first_next == t or first_next.startswith(t) for t in triggers)
        if not follows_command:
            return WakeMatch(False, reason="name followed by talk")

        command = " ".join(word for word, _ in remainder)
        return WakeMatch(True, command=command, name=name, reason="name + command")

    return WakeMatch(False, reason="no wake phrase")


def _phrases_from(value) -> tuple[str, ...]:
    """A list from config, or "عباس|يا عباس" from a --set line."""
    if isinstance(value, (list, tuple)):
        items = [str(item).strip() for item in value]
    elif isinstance(value, str):
        items = [item.strip() for item in re.split(r"[|,]", value)]
    else:
        items = []
    items = [item for item in items if item]
    return tuple(items) or DEFAULT_PHRASES


class WakeMatcher:
    """Thin wrapper around :func:`match` bound to the user's config."""

    def __init__(self, config=None, name_forms: tuple[str, ...] | None = None):
        self.name_forms = name_forms or DEFAULT_NAME_FORMS
        self.allow_name_alone = True
        self.phrases: tuple[str, ...] = DEFAULT_PHRASES
        if config is not None:
            forms = config.get("wake.name_forms") or []
            if forms:
                self.name_forms = tuple(dict.fromkeys((*forms, *self.name_forms)))
            self.allow_name_alone = bool(config.get("wake.allow_name_alone", True))
            self.phrases = _phrases_from(config.get("wake.phrases"))

    def name_first(self, text: str) -> bool:
        """Is the name among the first words, whatever follows it?"""
        pairs = _pairs(text)
        if not pairs:
            return False
        forms = tuple(normalize(f) for f in self.name_forms)
        index = 0
        while index < len(pairs) and _is_filler(pairs[index][1]):
            index += 1
        if index >= len(pairs):
            return False
        for phrase in self.phrases:
            wanted = _phrase_tokens(phrase)
            if not wanted or index + len(wanted) > len(pairs):
                continue
            if all(
                _token_matches(pairs[index + offset][1], wanted[offset], forms)
                for offset in range(len(wanted))
            ):
                return True
        return False

    def check(self, text: str) -> WakeMatch:
        return match(
            text,
            name_forms=self.name_forms,
            allow_name_alone=self.allow_name_alone,
            phrases=self.phrases,
        )
