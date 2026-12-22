import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import importlib  # noqa: E402

MODULES = (
    "abbas",
    "abbas.actions",
    "abbas.apps",
    "abbas.assistant",
    "abbas.audio",
    "abbas.autostart",
    "abbas.brain",
    "abbas.cli",
    "abbas.config",
    "abbas.llm",
    "abbas.nlu",
    "abbas.safety",
    "abbas.selfcheck",
    "abbas.stt",
    "abbas.text_ar",
    "abbas.tray",
    "abbas.tts",
    "abbas.wake",
)

WINDOWS_ONLY = ("winsound", "winreg", "pycaw", "comtypes", "pystray", "pynput", "pyautogui")


class ImportTests(unittest.TestCase):
    def test_every_module_imports(self):
        for name in MODULES:
            with self.subTest(module=name):
                importlib.import_module(name)

    def test_nothing_windows_only_loads_at_import_time(self):
        for name in MODULES:
            importlib.import_module(name)
        loaded = [name for name in WINDOWS_ONLY if name in sys.modules]
        self.assertEqual(loaded, [], f"دول اتحملوا ولسه مش وقتهم: {loaded}")

    def test_version(self):
        import abbas

        self.assertTrue(abbas.__version__)


if __name__ == "__main__":
    unittest.main()
