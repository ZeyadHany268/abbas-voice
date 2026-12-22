"""Whisper needs a usable level, not just a signal."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from abbas.stt import Transcriber  # noqa: E402


def transcriber(captured):
    tr = Transcriber(model_size="tiny")

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            captured.append(audio)
            return [], {}

    tr._model = FakeModel()
    return tr


class QuietAudioTests(unittest.TestCase):
    def test_a_quiet_clip_is_lifted_before_whisper(self):
        captured = []
        quiet = (np.random.rand(16000).astype("float32") - 0.5) * 0.08  # peak ~0.04
        transcriber(captured).transcribe(quiet)
        self.assertGreater(float(np.max(np.abs(captured[0]))), 0.4)

    def test_a_normal_clip_is_left_alone(self):
        captured = []
        loud = (np.random.rand(16000).astype("float32") - 0.5) * 2 * 0.9
        transcriber(captured).transcribe(loud)
        self.assertAlmostEqual(
            float(np.max(np.abs(captured[0]))), float(np.max(np.abs(loud))), places=5
        )

    def test_a_silent_clip_is_not_amplified(self):
        captured = []
        self.assertEqual(transcriber(captured).transcribe(np.zeros(16000, dtype="float32")), "")
        self.assertEqual(captured, [])
