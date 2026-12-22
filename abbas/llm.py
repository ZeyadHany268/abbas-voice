"""The optional second brain.

The rule engine in :mod:`abbas.nlu` handles the everyday commands with no
model, no key and no internet. This module is what answers everything else:
"اشرحلي الـ event loop", "ايه الفرق بين let و var", or "افتح النوتة وقولي
الطقس" style open requests.

Two backends, both OpenAI-shaped:
* ``ollama`` - a local model, no key, no data leaves the laptop.
* ``openai``/``groq``/``openrouter``/``gemini``/``together`` - a cloud key.

The model can also propose an action; the reply is parsed as JSON and the action
is handed back to the safety layer, which treats anything a model wrote as
untrusted.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import Config
from .nlu import Intent

__all__ = [
    "LLMError",
    "Provider",
    "OllamaProvider",
    "OpenAICompatProvider",
    "build_provider",
    "parse_model_reply",
    "SYSTEM_PROMPT",
]


class LLMError(Exception):
    pass


SYSTEM_PROMPT = """أنت "عباس"، مساعد صوتي على لابتوب ويندوز بيخص زياد، طالب هندسة حاسبات ومطور فرونت إند.
قواعد الرد:
1) اتكلم بالعامية المصرية، بنفس أسلوب زياد. المصطلحات التقنية (React, event loop, API) سيبها إنجليزي.
2) الرد بيتقرا بصوت عالي، فخليه قصير: جملة أو اتنين أو تلاتة بالكتير. مفيش ماركداون ولا lists ولا كود طويل.
3) لو السؤال محتاج خطوات كتير، ادي أهم خطوتين وقوله "أقولك الباقي؟".
4) لو المستخدم طلب منك تعمل حاجة على الجهاز (تفتح حاجة، تكتب، تنفذ أمر، تمسح ملف، تقفل الجهاز)، رد بـ JSON بس ومفيش أي كلام حواليه:
{"say": "جملة قصيرة تتقال بصوت", "action": {"type": "open_site", "target": "youtube"}}
5) لو مش طلب تنفيذ، رد بـ JSON كمان بنفس الشكل بس من غير action:
{"say": "الرد بتاعك"}

الأنواع المسموحة في action:
- open_app  {"type":"open_app","target":"chrome"}
- open_site {"type":"open_site","target":"youtube"}  أو {"type":"open_site","url":"https://..."}
- search_web {"type":"search_web","query":"..."}
- search_site {"type":"search_site","site":"youtube","query":"..."}
- type_text {"type":"type_text","text":"..."}
- timer {"type":"timer","seconds":600}
- volume {"type":"volume","action":"up|down|mute|unmute|set","value":50}
- screenshot {"type":"screenshot"}
- media {"type":"media"}
- run_command {"type":"run_command","command":"..."}
- delete {"type":"delete","path":"..."}
- lock / shutdown / restart {"type":"lock"}
- none {"type":"none"}
"""


# "model is experiencing high demand" arrives as 503, and 429 means "slow
# down". Both are worth one more try before telling the user the AI is down.
RETRY_STATUS = {429, 500, 502, 503, 504}


def _default_transport(
    url: str,
    payload: dict,
    headers: dict,
    timeout: float,
    retries: int = 1,
) -> dict:
    body = json.dumps(payload).encode("utf-8")
    last_error = ""
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=body, method="POST")
        request.add_header("Content-Type", "application/json")
        for key, value in headers.items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:  # 401, 404, 429 ...
            detail = exc.read().decode("utf-8", "replace")[:300]
            last_error = f"HTTP {exc.code}: {detail}"
            if exc.code in RETRY_STATUS and attempt < retries:
                time.sleep(1.2 * (attempt + 1))
                continue
            raise LLMError(last_error) from exc
        except urllib.error.URLError as exc:
            last_error = f"مش قادر أوصل للسيرفر: {exc.reason}"
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
                continue
            raise LLMError(last_error) from exc
        except OSError as exc:
            raise LLMError(f"مشكلة شبكة: {exc}") from exc
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise LLMError("رد السيرفر مش JSON") from exc
    raise LLMError(last_error or "فشل الاتصال")


class Provider:
    name = "none"

    def __init__(self, model: str, timeout: float = 30.0, transport=_default_transport):
        self.model = model
        self.timeout = timeout
        self._transport = transport

    def ask(self, messages: list[dict]) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    def available(self) -> tuple[bool, str]:
        return False, "متظبطش"


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float = 60.0, transport=_default_transport):
        super().__init__(model, timeout, transport)
        self.base_url = (base_url or "http://localhost:11434/v1").rstrip("/")
        if self.base_url.endswith("/v1"):
            self.base_url = self.base_url[: -len("/v1")]

    def ask(self, messages: list[dict]) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.4},
        }
        data = self._transport(f"{self.base_url}/api/chat", payload, {}, self.timeout)
        message = (data or {}).get("message") or {}
        content = message.get("content")
        if not content:
            raise LLMError("رد فاضي من Ollama")
        return str(content)


class OpenAICompatProvider(Provider):
    name = "openai"

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        timeout: float = 30.0,
        max_tokens: int = 500,
        transport=_default_transport,
    ):
        super().__init__(model, timeout, transport)
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key
        self.max_tokens = max_tokens

    def ask(self, messages: list[dict]) -> str:
        if not self.base_url:
            raise LLMError("مفيش base_url")
        if not self.api_key:
            raise LLMError("مفيش مفتاح API")
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.4,
            "max_tokens": self.max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        data = self._transport(f"{self.base_url}/chat/completions", payload, headers, self.timeout)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("شكل الرد مش متوقع") from exc
        if not content:
            raise LLMError("رد فاضي")
        return str(content)


def build_provider(config: Config):
    """Return a provider, or None when the LLM path is switched off."""
    provider = str(config.get("llm.provider", "none") or "none").lower()
    if provider == "none":
        return None
    model = str(config.get("llm.model") or "")
    timeout = float(config.get("llm.timeout_seconds", 30) or 30)
    if provider == "ollama":
        return OllamaProvider(
            base_url=str(config.get("llm.base_url") or "http://localhost:11434"),
            model=model or "qwen2.5:3b-instruct",
            timeout=max(timeout, 60),
        )
    return OpenAICompatProvider(
        base_url=str(config.get("llm.base_url") or ""),
        model=model or "gpt-4o-mini",
        api_key=config.llm_api_key(),
        timeout=timeout,
        max_tokens=int(config.get("llm.max_tokens", 500) or 500),
    )


# --------------------------------------------------------------------------
# reading what the model said
# --------------------------------------------------------------------------

def _first_json_object(text: str) -> dict | None:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _as_text(value) -> str:
    return value if isinstance(value, str) else ""


def _intent_from_action(action: dict) -> Intent | None:
    if not isinstance(action, dict):
        return None
    kind = _as_text(action.get("type") or action.get("kind")).strip().lower()
    if not kind or kind in {"none", "answer"}:
        return None

    target = _as_text(action.get("target") or action.get("site") or action.get("app"))
    text = _as_text(action.get("text") or action.get("query") or action.get("command") or action.get("path"))
    url = _as_text(action.get("url"))

    if kind == "open_app":
        return Intent("open_app", target=target or text, extra={"name": target or text})
    if kind == "open_site":
        if url:
            return Intent("open_site", target=url, extra={"url": url})
        return Intent("open_site", target=target, extra={"url": ""})
    if kind == "search_web":
        return Intent("search_web", arg=text or target, target="google")
    if kind == "search_site":
        return Intent("search_site", target=target, arg=text)
    if kind == "type_text":
        return Intent("type_text", arg=text)
    if kind == "timer":
        try:
            seconds = float(action.get("seconds") or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        if seconds <= 0:
            return None
        return Intent("timer", number=seconds, unit="ثانية", extra={"spoken_duration": f"{int(seconds)} ثانية"})
    if kind == "volume":
        return Intent(
            "volume",
            number=float(action.get("value") or 0) or None,
            extra={"action": _as_text(action.get("action")) or "up"},
        )
    if kind in {"screenshot", "media", "lock", "shutdown", "restart"}:
        return Intent(kind)
    if kind == "run_command":
        return Intent("run_command", arg=text or target)
    if kind == "delete":
        return Intent("delete", target=text or target, arg=text or target)
    return None


@dataclass
class ModelReply:
    say: str
    intent: Intent | None


def parse_model_reply(text: str) -> ModelReply:
    """Read the model's JSON (or plain text) reply without trusting it."""
    raw = (text or "").strip()
    if not raw:
        return ModelReply("", None)
    cleaned = raw
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
    payload = _first_json_object(cleaned)
    if payload is None:
        return ModelReply(raw, None)
    say = _as_text(payload.get("say") or payload.get("reply") or payload.get("answer")).strip()
    intent = _intent_from_action(payload.get("action") or {})
    if not say and intent is not None:
        say = intent.describe()
    return ModelReply(say, intent)
