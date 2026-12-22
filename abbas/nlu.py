"""The fast, local path: Arabic sentence -> intent.

No model is involved here. These rules cover the commands people actually say
("افتح يوتيوب", "نبهني بعد عشر دقايق", "علي الصوت"), which is why the assistant
still works with no API key and no internet.

Anything the rules cannot place comes back as ``kind="ask"`` and is handed to
the LLM when one is configured.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import apps
from .text_ar import HUNDREDS, ONES, TENS, normalize, parse_quantity

__all__ = ["Intent", "parse", "describe_kinds", "KINDS"]

KINDS = (
    "open_app", "open_site", "search_web", "search_site", "type_text",
    "run_command", "volume", "screenshot", "timer", "cancel_timer", "time", "date", "media",
    "lock", "shutdown", "restart", "delete", "send", "stop", "help",
    "greeting", "repeat", "ask",
)


@dataclass
class Intent:
    kind: str
    raw: str = ""
    target: str = ""
    arg: str = ""
    number: float | None = None
    unit: str = ""
    extra: dict = field(default_factory=dict)

    def describe(self) -> str:
        """One Arabic line, used for dry runs, logs and spoken feedback."""
        kind = self.kind
        if kind == "open_app":
            return f"أفتح برنامج {self.target}"
        if kind == "open_site":
            url = self.extra.get("url") or ""
            return f"أفتح موقع {self.target}" + (f" ({url})" if url else "")
        if kind == "search_web":
            return f"أبحث في جوجل عن: {self.arg}"
        if kind == "search_site":
            return f"أبحث في {self.target} عن: {self.arg}"
        if kind == "type_text":
            return f"أكتب: {self.arg}"
        if kind == "run_command":
            return f"أنفذ الأمر: {self.arg}"
        if kind == "volume":
            action = self.extra.get("action", "")
            if action == "set":
                return f"أخلي الصوت {int(self.number or 0)}%"
            return {
                "up": "أعلي الصوت",
                "down": "أوطي الصوت",
                "mute": "أكتم الصوت",
                "unmute": "أشغل الصوت",
            }.get(action, "أعدل الصوت")
        if kind == "screenshot":
            return "أصور الشاشة"
        if kind == "timer":
            return f"أعمل مؤقت {self.extra.get('spoken_duration', self.unit)}"
        if kind == "time":
            return "أقولك الساعة كام"
        if kind == "date":
            return "أقولك تاريخ النهارده"
        if kind == "media":
            return "أشغل أو أوقف الوسائط"
        if kind == "lock":
            return "أقفل الشاشة"
        if kind == "shutdown":
            return "أقفل الجهاز"
        if kind == "restart":
            return "أعمل ريستارت للجهاز"
        if kind == "delete":
            return f"أمسح {self.target}"
        if kind == "send":
            return f"أبعت: {self.arg}"
        if kind == "stop":
            return "أرجع أنام وأستنى اسمي"
        if kind == "help":
            return "أقولك تقدر تقولي إيه"
        if kind == "greeting":
            return "أرد على التحية"
        if kind == "repeat":
            return "أعيد آخر حاجة قلتها"
        return "أسأل الذكاء الاصطناعي"


def describe_kinds() -> str:
    return ", ".join(KINDS)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

_CONNECTORS = ("عن", "علي", "في", "علي جوجل", "في جوجل", "علي النت", "في النت", "about", "for")

_HINTS = {
    "موقع": "site", "الموقع": "site", "صفحه": "site", "الصفحه": "site",
    "site": "site", "website": "site",
    "برنامج": "app", "البرنامج": "app", "ابليكيشن": "app", "الابليكيشن": "app",
    "ابلكيشن": "app", "تطبيق": "app", "التطبيق": "app", "app": "app",
    "فولدر": "folder", "الفولدر": "folder", "folder": "folder",
    "ملف": "file", "الملف": "file", "file": "file",
}

OPEN_RE = re.compile(
    r"^(?:افتح|فتح|افتحلي|شغل|ابدا|start|open|روح علي|روح|ادخل علي|ادخل|خدني علي|خدني|يلا علي)\s+(.+)$"
)
SEARCH_RE = re.compile(r"^(?:ابحث|دور|سيرش|فتش|search|جوجل|google)\s+(.+)$")
TYPE_RE = re.compile(r"^(?:اكتب|اكتبلي|اكتب لي|type)\s+(.+)$")
RUN_RE = re.compile(
    r"^(?:نفذ|نفذلي|شغل امر|شغل كوماند|اعمل امر|رن|execute|run command|run)\s+(.+)$"
)
DELETE_RE = re.compile(r"^(?:امسح|احذف|امسحلي|delete|remove)\s+(.+)$")

STOP_WORDS = ("اسكت", "اسكتي", "نام", "خلصنا", "كفايه", "سلام", "باي", "شكرا", "وقف")
HELP_WORDS = ("بتعمل ايه", "تعمل ايه", "المساعده", "مساعده", "help", "الاوامر", "بتعرف تعمل ايه", "تقدر تعمل ايه")
GREETING_WORDS = ("ازيك", "عامل ايه", "اخبارك", "صباح الخير", "مساء الخير", "هاي", "اهلا", "hello", "hi")
REPEAT_WORDS = ("تاني", "قول تاني", "كرر", "اعد", "repeat")

VOLUME_UP = re.compile(r"^(?:علي|زود|ارفع|كبر|اعلي|increase|volume up)\s*(?:شويه|شوية)?\s*(?:الصوت|صوت|volume)?$")
VOLUME_DOWN = re.compile(r"^(?:وطي|نزل|اخفض|قلل|صغر|decrease|volume down)\s*(?:شويه|شوية)?\s*(?:الصوت|صوت|volume)?$")
VOLUME_MUTE = re.compile(r"^(?:اكتم|كتم|mute)\s*(?:الصوت|صوت)?$")
VOLUME_UNMUTE = re.compile(r"^(?:الغي الكتم|فك الكتم|شغل الصوت|رجع الصوت|unmute)$")
VOLUME_SET = re.compile(r"^(?:خلي|خليلي|اضبط|حط|set)\s*(?:الصوت|صوت|volume)\s*(?:علي|عند|ب|علي قد ايه)?\s*(\d{1,3})$")
VOLUME_SET_ALT = re.compile(r"^(?:الصوت|صوت)\s*(?:علي|عند|ب)?\s*(\d{1,3})$")

_UNIT_TOKENS = sorted(
    set(
        list(ONES) + list(TENS) + list(HUNDREDS)
        + ["نص", "نصف", "ربع"]
    ),
    key=len,
    reverse=True,
)
DURATION_RE = re.compile(
    r"(\d+(?:[.,]\d+)?|" + "|".join(_UNIT_TOKENS) + r")\s*"
    r"(ثانيه|ثواني|ثوان|دقيقه|دقايق|دقائق|دقيقتين|ساعه|ساعات|ساعتين|"
    r"second|seconds|minute|minutes|hour|hours)"
)

UNIT_NAME = {
    "ثانيه": "ثانية", "ثواني": "ثانية", "ثوان": "ثانية", "second": "ثانية", "seconds": "ثانية",
    "دقيقه": "دقيقة", "دقايق": "دقيقة", "دقائق": "دقيقة", "minute": "دقيقة", "minutes": "دقيقة",
    "ساعه": "ساعة", "ساعات": "ساعة", "hour": "ساعة", "hours": "ساعة",
}
UNIT_FACTOR = {"ثانية": 1, "دقيقة": 60, "ساعة": 3600}

TIME_PHRASES = ("الساعه كام", "كام الساعه", "الوقت كام", "الوقت ايه", "الساعه ايه", "what time")
DATE_PHRASES = ("التاريخ", "تاريخ النهارده", "النهارده كام", "انهارده كام", "تاريخ اليوم", "what date", "todays date")

MEDIA_PHRASES = (
    "شغل الموسيقي", "وقف الموسيقي", "شغل الاغنيه", "وقف الاغنيه", "بلاي", "بوز",
    "شغل الفيديو", "وقف الفيديو", "play", "pause", "شغل الاغاني", "وقف الاغاني",
)

LOCK_PHRASES = ("اقفل الشاشه", "قفل الشاشه", "اقفل الكمبيوتر والشاشه", "lock")
SHUTDOWN_PHRASES = ("اقفل الكمبيوتر", "اقفل الجهاز", "اطفي الكمبيوتر", "اطفي الجهاز", "shutdown", "سيب الجهاز")
RESTART_PHRASES = ("ريستارت", "ريستار", "اعاده تشغيل", "عيد تشغيل", "restart", "reboot")
SCREENSHOT_PHRASES = ("سكرين", "screenshot", "صور الشاشه", "خد صوره", "صوره للشاشه", "شاشه صوره")


def _arg(raw: str, norm: str, match: re.Match) -> str:
    """Slice the original (diacritic-free) text that follows the trigger."""
    if match.lastindex is None:
        return ""
    before = norm[: match.start(1)]
    skip = len(before.split())
    return " ".join(raw.split()[skip:]).strip()


def _strip_connectors(text: str) -> str:
    words = text.split()
    while words and normalize(words[0]) in _CONNECTORS:
        words.pop(0)
    return " ".join(words).strip()


def _strip_hint(text: str) -> tuple[str, str]:
    """('موقع', 'يوتيوب') -> ('site', 'يوتيوب')"""
    words = text.split()
    if words:
        hint = _HINTS.get(normalize(words[0]))
        if hint:
            return hint, " ".join(words[1:]).strip()
    return "", text.strip()


DUAL_DURATIONS = {"دقيقتين": (120.0, "دقيقة", "دقيقتين"), "ساعتين": (7200.0, "ساعة", "ساعتين")}


def _duration_seconds(norm_text: str) -> tuple[float | None, str, str]:
    """Return (seconds, unit name, spoken duration)."""
    for token, (seconds, unit, spoken) in DUAL_DURATIONS.items():
        if token in norm_text.split() or f" {token}" in norm_text:
            return seconds, unit, spoken
    match = DURATION_RE.search(norm_text)
    if not match:
        # "نبهني بعد ساعة" - a bare unit means one of it
        for token in norm_text.split():
            unit = UNIT_NAME.get(token, "")
            if unit:
                return float(UNIT_FACTOR[unit]), unit, _spoken_duration(1.0, unit)
        return None, "", ""
    unit_token = match.group(2)
    unit = UNIT_NAME.get(unit_token, "")
    if unit_token in {"دقيقتين", "ساعتين"}:
        value: float | None = 2.0
    else:
        value = parse_quantity(norm_text[: match.start(2)])
        if value is None:
            value = 1.0
    if not unit:
        return None, "", ""
    seconds = value * UNIT_FACTOR[unit]
    return seconds, unit, _spoken_duration(value, unit)


def _spoken_duration(value: float, unit: str) -> str:
    """Egyptian Arabic wording: 1 دقيقة, 2 دقيقتين, 10 دقايق."""
    if value != int(value):
        if unit == "ساعة" and value == 0.5:
            return "نص ساعة"
        if unit == "دقيقة" and value == 0.5:
            return "نص دقيقة"
        return f"{value} {unit}"
    count = int(value)
    if unit == "دقيقة":
        return {1: "دقيقة", 2: "دقيقتين"}.get(count, f"{count} دقايق")
    if unit == "ساعة":
        return {1: "ساعة", 2: "ساعتين"}.get(count, f"{count} ساعات")
    return {1: "ثانية", 2: "ثانيتين"}.get(count, f"{count} ثواني")


def _pretty_number(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return str(value)


def _volume_intent(text: str, norm: str) -> Intent | None:
    if VOLUME_UNMUTE.match(norm):
        return Intent("volume", raw=text, extra={"action": "unmute"})
    if VOLUME_MUTE.match(norm):
        return Intent("volume", raw=text, extra={"action": "mute"})
    if VOLUME_UP.match(norm):
        return Intent("volume", raw=text, extra={"action": "up"})
    if VOLUME_DOWN.match(norm):
        return Intent("volume", raw=text, extra={"action": "down"})
    match = VOLUME_SET.match(norm) or VOLUME_SET_ALT.match(norm)
    if match:
        level = int(match.group(1))
        if 0 <= level <= 100:
            return Intent("volume", raw=text, number=float(level), extra={"action": "set"})
    # "علي الصوت شويه" / "وطي الصوت شوية"
    if re.match(r"^(?:علي|ارفع|زود)\b.*\bالصوت\b", norm):
        return Intent("volume", raw=text, extra={"action": "up"})
    if re.match(r"^(?:وطي|نزل|اخفض|قلل)\b.*\bالصوت\b", norm):
        return Intent("volume", raw=text, extra={"action": "down"})
    return None


# --------------------------------------------------------------------------
# the parser
# --------------------------------------------------------------------------

def parse(text: str) -> Intent:
    """Turn an Arabic sentence into an :class:`Intent`."""
    raw = (text or "").strip()
    norm = normalize(raw)
    if not norm:
        return Intent("ask", raw=raw, arg=raw)

    words = norm.split()

    # 1. go back to sleep ------------------------------------------------
    if norm in {normalize(w) for w in STOP_WORDS} or norm.startswith("اسكت"):
        return Intent("stop", raw=raw)

    # 2. what can you do --------------------------------------------------
    if any(phrase in norm for phrase in (normalize(p) for p in HELP_WORDS)):
        return Intent("help", raw=raw)

    # 3. greetings --------------------------------------------------------
    if norm in {normalize(w) for w in GREETING_WORDS}:
        return Intent("greeting", raw=raw)

    # 4. say that again ---------------------------------------------------
    if norm in {normalize(w) for w in REPEAT_WORDS}:
        return Intent("repeat", raw=raw)

    # 5. volume -----------------------------------------------------------
    volume = _volume_intent(raw, norm)
    if volume is not None:
        return volume

    # 6. timers -----------------------------------------------------------
    cancel_phrases = ("الغي المؤقت", "الغى المؤقت", "الغي التنبيه", "الغى التنبيه",
                      "الغي المنبه", "الغى المنبه", "وقف المؤقت", "قفل المؤقت",
                      "الغي التايمر", "cancel timer")
    if any(normalize(p) in norm for p in cancel_phrases):
        return Intent("cancel_timer", raw=raw)

    timer_triggers = ("نبهني", "فكرني", "ذكرني", "نبه", "مؤقت", "موقت", "timer", "remind", "بعد")
    if any(normalize(k) in norm for k in timer_triggers):
        seconds, unit, spoken = _duration_seconds(norm)
        if seconds:
            return Intent(
                "timer",
                raw=raw,
                number=seconds,
                unit=unit,
                extra={"spoken_duration": spoken},
            )

    # 7. screenshot -------------------------------------------------------
    if any(p in norm for p in (normalize(p) for p in SCREENSHOT_PHRASES)):
        return Intent("screenshot", raw=raw)

    # 8. delete -----------------------------------------------------------
    match = DELETE_RE.match(norm)
    if match:
        target = _strip_connectors(_arg(raw, norm, match))
        _, target = _strip_hint(target)
        return Intent("delete", raw=raw, target=target, arg=target)

    # 9. power ------------------------------------------------------------
    if any(p in norm for p in (normalize(p) for p in SHUTDOWN_PHRASES)):
        return Intent("shutdown", raw=raw)
    if any(p in norm for p in (normalize(p) for p in RESTART_PHRASES)):
        return Intent("restart", raw=raw)
    if norm in {"اقفل", "اقفل الشاشه", "قفل", "lock"} or any(
        p in norm for p in (normalize(p) for p in LOCK_PHRASES)
    ):
        return Intent("lock", raw=raw)

    # 10. shell command ---------------------------------------------------
    match = RUN_RE.match(norm)
    if match and len(words) > 1:
        return Intent("run_command", raw=raw, arg=_arg(raw, norm, match))

    # 11. typing ----------------------------------------------------------
    match = TYPE_RE.match(norm)
    if match and len(words) > 1:
        return Intent("type_text", raw=raw, arg=_arg(raw, norm, match))

    # 12. search on a specific site ---------------------------------------
    match = SEARCH_RE.match(norm)
    if match:
        tail = _arg(raw, norm, match)
        tail_norm = normalize(tail)
        for spec in apps.SITES:
            for alias in spec.names:
                alias_norm = normalize(alias)
                if not alias_norm:
                    continue
                pattern = r"^(?:في|علي)?\s*" + re.escape(alias_norm) + r"\s+(?:عن|علي|for|about)?\s*(.+)$"
                site_match = re.match(pattern, tail_norm)
                if site_match:
                    query_norm = site_match.group(1)
                    skip = len(tail_norm[: site_match.start(1)].split())
                    query = " ".join(tail.split()[skip:]).strip()
                    if query_norm and query:
                        return Intent(
                            "search_site",
                            raw=raw,
                            target=spec.key,
                            arg=query,
                            extra={"url": apps.site_search_url(spec, query)},
                        )
        query = _strip_connectors(tail)
        if query:
            return Intent("search_web", raw=raw, arg=query, target="google")
        return Intent("ask", raw=raw, arg=raw)

    # 13. media keys ------------------------------------------------------
    if any(p in norm for p in (normalize(p) for p in MEDIA_PHRASES)):
        return Intent("media", raw=raw)

    # 14. open something --------------------------------------------------
    match = OPEN_RE.match(norm)
    if match and len(words) > 1:
        target = _strip_connectors(_arg(raw, norm, match))
        hint, target = _strip_hint(target)
        if not target:
            return Intent("ask", raw=raw, arg=raw)

        domain = apps.looks_like_domain(target)
        site = apps.resolve_site(target)
        app = apps.find_app(target)

        if hint == "site":
            if site is not None:
                return Intent("open_site", raw=raw, target=site.key, extra={"url": site.url})
            if domain:
                return Intent(
                    "open_site", raw=raw,
                    target=domain.replace("https://", ""),
                    extra={"url": domain},
                )
            return Intent("open_site", raw=raw, target=target, extra={"url": ""})
        if hint == "app":
            if app is not None:
                return Intent("open_app", raw=raw, target=app.key, extra={"name": target})
            return Intent("open_app", raw=raw, target=target, extra={"name": target})
        if domain:
            spoken_target = domain.replace("https://", "").replace("http://", "")
            return Intent("open_site", raw=raw, target=spoken_target, extra={"url": domain})
        if site is not None and app is None:
            return Intent("open_site", raw=raw, target=site.key, extra={"url": site.url})
        if app is not None:
            return Intent("open_app", raw=raw, target=app.key, extra={"name": target})
        if site is not None:
            return Intent("open_site", raw=raw, target=site.key, extra={"url": site.url})
        return Intent("open_app", raw=raw, target=target, extra={"name": target})

    # 15. clock and calendar ---------------------------------------------
    if any(p in norm for p in (normalize(p) for p in TIME_PHRASES)):
        return Intent("time", raw=raw)
    if any(p in norm for p in (normalize(p) for p in DATE_PHRASES)):
        return Intent("date", raw=raw)

    # 16. anything else ---------------------------------------------------
    return Intent("ask", raw=raw, arg=raw)
