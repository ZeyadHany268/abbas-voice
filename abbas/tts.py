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
import os
import socket
import ssl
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
    "install_voice",
    "audition_voices",
    "ARABIC_VOICES",
    "describe_voices",
    "ACK_PHRASES",
]

# The one phrase that has to be instant: it is played the moment he stops
# talking, to cover the wait for the transcript. The others are kept warm
# for anyone who asks for a spoken ack instead.
ACK_PHRASES = ("لحظة", "أيوه؟", "تمام", "ماشي")

PIPER_VOICE = "ar_JO-kareem-medium"
PIPER_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium/"
PIPER_FILES = (
    (f"{PIPER_VOICE}.onnx", 63_221_984),
    (f"{PIPER_VOICE}.onnx.json", 6_084),
)

# Arabic voices that run offline with piper. "kareem" is the official one;
# the rest are community models on Hugging Face, listed here because they
# sound much closer to how people actually speak than kareem does.
ARABIC_VOICES: dict[str, dict] = {
    "dii": {
        "label": "دِي — بنت، سعودي، جودة عالية",
        "repo": "csukuangfj/vits-piper-ar_JO-SA_dii-high",
        "folder": "",
        "onnx": "ar_JO-SA_dii-high.onnx",
        "config": "ar_JO-SA_dii-high.onnx.json",
        "mb": 60,
    },
    "miro": {
        "label": "مِيرو — راجل، سعودي، جودة عالية",
        "repo": "csukuangfj/vits-piper-ar_JO-SA_miro_V2-high",
        "folder": "",
        "onnx": "ar_JO-SA_miro_V2-high.onnx",
        "config": "ar_JO-SA_miro_V2-high.onnx.json",
        "mb": 60,
    },
    "emirati": {
        "label": "إماراتية — بنت، خليجي، جودة متوسطة",
        "repo": "vadimbelsky/arabic-emirati-female-piper",
        "folder": "",
        "onnx": "arabic-emirati-female-model.onnx",
        "config": "arabic-emirati-female-model.onnx.json",
        "mb": 61,
    },
    "kareem": {
        "label": "كَرِيم — راجل، أردني، جودة متوسطة (الافتراضي القديم)",
        "repo": "rhasspy/piper-voices",
        "folder": "ar/ar_JO/kareem/medium/",
        "onnx": f"{PIPER_VOICE}.onnx",
        "config": f"{PIPER_VOICE}.onnx.json",
        "mb": 61,
    },
}

AUDITION_TEXT = "أنا الصوت الجديد. نبهني بعد عشر دقايق وأنا هقولك كل حاجة."

# "TTS_MS_AR-EG_SALMA_11.0" / "Microsoft Naayf" / ...
ARABIC_SAPI_HINTS = ("ar-", "arabic", "عربي", "naayf", "hamed", "salma", "hoda", "shakir")


def _why(exc: BaseException) -> str:
    """A failure nobody can read is not a log line.

    asyncio's timeout arrives with an empty message, which used to reach the
    log as ``edge-tts فشل ()`` and told us nothing at all.
    """
    text = str(exc).strip()
    if text:
        return f"{type(exc).__name__}: {text}"
    return f"{type(exc).__name__} (مفيش رسالة) {exc!r}"


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("'", "&apos;")
        .replace('"', "&quot;")
    )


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
    """Download the official offline Arabic voice (~61 MB)."""
    return install_voice("kareem", config=config, log=log, out=out, select=True)


def install_voice(
    name: str,
    config: Config | None = None,
    log=None,
    out=print,
    select: bool = False,
) -> Path | None:
    """Download one Arabic voice from the catalog into the app's data folder."""
    info = ARABIC_VOICES.get(name)
    if info is None:
        out(f"مفيش صوت بالاسم ده. المتاح: {', '.join(ARABIC_VOICES)}")
        return None
    target_dir = voices_dir()
    target = target_dir / str(info["onnx"])
    if target.exists() and target.stat().st_size > 1_000_000:
        out(f"الصوت موجود خلاص: {target.name}")
        if select and config is not None:
            config.set("tts.piper_voice", str(target))
        return target

    base = f"https://huggingface.co/{info['repo']}/resolve/main/{info['folder']}"
    for filename, expected in ((str(info["onnx"]), 1_000_000), (str(info["config"]), 1_000)):
        url = base + filename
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
    out(f"تمام، الصوت جاهز: {target.name}")
    if select and config is not None:
        config.set("tts.piper_voice", str(target))
    return target


def _synth_with_voice(voice, text: str, length_scale: float = 1.0):
    """(samples, samplerate) from a loaded piper voice."""
    import numpy as np
    from piper import SynthesisConfig

    chunks = list(voice.synthesize(text, syn_config=SynthesisConfig(length_scale=length_scale)))
    if not chunks:
        return None, 0
    audio = np.concatenate([np.asarray(chunk.audio_int16_array) for chunk in chunks])
    rate = int(getattr(getattr(voice, "config", None), "sample_rate", 22050))
    return audio.astype(np.float32) / 32768.0, rate


def audition_voices(
    config: Config,
    log=None,
    out=print,
    names=None,
    text: str = AUDITION_TEXT,
    speaker: "Speaker | None" = None,
) -> list[tuple[str, Path]]:
    """Play the same sentence in every Arabic voice so he can pick by ear.

    Downloads only what is missing, one voice at a time, so he can stop with
    Ctrl+C after two if he already likes one.
    """
    from piper import PiperVoice

    if speaker is None:
        speaker = Speaker(config, log=log)
    picked: list[tuple[str, Path]] = []
    order = names or list(ARABIC_VOICES)
    out(f"هسمعك {len(order)} أصوات بالجملة دي: «{text}»")
    for name in order:
        info = ARABIC_VOICES.get(name)
        if info is None:
            continue
        out(f"\n▶ {name} — {info['label']}  (~{info['mb']} ميجا لو مش متحمل)")
        path = install_voice(name, config=config, log=log, out=out)
        if path is None:
            out("  التنزيل فشل، هنعدي ده.")
            continue
        try:
            voice = PiperVoice.load(str(path))
            samples, rate = _synth_with_voice(voice, text)
            if samples is None:
                out("  مطلعش صوت.")
                continue
            speaker._play_audio(samples, rate)
        except Exception as exc:
            out(f"  مقدرتش أشغله: {_why(exc)}")
            continue
        picked.append((name, path))

    if picked:
        out("\nتختار واحد منهم بالأمر ده (وغيّر المسار للصوت اللي عجبك):")
        for name, path in picked:
            out(f'  python -m abbas --set tts.piper_voice="{path}"')
        out("  python -m abbas --set tts.engine=piper")
    return picked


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


def diagnose(config: Config, log=None) -> list[tuple[str, bool, str]]:
    """Walk the whole voice path and report where it breaks.

    This is what answers "why is there no sound on this network": DNS, TCP,
    the TLS certificate issuer (an antivirus that intercepts TLS breaks
    websockets), then one real synthesis attempt per engine.
    """
    steps: list[tuple[str, bool, str]] = []
    speaker = Speaker(config, log=log)
    phrase = "أهلاً"

    host = "speech.platform.bing.com"
    try:
        address = socket.gethostbyname(host)
        steps.append((f"DNS {host}", True, address))
    except Exception as exc:
        steps.append((f"DNS {host}", False, str(exc)))

    try:
        with socket.create_connection((host, 443), timeout=6):
            steps.append(("TCP 443", True, "متصل"))
    except Exception as exc:
        steps.append(("TCP 443", False, str(exc)))

    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=6) as raw:
            with context.wrap_socket(raw, server_hostname=host) as secure:
                cert = secure.getpeercert() or {}
                issuer = dict(entry[0] for entry in cert.get("issuer", ())).get("organizationName", "?")
        genuine = "microsoft" in issuer.lower()
        steps.append((
            "TLS certificate",
            genuine,
            f"issuer: {issuer}" + ("" if genuine else "  <-- something is intercepting TLS"),
        ))
    except Exception as exc:
        steps.append(("TLS certificate", False, str(exc)))

    edge_path = None
    try:
        edge_path = speaker._synth_edge_file(phrase, fresh=True)
        steps.append(("edge-tts (websocket)", True, f"{edge_path.stat().st_size} bytes"))
    except Exception as exc:
        steps.append(("edge-tts (websocket)", False, _why(exc)))

    # Audio arriving is only half the story: if the mp3 cannot be decoded,
    # the voice you hear is the offline one even though edge "worked".
    if edge_path is not None:
        try:
            import soundfile as sf

            sf.read(str(edge_path), dtype="float32")
            steps.append(("mp3 decode (soundfile)", True, "تمام"))
        except Exception as exc:
            steps.append((
                "mp3 decode (soundfile)",
                False,
                f"{_why(exc)}  <-- ده اللي بيرميك على الصوت المحلي",
            ))

    if speaker.azure_key:
        try:
            path = speaker._synth_azure_file(phrase)
            steps.append(("Azure Speech (https)", True, f"{path.stat().st_size} bytes"))
        except Exception as exc:
            steps.append(("Azure Speech (https)", False, _why(exc)))
    else:
        steps.append(("Azure Speech (https)", False, "مفيش مفتاح (tts.azure_key)"))

    try:
        path = speaker._synth_gtts_file(phrase)
        steps.append(("gTTS (https, no key)", True, f"{path.stat().st_size} bytes"))
    except Exception as exc:
        steps.append(("gTTS (https, no key)", False, _why(exc)))

    model = piper_model_path(config)
    steps.append(("Piper (offline)", bool(model), str(model) if model else "شغل: abbas --install-voice"))
    arabic = [name for _, name in _arabic_sapi_voices()]
    steps.append(("SAPI عربي", bool(arabic), "، ".join(arabic) if arabic else "مفيش صوت عربي في ويندوز"))
    return steps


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

        self.azure_key = str(config.get("tts.azure_key") or "").strip()
        self.azure_region = str(config.get("tts.azure_region") or "").strip() or "westeurope"
        self.azure_voice = str(config.get("tts.azure_voice") or "") or self.voice
        self.http_timeout = float(config.get("tts.http_timeout_seconds", 6) or 6)
        self.gtts_lang = str(config.get("tts.gtts_lang", "ar") or "ar")

        self._lock = threading.Lock()
        self._edge_down_until = 0.0
        self._azure_down_until = 0.0
        self._gtts_down_until = 0.0
        self._net_failures = {"edge": 0, "azure": 0, "gtts": 0}
        self._edge_tried = False
        self._warned_text_only = False
        self._piper = None
        self._piper_checked = False
        self.last_engine = ""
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
        for path in self._cached_paths(text):
            if not path.exists() or path.stat().st_size == 0:
                continue
            try:
                self._play_file(path)
                return True
            except Exception:
                continue
        return False

    def _cached_paths(self, text: str) -> list[Path]:
        paths: list[Path] = []
        if self.engine == "piper":
            paths.append(self._piper_cache_path(text))
        paths.append(self._cache_path(text))
        return paths

    def precache(self, phrases=None) -> None:
        """Warm the cached phrases, and use the attempt as an edge health check."""
        phrases = tuple(phrases or ACK_PHRASES)
        extra = str(self.config.get("ui.ack_phrase", "") or "").strip()
        if extra and extra not in phrases:
            phrases = phrases + (extra,)
        if self.engine == "piper":
            # loading the model takes about a second, and synthesizing "لحظة"
            # takes another half. Both belong at startup, never in the moment
            # he stops talking.
            def warm():
                if self._load_piper() is None:
                    return
                for phrase in phrases:
                    try:
                        self._synth_piper_file(phrase)
                    except Exception as exc:
                        if self.log is not None:
                            self.log.warning("مقدرتش أجهز %r: %s", phrase, exc)
                        return
                if self.log is not None:
                    self.log.info("الردود القصيرة جاهزة (%d)", len(phrases))

            threading.Thread(target=warm, daemon=True).start()
            return
        if not self.use_cache or self.engine not in {"auto", "edge"}:
            return

        def worker():
            for phrase in phrases:
                if time.monotonic() < self._edge_down_until:
                    return
                try:
                    self._edge_synth(phrase)
                except Exception as exc:
                    self._edge_down_until = self._trip("edge")
                    if self.log is not None:
                        self.log.warning(
                            "edge-tts مش شغال دلوقتي (%s). هجرب تاني لوحده.",
                            _why(exc),
                        )
                    return

        threading.Thread(target=worker, daemon=True).start()

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    # -- network engines: back off, then try again -----------------------
    def _cooldown(self, engine: str) -> float:
        """30s, then 60s, 120s ... capped. Never a permanent ban."""
        base = float(self.config.get("tts.edge_retry_seconds", 30) or 30)
        cap = float(self.config.get("tts.edge_cooldown_seconds", 900) or 900)
        failures = max(1, self._net_failures.get(engine, 1))
        return min(cap, base * (2 ** (failures - 1)))

    def _trip(self, engine: str) -> float:
        self._net_failures[engine] = self._net_failures.get(engine, 0) + 1
        return time.monotonic() + self._cooldown(engine)

    def _recovered(self, engine: str) -> None:
        self._net_failures[engine] = 0

    # -- the chain -------------------------------------------------------
    def _speak(self, text: str) -> bool:
        order = {
            # auto: the nice Microsoft voice if the network allows it, then
            # Azure's REST version of the same voices, then offline.
            "auto": ("edge", "azure", "piper", "sapi"),
            "edge": ("edge", "azure", "piper", "sapi"),
            "azure": ("azure", "gtts", "piper", "sapi"),
            "gtts": ("gtts", "piper", "sapi"),
            "piper": ("piper", "sapi"),
            "sapi": ("sapi", "piper"),
        }.get(self.engine, ("piper", "sapi"))

        for name in order:
            step = getattr(self, f"_speak_{name}", None)
            if step is None:
                continue
            try:
                if step(text):
                    self.last_engine = name
                    if self.log is not None:
                        self.log.info("اتكلم بصوت: %s", name)
                    return True
            except Exception as exc:
                if self.log is not None:
                    self.log.warning("tts %s failed: %s", name, _why(exc))
        return False

    # -- edge (network) --------------------------------------------------
    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.voice}|{self.rate}|{self.volume}|{text}".encode("utf-8")).hexdigest()
        return cache_dir() / f"{key}.mp3"

    def _piper_cache_path(self, text: str) -> Path:
        """The local voice's own cache, keyed by the model it was made with.

        Change the piper voice, or its speed, and the key changes with it: the
        old file is simply never asked for again and the phrase is synthesized
        once in the new voice.
        """
        model = piper_model_path(self.config)
        length = str(self.config.get("tts.piper_length_scale", 1.0) or 1.0)
        key = hashlib.sha1(f"piper|{model}|{length}|{text}".encode("utf-8")).hexdigest()
        return cache_dir() / f"{key}.wav"

    def _synth_piper_file(self, text: str) -> Path:
        """Synthesize one phrase to a wav on disk, so playing it is instant."""
        path = self._piper_cache_path(text)
        if self.use_cache and path.exists() and path.stat().st_size > 0:
            return path
        voice = self._load_piper()
        if voice is None:
            raise RuntimeError("الصوت المحلي مش جاهز")
        import wave

        import numpy as np
        from piper import SynthesisConfig

        length_scale = float(self.config.get("tts.piper_length_scale", 1.0) or 1.0)
        chunks = list(voice.synthesize(text, syn_config=SynthesisConfig(length_scale=length_scale)))
        if not chunks:
            raise RuntimeError("مفيش صوت")
        audio = np.concatenate([np.asarray(chunk.audio_int16_array) for chunk in chunks])
        samplerate = int(getattr(getattr(voice, "config", None), "sample_rate", 22050))
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".part")
        with wave.open(str(temp), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(samplerate)
            handle.writeframes(audio.astype("<i2").tobytes())
        temp.replace(path)
        return path

    def _synth_edge_file(self, text: str, fresh: bool = False) -> Path:
        """Download one sentence from edge-tts.

        Written to a ``.part`` file and moved into place only when it is
        complete: a timeout in the middle of the download used to leave a
        truncated mp3 sitting at the cache path, and every later reply with
        the same words replayed that chopped-up audio.
        """
        path = self._cache_path(text)
        if not fresh and self.use_cache and path.exists() and path.stat().st_size > 0:
            return path
        import edge_tts

        partial = path.with_suffix(".part")
        try:
            partial.unlink()
        except OSError:
            pass

        async def build() -> None:
            communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, volume=self.volume)
            await communicate.save(str(partial))

        async def guarded() -> None:
            await asyncio.wait_for(build(), timeout=self.edge_timeout)

        try:
            asyncio.run(guarded())
        except (asyncio.TimeoutError, TimeoutError) as exc:
            try:
                partial.unlink()
            except OSError:
                pass
            raise TimeoutError(
                f"edge-tts مردش في {self.edge_timeout:.0f} ثانية"
            ) from exc
        except BaseException:
            try:
                partial.unlink()
            except OSError:
                pass
            raise
        if not partial.exists() or partial.stat().st_size == 0:
            try:
                partial.unlink()
            except OSError:
                pass
            raise OSError("ملف الصوت فاضي")
        partial.replace(path)
        return path

    def _speak_edge(self, text: str) -> bool:
        if time.monotonic() < self._edge_down_until:
            return False
        self._edge_tried = True
        try:
            path = self._edge_synth(text)
        except Exception as exc:
            self._edge_down_until = self._trip("edge")
            if self.log is not None:
                self.log.warning(
                    "edge-tts فشل (%s). هجرب تاني بعد %d ثانية.",
                    _why(exc),
                    int(self._edge_down_until - time.monotonic()),
                )
            return False
        self._recovered("edge")
        try:
            self._play_file(path)
        except Exception as exc:
            if self.log is not None:
                self.log.warning("مش قادر أشغل الصوت: %s", _why(exc))
            return False
        return True

    # -- Azure Speech (same Egyptian voices, plain HTTPS) ------------------
    def _azure_cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"azure|{self.azure_voice}|{text}".encode("utf-8")).hexdigest()
        return cache_dir() / f"{key}.mp3"

    def _synth_azure_file(self, text: str) -> Path:
        if not self.azure_key:
            raise RuntimeError("مفيش مفتاح Azure (tts.azure_key)")
        path = self._azure_cache_path(text)
        if self.use_cache and path.exists() and path.stat().st_size > 0:
            return path
        ssml = (
            "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='ar-EG'>"
            f"<voice name='{self.azure_voice}'>{_xml_escape(text)}</voice></speak>"
        )
        request = urllib.request.Request(
            f"https://{self.azure_region}.tts.speech.microsoft.com/cognitiveservices/v1",
            data=ssml.encode("utf-8"),
            method="POST",
        )
        request.add_header("Ocp-Apim-Subscription-Key", self.azure_key)
        request.add_header("Content-Type", "application/ssml+xml")
        request.add_header("X-Microsoft-OutputFormat", "audio-24khz-48kbitrate-mono-mp3")
        request.add_header("User-Agent", "abbas")
        with urllib.request.urlopen(request, timeout=self.http_timeout) as response:
            audio = response.read()
        if len(audio) < 500:
            raise RuntimeError("Azure رجع صوت فاضي")
        path.write_bytes(audio)
        return path

    def _speak_azure(self, text: str) -> bool:
        if not self.azure_key or time.monotonic() < self._azure_down_until:
            return False
        try:
            path = self._synth_azure_file(text)
            self._play_file(path)
            self._recovered("azure")
            return True
        except Exception as exc:
            self._azure_down_until = self._trip("azure")
            if self.log is not None:
                self.log.warning("azure tts فشل (%s)", _why(exc))
            return False

    # -- gTTS (free, no key, plain HTTPS) ---------------------------------
    def _gtts_cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"gtts|{self.gtts_lang}|{text}".encode("utf-8")).hexdigest()
        return cache_dir() / f"{key}.mp3"

    def _synth_gtts_file(self, text: str) -> Path:
        from gtts import gTTS

        path = self._gtts_cache_path(text)
        if self.use_cache and path.exists() and path.stat().st_size > 0:
            return path
        gTTS(text=text, lang=self.gtts_lang).save(str(path))
        if not path.exists() or path.stat().st_size < 500:
            raise RuntimeError("gTTS رجع صوت فاضي")
        return path

    def _speak_gtts(self, text: str) -> bool:
        if time.monotonic() < self._gtts_down_until:
            return False
        try:
            path = self._synth_gtts_file(text)
            self._play_file(path)
            self._recovered("gtts")
            return True
        except Exception as exc:
            self._gtts_down_until = self._trip("gtts")
            if self.log is not None:
                self.log.warning("gtts فشل (%s)", _why(exc))
            return False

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
        """Play an mp3 with the first method that works.

        ``soundfile`` needs a libsndfile built with mp3 support. On some
        Windows installs it has none, and then every network engine looks
        broken while its audio arrives perfectly - the old code counted that
        as an edge-tts failure and fell back to the offline voice. Windows'
        own MCI player decodes mp3 with no extra packages, so it is tried
        second.
        """
        errors: list[str] = []
        for method in (self._play_with_soundfile, self._play_with_windows_mci):
            try:
                method(path)
                return
            except Exception as exc:
                errors.append(f"{getattr(method, '__name__', method)}: {exc}")
        raise RuntimeError(" | ".join(errors))

    def _play_with_soundfile(self, path: Path) -> None:
        import soundfile as sf

        data, samplerate = sf.read(str(path), dtype="float32")
        if getattr(data, "ndim", 1) > 1:
            data = data.mean(axis=1)
        self._play_impl(data, samplerate)

    def _play_with_windows_mci(self, path: Path) -> None:
        if os.name != "nt":
            raise RuntimeError("MCI على ويندوز بس")
        import ctypes

        winmm = ctypes.windll.winmm
        alias = "abbas%d" % (int(time.monotonic() * 1000) % 1000000)

        def mci(command: str) -> None:
            buffer = ctypes.create_unicode_buffer(512)
            code = winmm.mciSendStringW(command, buffer, 512, None)
            if code:
                message = ctypes.create_unicode_buffer(512)
                winmm.mciGetErrorStringW(code, message, 512)
                raise RuntimeError(message.value or f"MCI error {code}")

        try:
            mci(f'open "{path}" type mpegvideo alias {alias}')
            mci(f"play {alias} wait")
        finally:
            try:
                mci(f"close {alias}")
            except Exception:
                pass

    def _play_audio(self, samples, samplerate: int) -> None:
        """Play, but never wait forever.

        ``sd.wait()`` has no timeout, and on a machine where the output device
        is grabbed by something else it can simply never return. The speaker
        lock is held while it waits, so one stuck reply froze the whole
        assistant: the first command worked and nothing after it did, until a
        restart. Waiting with a deadline costs nothing and cannot hang.
        """
        import time

        import sounddevice as sd

        sd.play(samples, samplerate)
        seconds = float(len(samples)) / float(samplerate or 1)
        deadline = time.monotonic() + seconds + 5.0
        while time.monotonic() < deadline:
            try:
                stream = sd.get_stream()
            except Exception:
                return
            if stream is None or not getattr(stream, "active", False):
                return
            time.sleep(0.05)
        try:
            sd.stop()
        except Exception:
            pass
        raise RuntimeError("الصوت ما خلصش في الوقت المتوقع")

    # -- last resort -----------------------------------------------------
    def _text_only(self, text: str) -> None:
        print(f"عباس: {text}")
        if not self._warned_text_only:
            self._warned_text_only = True
            print(
                "  (مفيش صوت عربي على الجهاز. شغل: python -m abbas --install-voice "
                "عشان ينزل صوت عربي محلي يشتغل من غير نت.)"
            )
