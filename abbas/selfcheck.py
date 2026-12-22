"""The first-run health check.

Prints, in Arabic, exactly what is ready and what is missing, so nobody has to
guess why the microphone stays quiet.
"""

from __future__ import annotations

import importlib
import os
import socket
import sys
from pathlib import Path

from . import autostart
from .config import Config

__all__ = ["run_selfcheck", "checks"]

PACKAGES = (
    ("faster_whisper", "faster-whisper", "تحويل الكلام لنص"),
    ("sounddevice", "sounddevice", "قراءة المايك"),
    ("soundfile", "soundfile", "تشغيل الردود"),
    ("numpy", "numpy", "الحسابات الصوتية"),
    ("edge_tts", "edge-tts", "الصوت العربي"),
    ("pyautogui", "pyautogui", "الكتابة والسكرين شوت"),
    ("pyperclip", "pyperclip", "لصق النص"),
    ("pystray", "pystray", "أيقونة التراي"),
    ("PIL", "pillow", "أيقونة التراي"),
    ("pynput", "pynput", "الهوت كي"),
    ("send2trash", "send2trash", "مسح آمن"),
)

WINDOWS_PACKAGES = (
    ("pycaw", "pycaw", "التحكم في الصوت"),
    ("comtypes", "comtypes", "التحكم في الصوت"),
)


def _ok(flag: bool, label: str, note: str = "") -> tuple[bool, str, str]:
    return flag, label, note


def check_python() -> tuple[bool, str, str]:
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    good = (3, 10) <= sys.version_info[:2] <= (3, 12)
    note = "" if good else "محتاج Python من 3.10 لـ 3.12"
    return _ok(good, f"Python {version}", note)


def check_packages() -> list[tuple[bool, str, str]]:
    results = []
    for module, pip_name, purpose in PACKAGES:
        try:
            importlib.import_module(module)
            results.append(_ok(True, f"{pip_name}", purpose))
        except Exception:
            results.append(_ok(False, pip_name, f"{purpose}: مش متسطب: pip install {pip_name}"))
    if os.name == "nt":
        for module, pip_name, purpose in WINDOWS_PACKAGES:
            try:
                importlib.import_module(module)
                results.append(_ok(True, pip_name, purpose))
            except Exception:
                results.append(_ok(False, pip_name, f"{purpose}: مش متسطب: pip install {pip_name}"))
    return results


def check_microphone() -> tuple[bool, str, str]:
    try:
        import sounddevice as sd
    except Exception:
        return _ok(False, "المايك", "sounddevice مش متسطب")
    try:
        devices = sd.query_devices()
        inputs = [d for d in devices if d.get("max_input_channels", 0) > 0]
        default_in = None
        try:
            default_in = sd.default.device[0]
        except Exception:
            default_in = None
        if not inputs:
            return _ok(False, "المايك", "مفيش مايك متوصل")
        name = devices[default_in].get("name") if isinstance(default_in, int) and default_in >= 0 else inputs[0].get("name")
        return _ok(True, f"المايك ({name})", f"{len(inputs)} جهاز إدخال")
    except Exception as exc:
        return _ok(False, "المايك", f"مش قادر أقرأ الأجهزة: {exc}")


def check_speaker() -> tuple[bool, str, str]:
    try:
        import sounddevice as sd

        outputs = [d for d in sd.query_devices() if d.get("max_output_channels", 0) > 0]
        if not outputs:
            return _ok(False, "السماعات", "مفيش جهاز إخراج صوت")
        return _ok(True, "السماعات", f"{len(outputs)} جهاز إخراج")
    except Exception as exc:
        return _ok(False, "السماعات", str(exc))


def check_models(config: Config) -> tuple[bool, str, str]:
    hub = Path.home() / ".cache" / "huggingface" / "hub"
    wanted = [
        str(config.get("stt.model", "small")),
        str(config.get("stt.wake_model", "tiny")),
    ]
    found, missing = [], []
    for size in dict.fromkeys(wanted):
        exists = any(
            path.name.startswith("models--") and f"faster-whisper-{size}" in path.name
            for path in hub.glob("*")
        ) if hub.exists() else False
        (found if exists else missing).append(size)
    if not missing:
        return _ok(True, "موديلات Whisper", "، ".join(found) + " متسطبين")
    return _ok(
        False,
        "موديلات Whisper",
        f"{'، '.join(missing)} هيتحملوا أول مرة (محتاج نت) - أو: abbas --download-models",
    )


def check_internet() -> tuple[bool, str, str]:
    for host in ("speech.platform.bing.com", "www.bing.com"):
        try:
            with socket.create_connection((host, 443), timeout=3):
                return _ok(True, "الإنترنت", "متاح")
        except OSError:
            continue
    return _ok(
        False,
        "الإنترنت",
        "مفيش نت: الأوامر المحلية شغالة، لكن صوت edge والذكاء الاصطناعي السحابي مش هيشتغلوا",
    )


def check_voices(config: Config) -> tuple[bool, str, str]:
    from .tts import describe_voices

    report = describe_voices(config)
    engine = report["engine"]
    if engine == "none":
        return _ok(True, "الصوت", "متقفل (وضع نص)")
    parts = []
    if report["piper_model"]:
        parts.append("صوت محلي أوفلاين جاهز")
    elif report["piper_package"]:
        parts.append("piper متسطب بس الصوت مش متحمل: شغل abbas --install-voice")
    if report["sapi_arabic"]:
        parts.append("صوت ويندوز عربي: " + "، ".join(report["sapi_arabic"][:2]))
    if parts:
        return _ok(True, f"الصوت ({engine})", " | ".join(parts))
    return _ok(
        False,
        f"الصوت ({engine})",
        "مفيش صوت عربي على الجهاز: شغل abbas --install-voice (61 ميجا مرة واحدة)",
    )


def check_llm(config: Config) -> tuple[bool, str, str]:
    provider = str(config.get("llm.provider", "none") or "none")
    if provider == "none":
        return _ok(True, "الذكاء الاصطناعي", "متقفل: شغال بالأوامر المحلية بس (تقدر تظبطه بعدين)")
    if provider == "ollama":
        import json
        import urllib.request

        base = str(config.get("llm.base_url") or "http://localhost:11434")
        base = base.rstrip("/")
        if base.endswith("/v1"):
            base = base[: -len("/v1")]
        try:
            with urllib.request.urlopen(f"{base}/api/tags", timeout=4) as response:
                data = json.loads(response.read().decode("utf-8", "replace"))
            names = [m.get("name", "") for m in data.get("models", [])]
            model = str(config.get("llm.model") or "")
            if model and not any(name.split(":")[0] == model.split(":")[0] for name in names):
                return _ok(False, "Ollama", f"شغال بس الموديل {model} مش مسحوب: ollama pull {model}")
            return _ok(True, "Ollama", f"{len(names)} موديل متاح")
        except Exception as exc:
            return _ok(False, "Ollama", f"مش شغال على {base}: {exc}")
    key = config.llm_api_key()
    if not key:
        return _ok(False, provider, "مفيش مفتاح: حطه في ABBAS_LLM_KEY أو llm.api_key")
    return _ok(True, provider, f"{config.get('llm.model')} - المفتاح موجود")


def checks(config: Config) -> list[tuple[bool, str, str]]:
    results = [check_python()]
    results.extend(check_packages())
    results.append(check_microphone())
    results.append(check_speaker())
    results.append(check_models(config))
    results.append(check_voices(config))
    results.append(check_internet())
    results.append(check_llm(config))
    results.append(_ok(autostart.status(), "التشغيل مع الويندوز", "متظبط" if autostart.status() else "مش متظبط"))
    return results


def run_selfcheck(config: Config, out=print) -> int:
    out("")
    out("== فحص عباس ==")
    out(f"الإعدادات: {config.path}")
    out(f"اللوج: {config.log_dir()}")
    out("")
    problems = 0
    for ok, label, note in checks(config):
        mark = "✔" if ok else "✖"
        line = f"{mark} {label}"
        if note:
            line += f" - {note}"
        out(line)
        if not ok:
            problems += 1
    out("")
    if problems == 0:
        out("كل حاجة تمام. شغل: abbas  (أو دوس على أيقونة التراي)")
    else:
        out(f"فيه {problems} حاجة محتاجة تتظبط (شوف اللي عليه ✖ فوق).")
        out("أسهل حل: شغل setup.ps1 تاني، هو بيسطب الناقص.")
    out("")
    return 0 if problems == 0 else 1
