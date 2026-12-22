import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas import llm  # noqa: E402
from abbas.config import Config, apply_llm_preset  # noqa: E402
from abbas.llm import (  # noqa: E402
    LLMError,
    OllamaProvider,
    OpenAICompatProvider,
    build_provider,
    parse_model_reply,
)


class ReplyParsingTests(unittest.TestCase):
    def test_plain_answer(self):
        reply = parse_model_reply('{"say": "الـ event loop بيدور في تاسك واحد"}')
        self.assertEqual(reply.say, "الـ event loop بيدور في تاسك واحد")
        self.assertIsNone(reply.intent)

    def test_fenced_json(self):
        reply = parse_model_reply('```json\n{"say":"هفتح يوتيوب","action":{"type":"open_site","target":"youtube"}}\n```')
        self.assertEqual(reply.say, "هفتح يوتيوب")
        self.assertEqual(reply.intent.kind, "open_site")

    def test_plain_text_fallback(self):
        reply = parse_model_reply("معلش مش فاهم")
        self.assertEqual(reply.say, "معلش مش فاهم")
        self.assertIsNone(reply.intent)

    def test_open_app(self):
        reply = parse_model_reply('{"action": {"type": "open_app", "target": "chrome"}}')
        self.assertEqual(reply.intent.kind, "open_app")
        self.assertEqual(reply.intent.target, "chrome")

    def test_open_site_with_url(self):
        reply = parse_model_reply('{"action": {"type": "open_site", "url": "https://github.com"}}')
        self.assertEqual(reply.intent.extra["url"], "https://github.com")

    def test_timer(self):
        reply = parse_model_reply('{"action": {"type": "timer", "seconds": 600}}')
        self.assertEqual(reply.intent.kind, "timer")
        self.assertEqual(reply.intent.number, 600)

    def test_timer_without_seconds_is_ignored(self):
        reply = parse_model_reply('{"action": {"type": "timer"}}')
        self.assertIsNone(reply.intent)

    def test_volume(self):
        reply = parse_model_reply('{"action": {"type": "volume", "action": "set", "value": 30}}')
        self.assertEqual(reply.intent.kind, "volume")
        self.assertEqual(reply.intent.number, 30)

    def test_unknown_type_is_ignored(self):
        reply = parse_model_reply('{"action": {"type": "rm_rf_everything"}}')
        self.assertIsNone(reply.intent)

    def test_none_action(self):
        reply = parse_model_reply('{"say": "أهلاً", "action": {"type": "none"}}')
        self.assertIsNone(reply.intent)

    def test_json_inside_prose(self):
        reply = parse_model_reply('تمام يا فندم\n{"say":"فتحت يوتيوب","action":{"type":"open_site","target":"youtube"}}')
        self.assertEqual(reply.intent.kind, "open_site")


class ProviderTests(unittest.TestCase):
    def test_ollama_request_shape(self):
        captured = {}

        def transport(url, payload, headers, timeout):
            captured.update(url=url, payload=payload, headers=headers, timeout=timeout)
            return {"message": {"content": '{"say":"تمام"}'}}

        provider = OllamaProvider("http://localhost:11434/v1", "qwen2.5:3b", transport=transport)
        answer = provider.ask([{"role": "user", "content": "ازيك"}])
        self.assertIn("تمام", answer)
        self.assertEqual(captured["url"], "http://localhost:11434/api/chat")
        self.assertEqual(captured["payload"]["model"], "qwen2.5:3b")
        self.assertFalse(captured["payload"]["stream"])

    def test_openai_request_shape(self):
        captured = {}

        def transport(url, payload, headers, timeout):
            captured.update(url=url, headers=headers, payload=payload)
            return {"choices": [{"message": {"content": "أهلاً"}}]}

        provider = OpenAICompatProvider(
            "https://api.openai.com/v1", "gpt-4o-mini", "sk-test", transport=transport
        )
        self.assertEqual(provider.ask([{"role": "user", "content": "hi"}]), "أهلاً")
        self.assertEqual(captured["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-test")

    def test_openai_without_key(self):
        provider = OpenAICompatProvider("https://api.openai.com/v1", "gpt-4o-mini", "")
        with self.assertRaises(LLMError):
            provider.ask([{"role": "user", "content": "hi"}])

    def test_bad_response_shape(self):
        provider = OpenAICompatProvider(
            "https://x/v1", "m", "k", transport=lambda *a, **k: {"oops": True}
        )
        with self.assertRaises(LLMError):
            provider.ask([{"role": "user", "content": "hi"}])

    def test_build_provider_none(self):
        self.assertIsNone(build_provider(Config({})))

    def test_build_provider_ollama(self):
        cfg = Config({"llm": {"provider": "ollama", "model": "qwen2.5:3b"}})
        provider = build_provider(cfg)
        self.assertIsInstance(provider, OllamaProvider)

    def test_build_provider_openai(self):
        cfg = apply_llm_preset(Config({}), "groq")
        cfg.set("llm.api_key", "sk-x")
        provider = build_provider(cfg)
        self.assertIsInstance(provider, OpenAICompatProvider)
        self.assertEqual(provider.base_url, "https://api.groq.com/openai/v1")


if __name__ == "__main__":
    unittest.main()


class TransportRetryTests(unittest.TestCase):
    def test_a_503_is_retried_once_then_gives_up(self):
        import urllib.error

        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            raise urllib.error.HTTPError("u", 503, "high demand", {}, None)

        with mock.patch("urllib.request.urlopen", flaky), mock.patch("time.sleep", lambda s: None):
            with self.assertRaises(llm.LLMError) as caught:
                llm._default_transport("https://x", {}, {}, 5)
        self.assertEqual(calls["n"], 2)
        self.assertIn("503", str(caught.exception))

    def test_a_503_that_recovers_is_not_an_error(self):
        import urllib.error

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ok": true}'

        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError("u", 503, "high demand", {}, None)
            return Response()

        with mock.patch("urllib.request.urlopen", flaky), mock.patch("time.sleep", lambda s: None):
            data = llm._default_transport("https://x", {}, {}, 5)
        self.assertEqual(data, {"ok": True})
        self.assertEqual(calls["n"], 2)

    def test_a_401_is_not_retried(self):
        import urllib.error

        calls = {"n": 0}

        def bad(*args, **kwargs):
            calls["n"] += 1
            raise urllib.error.HTTPError("u", 401, "bad key", {}, None)

        with mock.patch("urllib.request.urlopen", bad), mock.patch("time.sleep", lambda s: None):
            with self.assertRaises(llm.LLMError):
                llm._default_transport("https://x", {}, {}, 5)
        self.assertEqual(calls["n"], 1)
