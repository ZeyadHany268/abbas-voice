import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas import nlu  # noqa: E402
from abbas.actions import ActionRunner, clock_words, date_words, resolve_path  # noqa: E402
from abbas.config import Config  # noqa: E402
from abbas.nlu import Intent  # noqa: E402


def dry_runner() -> ActionRunner:
    return ActionRunner(Config({}), dry_run=True, platform="win32")


class DryRunTests(unittest.TestCase):
    def setUp(self):
        self.runner = dry_runner()

    def test_every_intent_plans_something(self):
        commands = (
            "افتح يوتيوب",
            "شغل كروم",
            "ابحث عن لابتوب",
            "ابحث في يوتيوب عن react",
            "اكتب صباح الخير",
            "نفذ dir",
            "علي الصوت",
            "خلي الصوت 40",
            "خد سكرين شوت",
            "نبهني بعد عشر دقايق",
            "شغل الموسيقي",
            "اقفل الشاشه",
            "اقفل الكمبيوتر",
            "اعمل ريستارت",
            "امسح فولدر الداونلود",
        )
        for command in commands:
            with self.subTest(command=command):
                intent = nlu.parse(command)
                result = self.runner.execute(intent)
                self.assertTrue(result.ok, f"{command}: {result.spoken}")
                self.assertEqual(result.detail, "dry-run")
                self.assertTrue(result.spoken.strip())

    def test_reading_the_clock_is_not_an_action(self):
        for command in ("الساعه كام", "التاريخ"):
            with self.subTest(command=command):
                result = self.runner.execute(nlu.parse(command))
                self.assertTrue(result.ok)
                self.assertTrue(result.spoken)

    def test_dry_run_never_touches_the_system(self):
        result = self.runner.execute(nlu.parse("نفذ echo hi"))
        self.assertEqual(result.detail, "dry-run")
        self.assertEqual(result.spoken, "أنفذ الأمر: echo hi")

    def test_delete_plan_shows_the_real_path(self):
        result = self.runner.execute(nlu.parse("امسح فولدر الداونلود"))
        self.assertIn("Downloads", result.spoken)

    def test_screenshot_plan_names_the_file(self):
        result = self.runner.execute(nlu.parse("خد سكرين شوت"))
        self.assertIn(".png", result.spoken)

    def test_open_app_with_a_real_path(self):
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".txt") as handle:
            intent = Intent("open_app", target=handle.name, extra={"name": handle.name})
            result = dry_runner().execute(intent)
            self.assertTrue(result.ok)
            self.assertIn(handle.name, result.spoken)

    def test_unknown_kind_is_refused(self):
        result = self.runner.execute(Intent("nonsense"))
        self.assertFalse(result.ok)

    def test_send_is_not_supported(self):
        result = self.runner.execute(Intent("send", arg="hi"))
        self.assertFalse(result.ok)


class PlatformTests(unittest.TestCase):
    def test_windows_only_actions_refuse_elsewhere(self):
        runner = ActionRunner(Config({}), dry_run=False, platform="linux")
        for kind in ("volume", "media", "lock", "shutdown", "restart"):
            with self.subTest(kind=kind):
                result = runner.execute(Intent(kind))
                self.assertFalse(result.ok)
                self.assertTrue(result.spoken)

    def test_open_app_unknown_fails_cleanly(self):
        runner = ActionRunner(Config({}), dry_run=False, platform="linux")
        result = runner.execute(Intent("open_app", target="برنامج مش موجود"))
        self.assertFalse(result.ok)


class HelperTests(unittest.TestCase):
    def test_resolve_path_known_folder(self):
        self.assertEqual(resolve_path("الداونلود"), Path.home() / "Downloads")
        self.assertEqual(resolve_path("التحميلات"), Path.home() / "Downloads")
        self.assertEqual(resolve_path("المستندات"), Path.home() / "Documents")

    def test_resolve_path_relative(self):
        self.assertEqual(resolve_path("notes.txt"), Path.home() / "notes.txt")

    def test_clock_words(self):
        self.assertEqual(clock_words(datetime(2026, 12, 22, 10, 12)), "الساعة 10 و 12 دقيقة الصبح")
        self.assertEqual(clock_words(datetime(2026, 12, 22, 15, 0)), "الساعة 3 بالظبط بعد الظهر")
        self.assertEqual(clock_words(datetime(2026, 12, 22, 21, 5)), "الساعة 9 و 5 دقيقة بالليل")

    def test_date_words(self):
        self.assertEqual(date_words(datetime(2026, 12, 22)), "النهارده التلات 22 ديسمبر 2026")


if __name__ == "__main__":
    unittest.main()


class TimerTests(unittest.TestCase):
    def _runner(self, tmpdir):
        runner = ActionRunner(Config({}), speaker=None, dry_run=False)
        runner._timers_path = lambda: Path(tmpdir) / "timers.json"
        return runner

    def test_a_timer_is_written_down_and_restored(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner._timer(Intent("timer", number=600, extra={"spoken_duration": "عشر دقايق"}))
            self.assertTrue((Path(tmp) / "timers.json").exists())
            self.assertEqual(len(runner._timers), 1)

            fresh = self._runner(tmp)
            self.assertEqual(fresh.restore_timers(), 1)
            self.assertEqual(len(fresh._timers), 1)
            fresh.cancel_timers()

    def test_cancel_stops_everything_and_clears_the_file(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            runner._timer(Intent("timer", number=600, extra={"spoken_duration": "عشر دقايق"}))
            result = runner._cancel_timer(Intent("cancel_timer"))
            self.assertTrue(result.ok)
            self.assertEqual(runner._timers, [])
            self.assertEqual(json.loads((Path(tmp) / "timers.json").read_text()), [])

    def test_cancelling_with_nothing_pending_says_so(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            self.assertIn("مفيش", runner._cancel_timer(Intent("cancel_timer")).spoken)
