import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas import autostart  # noqa: E402


class AutostartTests(unittest.TestCase):
    def test_command_line_points_at_the_launcher(self):
        line = autostart.command_line()
        self.assertIn("abbas.pyw", line)
        self.assertTrue(line.startswith('"'))
        self.assertEqual(line.count('"'), 4)

    @unittest.skipIf(os.name == "nt", "بنختبر السلوك على غير ويندوز")
    def test_off_windows_it_refuses_quietly(self):
        self.assertFalse(autostart.enable())
        self.assertFalse(autostart.status())
        self.assertFalse(autostart.disable())


if __name__ == "__main__":
    unittest.main()
