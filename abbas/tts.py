"""Speaking Arabic.

Primary engine is edge-tts: Microsoft's neural Arabic voices (ar-EG), which
sound like a person rather than a robot, are free and need no key. They do need
internet, so everything falls back to the Windows SAPI voice when offline.

Frequent short phrases ("أيوه؟", "تمام") are cached as audio files, so the
assistant answers instantly instead of waiting on the network.
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from pathlib import Path

from .config import Config, data_dir

__all__ = ["Speaker", "NullSpeaker", "cache_dir"]

ACK_PHRASES = ("أيوه؟", "تمام", "ماشي", "ثانية واحدة")


def cache_dir() -> Path:
    path = data_dir() / "tts-cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


class NullSpeaker:
    """Used in text mode and in tests: prints instead of speaking."""

    def __init__(self, echo: bool = True):
        self.echo = echo
        self.spoken: list[str] = []

    def say(self, text: str, block: bool = True) -> None:  # noqa: ARG002
        self.spoken.append(text)
        if self.echo:
            print(f"عباس: {text}")

    def precache(self, phrases) -> None:  # noqa: ARG002
        return

    def stop(self) -> None:
        return


class Speaker:
    def __init__(self, config: Config, log=None):
        self.config = config
        self.log = log
        self.engine = str(config.get("tts.engine", "edge") or "edge")
        self.voice = str(config.get("tts.voice", "ar-EG-ShakirNeural") or "ar-EG-ShakirNeural")
        self.rate = str(config.get("tts.rate", "+0%") or "+0%")
        self.volume = str(config.get("tts.volume", "+0%") or "+0%")
        self.use_cache = bool(config.get("tts.cache", True))
        self._lock = threading.Lock()

    # -- public ----------------------------------------------------------
    def say(self, text: str, block: bool = True) -> None:
        text = (text or "").strip()
        if not text or self.engine == "none":
            return
        with self._lock:
            try:
                if self.engine == "edge":
                    self._say_edge(text)
                else:
                    self._say_sapi(text)
            except Exception as exc:  # never let audio kill the loop
                if self.log is not None:
                    self.log.warning("tts %s failed (%s), falling back", self.engine, exc)
                try:
                    self._say_sapi(text)
                except Exception as inner:
                    if self.log is not None:
                        self.log.error("tts fallback failed: %s", inner)

    def precache(self, phrases=ACK_PHRASES) -> None:
        if not self.use_cache or self.engine != "edge":
            return

        def worker():
            for phrase in phrases:
                try:
                    self._edge_file(phrase)
                except Exception:
                    return

        threading.Thread(target=worker, daemon=True).start()

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    # -- engines ---------------------------------------------------------
    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.voice}|{self.rate}|{self.volume}|{text}".encode("utf-8")).hexdigest()
        return cache_dir() / f"{key}.mp3"

    def _edge_file(self, text: str) -> Path:
        path = self._cache_path(text)
        if self.use_cache and path.exists() and path.stat().st_size > 0:
            return path
        import edge_tts

        async def build() -> None:
            communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, volume=self.volume)
            await communicate.save(str(path))

        # The service drops connections now and then ("closed before sending
        # audio"). It is transient, so try a few times before falling back to
        # the local Windows voice.
        last: Exception | None = None
        for attempt in range(3):
            try:
                asyncio.run(build())
                if path.exists() and path.stat().st_size > 0:
                    return path
                raise OSError("ملف الصوت فاضي")
            except Exception as exc:  # noqa: BLE001
                last = exc
                if self.log is not None:
                    self.log.warning("edge-tts attempt %s failed: %s", attempt + 1, exc)
                time.sleep(0.4 * (attempt + 1))
        if last is not None:
            raise last
        return path

    def _say_edge(self, text: str) -> None:
        path = self._edge_file(text)
        self._play(path)

    def _play(self, path: Path) -> None:
        import sounddevice as sd
        import soundfile as sf

        data, samplerate = sf.read(str(path), dtype="float32")
        sd.play(data, samplerate)
        sd.wait()

    def _say_sapi(self, text: str) -> None:
        import pyttsx3

        engine = pyttsx3.init()
        for voice in engine.getProperty("voices"):
            if "arabic" in str(voice.name).lower() or "ar-eg" in str(voice.id).lower():
                engine.setProperty("voice", voice.id)
                break
        engine.say(text)
        engine.runAndWait()
