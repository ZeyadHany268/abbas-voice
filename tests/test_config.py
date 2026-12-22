import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas.config import DEFAULTS, Config, apply_llm_preset  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_defaults_are_there(self):
        cfg = Config({})
        self.assertEqual(cfg.get("stt.model"), "small")
        self.assertEqual(cfg.get("tts.voice"), "ar-EG-ShakirNeural")
        self.assertEqual(cfg.get("llm.provider"), "none")
        self.assertTrue(cfg.get("behavior.confirm_destructive"))

    def test_get_missing_returns_default(self):
        cfg = Config({})
        self.assertEqual(cfg.get("nope.nope", "fallback"), "fallback")

    def test_set_creates_nested_keys(self):
        cfg = Config({})
        cfg.set("llm.model", "qwen2.5:7b")
        self.assertEqual(cfg.get("llm.model"), "qwen2.5:7b")

    def test_partial_config_merges_with_defaults(self):
        cfg = Config({"stt": {"model": "medium"}})
        self.assertEqual(cfg.get("stt.model"), "medium")
        self.assertEqual(cfg.get("stt.language"), "ar")

    def test_save_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = Config({"stt": {"model": "base"}}, path)
            cfg.save()
            again = Config.load(path)
            self.assertEqual(again.get("stt.model"), "base")
            self.assertEqual(again.get("tts.voice"), DEFAULTS["tts"]["voice"])

    def test_broken_file_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{ not json", encoding="utf-8")
            cfg = Config.load(path)
            self.assertEqual(cfg.get("stt.model"), "small")

    def test_problems_flags_unknown_provider(self):
        cfg = Config({"llm": {"provider": "magic"}})
        self.assertTrue(any("magic" in issue for issue in cfg.problems()))

    def test_problems_flags_missing_key(self):
        cfg = Config({"llm": {"provider": "openai", "api_key": ""}})
        os.environ.pop("ABBAS_LLM_KEY", None)
        self.assertTrue(any("مفتاح" in issue for issue in cfg.problems()))

    def test_preset(self):
        cfg = apply_llm_preset(Config({}), "ollama")
        self.assertEqual(cfg.get("llm.provider"), "ollama")
        self.assertEqual(cfg.get("llm.base_url"), "http://localhost:11434/v1")
        self.assertTrue(cfg.get("llm.model"))

    def test_preset_rejects_unknown(self):
        with self.assertRaises(ValueError):
            apply_llm_preset(Config({}), "nope")

    def test_api_key_from_env(self):
        os.environ["ABBAS_LLM_KEY"] = "sk-from-env"
        try:
            cfg = Config({"llm": {"provider": "openai"}})
            self.assertEqual(cfg.llm_api_key(), "sk-from-env")
        finally:
            os.environ.pop("ABBAS_LLM_KEY", None)

    def test_screenshot_dir_default(self):
        cfg = Config({})
        self.assertIn("Abbas Screenshots", str(cfg.screenshot_dir()))


if __name__ == "__main__":
    unittest.main()
