"""Speaking Arabic, with a local voice that always works.

Three engines, in order of how good they sound:

* **edge** - Microsoft's neural Arabic voices. Best quality, needs internet,
  and on some networks it simply never connects. One short attempt only.
* **piper** - a neural Arabic voice that runs on the laptop, offline, about ten
  times faster than real time. This is the one that makes the assistant usable
  when the network is bad.
* **sapi** - Windows' own voices. Only used when an *Arabic* voice is installed;
  an English voice reading Arabic is worse than silence.

``tts.engine`` picks the order: ``auto`` tries edge once and then falls back
forever (until a cooldown passes), ``piper`` and ``sapi`` skip the network
completely, ``none`` is text only.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import threading
import time
import urllib.request
from pathlib import Path

from .config import Config, data_dir

__all__ = [
    "Speaker",
    "NullSpeaker",
    "cache_dir",
    "voices_dir",
    "piper_model_path",
    "install_piper_voice",
    "describe_voices",
    "ACK_PHRASES",
]

ACK_PHRASES = ("أيوه؟", "تمام", "ماشي", "ثانية واحدة")

PIPER_VOICE = "ar_JO-kareem-medium"
PIPER_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/"
PIPER_FILES = (
    (f"{PIPER_VOICE}.onnx", 63_221_984),
    (f"{PIPER_VOICE}.onnx.json", 6_084),
)

# "TTS_MS_AR-EG_SALMA_11.0" / "Microsoft Naayf" / ...
ARABIC_SAPI_HINTS = ("ar-", "arabic", "عربي", "naayf", "hamed", "salma", "hoda", "shakir")


def cache_dir() -> Path:
    path = data_dir() / "tts-cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def voices_dir() -> Path:
    path = data_dir() / "voices"
    path.mkdir(parents=True, exist_ok=True)
    return path


def piper_model_path(config: Config | None = None) -> Path | None:
    """Where the offline Arabic voice lives, if it has been installed."""
    configured = ""
    if config is not None:
        configured = str(config.get("tts.piper_voice") or "").strip()
    if configured:
        path = Path(configured).expanduser()
        return path if path.exists() else None
    for candidate in sorted(voices_dir().glob("*.onnx")):
        return candidate
    return None


def install_piper_voice(config: Config | None = None, log=None, out=print) -> Path | None:
    """Download the offline Arabic voice (~61 MB) into the app's data folder."""
    target_dir = voices_dir()
    target = target_dir / f"{PIPER_VOICE}.onnx"
    if target.exists() and target.stat().st_size > 1_000_000:
        out(f"الصوت المحلي موجود خلاص: {target}")
        return target

    for filename, expected in PIPER_FILES:
        url = PIPER_BASE_URL + filename
        destination = target_dir / filename
        partial = destination.with_suffix(destination.suffix + ".part")
        out(f"بننزل {filename} ...")
        try:
            with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as handle:
                downloaded = 0
                while True:
                    block = response.read(262_144)
                    if not block:
                        break
                    handle.write(block)
                    downloaded += len(block)
            if downloaded < 1000:
                raise OSError(f"{filename} نزل فاضي")
            partial.replace(destination)
        except Exception as exc:
            try:
                partial.unlink()
            except OSError:
                pass
            if log is not None:
                log.error("voice download failed: %s", exc)
            out(f"فشل تنزيل {filename}: {exc}")
            return None

    if not target.exists():
        return None
    out(f"تمام، الصوت المحلي جاهز: {target}")
    if config is not None:
        config.set("tts.piper_voice", str(target))
    return target


def _arabic_sapi_voices() -> list[tuple[str, str]]:
    """(id, name) for every Arabic voice Windows offers."""
    try:
        import pyttsx3
    except Exception:
        return []
    try:
        engine = pyttsx3.init()
        voices = engine.getProperty("voices") or []
    except Exception:
        return []
    found = []
    for voice in voices:
        blob = f"{getattr(voice, 'id', '')} {getattr(voice, 'name', '')}".lower()
        if any(hint in blob for hint in ARABIC_SAPI_HINTS):
            found.append((str(getattr(voice, "id", "")), str(getattr(voice, "name", ""))))
    return found


def describe_voices(config: Config) -> dict:
    """A cheap, side-effect-free report used by the self-check."""
    model = piper_model_path(config)
    return {
        "engine": str(config.get("tts.engine", "auto") or "auto"),
        "piper_package": importlib.util.find_spec("piper") is not None
        or importlib.util.find_spec("piper_tts") is not None,
        "piper_model": str(model) if model else "",
        "sapi_arabic": [name for _, name in _arabic_sapi_voices()],
    }


class NullSpeaker:
    """Used in text mode and in tests: prints instead of speaking."""

    def __init__(self, echo: bool = True):
        self.echo = echo
        self.spoken: list[str] = []

    def say(self, text: str, block: bool = True) -> None:  # noqa: ARG002
        self.spoken.append(text)
        if self.echo:
            print(f"عباس: {text}")

    def precache(self, phrases=None) -> None:  # noqa: ARG002
        return

    def stop(self) -> None:
        return


class Speaker:
    def __init__(self, config: Config, log=None, play=None, edge_synth=None):
        self.config = config
        self.log = log
        self.engine = str(config.get("tts.engine", "auto") or "auto").lower()
        self.voice = str(config.get("tts.voice", "ar-EG-ShakirNeural") or "ar-EG-ShakirNeural")
        self.rate = str(config.get("tts.rate", "+0%") or "+0%")
        self.volume = str(config.get("tts.volume", "+0%") or "+0%")
        self.use_cache = bool(config.get("tts.cache", True))
        self.edge_timeout = float(config.get("tts.edge_timeout_seconds", 4) or 4)
        self.edge_cooldown = float(config.get("tts.edge_cooldown_seconds", 900) or 900)

        self._lock = threading.Lock()
        self._edge_down_until = 0.0
        self._edge_tried = False
        self._warned_text_only = False
        self._piper = None
        self._piper_checked = False
        self._sapi_voice = None
        self._sapi_checked = False

        self._play_impl = play or self._play_audio
        self._edge_synth = edge_synth or self._synth_edge_file

    # -- public ----------------------------------------------------------
    def say(self, text: str, block: bool = True) -> None:  # noqa: ARG002
        text = (text or "").strip()
        if not text:
            return
        if self.engine == "none":
            print(f"عباس: {text}")
            return
        with self._lock:
            if self._speak(text):
                return
            self._text_only(text)

    def say_cached(self, text: str) -> bool:
        """Play a phrase only if its audio is already on disk (no synthesis)."""
        if not self.use_cache:
            return False
        path = self._cache_path(text)
        if not path.exists() or path.stat().st_size == 0:
            return False
        try:
            self._play_file(path)
            return True
        except Exception:
            return False

    def precache(self, phrases=ACK_PHRASES) -> None:
        """Warm the cached phrases, and use the attempt as an edge health check."""
        if not self.use_cache or self.engine not in {"auto", "edge"}:
            return

        def worker():
            for phrase in phrases:
                if time.monotonic() < self._edge_down_until:
                    return
                try:
                    self._edge_synth(phrase)
                except Exception as exc:
                    self._edge_down_until = time.monotonic() + self.edge_cooldown
                    if self.log is not None:
                        self.log.warning(
                            "edge-tts مش شغال (%s). هستخدم الصوت المحلي لمدة %d دقيقة.",
                            exc,
                            int(self.edge_cooldown / 60),
                        )
                    return

        threading.Thread(target=worker, daemon=True).start()

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    # -- the chain -------------------------------------------------------
    def _speak(self, text: str) -> bool:
        order = {
            "auto": (self._speak_edge, self._speak_piper, self._speak_sapi),
            "edge": (self._speak_edge, self._speak_piper, self._speak_sapi),
            "piper": (self._speak_piper, self._speak_sapi),
            "sapi": (self._speak_sapi, self._speak_piper),
        }.get(self.engine, (self._speak_piper, self._speak_sapi))

        for step in order:
            try:
                if step(text):
                    return True
            except Exception as exc:
                if self.log is not None:
                    self.log.warning("tts %s failed: %s", getattr(step, "__name__", step), exc)
        return False

    # -- edge (network) --------------------------------------------------
    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.voice}|{self.rate}|{self.volume}|{text}".encode("utf-8")).hexdigest()
        return cache_dir() / f"{key}.mp3"

    def _synth_edge_file(self, text: str) -> Path:
        path = self._cache_path(text)
        if self.use_cache and path.exists() and path.stat().st_size > 0:
            return path
        import edge_tts

        async def build() -> None:
            communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, volume=self.volume)
            await communicate.save(str(path))

        async def guarded() -> None:
            await asyncio.wait_for(build(), timeout=self.edge_timeout)

        asyncio.run(guarded())
        if not path.exists() or path.stat().st_size == 0:
            raise OSError("ملف الصوت فاضي")
        return path

    def _speak_edge(self, text: str) -> bool:
        if time.monotonic() < self._edge_down_until:
            return False
        self._edge_tried = True
        try:
            path = self._edge_synth(text)
        except Exception as exc:
            self._edge_down_until = time.monotonic() + self.edge_cooldown
            if self.log is not None:
                self.log.warning(
                    "edge-tts فشل (%s). هستخدم الصوت المحلي لمدة %d دقيقة.",
                    exc,
                    int(self.edge_cooldown / 60),
                )
            return False
        try:
            self._play_file(path)
        except Exception as exc:
            if self.log is not None:
                self.log.warning("مش قادر أشغل الصوت: %s", exc)
            return False
        return True

    # -- piper (offline) -------------------------------------------------
    def _load_piper(self):
        if self._piper_checked:
            return self._piper
        self._piper_checked = True
        path = piper_model_path(self.config)
        if path is None:
            return None
        try:
            from piper import PiperVoice
        except Exception as exc:
            if self.log is not None:
                self.log.info("piper مش متسطب (%s)، هستخدم SAPI", exc)
            return None
        try:
            self._piper = PiperVoice.load(str(path))
            if self.log is not None:
                self.log.info("الصوت المحلي جاهز: %s", path.name)
        except Exception as exc:
            if self.log is not None:
                self.log.warning("مقدرتش أحمّل الصوت المحلي: %s", exc)
            self._piper = None
        return self._piper

    def _speak_piper(self, text: str) -> bool:
        voice = self._load_piper()
        if voice is None:
            return False
        from piper import SynthesisConfig

        length_scale = float(self.config.get("tts.piper_length_scale", 1.0) or 1.0)
        chunks = list(voice.synthesize(text, syn_config=SynthesisConfig(length_scale=length_scale)))
        if not chunks:
            return False
        import numpy as np

        audio = np.concatenate([np.asarray(chunk.audio_int16_array) for chunk in chunks])
        samples = audio.astype(np.float32) / 32768.0
        samplerate = int(getattr(getattr(voice, "config", None), "sample_rate", 22050))
        self._play_impl(samples, samplerate)
        return True

    # -- SAPI (Windows voices) -------------------------------------------
    def _find_sapi_voice(self) -> str | None:
        if self._sapi_checked:
            return self._sapi_voice
        self._sapi_checked = True
        preferred = str(self.config.get("tts.sapi_voice") or "").strip().lower()
        voices = _arabic_sapi_voices()
        if preferred:
            for voice_id, name in voices:
                if preferred in f"{voice_id} {name}".lower():
                    self._sapi_voice = voice_id
                    return self._sapi_voice
        if voices:
            self._sapi_voice = voices[0][0]
        return self._sapi_voice

    def _speak_sapi(self, text: str) -> bool:
        voice_id = self._find_sapi_voice()
        if not voice_id:
            return False
        import pyttsx3

        engine = pyttsx3.init()
        engine.setProperty("voice", voice_id)
        engine.say(text)
        engine.runAndWait()
        return True

    # -- audio out -------------------------------------------------------
    def _play_file(self, path: Path) -> None:
        import soundfile as sf

        data, samplerate = sf.read(str(path), dtype="float32")
        if getattr(data, "ndim", 1) > 1:
            data = data.mean(axis=1)
        self._play_impl(data, samplerate)

    def _play_audio(self, samples, samplerate: int) -> None:
        import sounddevice as sd

        sd.play(samples, samplerate)
        sd.wait()

    # -- last resort -----------------------------------------------------
    def _text_only(self, text: str) -> None:
        print(f"عباس: {text}")
        if not self._warned_text_only:
            self._warned_text_only = True
            print(
                "  (مفيش صوت عربي على الجهاز. شغل: python -m abbas --install-voice "
                "عشان ينزل صوت عربي محلي يشتغل من غير نت.)"
            )
