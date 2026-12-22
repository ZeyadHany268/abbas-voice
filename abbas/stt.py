"""Speech to text with faster-whisper.

Whisper handles Egyptian Arabic well when it is told the language is Arabic and
given an Arabic prompt, which is exactly what this wrapper does. The wake word
uses a tiny model (fast, always listening); commands use a bigger one for
accuracy.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["Transcriber", "MODEL_SIZES"]

MODEL_SIZES = ("tiny", "base", "small", "medium", "large-v3")


@dataclass
class Transcriber:
    model_size: str = "small"
    compute_type: str = "int8"
    language: str = "ar"
    beam_size: int = 1
    initial_prompt: str = ""
    device: str = "cpu"
    log: object | None = None
    # Whisper throws its own result away when it decides a window is "not
    # speech". On a noisy laptop microphone that decision is often wrong and
    # the answer is an empty string with no explanation anywhere. The caller
    # already decided this is speech (the detector only hands over utterances),
    # so the throwing-away is disabled by default.
    no_speech_threshold: float | None = 1.0
    log_prob_threshold: float | None = None

    def __post_init__(self) -> None:
        self._model = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel

        if self.log is not None:
            self.log.info("loading whisper model %s (%s)", self.model_size, self.compute_type)
        try:
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
        except Exception as exc:
            # int8 needs a reasonably modern CPU; old laptops fall back to float32
            if self.compute_type == "float32":
                raise
            if self.log is not None:
                self.log.warning("int8 مش شغال (%s)، هنستخدم float32", exc)
            self.compute_type = "float32"
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type="float32",
            )

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        if audio is None or getattr(audio, "size", 0) == 0:
            return ""
        if audio.dtype != np.float32:
            audio = audio.astype(np.float32)
        peak = float(np.max(np.abs(audio)))
        if peak < 1e-4:
            return ""
        if peak < 0.2:
            # A quiet laptop microphone can land around -28 dBFS, which is
            # enough for a human and not enough for Whisper: it answers with
            # nothing at all. Lifting the clip to a comfortable level is safe
            # and costs one multiply, and it is capped so a silent room is not
            # amplified into a hiss.
            audio = audio * min(20.0, 0.5 / peak)
        self.load()
        segments, info = self._model.transcribe(
            audio,
            language=language or self.language,
            beam_size=self.beam_size,
            initial_prompt=self.initial_prompt or None,
            condition_on_previous_text=False,
            vad_filter=False,
            no_speech_threshold=self.no_speech_threshold,
            log_prob_threshold=self.log_prob_threshold,
        )
        if self.log is not None:
            self.log.debug(
                "whisper %s: duration=%.1f lang=%s p=%.2f",
                self.model_size,
                getattr(info, "duration", 0.0) or 0.0,
                getattr(info, "language", "?"),
                getattr(info, "language_probability", 0.0) or 0.0,
            )
        return " ".join(segment.text.strip() for segment in segments).strip()
