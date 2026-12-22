"""End to end: a real wav in, a real command out.

This is the test that matters. It does not test helpers in isolation: it feeds
frames into the microphone queue exactly like the sound card callback does, and
then runs the assistant's own loop, so the voice detector, the speech model, the
wake matcher, the command model and the brain all run for real.

It needs a wav, so it is skipped unless ABBAS_E2E_WAV points at one:

    ABBAS_E2E_WAV=/path/to/mic-test.wav python -m unittest tests.test_pipeline_e2e

The wav should be 16 kHz mono, somebody saying the name and then a command,
which is exactly what --mic-check records. One assistant runs all three
variants because loading the speech model three times needs more memory than a
laptop has.
"""

import os
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from abbas.assistant import Assistant  # noqa: E402
from abbas.config import Config  # noqa: E402

WAV = os.environ.get("ABBAS_E2E_WAV", "")


def load_wav(path: str) -> np.ndarray:
    import soundfile as sf

    data, rate = sf.read(path, dtype="float32")
    if getattr(data, "ndim", 1) > 1:
        data = data[:, 0]
    if rate != 16000:
        index = (np.arange(int(len(data) * 16000 / rate)) * rate / 16000).astype(int)
        data = data[index]
    data = data.astype(np.float32)
    # A real recording always ends with the room being quiet again. Without
    # that the detector is still mid-utterance when the file runs out and the
    # segment is never handed over, which is true of any clip cut off mid-word
    # and not what a conversation looks like.
    tail = float(np.sqrt(np.mean(data[-1600:] ** 2))) if len(data) > 1600 else 0.0
    if tail > 0.01:
        data = np.concatenate([data, np.zeros(16000 * 3 // 2, dtype=np.float32)])
    return data


@unittest.skipUnless(WAV and Path(WAV).exists(), "set ABBAS_E2E_WAV to a real Arabic wav")
class EndToEndAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = Config(
            {
                "stt": {"model": "small", "wake_model": "small"},
                "behavior": {"silence_ms": 600, "min_speech_ms": 250},
                "ui": {"beep_on_speech_start": False, "ack_phrase": ""},
            }
        )
        cls.assistant = Assistant(config, log=None, dry_run=True)
        cls.assistant.mic.open = lambda: None  # no sound card in a test
        cls.original_handle = cls.assistant.handle

    def _feed(self, audio):
        assistant = self.assistant
        handled = []

        def record(text):
            handled.append(text)
            return None  # the brain is not under test here

        assistant.handle = record
        assistant.mic.drop_pending()
        assistant.mic.vad.reset()

        frame = assistant.mic.vad.config.frame_samples
        frames = [audio[i : i + frame] for i in range(0, len(audio) - frame + 1, frame)]
        done = threading.Event()

        def producer():
            for chunk in frames:
                assistant.mic._queue.put(chunk)
                time.sleep(0.030)  # the sound card delivers a frame every 30 ms
            done.set()

        threading.Thread(target=producer, daemon=True).start()
        deadline = time.time() + 120
        while time.time() < deadline:
            assistant._one_round()
            if done.is_set() and assistant.mic._queue.empty():
                break
        assistant.handle = self.original_handle
        return handled

    def test_the_whole_path_on_the_real_recording(self):
        audio = load_wav(WAV)
        self.assertGreater(float(np.abs(audio).max()), 0.01, "the wav is silent")

        handled = self._feed(audio)
        self.assertTrue(handled, "nothing reached the brain: no segment was handed over")
        joined = " ".join(handled)
        self.assertTrue(
            any(word in joined for word in ("افتح", "فتح", "يوتيوب", "تيو")),
            f"the command was not understood as an open request: {joined!r}",
        )

        peak = float(np.abs(audio).max())
        quiet = audio * (0.05 / peak) if peak else audio
        self.assertTrue(self._feed(quiet), "a quiet speaker was not heard at all")

        rng = np.random.default_rng(7)
        noise = rng.normal(0, 1, len(audio)).astype(np.float32)
        noise *= 0.02 / float(np.sqrt((noise**2).mean()))
        self.assertTrue(self._feed(audio + noise), "background noise stopped the detector")


class LoopSurvivesTests(unittest.TestCase):
    """The assistant's own run() loop, not just one call to it."""

    @unittest.skipUnless(WAV and Path(WAV).exists(), "set ABBAS_E2E_WAV to a real Arabic wav")
    def test_two_commands_in_a_row_through_the_live_loop(self):
        config = Config(
            {
                "stt": {"model": "small", "wake_model": "small"},
                "behavior": {"silence_ms": 600, "min_speech_ms": 250},
                "ui": {"beep_on_speech_start": False, "ack_phrase": ""},
            }
        )
        assistant = Assistant(config, log=None, dry_run=True)
        assistant.mic.open = lambda: None
        assistant.mic.close = lambda: None
        handled = []

        def record(text):
            handled.append(text)

        assistant.handle = record

        audio = load_wav(WAV)
        frame = assistant.mic.vad.config.frame_samples
        frames = [audio[i : i + frame] for i in range(0, len(audio) - frame + 1, frame)]

        thread = threading.Thread(target=assistant.run, daemon=True)
        thread.start()

        def feed(count, timeout=90):
            for chunk in frames:
                assistant.mic._queue.put(chunk)
                time.sleep(0.030)
            deadline = time.time() + timeout
            while time.time() < deadline and len(handled) < count:
                time.sleep(0.2)

        feed(1)
        self.assertEqual(len(handled), 1, "the first command did not arrive")
        feed(2)
        self.assertEqual(len(handled), 2, "the second command never arrived: the loop died after the first")
        assistant.stop()
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive(), "run() did not stop when asked")


if __name__ == "__main__":
    unittest.main()
