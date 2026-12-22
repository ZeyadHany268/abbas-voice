"""The two sounds, and the moment the first one fires.

He asked for feedback the instant he is heard: the blip belongs to the detector
deciding speech has started, not to the transcript. That is what these tests
pin down, together with the two sounds staying different from each other.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from abbas import sounds  # noqa: E402
from abbas.audio import EnergyVAD, Microphone, VadConfig  # noqa: E402


class SoundTests(unittest.TestCase):
    def test_heard_and_action_are_not_the_same_sound(self):
        self.assertNotEqual(sounds.HEARD, sounds.ACTION)
        self.assertNotEqual(sounds.HEARD[0], sounds.ACTION[0], "a different pitch, or they blur")

    def test_the_action_tick_is_the_shorter_one(self):
        self.assertLess(sounds.ACTION[1], sounds.HEARD[1])

    def test_the_alarm_is_a_pattern_not_a_blip(self):
        self.assertGreater(len(sounds.ALARM), 1)
        self.assertGreater(sounds.ALARM[0][1], sounds.HEARD[1], "a timer has to be noticed")

    def test_playing_never_raises_without_a_sound_card(self):
        self.assertIn(sounds.play(1200, 90), (True, False))
        sounds.missed()  # must not raise


def frames(seconds: float, amplitude: float, frame_ms: int = 30):
    size = int(16000 * frame_ms / 1000)
    count = int(seconds * 1000 / frame_ms)
    rng = np.random.default_rng(7)
    return [rng.normal(0, amplitude, size).astype(np.float32) for _ in range(count)]


class SpeechStartTests(unittest.TestCase):
    def build(self):
        mic = Microphone(VadConfig())
        heard = []
        mic.on_speech_start = lambda: heard.append("now")
        return mic, heard

    def test_the_hook_fires_when_speech_starts_not_when_it_ends(self):
        mic, heard = self.build()
        # 450 ms of a quiet room, then loud speech
        for frame in frames(0.5, 0.0005) + frames(0.6, 0.08):
            mic._queue.put(frame)
        mic.read_utterance(timeout=2.0)
        self.assertEqual(heard, ["now"], "one blip per utterance, at its start")

    def test_scrub_replaces_the_frames_the_blip_would_be_in(self):
        mic, heard = self.build()
        mic.scrub(150)
        self.assertEqual(mic._scrub_frames, 5)
        for frame in frames(0.5, 0.0005) + frames(0.6, 0.08) + frames(0.9, 0.0005):
            mic._queue.put(frame)
        audio = mic.read_utterance(timeout=2.0)
        self.assertIsNotNone(audio)
        self.assertEqual(heard, ["now"])

    def test_a_blip_alone_cannot_open_an_utterance(self):
        # 90 ms of tone is three frames, and the detector wants six of eight
        vad = EnergyVAD(VadConfig())
        for frame in frames(0.5, 0.0005):
            vad.push(frame)
        states = [vad.push(frame) for frame in frames(0.09, 0.3)]
        self.assertNotIn("start", states)


if __name__ == "__main__":
    unittest.main()
