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

from dataclasses import dataclass

from .text_ar import normalize, normalize_token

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
LEADING_FILLERS: tuple[str, ...] = ("يا", "هيا", "هي", "امم", "همم", "ام", "طب", "ايه", "ايوة")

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


def _is_name(token: str, name_forms: tuple[str, ...]) -> bool:
    return token in name_forms


def match(
    text: str,
    name_forms: tuple[str, ...] = DEFAULT_NAME_FORMS,
    command_triggers: tuple[str, ...] = COMMAND_TRIGGERS,
    allow_name_alone: bool = True,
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
    while index < len(pairs) and pairs[index][1] in LEADING_FILLERS:
        index += 1
    if index >= len(pairs):
        return WakeMatch(False, reason="fillers only")

    word, norm = pairs[index]
    if not _is_name(norm, forms):
        return WakeMatch(False, reason="name not first")

    remainder = pairs[index + 1 :]
    if not remainder:
        if allow_name_alone:
            return WakeMatch(True, command="", name=norm, reason="name alone")
        return WakeMatch(False, reason="name alone not allowed")

    first_next = remainder[0][1]
    follows_command = any(first_next == t or first_next.startswith(t) for t in triggers)
    if not follows_command:
        return WakeMatch(False, reason="name followed by talk")

    command = " ".join(word for word, _ in remainder)
    return WakeMatch(True, command=command, name=norm, reason="name + command")


class WakeMatcher:
    """Thin wrapper around :func:`match` bound to the user's config."""

    def __init__(self, config=None, name_forms: tuple[str, ...] | None = None):
        self.name_forms = name_forms or DEFAULT_NAME_FORMS
        self.allow_name_alone = True
        if config is not None:
            forms = config.get("wake.name_forms") or []
            if forms:
                self.name_forms = tuple(dict.fromkeys((*forms, *self.name_forms)))
            self.allow_name_alone = bool(config.get("wake.allow_name_alone", True))

    def name_first(self, text: str) -> bool:
        """Is the very first word the name, whatever follows it?"""
        pairs = _pairs(text)
        if not pairs:
            return False
        forms = tuple(normalize(f) for f in self.name_forms)
        index = 0
        while index < len(pairs) and pairs[index][1] in LEADING_FILLERS:
            index += 1
        if index >= len(pairs):
            return False
        return _is_name(pairs[index][1], forms)

    def check(self, text: str) -> WakeMatch:
        return match(
            text,
            name_forms=self.name_forms,
            allow_name_alone=self.allow_name_alone,
        )
