"""Deciding what is dangerous enough to ask about first.

Anything that deletes, overwrites, shuts down, sends on the user's behalf or
runs a shell command that could do real damage needs a spoken yes before it
happens. Everything else just runs and says what it did.
"""

from __future__ import annotations

import re

from .text_ar import normalize

DESTRUCTIVE_KINDS = frozenset({"delete", "shutdown", "restart", "send"})

# Command fragments that are never run without a confirmation, even when the
# user typed the command themselves.
DANGEROUS_COMMAND_PATTERNS: tuple[re.Pattern, ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bformat\s+[a-z]:",
        r"\bdiskpart\b",
        r"\bdel\s+/[a-z]*[sq]",
        r"\berase\s+/",
        r"\brd\s+/s",
        r"\brmdir\s+/s",
        r"remove-item\b.*-recurse",
        r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r",
        r"\bshutdown\b",
        r"\brestart-computer\b",
        r"\bstop-computer\b",
        r"\btaskkill\b",
        r"\breg\s+delete\b",
        r"\bnet\s+user\b",
        r"\bbcdedit\b",
        r"\bcipher\s+/w",
        r"\bvssadmin\b",
        r"\btakeown\b",
        r"\bicacls\b",
        r"\bmkfs\b",
        r"\bdd\s+if=",
        r"git\s+push\b.*--force",
        r"git\s+reset\s+--hard",
        r"git\s+clean\s+-[a-z]*f",
        r"\bnpm\s+publish\b",
        r"pip\s+uninstall\b",
        r"\bcurl\b.*\|\s*(?:bash|sh|zsh|iex|powershell)",
        r"\biwr\b.*\b(?:iex|invoke-expression)\b",
        r"powershell\b.*-(?:enc|encodedcommand)\b",
        r"\bdel\s+\*",
        r"\brm\s+-rf\s+/(?:\s|$)",
    )
)

YES_WORDS = frozenset(
    normalize(w)
    for w in (
        "ايوه", "ايوا", "أيوه", "نعم", "تمام", "ماشي", "اكد", "أكد", "اكيد",
        "موافق", "يلا", "اعمل", "نفذ", "yes", "y", "ok", "okay", "اوك", "اوكي",
        "بص", "الله ينور", "اكمل", "كمل", "confirm",
    )
)

NO_WORDS = frozenset(
    normalize(w)
    for w in (
        "لا", "لأ", "لاء", "بلاش", "الغاء", "الغي", "مش", "لا مش", "استني",
        "استنى", "بطل", "كفايه", "no", "n", "cancel", "stop", "متبلاش", "خلاص",
    )
)


def is_dangerous_command(command: str) -> bool:
    """True when a shell command matches the never-without-asking list."""
    text = command or ""
    return any(pattern.search(text) for pattern in DANGEROUS_COMMAND_PATTERNS)


def needs_confirmation(intent, config=None, from_llm: bool = False) -> bool:
    """Does this intent need a spoken yes before it runs?"""
    if config is not None and not config.get("behavior.confirm_destructive", True):
        return False

    kind = getattr(intent, "kind", "")
    if kind in DESTRUCTIVE_KINDS:
        return True
    if kind == "run_command":
        if from_llm:
            # A model wrote the command; never trust it with a shell.
            return True
        return is_dangerous_command(getattr(intent, "arg", ""))
    if kind == "type_text" and from_llm:
        return True
    return False


def confirmation_question(intent) -> str:
    """Arabic question spoken before a destructive action."""
    kind = getattr(intent, "kind", "")
    target = getattr(intent, "target", "") or getattr(intent, "arg", "")
    if kind == "delete":
        return f"متأكد إنك عايز أمسح {target}؟ ده هيروح سلة المحذوفات. قول أيوه أو لأ."
    if kind == "shutdown":
        return "متأكد إنك عايز أقفل الجهاز؟ قول أيوه أو لأ."
    if kind == "restart":
        return "متأكد إنك عايز أعمل ريستارت؟ قول أيوه أو لأ."
    if kind == "run_command":
        return f"الأمر ده ممكن يكون خطير: {target}. أنفذه؟ قول أيوه أو لأ."
    if kind == "send":
        return "متأكد إنك عايز أبعت ده؟ قول أيوه أو لأ."
    return "متأكد؟ قول أيوه أو لأ."


def is_yes(text: str) -> bool:
    words = normalize(text).split()
    if not words:
        return False
    if any(w in NO_WORDS for w in words):
        return False
    if any(w in YES_WORDS for w in words):
        return True
    joined = " ".join(words)
    return joined in YES_WORDS


def is_no(text: str) -> bool:
    words = normalize(text).split()
    if not words:
        return False
    if any(w in NO_WORDS for w in words):
        return True
    return " ".join(words) in NO_WORDS


def risk_label(intent) -> str:
    kind = getattr(intent, "kind", "")
    if kind in DESTRUCTIVE_KINDS:
        return "خطر"
    if kind == "run_command" and is_dangerous_command(getattr(intent, "arg", "")):
        return "خطر"
    return "آمن"


def first_dangerous_pattern(command: str) -> str:
    """Which rule matched, for the log file (never shown to the user)."""
    for pattern in DANGEROUS_COMMAND_PATTERNS:
        found = pattern.search(command or "")
        if found:
            return pattern.pattern
    return ""
