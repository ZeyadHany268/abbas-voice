import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas.actions import ActionResult  # noqa: E402
from abbas.brain import FALLBACK_LLM_ERROR, FALLBACK_NO_LLM, Brain  # noqa: E402
from abbas.config import Config  # noqa: E402
from abbas.llm import LLMError  # noqa: E402


class FakeRunner:
    def __init__(self):
        self.executed = []

    def execute(self, intent):
        self.executed.append(intent)
        return ActionResult(True, f"نفذت {intent.kind}")


class FakeSpeaker:
    def __init__(self):
        self.spoken = []

    def say(self, text, block=True):
        self.spoken.append(text)

    @property
    def last(self):
        return self.spoken[-1] if self.spoken else ""


class FakeProvider:
    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    def ask(self, messages):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class BrainTests(unittest.TestCase):
    def build(self, provider=None, answers=None):
        self.runner = FakeRunner()
        self.speaker = FakeSpeaker()
        answers = list(answers or [])

        def listener(timeout=None):
            return answers.pop(0) if answers else ""

        self.brain = Brain(
            Config({}),
            runner=self.runner,
            speaker=self.speaker,
            provider=provider,
            listener=listener,
        )
        return self.brain

    def test_rule_path_wins(self):
        brain = self.build()
        plan = brain.plan("افتح يوتيوب")
        self.assertEqual(plan.source, "rule")
        self.assertEqual(plan.intent.kind, "open_site")
        self.assertFalse(plan.needs_confirmation)

    def test_simple_command_runs_and_speaks(self):
        brain = self.build()
        brain.handle("افتح يوتيوب")
        self.assertEqual(len(self.runner.executed), 1)
        self.assertEqual(self.runner.executed[0].kind, "open_site")
        self.assertIn("نفذت", self.speaker.last)

    def test_delete_asks_first(self):
        brain = self.build(answers=["ايوه"])
        brain.handle("امسح ملف الداونلود")
        self.assertIn("متأكد", self.speaker.spoken[0])
        self.assertEqual(len(self.runner.executed), 1)
        self.assertEqual(self.runner.executed[0].kind, "delete")

    def test_delete_cancelled(self):
        brain = self.build(answers=["لا"])
        brain.handle("امسح ملف الداونلود")
        self.assertEqual(self.runner.executed, [])
        self.assertIn("لغيت", self.speaker.last)

    def test_delete_without_answer_does_nothing(self):
        brain = self.build(answers=[""])
        brain.handle("امسح ملف الداونلود")
        self.assertEqual(self.runner.executed, [])
        self.assertIn("مسمعتش", self.speaker.last)

    def test_shutdown_needs_confirmation(self):
        brain = self.build(answers=["ايوه"])
        brain.handle("اقفل الكمبيوتر")
        self.assertEqual([i.kind for i in self.runner.executed], ["shutdown"])

    def test_open_ended_question_without_model(self):
        brain = self.build()
        brain.handle("اشرحلي ال event loop")
        self.assertEqual(self.runner.executed, [])
        self.assertEqual(self.speaker.last, FALLBACK_NO_LLM)

    def test_model_answer(self):
        provider = FakeProvider('{"say": "الـ event loop بيلف على التاسكات"}')
        brain = self.build(provider=provider)
        brain.handle("اشرحلي ال event loop")
        self.assertEqual(self.runner.executed, [])
        self.assertIn("event loop", self.speaker.last)
        self.assertEqual(provider.calls, 1)

    def test_model_action_runs(self):
        provider = FakeProvider('{"say":"هفتح","action":{"type":"open_site","target":"youtube"}}')
        brain = self.build(provider=provider)
        brain.handle("افتحلي اليوتيوب بتاع المذاكرة")
        self.assertEqual([i.kind for i in self.runner.executed], ["open_site"])

    def test_model_written_shell_command_needs_confirmation(self):
        provider = FakeProvider('{"action":{"type":"run_command","command":"dir"}}')
        brain = self.build(provider=provider, answers=["لا"])
        brain.handle("اعمل اي حاجة تظهر الملفات")
        self.assertEqual(self.runner.executed, [])
        self.assertIn("لغيت", self.speaker.last)

    def test_model_error_is_spoken(self):
        provider = FakeProvider(LLMError("down"))
        brain = self.build(provider=provider)
        brain.handle("اشرحلي حاجة")
        self.assertEqual(self.speaker.last, FALLBACK_LLM_ERROR)

    def test_repeat_says_the_last_reply(self):
        brain = self.build()
        brain.handle("ازيك")
        first = self.speaker.last
        brain.handle("قول تاني")
        self.assertEqual(self.speaker.last, first)

    def test_stop_is_quiet(self):
        brain = self.build()
        brain.handle("اسكت")
        self.assertEqual(self.runner.executed, [])
        self.assertTrue(self.speaker.last)


if __name__ == "__main__":
    unittest.main()
