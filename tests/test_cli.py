import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas.cli import build_parser, main  # noqa: E402

HAS_PIL = importlib.util.find_spec("PIL") is not None


def run_cli(argv, config_path):
    os.environ["ABBAS_CONFIG"] = str(config_path)
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = main(argv)
    return code, buffer.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name) / "config.json"

    def tearDown(self):
        os.environ.pop("ABBAS_CONFIG", None)
        self.tmp.cleanup()

    def test_parser_builds(self):
        parser = build_parser()
        args = parser.parse_args(["--dry-run", "--ask", "افتح يوتيوب"])
        self.assertTrue(args.dry_run)
        self.assertEqual(args.ask, "افتح يوتيوب")

    def test_ask_dry_run_does_not_execute(self):
        code, out = run_cli(["--ask", "افتح يوتيوب", "--dry-run"], self.config)
        self.assertEqual(code, 0)
        self.assertIn("open_site", out)
        self.assertIn("youtube", out)

    def test_ask_prints_the_plan(self):
        code, out = run_cli(["--ask", "نبهني بعد عشر دقايق", "--dry-run"], self.config)
        self.assertEqual(code, 0)
        self.assertIn("timer", out)

    def test_set_writes_the_config_file(self):
        code, _ = run_cli(["--set", "stt.model=base"], self.config)
        self.assertEqual(code, 0)
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(saved["stt"]["model"], "base")

    def test_llm_preset_is_saved(self):
        run_cli(["--llm", "ollama:qwen2.5:3b"], self.config)
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(saved["llm"]["provider"], "ollama")
        self.assertEqual(saved["llm"]["model"], "qwen2.5:3b")

    def test_selfcheck_prints_a_report(self):
        code, out = run_cli(["--selfcheck"], self.config)
        self.assertIn("فحص عباس", out)
        self.assertIn(code, (0, 1))

    @unittest.skipUnless(HAS_PIL, "pillow مش متسطب")
    def test_make_icon(self):
        icon = Path(self.tmp.name) / "abbas.ico"
        code, _ = run_cli(["--make-icon", str(icon)], self.config)
        self.assertEqual(code, 0)
        self.assertTrue(icon.exists())
        self.assertGreater(icon.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main()
