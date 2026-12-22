"""The always-listening loop.

Two recognisers: a tiny one that only has to catch the name, and a bigger one
that transcribes the command. The microphone is muted (and its buffer cleared)
while عباس is speaking so it never answers itself.
"""

from __future__ import annotations

import threading
import time

from . import sounds
from .actions import ActionRunner
from .audio import Microphone, VadConfig
from .brain import Brain
from .config import Config
from .stt import Transcriber
from .tts import Speaker
from .wake import WakeMatcher

__all__ = ["Assistant", "preflight"]


def preflight(config: Config) -> tuple[bool, str]:
    """Can we even start? Returns (ok, message) with an Arabic explanation."""
    try:
        import sounddevice as sd
    except Exception:
        return False, (
            "محتاج تسطّب مكتبات الصوت الأول:\n"
            "  pip install -r requirements.txt\n"
            "أو شغل setup.ps1 وهو بيسطّب كل حاجة."
        )
    try:
        devices = [d for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
    except Exception as exc:
        return False, f"مش قادر أقرأ أجهزة الصوت: {exc}\nشغل: abbas --list-devices"
    if not devices:
        return False, "مفيش مايك متوصل. وصّل مايك وشغل: abbas --list-devices"
    return True, ""


def _optional_float(value):
    """A number, or None when the setting is empty (meaning "no limit")."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


class _MicAwareSpeaker:
    """Puts the microphone to sleep while audio is playing."""

    def __init__(self, assistant: "Assistant", speaker):
        self.assistant = assistant
        self.speaker = speaker

    def say(self, text: str, block: bool = True) -> None:
        assistant = self.assistant
        assistant.speaking = True
        started = time.monotonic()
        try:
            self.speaker.say(text, block=block)
        finally:
            assistant.speaking = False
            # only as much as our own voice could have put in the buffer: a
            # blind drain would swallow the first word of his next sentence
            assistant.mic.flush(time.monotonic() - started + 0.1)

    def precache(self, phrases=None) -> None:
        if phrases is None:
            self.speaker.precache()
        else:
            self.speaker.precache(phrases)

    def say_cached(self, text: str) -> bool:
        method = getattr(self.speaker, "say_cached", None)
        if not callable(method):
            return False
        assistant = self.assistant
        assistant.speaking = True
        started = time.monotonic()
        try:
            return bool(method(text))
        finally:
            assistant.speaking = False
            assistant.mic.flush(time.monotonic() - started + 0.1)

    def stop(self) -> None:
        self.speaker.stop()


class Assistant:
    def __init__(self, config: Config, log=None, dry_run: bool = False, speaker=None):
        self.config = config
        self.log = log
        self.dry_run = dry_run
        self.speaking = False
        self._stop = threading.Event()
        self._manual = threading.Event()

        vad = VadConfig(
            silence_ms=int(config.get("behavior.silence_ms", 500) or 500),
            max_utterance_seconds=float(config.get("behavior.max_utterance_seconds", 15) or 15),
            min_speech_seconds=float(config.get("behavior.min_speech_ms", 250) or 250) / 1000.0,
            min_rms=float(config.get("behavior.min_rms", 0.006) or 0.006),
            threshold_factor=float(config.get("behavior.threshold_factor", 2.8) or 2.8),
            speech_start_frames=max(
                2,
                int(float(config.get("behavior.speech_start_ms", 180) or 180) / VadConfig().frame_ms),
            ),
        )
        from .audio import resolve_input_device

        self.mic = Microphone(vad, log=log, device=resolve_input_device(config.get("audio.input_device")))
        self.mic.on_speech_start = self._heard_you
        self._ack_at = 0.0
        self.matcher = WakeMatcher(config)
        self.speaker = speaker if speaker is not None else Speaker(config, log=log)
        self.runner = ActionRunner(config, speaker=None, log=log, dry_run=dry_run)

        # One model, one transcript. The old design used tiny to spot the name
        # and then re-ran the same audio through the big model, which doubled
        # the work and added a whole failure mode: on real Egyptian Arabic tiny
        # writes things like "ورسفة في الهاتف" for a plain sentence, so the
        # name was never seen and nothing happened. The command model now does
        # both jobs, and when the two settings are equal they share one
        # instance instead of loading the weights twice.
        self.wake_stt = Transcriber(
            model_size=str(config.get("stt.wake_model", "small") or "small"),
            compute_type=str(config.get("stt.compute_type", "int8") or "int8"),
            language=str(config.get("stt.language", "ar") or "ar"),
            beam_size=1,
            initial_prompt="",
            device=str(config.get("stt.device", "cpu") or "cpu"),
            log=log,
        )
        self.command_stt = Transcriber(
            model_size=str(config.get("stt.model", "small") or "small"),
            compute_type=str(config.get("stt.compute_type", "int8") or "int8"),
            language=str(config.get("stt.language", "ar") or "ar"),
            beam_size=int(config.get("stt.beam_size", 1) or 1),
            initial_prompt=str(config.get("stt.initial_prompt", "") or ""),
            device=str(config.get("stt.device", "cpu") or "cpu"),
            no_speech_threshold=float(config.get("stt.no_speech_threshold", 1.0) or 1.0),
            log_prob_threshold=_optional_float(config.get("stt.log_prob_threshold", "")),
            log=log,
        )

        if self.wake_stt.model_size == self.command_stt.model_size:
            # same weights, one load
            self.wake_stt = self.command_stt

        guarded = _MicAwareSpeaker(self, self.speaker)
        self.runner.speaker = guarded
        self.brain = Brain(
            config,
            runner=self.runner,
            speaker=guarded,
            listener=self.listen_for_answer,
            log=log,
        )

    # -- lifecycle -------------------------------------------------------
    def run(self) -> None:
        if self.log is not None:
            from . import __version__

            self.log.info("عباس %s بدأ يسمع", __version__)
        try:
            self.speaker.precache()
        except Exception:
            pass
        try:
            print("بجهز موديل الاسم...")
            self.wake_stt.load()
            threading.Thread(target=self._load_command_model, daemon=True).start()
        except Exception as exc:
            if self.log is not None:
                self.log.warning("model preload failed: %s", exc)

        try:
            restored = self.runner.restore_timers()
            if restored and self.log is not None:
                self.log.info("رجعت %d مؤقت كان لسه شغال", restored)
        except Exception:
            pass
        try:
            self.mic.open()
        except Exception as exc:
            message = f"مش قادر أفتح المايك: {exc}\nشغل: abbas --selfcheck"
            if self.log is not None:
                self.log.error(message)
            print(message)
            return
        try:
            while not self._stop.is_set():
                # One bad turn must never end the assistant. This loop used to
                # have no except at all, so the first exception anywhere - a
                # reply that failed to play, an action that raised, a device
                # that vanished - fell through to the finally below, closed the
                # microphone and killed the thread. The tray icon stayed up and
                # the app looked alive while being completely deaf: the first
                # command worked and nothing after it did.
                try:
                    if self._manual.is_set():
                        self._manual.clear()
                        self.listen_now()
                        continue
                    self._one_round(force=False)
                except Exception:
                    if self.log is not None:
                        self.log.exception("جولة فشلت، وعباس لسه شغال")
                    self.mic.drop_pending()
                    self.speaking = False
                    time.sleep(0.2)
        finally:
            self.mic.close()
            self.runner.cancel_timers()
            if self.log is not None:
                self.log.info("عباس وقف")

    def stop(self) -> None:
        self._stop.set()

    def trigger(self) -> None:
        """Listen now, without waiting for the name (hotkey / tray)."""
        self._manual.set()

    # -- one pass of the loop --------------------------------------------
    def _one_round(self, force: bool = False) -> None:
        if self.log is not None:
            self.log.debug("دورة: بستنى كلام")
        audio = self.mic.read_utterance(timeout=0.5)
        if audio is None:
            return
        if self.speaking:
            return
        # He stopped talking: say "لحظة" now, before the transcript starts, so
        # the wait is covered by an answer instead of silence.
        self._ack()
        if force:
            self.handle(self.command_stt.transcribe(audio))
            return

        heard = self.wake_stt.transcribe(audio)
        if self.log is not None:
            # one line per captured sound: this is how we find out whether the
            # microphone is opening at all, and what tiny heard when it did
            self.log.info("سمعت %r (مقطع %.2f ثانية)", heard, len(audio) / 16000)
        if not heard:
            return
        match = self.matcher.check(heard)
        if (
            not match.matched
            and self.wake_stt is not self.command_stt
            and self.matcher.name_first(heard)
        ):
            # The tiny model heard the name but garbled what came after it.
            # Decide with the accurate model before ignoring the user.
            accurate = self.command_stt.transcribe(audio)
            if self.log is not None:
                self.log.debug("second opinion=%r", accurate)
            match = self.matcher.check(accurate)
            if match.matched and not match.command:
                match.command = ""
        if self.log is not None:
            self.log.debug("heard=%r matched=%s", heard, match.matched)
        if not match.matched:
            return

        # The blip already went out when the detector said speech had started:
        # he hears "I am listening" immediately and then waits for the work,
        # which is the right way round.
        if match.command:
            if self.wake_stt is self.command_stt:
                # the transcript we just made is already the good one, and the
                # matcher has already cut the greeting and the name off the
                # front, so the brain sees "افتح يوتيوب" and not "صباح الخير
                # يا عباس افتح يوتيوب"
                self.handle(match.command)
                return
            # two different models: the small one only had to spot the name, so
            # transcribe the same audio again for accurate words, then cut the
            # greeting and the name off that version too
            accurate = self.command_stt.transcribe(audio)
            again = self.matcher.check(accurate) if accurate else None
            if again is not None and again.matched and again.command:
                self.handle(again.command)
            else:
                self.handle(accurate or match.command)
            return

        timeout = float(self.config.get("behavior.listen_timeout_seconds", 7) or 7)
        audio = self.mic.read_utterance(timeout=timeout)
        if audio is None:
            # silence here used to be invisible in the log, which made this
            # exact failure impossible to diagnose from the user's side
            if self.log is not None:
                self.log.info("مفيش أمر بعد النداء (استنيت %.0f ثانية)", timeout)
            self._beep_missed()
            return
        text = self.command_stt.transcribe(audio)
        if not text.strip():
            if self.log is not None:
                self.log.info("الأمر طلع فاضي (مقطع %.2f ثانية)", len(audio) / 16000)
            self._beep_missed()
            return
        self.handle(text)

    def _load_command_model(self) -> None:
        try:
            self.command_stt.load()
            if self.log is not None:
                self.log.info("command model ready")
        except Exception as exc:
            if self.log is not None:
                self.log.warning("command model preload failed: %s", exc)

    def listen_now(self) -> None:
        """Hotkey / tray: listen for one command without the wake word."""
        timeout = float(self.config.get("behavior.listen_timeout_seconds", 7) or 7)
        audio = self.mic.read_utterance(timeout=timeout)
        if audio is None:
            return
        self.handle(self.command_stt.transcribe(audio))

    def handle(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.log is not None:
            self.log.info("command=%r", text)
        try:
            self.brain.handle(text)
        except Exception:
            if self.log is not None:
                self.log.exception("handle failed for %r", text)
            try:
                self.brain.say("حصلت مشكلة، جرب تاني.")
            except Exception:
                pass

    def listen_for_answer(self, timeout: float | None = None) -> str:
        audio = self.mic.read_utterance(timeout=timeout)
        if audio is None:
            return ""
        return self.command_stt.transcribe(audio)

    # -- little helpers ---------------------------------------------------
    def _ack(self) -> None:
        """Say "لحظة" out loud the moment the segment closes.

        It is played from a wav that was synthesized at startup, so it starts
        at once instead of waiting on a synth call, and it runs on its own
        thread so the transcript is being made while he hears it. The guarded
        speaker drains the echo and leaves everything newer alone.
        """
        phrase = str(self.config.get("ui.ack_phrase", "لحظة") or "").strip()
        if not phrase or self.speaking:
            return
        now = time.monotonic()
        gap = float(self.config.get("ui.ack_min_seconds", 2.5) or 0)
        if now - self._ack_at < gap:
            return
        speaker = getattr(self.brain, "speaker", None)
        cached = getattr(speaker, "say_cached", None)
        if not callable(cached):
            return
        self._ack_at = now

        def worker():
            try:
                if cached(phrase):
                    return
                say = getattr(speaker, "say", None)
                if callable(say):
                    # first run, or the voice changed and the cache is cold:
                    # synthesize it once, off the main path
                    say(phrase)
            except Exception:
                pass

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread

    def _heard_you(self) -> None:
        """Speech just started: say so now, before anything is transcribed."""
        if not self.config.get("ui.beep_on_speech_start", False):
            return
        if self.speaking:
            # it is our own voice coming back through the speakers, and beeping
            # at it would start a conversation with itself
            return
        scrub = getattr(self.mic, "scrub", None)
        if callable(scrub):
            scrub(150)
        sounds.in_background(sounds.heard)

    def _beep_missed(self) -> None:
        """Two low blips mean "I am here but I heard no command"."""
        if not self.config.get("ui.beep_on_missed", True):
            return
        sounds.in_background(sounds.missed)

    # -- hotkey -----------------------------------------------------------
    def start_hotkey(self) -> None:
        spec = str(self.config.get("ui.hotkey", "ctrl+alt+a") or "")
        if not spec:
            return
        try:
            from pynput import keyboard
        except Exception:
            if self.log is not None:
                self.log.warning("pynput مش متاح، الهوت كي مش هيشتغل")
            return
        combo = "+".join(f"<{part.strip()}>" if len(part.strip()) > 1 else part.strip() for part in spec.split("+"))
        try:
            listener = keyboard.GlobalHotKeys({combo: self.trigger})
            listener.daemon = True
            listener.start()
        except Exception:
            if self.log is not None:
                self.log.exception("مقدرتش أسجل الهوت كي %s", combo)
