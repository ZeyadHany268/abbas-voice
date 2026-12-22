"""Microphone capture and voice activity detection.

A small energy VAD, deliberately dependency-light: it tracks the room's noise
floor and calls anything clearly louder than it "speech". That is enough to cut
the stream into utterances, which is all the wake word and the command
recogniser need. No cloud, no upload, nothing recorded to disk.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass

import numpy as np

__all__ = [
    "SAMPLE_RATE",
    "VadConfig",
    "EnergyVAD",
    "Microphone",
    "list_input_devices",
    "resolve_input_device",
    "mic_check",
]

SAMPLE_RATE = 16000


@dataclass
class VadConfig:
    frame_ms: int = 30
    min_rms: float = 0.006
    threshold_factor: float = 2.8
    # Sound before we call it speech. Six of the last eight frames is 180 ms of
    # a 240 ms window: a 90 ms beep from the speakers can never fill that, and
    # one quiet frame in the middle of a word does not spoil it either.
    speech_start_frames: int = 6
    speech_window_frames: int = 8
    silence_ms: int = 600
    max_utterance_seconds: float = 15.0
    min_speech_seconds: float = 0.25
    noise_floor_alpha: float = 0.05
    preroll_frames: int = 6
    warmup_frames: int = 15  # ~450ms of listening to the room before trusting it

    @property
    def frame_samples(self) -> int:
        return int(SAMPLE_RATE * self.frame_ms / 1000)


class EnergyVAD:
    """Frame-at-a-time voice activity detector.

    ``push`` returns one of ``silence``, ``start``, ``speech`` or ``end``.
    ``utterance`` holds the samples of the segment that just ended.
    """

    def __init__(self, config: VadConfig | None = None):
        self.config = config or VadConfig()
        self.reset()

    def reset(self, keep_room: bool = False) -> None:
        """Forget the current utterance.

        ``keep_room`` keeps what it learned about the room: the noise floor and
        the fact that warm-up already happened. Without it, everything spoken
        in the first 450ms after a reset is thrown away as warm-up, which is
        exactly the wrong thing to do right after a beep.
        """
        noise_floor = self._noise_floor if keep_room else 0.0
        warmup = self._warmup if keep_room else 0
        self._speaking = False
        self._speech_frames = 0
        self._loud_history: list[bool] = []
        self._silence_frames = 0
        self._noise_floor = noise_floor
        self._frames: list[np.ndarray] = []
        self._preroll: list[np.ndarray] = []
        self._warmup = warmup
        self.utterance: np.ndarray | None = None

    @property
    def speaking(self) -> bool:
        return self._speaking

    def _threshold(self) -> float:
        return max(self.config.min_rms, self._noise_floor * self.config.threshold_factor)

    def _learn_room(self, rms: float) -> None:
        """Track the quietest the room gets, not its average.

        The old average-based floor had a fatal flaw: speak during the first
        half second, which is exactly what somebody does when the assistant
        starts, and the average rises to speech level. The bar then sits 2.8x
        above his own voice and he is deaf until it slowly decays. A minimum
        cannot be poisoned by speech, and it still follows a room that gets
        noisier, because it leaks upwards very slowly.
        """
        if self._noise_floor <= 0 or rms < self._noise_floor:
            self._noise_floor = rms
        else:
            self._noise_floor += (rms - self._noise_floor) * 0.0005
        if self._noise_floor < 1e-5:
            self._noise_floor = 1e-5

    def push(self, frame: np.ndarray) -> str:
        if frame.size == 0:
            return "silence"
        rms = float(np.sqrt(np.mean(np.square(frame, dtype=np.float64))))
        loud = rms > self._threshold()
        max_frames = int(self.config.max_utterance_seconds * 1000 / self.config.frame_ms)
        silence_needed = int(self.config.silence_ms / self.config.frame_ms)

        if not self._speaking:
            self._learn_room(rms)
            if self._warmup < self.config.warmup_frames:
                self._warmup += 1
                return "silence"
            self._preroll.append(frame)
            if len(self._preroll) > self.config.preroll_frames:
                self._preroll.pop(0)
            self._loud_history.append(loud)
            if len(self._loud_history) > self.config.speech_window_frames:
                self._loud_history.pop(0)
            self._speech_frames = sum(1 for item in self._loud_history if item)
            if self._speech_frames >= self.config.speech_start_frames:
                self._speaking = True
                self._silence_frames = 0
                self._loud_history = []
                self._frames = list(self._preroll)
                self._preroll = []
                self.utterance = None
                return "start"
            return "silence"

        self._frames.append(frame)
        if loud:
            self._silence_frames = 0
        else:
            self._silence_frames += 1

        if self._silence_frames >= silence_needed or len(self._frames) >= max_frames:
            self.utterance = self._finish()
            return "end"
        return "speech"

    def _finish(self) -> np.ndarray | None:
        frames = self._frames
        self._speaking = False
        self._frames = []
        self._speech_frames = 0
        self._loud_history = []
        self._silence_frames = 0
        if not frames:
            return None
        audio = np.concatenate(frames).astype(np.float32)
        seconds = audio.size / SAMPLE_RATE
        if seconds < self.config.min_speech_seconds:
            return None
        return audio


class Microphone:
    """Thin wrapper over sounddevice: frames in, utterances out."""

    def __init__(self, vad_config: VadConfig | None = None, device=None, log=None):
        self.vad = EnergyVAD(vad_config)
        self.device = device
        self.log = log
        self._queue: queue.Queue = queue.Queue(maxsize=400)
        self._stream = None
        self._lock = threading.Lock()

    # -- lifecycle -------------------------------------------------------
    def open(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        frame = self.vad.config.frame_samples
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            blocksize=frame,
            channels=1,
            dtype="float32",
            device=self.device,
            callback=self._callback,
        )
        self._stream.start()

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ARG002
        try:
            self._queue.put_nowait(indata[:, 0].copy())
        except queue.Full:
            pass

    def close(self) -> None:
        with self._lock:
            if self._stream is not None:
                try:
                    self._stream.stop()
                    self._stream.close()
                finally:
                    self._stream = None

    def drop_pending(self) -> None:
        """Throw away buffered audio without forgetting the room.

        Used after the beep: the beep comes out of the speakers and goes
        straight back into the microphone, and those few loud frames used to
        look like the start of a command.
        """
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def flush(self) -> None:
        """Throw away whatever is buffered (used right after speaking)."""
        self.drop_pending()
        self.vad.reset(keep_room=True)

    # -- reading ---------------------------------------------------------
    def read_utterance(self, timeout: float | None = None) -> np.ndarray | None:
        """Block until a whole utterance is available (or timeout)."""
        import time

        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if remaining is not None and remaining <= 0:
                return None
            try:
                frame = self._queue.get(timeout=0.2 if remaining is None else min(0.2, remaining))
            except queue.Empty:
                continue
            state = self.vad.push(frame)
            if state == "end":
                audio = self.vad.utterance
                self.vad.utterance = None
                if audio is not None:
                    return audio


def resolve_input_device(value) -> int | None:
    """A device index from a config value: "", "3" or part of a name."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    try:
        import sounddevice as sd

        for index, device in enumerate(sd.query_devices()):
            if device.get("max_input_channels", 0) <= 0:
                continue
            if text.lower() in str(device.get("name", "")).lower():
                return index
    except Exception:
        return None
    return None


def mic_check(config, seconds: float = 5.0, out=print, log=None) -> int:
    """Record once, show the level, and say what Whisper heard.

    This is the one check that separates "the microphone is wrong" from
    "Whisper heard nothing" from "the detector closed too early".
    """
    import sounddevice as sd

    device = resolve_input_device(config.get("audio.input_device"))
    try:
        info = sd.query_devices(device, kind="input") if device is not None else sd.query_devices(kind="input")
    except Exception as exc:
        out(f"مش قادر أقرأ إعدادات المايك: {exc}")
        return 1
    out(f"المايك: {info.get('name', '?')}")
    out(f"اتكلم دلوقتي بالجملة اللي بتقولها عادةً... ({seconds:.0f} ثواني)")
    try:
        audio = sd.rec(
            int(seconds * SAMPLE_RATE),
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            device=device,
        )
        sd.wait()
    except Exception as exc:
        out(f"التسجيل فشل: {exc}")
        return 1

    samples = audio[:, 0] if getattr(audio, "ndim", 1) > 1 else audio
    peak = float(np.abs(samples).max())
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    out(f"أعلى مستوى: {peak:.4f}   متوسط: {rms:.4f}")
    if peak < 0.01:
        out("المايك شبه ساكت: يا إما الجهاز ده مش مايك، يا إما مكتوم من ويندوز. جرّب --list-devices وحدد واحد بـ --set audio.input_device=N")

    from .stt import Transcriber

    model = str(config.get("stt.model", "small") or "small")
    transcriber = Transcriber(
        model_size=model,
        compute_type=str(config.get("stt.compute_type", "int8") or "int8"),
        language=str(config.get("stt.language", "ar") or "ar"),
        beam_size=int(config.get("stt.beam_size", 5) or 5),
        log=log,
    )
    heard = transcriber.transcribe(samples)
    out(f"whisper {model} سمع: {heard!r}")
    if not heard.strip():
        out("يعني المايك شغال لكن Whisper مطلعش كلام من التسجيل ده.")
    return 0


def list_input_devices() -> list[str]:
    """Every input device Windows reports, as readable lines."""
    try:
        import sounddevice as sd
    except Exception:
        return []
    names = []
    try:
        for index, device in enumerate(sd.query_devices()):
            if device.get("max_input_channels", 0) > 0:
                names.append(f"[{index}] {device.get('name', '?')}")
    except Exception:
        return []
    return names
