"""Wiring: sentence -> plan -> (confirmation) -> action.

The brain owns the two-brain decision (rules first, model second) and the
confirmation dialogue. Everything it touches is injected, so the whole flow is
testable without a microphone or a speaker.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import nlu
from .config import Config
from .llm import LLMError, SYSTEM_PROMPT, build_provider, parse_model_reply
from .nlu import Intent
from .safety import confirmation_question, is_no, is_yes, needs_confirmation

__all__ = ["Plan", "Brain"]

FALLBACK_NO_LLM = (
    "مش فاهم الأمر ده. جرب: افتح يوتيوب، نبهني بعد عشر دقايق، علي الصوت، "
    "خد سكرين شوت، أو اسألني سؤال."
)
FALLBACK_LLM_ERROR = "الذكاء الاصطناعي مش راضي يرد دلوقتي، جرب تاني بعد شوية."


@dataclass
class Plan:
    intent: Intent
    source: str = "rule"           # rule | llm | none
    needs_confirmation: bool = False
    question: str = ""
    reply: str = ""
    notes: list[str] = field(default_factory=list)


class Brain:
    def __init__(self, config: Config, runner, speaker=None, provider=None, listener=None, log=None):
        self.config = config
        self.runner = runner
        self.speaker = speaker
        self.listener = listener
        self.log = log
        self.provider = provider if provider is not None else build_provider(config)
        self.last_reply = ""

    # -- helpers ---------------------------------------------------------
    def say(self, text: str) -> None:
        if not text:
            return
        self.last_reply = text
        if self.speaker is not None:
            self.speaker.say(text)
        if self.log is not None:
            self.log.info("abbas: %s", text)

    def _ask_model(self, text: str) -> Plan:
        if self.provider is None:
            return Plan(Intent("ask", raw=text, arg=text), source="none", reply=FALLBACK_NO_LLM)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ]
        try:
            raw = self.provider.ask(messages)
        except LLMError as exc:
            if self.log is not None:
                self.log.warning("llm error: %s", exc)
            return Plan(Intent("ask", raw=text, arg=text), source="llm", reply=FALLBACK_LLM_ERROR)
        parsed = parse_model_reply(raw)
        if not self.config.get("llm.allow_actions", True):
            return Plan(Intent("ask", raw=text, arg=text), source="llm", reply=parsed.say)
        if parsed.intent is None:
            return Plan(Intent("ask", raw=text, arg=text), source="llm", reply=parsed.say)
        return Plan(
            parsed.intent,
            source="llm",
            reply=parsed.say,
            needs_confirmation=needs_confirmation(parsed.intent, self.config, from_llm=True),
        )

    # -- planning --------------------------------------------------------
    def plan(self, text: str) -> Plan:
        intent = nlu.parse(text)
        if intent.kind != "ask":
            return Plan(
                intent,
                source="rule",
                needs_confirmation=needs_confirmation(intent, self.config),
                question=confirmation_question(intent) if needs_confirmation(intent, self.config) else "",
            )
        return self._ask_model(text)

    # -- doing -----------------------------------------------------------
    def handle(self, text: str):
        plan = self.plan(text)
        if plan.reply:
            self.say(plan.reply)

        if plan.intent.kind == "repeat":
            if self.last_reply:
                self.say(self.last_reply)
            return None

        if plan.intent.kind == "ask" and not plan.reply:
            self.say(FALLBACK_NO_LLM)
            return None

        if plan.intent.kind in {"greeting", "help", "stop"}:
            self.say(_small_talk(plan.intent.kind))
            return None

        if plan.intent.kind == "ask":
            return None

        if plan.needs_confirmation:
            question = plan.question or confirmation_question(plan.intent)
            self.say(question)
            answer = self._listen_for_answer()
            if answer and is_yes(answer):
                return self._run(plan.intent)
            if answer and is_no(answer):
                self.say("تمام، لغيت.")
                return None
            self.say("مسمعتش رد واضح، فمهوّش نفّذت حاجة.")
            return None

        return self._run(plan.intent)

    def _listen_for_answer(self) -> str:
        if self.listener is None:
            return ""
        timeout = float(self.config.get("behavior.confirm_timeout_seconds", 9) or 9)
        try:
            return self.listener(timeout) or ""
        except TypeError:
            return self.listener() or ""

    def _run(self, intent: Intent):
        result = self.runner.execute(intent)
        if result is not None and getattr(result, "spoken", ""):
            self.say(result.spoken)
        return result


def _small_talk(kind: str) -> str:
    if kind == "greeting":
        return "أهلاً بيك، تحت أمرك."
    if kind == "help":
        return (
            "بتقدر تقولي: افتح يوتيوب، شغل كروم، اكتب، ابحث عن، علي أو وطي الصوت، "
            "خد سكرين شوت، نبهني بعد عشر دقايق، الساعة كام، امسح ملف، اقفل الجهاز، "
            "أو اسألني أي سؤال."
        )
    return "تمام، نايم. ناديني باسمي لما تحتاجني."
