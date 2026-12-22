"""End-to-end glue test: audio in, wake decision, command, action.

No microphone and no Whisper: the audio source and both recognisers are fakes,
so what is under test is the real Assistant wiring.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from abbas.actions import ActionResult  # noqa: E402
from abbas.assistant import Assistant, preflight  # noqa: E402
from abbas.config import Config  # noqa: E402


class FakeMic:
    def __init__(self, utterances):
        self.utterances = list(utterances)
        self.flushed = 0
        self.opened = False

    def open(self):
        self.opened = True

    def close(self):
        self.opened = False

    def flush(self):
        self.flushed += 1

    def drop_pending(self):
        self.dropped = getattr(self, "dropped", 0) + 1

    def read_utterance(self, timeout=None):
        if not self.utterances:
            return None
        return self.utterances.pop(0)


class FakeTranscriber:
    def __init__(self, texts):
        self.texts = list(texts)

    def transcribe(self, audio, language=None):
        if not self.texts:
            return ""
        return self.texts.pop(0)


class FakeSpeaker:
    def __init__(self):
        self.spoken = []
        self.cached_played = []

    def say(self, text, block=True):
        self.spoken.append(text)

    def say_cached(self, text):
        self.cached_played.append(text)
        return True

    def precache(self, phrases=None):
        return

    def stop(self):
        return


class FakeRunner:
    def __init__(self):
        self.executed = []

    def execute(self, intent):
        self.executed.append(intent)
        return ActionResult(True, f"نفذت {intent.kind}")

    def cancel_timers(self):
        return


def audio(seconds: float = 1.0):
    return np.zeros(int(16000 * seconds), dtype=np.float32)


class AssistantFlowTests(unittest.TestCase):
    def build(self, wake_texts, command_texts, utterances, config=None):
        assistant = Assistant(config or Config({}), dry_run=True, speaker=FakeSpeaker())
        assistant.beeped = []
        assistant._beep = lambda: assistant.beeped.append("wake")
        assistant._beep_missed = lambda: assistant.beeped.append("missed")
        assistant.mic = FakeMic(utterances)
        assistant.wake_stt = FakeTranscriber(wake_texts)
        assistant.command_stt = FakeTranscriber(command_texts)
        assistant.runner = FakeRunner()
        assistant.brain.runner = assistant.runner
        return assistant

    def test_name_then_command(self):
        assistant = self.build(
            wake_texts=["عباس"],
            command_texts=["افتح يوتيوب"],
            utterances=[audio(), audio()],
        )
        assistant._one_round()
        self.assertEqual([intent.kind for intent in assistant.runner.executed], ["open_site"])
        # by default the beep is the only signal, so nothing mutes the mic
        self.assertEqual(assistant.speaker.spoken, ["نفذت open_site"])
        self.assertEqual(assistant.beeped, ["wake"])

    def test_name_and_command_in_one_breath(self):
        assistant = self.build(
            wake_texts=["عباس افتح يوتيوب"],
            command_texts=["افتح يوتيوب"],
            utterances=[audio()],
        )
        assistant._one_round()
        self.assertEqual([intent.kind for intent in assistant.runner.executed], ["open_site"])

    def test_second_opinion_recovers_a_garbled_command(self):
        # الموديل الصغير سمع الاسم بس لخبط اللي بعده، فبنعيد بموديل أدق
        assistant = self.build(
            wake_texts=["يا عباس في تخيوتيو"],
            command_texts=["يا عباس افتح يوتيوب"],
            utterances=[audio()],
        )
        assistant._one_round()
        self.assertEqual([intent.kind for intent in assistant.runner.executed], ["open_site"])

    def test_ordinary_sentence_does_nothing(self):
        assistant = self.build(
            wake_texts=["رحت مع عباس امبارح"],
            command_texts=[],
            utterances=[audio()],
        )
        assistant._one_round()
        self.assertEqual(assistant.runner.executed, [])
        self.assertEqual(assistant.speaker.spoken, [])

    def test_silence_does_nothing(self):
        assistant = self.build(wake_texts=[], command_texts=[], utterances=[None])
        assistant._one_round()
        self.assertEqual(assistant.runner.executed, [])

    def test_name_alone_without_a_following_command(self):
        assistant = self.build(
            wake_texts=["عباس"],
            command_texts=[],
            utterances=[audio()],
        )
        assistant._one_round()
        self.assertEqual(assistant.runner.executed, [])
        # the listen window closed with nothing, so he gets the "missed" beeps
        self.assertEqual(assistant.beeped, ["wake", "missed"])

    def test_spoken_ack_only_when_it_is_cached(self):
        assistant = self.build(
            wake_texts=["عباس"],
            command_texts=["افتح يوتيوب"],
            utterances=[audio(), audio()],
            config=Config({"ui": {"ack_phrase": "أيوه؟"}}),
        )
        assistant._one_round()
        self.assertEqual(assistant.speaker.cached_played, ["أيوه؟"])
        self.assertEqual([intent.kind for intent in assistant.runner.executed], ["open_site"])

    def test_empty_transcript_is_reported_not_ignored(self):
        assistant = self.build(
            wake_texts=["عباس"],
            command_texts=[""],
            utterances=[audio(), audio()],
        )
        assistant._one_round()
        self.assertEqual(assistant.runner.executed, [])
        self.assertEqual(assistant.beeped, ["wake", "missed"])

    def test_manual_trigger_skips_the_name(self):
        assistant = self.build(wake_texts=[], command_texts=["الساعه كام"], utterances=[audio()])
        assistant.listen_now()
        self.assertEqual([intent.kind for intent in assistant.runner.executed], ["time"])

    def test_preflight_returns_a_clear_answer(self):
        ok, message = preflight(Config({}))
        self.assertIsInstance(ok, bool)
        self.assertIsInstance(message, str)
        if not ok:
            self.assertTrue(message)


if __name__ == "__main__":
    unittest.main()
