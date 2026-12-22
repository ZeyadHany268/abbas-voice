import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from unittest import mock  # noqa: E402

from abbas.audio import (  # noqa: E402
    SAMPLE_RATE,
    EnergyVAD,
    Microphone,
    VadConfig,
    resolve_input_device,
)


def frame(amplitude: float) -> np.ndarray:
    samples = VadConfig().frame_samples
    return np.full(samples, amplitude, dtype=np.float32)


def warmup(vad: EnergyVAD, frames: int = 20, amplitude: float = 0.001) -> None:
    """Let the VAD listen to a quiet room first, like it does at startup."""
    for _ in range(frames):
        vad.push(frame(amplitude))


def noise_frame(amplitude: float, seed: int) -> np.ndarray:
    samples = VadConfig().frame_samples
    rng = np.random.default_rng(seed)
    return (rng.standard_normal(samples) * amplitude).astype(np.float32)


class InputDeviceTests(unittest.TestCase):
    def test_an_empty_setting_means_the_windows_default(self):
        self.assertIsNone(resolve_input_device(""))
        self.assertIsNone(resolve_input_device(None))

    def test_a_number_picks_that_device(self):
        self.assertEqual(resolve_input_device("3"), 3)

    def test_part_of_a_name_picks_the_first_match(self):
        fake = types.SimpleNamespace(
            query_devices=lambda: [
                {"name": "Speakers", "max_input_channels": 0},
                {"name": "Headset Microphone", "max_input_channels": 1},
                {"name": "USB Microphone", "max_input_channels": 1},
            ]
        )
        with mock.patch.dict(sys.modules, {"sounddevice": fake}):
            self.assertEqual(resolve_input_device("headset"), 1)
            self.assertIsNone(resolve_input_device("nothing like this"))


class RoomMemoryTests(unittest.TestCase):
    def test_reset_keeps_what_it_learned_about_the_room(self):
        vad = EnergyVAD(VadConfig())
        warmup(vad, 20)
        vad._noise_floor = 0.02
        vad.reset(keep_room=True)
        self.assertEqual(vad._warmup, VadConfig().warmup_frames)
        self.assertAlmostEqual(vad._noise_floor, 0.02)

    def test_a_plain_reset_forgets_the_room(self):
        vad = EnergyVAD(VadConfig())
        warmup(vad, 20)
        vad._noise_floor = 0.02
        vad.reset()
        self.assertEqual(vad._warmup, 0)
        self.assertEqual(vad._noise_floor, 0.0)

    def test_dropping_pending_audio_leaves_the_vad_alone(self):
        mic = Microphone(VadConfig())
        warmup(mic.vad, 20)
        mic._queue.put(frame(0.5))
        mic._queue.put(frame(0.5))
        mic.drop_pending()
        self.assertTrue(mic._queue.empty())
        self.assertEqual(mic.vad._warmup, VadConfig().warmup_frames)


class VadTests(unittest.TestCase):
    def test_quiet_room_is_silence(self):
        vad = EnergyVAD()
        states = [vad.push(frame(0.0)) for _ in range(20)]
        self.assertTrue(all(state == "silence" for state in states))

    def test_speech_is_detected_and_closed(self):
        vad = EnergyVAD(VadConfig(silence_ms=150, min_speech_seconds=0.1))
        warmup(vad)
        states = []
        for _ in range(6):
            states.append(vad.push(noise_frame(0.2, 1)))
        for _ in range(10):
            states.append(vad.push(frame(0.0)))
        self.assertIn("start", states)
        self.assertIn("end", states)
        self.assertIsNotNone(vad.utterance)
        self.assertGreater(vad.utterance.size, SAMPLE_RATE * 0.05)

    def test_a_beep_cannot_open_a_segment(self):
        # a winsound beep is 90 ms: three frames. It used to be enough to open
        # a segment that then closed 600 ms later with nothing in it.
        vad = EnergyVAD(VadConfig(silence_ms=150, min_speech_seconds=5.0))
        warmup(vad)
        for index in range(3):
            vad.push(noise_frame(0.2, index))
        states = [vad.push(frame(0.0)) for _ in range(10)]
        self.assertNotIn("start", states)
        self.assertIsNone(vad.utterance)

    def test_short_blip_is_dropped(self):
        vad = EnergyVAD(VadConfig(silence_ms=150, min_speech_seconds=5.0))
        warmup(vad)
        for index in range(8):
            vad.push(noise_frame(0.2, index))
        states = [vad.push(frame(0.0)) for _ in range(10)]
        self.assertIn("end", states)
        self.assertIsNone(vad.utterance)

    def test_loud_room_raises_the_threshold(self):
        vad = EnergyVAD()
        for index in range(40):
            vad.push(noise_frame(0.05, index))
        # a steady loud room must not look like somebody talking
        self.assertFalse(vad.speaking)

    def test_speech_over_a_loud_room_is_still_heard(self):
        vad = EnergyVAD(VadConfig(silence_ms=150))
        for index in range(20):
            vad.push(noise_frame(0.02, index))
        states = [vad.push(noise_frame(0.3, 100 + i)) for i in range(6)]
        self.assertIn("start", states)

    def test_max_length_forces_an_end(self):
        vad = EnergyVAD(VadConfig(max_utterance_seconds=0.3, silence_ms=5000))
        warmup(vad)
        states = [vad.push(noise_frame(0.3, index)) for index in range(40)]
        self.assertIn("end", states)

    def test_reset_clears_state(self):
        vad = EnergyVAD(VadConfig(silence_ms=60))
        warmup(vad)
        for _ in range(4):
            vad.push(noise_frame(0.3, 9))
        vad.reset()
        self.assertFalse(vad.speaking)
        self.assertIsNone(vad.utterance)


class DrainBudgetTests(unittest.TestCase):
    """The echo of "لحظة" must go, and his next sentence must stay."""

    def test_a_budgeted_drain_leaves_the_newer_frames_alone(self):
        mic = Microphone(VadConfig())
        for index in range(40):
            mic._queue.put(noise_frame(0.3, index))
        dropped = mic.drain(0.3)  # 10 frames of 30 ms
        self.assertEqual(dropped, 10)
        self.assertEqual(mic._queue.qsize(), 30)

    def test_a_blind_drain_still_exists_for_the_old_callers(self):
        mic = Microphone(VadConfig())
        for index in range(12):
            mic._queue.put(noise_frame(0.3, index))
        mic.drop_pending()
        self.assertEqual(mic._queue.qsize(), 0)


if __name__ == "__main__":
    unittest.main()
