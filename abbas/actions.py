"""The action layer: what actually happens on the machine.

Every handler has two modes. Normally it does the thing. With ``dry_run=True``
it only says what it *would* do, which is how the whole layer is tested on a
machine that is not Windows and has no microphone.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import apps, sounds
from .config import Config
from .nlu import Intent
from .text_ar import normalize

__all__ = ["ActionResult", "ActionRunner", "resolve_path", "clock_words", "date_words"]

KNOWN_FOLDERS = {
    "الداونلود": "Downloads",
    "التحميلات": "Downloads",
    "تحميلات": "Downloads",
    "downloads": "Downloads",
    "المستندات": "Documents",
    "documents": "Documents",
    "الصور": "Pictures",
    "pictures": "Pictures",
    "الديسكتوب": "Desktop",
    "سطح المكتب": "Desktop",
    "desktop": "Desktop",
    "الفيديوهات": "Videos",
    "فيديوهات": "Videos",
    "videos": "Videos",
    "الموسيقي": "Music",
    "music": "Music",
}

WEEKDAYS_AR = ("الاتنين", "التلات", "الاربع", "الخميس", "الجمعه", "السبت", "الحد")
MONTHS_AR = (
    "يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو",
    "يوليو", "اغسطس", "سبتمبر", "اكتوبر", "نوفمبر", "ديسمبر",
)

VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002


@dataclass
class ActionResult:
    ok: bool
    spoken: str
    detail: str = ""


def resolve_path(text: str) -> Path:
    """Turn "الداونلود" or "%USERPROFILE%\\x" into a real path."""
    raw = (text or "").strip().strip('"').strip("'")
    norm = normalize(raw)
    for key, folder in KNOWN_FOLDERS.items():
        if normalize(key) == norm:
            return Path.home() / folder
    expanded = os.path.expandvars(os.path.expanduser(raw))
    path = Path(expanded)
    if not path.is_absolute():
        path = Path.home() / path
    return path


def clock_words(moment: datetime | None = None) -> str:
    now = moment or datetime.now()
    hour = now.hour
    hour12 = hour % 12 or 12
    period = "الصبح" if hour < 12 else ("بعد الظهر" if hour < 17 else "بالليل")
    if now.minute == 0:
        return f"الساعة {hour12} بالظبط {period}"
    return f"الساعة {hour12} و {now.minute} دقيقة {period}"


def date_words(moment: datetime | None = None) -> str:
    now = moment or datetime.now()
    return f"النهارده {WEEKDAYS_AR[now.weekday()]} {now.day} {MONTHS_AR[now.month - 1]} {now.year}"


class ActionRunner:
    def __init__(self, config: Config, speaker=None, log=None, dry_run: bool = False, platform: str | None = None):
        self.config = config
        self.speaker = speaker
        self.log = log
        self.dry_run = dry_run
        self.platform = platform or sys.platform
        self._timers: list[threading.Timer] = []
        self._timers_due: list[float] = []
        self._tasks: list[str] = []
        self._volume = None

    # -- entry point -----------------------------------------------------
    def execute(self, intent: Intent) -> ActionResult:
        handler = {
            "open_app": self._open_app,
            "open_site": self._open_site,
            "search_web": self._search_web,
            "search_site": self._search_site,
            "type_text": self._type_text,
            "run_command": self._run_command,
            "volume": self._volume_control,
            "screenshot": self._screenshot,
            "timer": self._timer,
            "cancel_timer": self._cancel_timer,
            "time": self._time,
            "date": self._date,
            "media": self._media,
            "lock": self._lock,
            "shutdown": self._shutdown,
            "restart": self._restart,
            "delete": self._delete,
            "send": self._send,
        }.get(intent.kind)

        if handler is None:
            return ActionResult(False, "مش عارف أعمل ده لسه.")

        try:
            result = handler(intent)
        except Exception as exc:  # a broken action must never kill the assistant
            if self.log is not None:
                self.log.exception("action failed: %s", intent.kind)
            return ActionResult(False, "حصلت مشكلة وأنا بنفذ ده.", detail=str(exc))

        if self.log is not None:
            self.log.info("action %s ok=%s detail=%s", intent.kind, result.ok, result.detail)
        if result.ok and not self.dry_run:
            self._chirp()
        return result

    # -- helpers ---------------------------------------------------------
    def _dry(self, intent: Intent) -> ActionResult:
        return ActionResult(True, intent.describe(), detail="dry-run")

    def _is_windows(self) -> bool:
        return self.platform.startswith("win")

    def _popen(self, command: list[str]) -> None:
        flags = 0
        if self._is_windows():
            flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            command,
            close_fds=True,
            creationflags=flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _startfile(self, target: str) -> None:
        starter = getattr(os, "startfile", None)
        if starter is None:
            if target.startswith(("http://", "https://")):
                webbrowser.open(target)
                return
            raise OSError("os.startfile متاح على ويندوز بس")
        starter(target)

    def _beep(self) -> None:
        """The timer alarm: longer and lower than any other sound."""
        if not self.config.get("behavior.timer_sound", True):
            return
        sounds.alarm()

    def _chirp(self) -> None:
        """A short high tick when an action actually fired.

        Deliberately not the listening blip: one means "I heard you", this one
        means "it is done", and confusing them would be worse than silence.
        """
        if not self.config.get("ui.beep_on_action", True):
            return
        sounds.in_background(sounds.action)

    # -- openers ---------------------------------------------------------
    def _open_app(self, intent: Intent) -> ActionResult:
        name = intent.extra.get("name") or intent.target

        # "افتح ملف notes.txt" / "افتح فولدر المشاريع": a real path wins.
        candidate = resolve_path(name)
        if candidate.exists():
            if self.dry_run:
                return ActionResult(True, f"أفتح {candidate}", detail="dry-run")
            self._startfile(str(candidate))
            return ActionResult(True, f"فتحت {candidate.name}")

        plan = apps.plan_launch(name)
        if self.dry_run:
            return ActionResult(True, plan.description, detail="dry-run")
        if not plan.ok:
            return ActionResult(False, plan.description)

        if plan.kind in {"exe", "which"}:
            self._popen(list(plan.command))
        elif plan.kind in {"uri", "folder", "lnk"}:
            self._startfile(plan.target)
        else:
            return ActionResult(False, f"مش عارف أفتح {name}")
        return ActionResult(True, f"فتحت {name}")

    def _open_site(self, intent: Intent) -> ActionResult:
        url = intent.extra.get("url") or ""
        if not url:
            spec = apps.resolve_site(intent.target)
            if spec is not None:
                url = spec.url
        if not url:
            url = apps.looks_like_domain(intent.target) or ""
        if not url:
            candidate = normalize(intent.target).replace(" ", "")
            if "." in candidate:
                url = "https://" + candidate
        if not url:
            return ActionResult(False, f"مش عارف الموقع بتاع {intent.target}")
        if self.dry_run:
            return ActionResult(True, f"أفتح {url}", detail="dry-run")
        webbrowser.open(url)
        return ActionResult(True, f"فتحت {intent.target}")

    def _search_web(self, intent: Intent) -> ActionResult:
        from urllib.parse import quote_plus

        query = intent.arg or intent.raw
        url = "https://www.google.com/search?q=" + quote_plus(query)
        if self.dry_run:
            return ActionResult(True, f"أبحث في جوجل عن {query}", detail="dry-run")
        webbrowser.open(url)
        return ActionResult(True, f"دورت على {query}")

    def _search_site(self, intent: Intent) -> ActionResult:
        from urllib.parse import quote_plus

        spec = apps.resolve_site(intent.target)
        if spec is None:
            url = intent.extra.get("url") or ("https://www.google.com/search?q=" + quote_plus(intent.arg))
        else:
            url = apps.site_search_url(spec, intent.arg)
        if self.dry_run:
            return ActionResult(True, f"أبحث في {intent.target} عن {intent.arg}", detail="dry-run")
        webbrowser.open(url)
        return ActionResult(True, f"دورت في {intent.target} على {intent.arg}")

    # -- input -----------------------------------------------------------
    def _type_text(self, intent: Intent) -> ActionResult:
        text = intent.arg
        if not text:
            return ActionResult(False, "مفيش نص أكتبه.")
        if self.dry_run:
            return ActionResult(True, f"أكتب: {text}", detail="dry-run")
        try:
            import pyautogui
            import pyperclip
        except ImportError:
            return ActionResult(False, "محتاج pyautogui و pyperclip: pip install -r requirements.txt")
        pyperclip.copy(text)
        time.sleep(0.2)
        pyautogui.hotkey("ctrl", "v")
        return ActionResult(True, "كتبت النص.")

    def _run_command(self, intent: Intent) -> ActionResult:
        command = intent.arg.strip()
        if not command:
            return ActionResult(False, "مفيش أمر أنفذه.")
        if self.dry_run:
            return ActionResult(True, f"أنفذ الأمر: {command}", detail="dry-run")
        try:
            completed = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except subprocess.TimeoutExpired:
            return ActionResult(False, "الأمر خد وقت طويل فأوقفته.")
        except OSError as exc:
            return ActionResult(False, "مقدرتش أنفذ الأمر.", detail=str(exc))
        if completed.returncode == 0:
            return ActionResult(True, "الأمر اتنفذ.", detail=(completed.stdout or "")[:500])
        return ActionResult(
            False,
            f"الأمر فشل، كود الخروج {completed.returncode}.",
            detail=(completed.stderr or completed.stdout or "")[:500],
        )

    # -- system ----------------------------------------------------------
    def _volume_interface(self):
        if self._volume is not None:
            return self._volume
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        devices = AudioUtilities.GetSpeakers()
        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        self._volume = cast(interface, POINTER(IAudioEndpointVolume))
        return self._volume

    def _volume_control(self, intent: Intent) -> ActionResult:
        action = intent.extra.get("action", "up")
        if self.dry_run:
            return self._dry(intent)
        if not self._is_windows():
            return ActionResult(False, "الصوت بيتظبط على ويندوز بس.")
        try:
            volume = self._volume_interface()
        except Exception as exc:
            return ActionResult(False, "مش قادر أوصل لصوت الجهاز.", detail=str(exc))

        step = float(self.config.get("behavior.volume_step", 10) or 10) / 100.0
        current = float(volume.GetMasterVolumeLevelScalar())

        if action == "mute":
            volume.SetMute(1, None)
            return ActionResult(True, "كتمت الصوت.")
        if action == "unmute":
            volume.SetMute(0, None)
            return ActionResult(True, "شغلت الصوت.")
        if action == "set":
            level = max(0.0, min(1.0, float(intent.number or 0) / 100.0))
            volume.SetMasterVolumeLevelScalar(level, None)
            return ActionResult(True, f"خليت الصوت {int(level * 100)}%.")
        if action == "down":
            level = max(0.0, current - step)
        else:
            level = min(1.0, current + step)
        volume.SetMasterVolumeLevelScalar(level, None)
        return ActionResult(True, f"الصوت بقى {int(round(level * 100))}%.")

    def _screenshot(self, intent: Intent) -> ActionResult:
        target_dir = self.config.screenshot_dir()
        name = f"abbas-{datetime.now():%Y%m%d-%H%M%S}.png"
        if self.dry_run:
            return ActionResult(True, f"أصور الشاشة وأحفظها في {target_dir / name}", detail="dry-run")
        try:
            import pyautogui
        except ImportError:
            return ActionResult(False, "محتاج pyautogui: pip install -r requirements.txt")
        target_dir.mkdir(parents=True, exist_ok=True)
        pyautogui.screenshot(str(target_dir / name))
        return ActionResult(True, f"صورت الشاشة، الصورة اسمها {name}")

    def _timer(self, intent: Intent) -> ActionResult:
        seconds = float(intent.number or 0)
        if seconds <= 0:
            return ActionResult(False, "مش فاهم المدة.")
        spoken = intent.extra.get("spoken_duration") or f"{int(seconds)} ثانية"
        if self.dry_run:
            return ActionResult(True, f"أعمل مؤقت {spoken}", detail="dry-run")
        self._arm_timer(seconds, spoken)
        # Windows gets its own copy of anything long enough for a scheduled
        # task to be worth it: a task survives closing the app and a restart
        if seconds >= 120:
            self._schedule_system_task(time.time() + seconds, spoken)
        self._save_timers()
        return ActionResult(True, f"تمام، هفكرك بعد {spoken}.")

    def _arm_timer(self, seconds: float, spoken: str) -> None:
        timer = threading.Timer(max(0.0, seconds), self._timer_fired, args=(spoken,))
        timer.daemon = True
        timer.start()
        self._timers.append(timer)
        self._timers_due.append(time.time() + max(0.0, seconds))

    def _schedule_system_task(self, when: float, spoken: str) -> None:
        """Ask Windows to own this timer too, so it fires with عباس closed."""
        if self.dry_run:
            return
        try:
            from . import notify

            name = notify.add_task(when, spoken)
            if name:
                self._tasks.append(name)
        except Exception:
            pass

    def _drop_system_tasks(self) -> None:
        try:
            from . import notify

            for name in list(self._tasks):
                notify.remove_task(name)
        except Exception:
            pass
        self._tasks.clear()

    def _timer_fired(self, spoken: str) -> None:
        self._beep()
        try:
            from . import notify

            notify.timer_toast(spoken)
        except Exception:
            pass
        if self.speaker is not None:
            self.speaker.say(f"خلص المؤقت بتاع {spoken}.")
        self._drop_system_tasks()
        # forget the one that just went off, then rewrite the file
        self._timers_due = sorted(self._timers_due)[1:]
        self._save_timers()

    def _cancel_timer(self, intent: Intent) -> ActionResult:  # noqa: ARG002
        pending = len(self._timers)
        self._drop_system_tasks()
        for timer in self._timers:
            timer.cancel()
        self._timers.clear()
        self._timers_due.clear()
        self._save_timers()
        if not pending:
            return ActionResult(True, "مفيش مؤقت شغال أصلاً.")
        return ActionResult(True, "قفلت المؤقت.")

    # -- timers that survive a restart ------------------------------------
    def _timers_path(self):
        from .config import data_dir

        return data_dir() / "timers.json"

    def _save_timers(self) -> None:
        import json

        try:
            path = self._timers_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            now = time.time()
            path.write_text(
                json.dumps(
                    [{"left": round(due - now, 1)} for due in sorted(self._timers_due) if due > now - 1],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    def restore_timers(self) -> int:
        """Re-arm whatever was still pending when the app last closed."""
        import json

        try:
            path = self._timers_path()
            if not path.exists():
                return 0
            saved = json.loads(path.read_text(encoding="utf-8") or "[]")
        except Exception:
            return 0
        restored = 0
        for item in saved if isinstance(saved, list) else []:
            try:
                left = float(item.get("left", 0))
            except (TypeError, ValueError, AttributeError):
                continue
            spoken = _short_duration(left)
            if left <= 0:
                self._timer_fired(spoken)
            else:
                self._arm_timer(left, spoken)
                if left >= 120:
                    self._schedule_system_task(time.time() + left, spoken)
            restored += 1
        return restored

    def _time(self, intent: Intent) -> ActionResult:
        return ActionResult(True, clock_words())

    def _date(self, intent: Intent) -> ActionResult:
        return ActionResult(True, date_words())

    def _media(self, intent: Intent) -> ActionResult:
        if self.dry_run:
            return self._dry(intent)
        if not self._is_windows():
            return ActionResult(False, "أزرار الوسائط على ويندوز بس.")
        ctypes.windll.user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, 0, 0)
        time.sleep(0.05)
        ctypes.windll.user32.keybd_event(VK_MEDIA_PLAY_PAUSE, 0, KEYEVENTF_KEYUP, 0)
        return ActionResult(True, "شغلت أو وقفت الوسائط.")

    def _lock(self, intent: Intent) -> ActionResult:
        if self.dry_run:
            return self._dry(intent)
        if not self._is_windows():
            return ActionResult(False, "قفل الشاشة على ويندوز بس.")
        ctypes.windll.user32.LockWorkStation()
        return ActionResult(True, "قفلت الشاشة.")

    def _power(self, flag: str, spoken: str) -> ActionResult:
        if not self._is_windows():
            return ActionResult(False, "ده على ويندوز بس.")
        subprocess.run(["shutdown", flag, "/t", "5"], check=False)
        return ActionResult(True, spoken)

    def _shutdown(self, intent: Intent) -> ActionResult:
        if self.dry_run:
            return self._dry(intent)
        return self._power("/s", "تمام، الجهاز هيقفل بعد 5 ثواني.")

    def _restart(self, intent: Intent) -> ActionResult:
        if self.dry_run:
            return self._dry(intent)
        return self._power("/r", "تمام، الجهاز هيعمل ريستارت بعد 5 ثواني.")

    def _delete(self, intent: Intent) -> ActionResult:
        path = resolve_path(intent.target or intent.arg)
        if self.dry_run:
            return ActionResult(True, f"أمسح {path} (هيروح سلة المحذوفات)", detail="dry-run")
        if not path.exists():
            return ActionResult(False, f"مفيش حاجة اسمها {intent.target}.")
        try:
            from send2trash import send2trash

            send2trash(str(path))
        except ImportError:
            return ActionResult(False, "محتاج send2trash: pip install -r requirements.txt")
        except OSError as exc:
            return ActionResult(False, "مقدرتش أمسح الملف.", detail=str(exc))
        return ActionResult(True, f"مسحت {intent.target} وحطيتها في سلة المحذوفات.")

    def _send(self, intent: Intent) -> ActionResult:
        return ActionResult(
            False,
            "البعت مش مدعوم في النسخة دي، عشان مفيش حاجة تتبعت من غير ما تشوفها الأول.",
        )

    # -- lifecycle -------------------------------------------------------
    def cancel_timers(self) -> None:
        for timer in self._timers:
            timer.cancel()
        self._timers.clear()


def _short_duration(seconds: float) -> str:
    """How to say a remaining time out loud."""
    seconds = int(max(1, round(seconds)))
    if seconds < 90:
        return f"{seconds} ثانية"
    minutes = round(seconds / 60)
    if minutes < 60:
        return "دقيقة" if minutes == 1 else f"{minutes} دقيقة"
    hours = round(seconds / 3600)
    return "ساعة" if hours == 1 else f"{hours} ساعة"
