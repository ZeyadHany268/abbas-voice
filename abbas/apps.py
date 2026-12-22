"""What عباس knows how to open: Windows apps, folders and websites.

The catalog is data, and turning a spoken name into a launch plan is a pure
function, so the whole thing can be tested (and dry-run) without Windows.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from .text_ar import normalize

__all__ = [
    "AppSpec",
    "SiteSpec",
    "LaunchPlan",
    "APPS",
    "SITES",
    "find_app",
    "resolve_site",
    "plan_launch",
    "site_search_url",
    "looks_like_domain",
    "start_menu_shortcuts",
]


@dataclass(frozen=True)
class AppSpec:
    key: str
    names: tuple[str, ...]
    command: tuple[str, ...] = ()
    uri: str = ""
    which: tuple[str, ...] = ()
    folder: str = ""


@dataclass(frozen=True)
class SiteSpec:
    key: str
    names: tuple[str, ...]
    url: str
    search: str = ""


@dataclass
class LaunchPlan:
    ok: bool
    description: str
    kind: str = ""          # exe | uri | which | lnk | folder | none
    command: tuple[str, ...] = ()
    target: str = ""
    source: str = ""        # catalog | which | start-menu

    def spoken(self) -> str:
        return self.description


APPS: tuple[AppSpec, ...] = (
    AppSpec("notepad", ("نوتباد", "المفكره", "مفكره", "notepad"), command=("notepad.exe",)),
    AppSpec("calculator", ("الاله الحاسبه", "الحاسبه", "اله حاسبه", "كالكوليتر", "calculator", "calc"), command=("calc.exe",)),
    AppSpec("paint", ("الرسام", "بينت", "paint", "mspaint"), command=("mspaint.exe",)),
    AppSpec("explorer", ("الملفات", "ماي كمبيوتر", "الكمبيوتر", "فايلات", "explorer", "my files"), command=("explorer.exe",)),
    AppSpec("cmd", ("التيرمنال", "الترمنال", "الموجه", "الكوماند", "cmd", "terminal", "command prompt"), which=("wt.exe", "cmd.exe")),
    AppSpec("powershell", ("باور شل", "powershell", "pwsh"), which=("pwsh.exe", "powershell.exe")),
    AppSpec("vscode", ("في اس كود", "فيجوال ستوديو كود", "الكود", "فى اس كود", "vs code", "vscode", "code"), which=("code.cmd", "code.exe")),
    AppSpec("chrome", ("كروم", "جوجل كروم", "كروميوم", "chrome", "google chrome"), which=("chrome.exe",)),
    AppSpec("edge", ("ايدج", "مايكروسوفت ايدج", "edge", "microsoft edge"), which=("msedge.exe",)),
    AppSpec("brave", ("بريف", "brave"), which=("brave.exe",)),
    AppSpec("firefox", ("فايرفوكس", "فيرفوكس", "firefox"), which=("firefox.exe",)),
    AppSpec("word", ("وورد", "الوورد", "word", "microsoft word"), which=("winword.exe",)),
    AppSpec("excel", ("اكسل", "الاكسل", "excel"), which=("excel.exe",)),
    AppSpec("powerpoint", ("بوربوينت", "باور بوينت", "powerpoint"), which=("powerpnt.exe",)),
    AppSpec("whatsapp", ("واتساب", "واتس اب", "whatsapp"), which=("whatsapp.exe",), uri="whatsapp:"),
    AppSpec("telegram", ("تليجرام", "تلجرام", "تيليجرام", "telegram"), which=("telegram.exe",)),
    AppSpec("spotify", ("سبوتيفاي", "سبوتي فاي", "spotify"), which=("spotify.exe",)),
    AppSpec("discord", ("ديسكورد", "discord"), which=("discord.exe",)),
    AppSpec("steam", ("ستيم", "steam"), which=("steam.exe",)),
    AppSpec("notion", ("نوشن", "نوشين", "notion"), which=("notion.exe",)),
    AppSpec("obs", ("او بي اس", "obs"), which=("obs64.exe", "obs32.exe")),
    AppSpec("postman", ("بوستمان", "postman"), which=("postman.exe",)),
    AppSpec("docker", ("دوكر", "docker", "docker desktop"), which=("docker desktop.exe",)),
    AppSpec("settings", ("الاعدادات", "اعدادات الويندوز", "settings"), uri="ms-settings:"),
    AppSpec("taskmanager", ("تاسك مانجر", "مدير المهام", "task manager"), command=("taskmgr.exe",)),
    AppSpec("control", ("لوحه التحكم", "لوحة التحكم", "control panel"), command=("control.exe",)),
    AppSpec("snipping", ("قصاصه الشاشه", "سنيبينج", "snipping tool"), uri="ms-screenclip:"),
    AppSpec("recyclebin", ("سله المحذوفات", "سلة المحذوفات", "recycle bin"), uri="shell:RecycleBinFolder"),
    AppSpec("devmgmt", ("مدير الاجهزه", "device manager"), command=("devmgmt.msc",)),
    AppSpec("services", ("الخدمات", "services"), command=("services.msc",)),
    AppSpec("store", ("المتجر", "مايكروسوفت ستور", "store", "microsoft store"), uri="ms-windows-store:"),
    AppSpec("camera", ("الكاميرا", "كاميرا", "camera"), uri="microsoft.windows.camera:"),
    AppSpec("clock", ("الساعه", "المنبه", "clock", "alarms"), uri="ms-clock:"),
    AppSpec("calendar", ("التقويم", "الكاليندر", "calendar"), uri="outlookcal:"),
    AppSpec("downloads", ("التحميلات", "فولدر التحميل", "downloads"), folder="Downloads"),
    AppSpec("documents", ("المستندات", "فولدر المستندات", "documents"), folder="Documents"),
    AppSpec("pictures", ("الصور", "فولدر الصور", "pictures"), folder="Pictures"),
    AppSpec("desktop", ("الديسكتوب", "سطح المكتب", "desktop"), folder="Desktop"),
    AppSpec("videos", ("الفيديوهات", "فولدر الفيديوهات", "videos"), folder="Videos"),
    AppSpec("music", ("الموسيقي", "فولدر الموسيقي", "music"), folder="Music"),
    AppSpec("projects", ("المشاريع", "فولدر المشاريع", "projects"), folder="Projects"),
)


SITES: tuple[SiteSpec, ...] = (
    SiteSpec("youtube", ("يوتيوب", "يو تيوب", "youtube", "yt"), "https://www.youtube.com",
             "https://www.youtube.com/results?search_query={q}"),
    SiteSpec("google", ("جوجل", "جوجل دوت كوم", "google"), "https://www.google.com",
             "https://www.google.com/search?q={q}"),
    SiteSpec("gmail", ("جيميل", "الجيميل", "الميل", "gmail", "mail"), "https://mail.google.com"),
    SiteSpec("drive", ("جوجل درايف", "درايف", "drive", "google drive"), "https://drive.google.com"),
    SiteSpec("docs", ("جوجل دوكس", "دوكس", "google docs"), "https://docs.google.com"),
    SiteSpec("facebook", ("فيسبوك", "فيس بوك", "facebook", "fb"), "https://www.facebook.com"),
    SiteSpec("messenger", ("ماسنجر", "ميسنجر", "messenger"), "https://www.messenger.com"),
    SiteSpec("whatsapp-web", ("واتساب ويب", "واتس اب ويب", "whatsapp web"), "https://web.whatsapp.com"),
    SiteSpec("instagram", ("انستجرام", "انستقرام", "انستا", "instagram", "insta"), "https://www.instagram.com"),
    SiteSpec("x", ("تويتر", "اكس", "twitter", "x"), "https://x.com"),
    SiteSpec("tiktok", ("تيك توك", "تيكتوك", "tiktok"), "https://www.tiktok.com"),
    SiteSpec("github", ("جيت هب", "جيتهاب", "github"), "https://github.com",
             "https://github.com/search?q={q}"),
    SiteSpec("linkedin", ("لينكدان", "لينكد ان", "linkedin"), "https://www.linkedin.com"),
    SiteSpec("chatgpt", ("شات جي بي تي", "شات جيبيتي", "chatgpt", "chat gpt"), "https://chatgpt.com"),
    SiteSpec("gemini", ("جيميني", "gemini"), "https://gemini.google.com"),
    SiteSpec("claude", ("كلود", "claude"), "https://claude.ai"),
    SiteSpec("vercel", ("فيرسل", "فيرسيل", "vercel"), "https://vercel.com/dashboard"),
    SiteSpec("netlify", ("نتليفاي", "netlify"), "https://app.netlify.com"),
    SiteSpec("supabase", ("سوبابيز", "سوباباس", "supabase"), "https://supabase.com/dashboard"),
    SiteSpec("trello", ("تريلو", "trello"), "https://trello.com"),
    SiteSpec("notion-web", ("نوشن ويب", "notion web"), "https://www.notion.so"),
    SiteSpec("stackoverflow", ("ستاك اوفر فلو", "ستاكوفر فلو", "stackoverflow"), "https://stackoverflow.com"),
    SiteSpec("mdn", ("ام دي ان", "mdn"), "https://developer.mozilla.org"),
    SiteSpec("npm", ("ان بي ام", "npm"), "https://www.npmjs.com"),
    SiteSpec("wikipedia", ("ويكيبيديا", "wikipedia", "wiki"), "https://ar.wikipedia.org",
             "https://ar.wikipedia.org/w/index.php?search={q}"),
    SiteSpec("reddit", ("ريديت", "reddit"), "https://www.reddit.com"),
    SiteSpec("netflix", ("نتفليكس", "netflix"), "https://www.netflix.com"),
    SiteSpec("spotify-web", ("سبوتيفاي ويب", "spotify web"), "https://open.spotify.com"),
    SiteSpec("amazon", ("امازون", "amazon"), "https://www.amazon.com"),
    SiteSpec("noon", ("نون", "noon"), "https://www.noon.com/egypt-ar/"),
    SiteSpec("coursera", ("كورسيرا", "coursera"), "https://www.coursera.org"),
    SiteSpec("udemy", ("يوديمي", "يودمي", "udemy"), "https://www.udemy.com"),
    SiteSpec("asu", ("جامعه عين شمس", "عين شمس", "asu"), "https://www.asu.edu.eg"),
    SiteSpec("translate", ("ترجمه جوجل", "جوجل ترانسليت", "translate"), "https://translate.google.com"),
    SiteSpec("weather", ("الطقس", "الجو", "weather"), "https://www.google.com/search?q=weather+cairo"),
    SiteSpec("news", ("الاخبار", "اخبار", "news"), "https://news.google.com"),
)


_KNOWN_TLDS = (
    "com", "net", "org", "io", "dev", "ai", "app", "co", "me", "eg", "edu",
    "gov", "info", "xyz", "sh", "so", "tv", "gg", "cloud", "site", "online",
    "store", "tech", "pro", "link", "live", "news", "blog", "page", "vercel.app",
)


def _score(query: str, candidate: str) -> float:
    return SequenceMatcher(None, query, candidate).ratio()


def find_app(name: str) -> AppSpec | None:
    """Best catalog match for a spoken app name (or None)."""
    query = normalize(name)
    if not query:
        return None
    query = query.replace(" ", "")
    best: tuple[float, AppSpec] | None = None
    for spec in APPS:
        for alias in spec.names:
            norm = normalize(alias).replace(" ", "")
            if not norm:
                continue
            if norm == query:
                return spec
            if norm in query or query in norm:
                score = 0.95
            else:
                score = _score(query, norm)
            if score >= 0.78 and (best is None or score > best[0]):
                best = (score, spec)
    return best[1] if best else None


def resolve_site(name: str) -> SiteSpec | None:
    """Best catalog match for a spoken site name (or None)."""
    query = normalize(name)
    if not query:
        return None
    query = query.replace(" ", "")
    best: tuple[float, SiteSpec] | None = None
    for spec in SITES:
        for alias in spec.names:
            norm = normalize(alias).replace(" ", "")
            if not norm:
                continue
            if norm == query:
                return spec
            if norm in query or query in norm:
                score = 0.93
            else:
                score = _score(query, norm)
            if score >= 0.8 and (best is None or score > best[0]):
                best = (score, spec)
    return best[1] if best else None


def site_search_url(site: SiteSpec, query: str) -> str:
    if site.search:
        from urllib.parse import quote_plus

        return site.search.format(q=quote_plus(query))
    from urllib.parse import quote_plus

    return "https://www.google.com/search?q=" + quote_plus(f"site:{site.url.split('//')[-1]} {query}")


def looks_like_domain(text: str) -> str | None:
    """'github.com' -> 'https://github.com'; anything else -> None.

    Uses the raw text: normalisation strips dots, and dots are the whole point.
    """
    candidate = (text or "").strip().lower().replace(" ", "")
    candidate = candidate.rstrip(".,!?؟،")
    if not re.match(r"^[a-z0-9][a-z0-9\-]*(\.[a-z0-9\-]+)+$", candidate):
        return None
    if candidate.endswith(".vercel.app"):
        return "https://" + candidate
    tld = candidate.rsplit(".", 1)[-1]
    if tld not in _KNOWN_TLDS:
        return None
    return "https://" + candidate


def start_menu_shortcuts() -> list[Path]:
    """Every Start Menu shortcut Windows can offer (empty off Windows)."""
    if os.name != "nt":
        return []
    roots = []
    program_data = os.environ.get("ProgramData")
    appdata = os.environ.get("APPDATA")
    if program_data:
        roots.append(Path(program_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    if appdata:
        roots.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    shortcuts: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for pattern in ("*.lnk", "*.url", "*.appref-ms"):
            try:
                shortcuts.extend(root.rglob(pattern))
            except OSError:
                continue
    return shortcuts


def _shortcut_match(name: str, allow_system: bool) -> Path | None:
    query = normalize(name).replace(" ", "")
    if not query or not allow_system:
        return None
    best: tuple[float, Path] | None = None
    for path in start_menu_shortcuts():
        stem = normalize(path.stem).replace(" ", "")
        if not stem:
            continue
        score = 1.0 if stem == query else _score(query, stem)
        if score >= 0.72 and (best is None or score > best[0]):
            best = (score, path)
    return best[1] if best else None


def _which(name: str) -> str | None:
    for candidate in (name, f"{name}.exe", f"{name}.cmd", f"{name}.bat"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def plan_launch(name: str, allow_system: bool = True) -> LaunchPlan:
    """Turn a spoken app/folder name into a launch plan (no side effects)."""
    label = (name or "").strip()
    if not label:
        return LaunchPlan(False, "مفيش اسم أفتحه.")

    spec = find_app(label)
    if spec is not None:
        if spec.folder:
            base = Path.home()
            target = base / spec.folder
            return LaunchPlan(
                True,
                f"أفتح فولدر {spec.folder}",
                kind="folder",
                target=str(target),
                source="catalog",
            )
        if spec.uri:
            return LaunchPlan(
                True,
                f"أفتح {spec.key}",
                kind="uri",
                target=spec.uri,
                command=spec.command,
                source="catalog",
            )
        if spec.command:
            return LaunchPlan(
                True,
                f"أفتح {spec.key}",
                kind="exe",
                command=spec.command,
                source="catalog",
            )
        for candidate in spec.which:
            found = _which(candidate)
            if found:
                return LaunchPlan(True, f"أفتح {spec.key}", kind="which", command=(found,), source="catalog")
        if spec.which:
            return LaunchPlan(
                True,
                f"أفتح {spec.key}",
                kind="which",
                command=(spec.which[0],),
                source="catalog",
            )

    if allow_system:
        found = _which(label)
        if found:
            return LaunchPlan(True, f"أفتح {label}", kind="which", command=(found,), source="which")

        shortcut = _shortcut_match(label, allow_system)
        if shortcut is not None:
            return LaunchPlan(
                True,
                f"أفتح {shortcut.stem}",
                kind="lnk",
                target=str(shortcut),
                source="start-menu",
            )

    return LaunchPlan(False, f"مش لاقي حاجة اسمها {label}.")
