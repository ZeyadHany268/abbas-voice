"""The timer's Windows side: the notification, and the scheduled task.

Windows cannot be run here, so what is under test is exactly what عباس hands to
it: the PowerShell that registers the task, the time it registers, the command
line the task runs, and the clean-up when the task does not stick. Those are the
parts that break silently on a user's machine.
"""

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas import notify  # noqa: E402
from abbas.actions import ActionRunner  # noqa: E402
from abbas.config import Config  # noqa: E402
from abbas.nlu import Intent  # noqa: E402


class FakeWindows:
    """Records every call عباس makes to Windows, and answers for it."""

    def __init__(self, create_ok=True, task_exists=True):
        self.calls = []
        self.create_ok = create_ok
        self.task_exists = task_exists

    def __call__(self, args, timeout=25.0):
        self.calls.append(args)
        if args and args[0] == "powershell":
            code = 0 if self.create_ok else 1
            return mock.Mock(returncode=code, stdout="", stderr="boom" if code else "")
        if args and args[0] == "schtasks":
            if "/query" in args:
                if self.task_exists:
                    return mock.Mock(returncode=0, stdout="TaskName   AbbasTimer_1\n", stderr="")
                return mock.Mock(returncode=1, stdout="", stderr="not found")
            return mock.Mock(returncode=0, stdout="", stderr="")
        return mock.Mock(returncode=0, stdout="", stderr="")

    def scripts(self):
        return [args[-1] for args in self.calls if args and args[0] == "powershell"]


class TaskCommandTests(unittest.TestCase):
    def test_the_command_uses_absolute_paths_and_no_console(self):
        with mock.patch.object(notify.sys, "executable", r"C:\Users\ZeyadHany268\abbas\.venv\Scripts\python.exe"):
            command = notify._task_command("20 دقيقة")
            interpreter = notify._pythonw()
        self.assertIn(interpreter, command)
        self.assertIn(str(notify._launcher()), command)
        self.assertTrue(Path(notify._launcher()).is_absolute())
        self.assertIn("--timer-toast", command)
        self.assertIn("20 دقيقة", command)
        # pythonw, never python.exe: a console window must not flash in his face
        self.assertTrue(command.startswith('"'))
        self.assertIn("pythonw.exe", command)

    def test_the_registration_is_locale_independent(self):
        fake = FakeWindows()
        when = time.time() + 600
        with mock.patch.object(notify, "_is_windows", lambda: True), mock.patch.object(
            notify, "_run", fake
        ):
            name = notify.add_task(when, "20 دقيقة")
        self.assertIsNotNone(name)
        script = fake.scripts()[0]
        # an ISO timestamp parsed by PowerShell, not a short date that means
        # something different on an Egyptian Windows
        self.assertIn("ParseExact", script)
        self.assertIn(time.strftime("%Y-%m-%dT%H:%M", time.localtime(when)), script)
        self.assertIn("Register-ScheduledTask", script)
        self.assertIn("New-ScheduledTaskTrigger -Once", script)
        self.assertIn(notify.TASK_PREFIX, script)

    def test_a_task_that_cannot_be_read_back_is_deleted_not_left_behind(self):
        fake = FakeWindows(task_exists=False)
        with mock.patch.object(notify, "_is_windows", lambda: True), mock.patch.object(
            notify, "_run", fake
        ):
            name = notify.add_task(time.time() + 600, "20 دقيقة")
        self.assertIsNone(name, "a task that cannot be read back must not be trusted")
        kinds = [call[1] for call in fake.calls if call[0] == "schtasks"]
        self.assertIn("/query", kinds)
        self.assertIn("/delete", kinds, "an unverified task must be deleted, not left behind")

    def test_a_refused_registration_creates_nothing(self):
        fake = FakeWindows(create_ok=False)
        with mock.patch.object(notify, "_is_windows", lambda: True), mock.patch.object(
            notify, "_run", fake
        ):
            self.assertIsNone(notify.add_task(time.time() + 600, "20 دقيقة"))
        self.assertFalse([call for call in fake.calls if call[0] == "schtasks"])

    def test_a_timer_too_close_for_a_task_is_left_to_the_app(self):
        fake = FakeWindows()
        with mock.patch.object(notify, "_is_windows", lambda: True), mock.patch.object(
            notify, "_run", fake
        ):
            self.assertIsNone(notify.add_task(time.time() + 20, "20 ثانية"))
        self.assertEqual(fake.calls, [])

    def test_cancel_deletes_by_name(self):
        fake = FakeWindows()
        with mock.patch.object(notify, "_is_windows", lambda: True), mock.patch.object(
            notify, "_run", fake
        ):
            self.assertTrue(notify.remove_task("AbbasTimer_123"))
        self.assertEqual(fake.calls[0][:2], ["schtasks", "/delete"])

    def test_the_toast_survives_quotes_in_what_he_asked_for(self):
        fake = FakeWindows()
        with mock.patch.object(notify, "_is_windows", lambda: True), mock.patch.object(
            notify, "_run", fake
        ):
            notify.timer_toast("it's 20 دقيقة")
        script = fake.scripts()[0]
        self.assertIn("''", script, "a single quote must be doubled for PowerShell")
        self.assertIn("مؤقت", script)
        self.assertIn("خلص مؤقت", script)


class TimerWindowsTests(unittest.TestCase):
    def _runner(self, tmpdir):
        runner = ActionRunner(Config({}), speaker=None, dry_run=False)
        runner._timers_path = lambda: Path(tmpdir) / "timers.json"
        return runner

    def test_a_long_timer_asks_windows_and_a_short_one_does_not(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            calls = []

            def fake_add(when, spoken):
                calls.append(spoken)
                return "AbbasTimer_1"

            with mock.patch.object(notify, "add_task", fake_add):
                runner._timer(Intent("timer", number=1200, extra={"spoken_duration": "20 دقيقة"}))
                self.assertEqual(runner._tasks, ["AbbasTimer_1"])
                runner._cancel_timer(Intent("cancel_timer"))

                runner._timer(Intent("timer", number=30, extra={"spoken_duration": "30 ثانية"}))
                self.assertEqual(len(calls), 1, "a 30 second timer needs no scheduled task")
                runner.cancel_timers()

    def test_cancel_removes_the_scheduled_task_too(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            removed = []
            with mock.patch.object(notify, "add_task", lambda when, spoken: "AbbasTimer_9"), mock.patch.object(
                notify, "remove_task", lambda name: removed.append(name) or True
            ):
                runner._timer(Intent("timer", number=1200, extra={"spoken_duration": "20 دقيقة"}))
                runner._cancel_timer(Intent("cancel_timer"))
        self.assertEqual(removed, ["AbbasTimer_9"])

    def test_the_toast_is_raised_when_a_timer_fires(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            shown = []
            with mock.patch.object(notify, "timer_toast", lambda spoken: shown.append(spoken) or True):
                runner._timer_fired("20 دقيقة")
        self.assertEqual(shown, ["20 دقيقة"])

    def test_a_firing_timer_does_not_leave_its_task_behind(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._runner(tmp)
            removed = []
            with mock.patch.object(notify, "add_task", lambda when, spoken: "AbbasTimer_7"), mock.patch.object(
                notify, "remove_task", lambda name: removed.append(name) or True
            ), mock.patch.object(notify, "timer_toast", lambda spoken: True):
                runner._timer(Intent("timer", number=1200, extra={"spoken_duration": "20 دقيقة"}))
                runner._timer_fired("20 دقيقة")
        self.assertEqual(removed, ["AbbasTimer_7"])


if __name__ == "__main__":
    unittest.main()
