"""Configuration loading and saving.

The config lives in ``%APPDATA%\\Abbas\\config.json`` on Windows (and in the
usual XDG place elsewhere, which only matters for the test suite). Every key is
optional: anything missing falls back to ``DEFAULTS``.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

APP_NAME = "Abbas"

DEFAULTS: dict[str, Any] = {
    "wake": {
        "phrases": ["عباس", "يا عباس", "فوق يا عباس", "بت يا بوسي"],
        # The word you call him by. Say it alone ("عباس") or put it in front of
        # the command ("عباس افتح يوتيوب"). Anywhere else in a sentence it is
        # ignored, which is what keeps normal talk from waking him.
        "name_forms": [
            "عباس", "عباص", "عباسه", "عباسي", "اباس", "اباص", "ابس", "ابص",
            "عبص", "عبس", "abbas", "abbass", "abas", "abbase", "abbasi",
        ],
        "allow_name_alone": True,
    },
    "stt": {
        "model": "small",
        "wake_model": "small",
        "language": "ar",
        "compute_type": "int8",
        "no_speech_threshold": 1.0,
        "log_prob_threshold": "",
        "beam_size": 1,
        "device": "cpu",
        "initial_prompt": (
            "دي أوامر بالعربي المصري: يا عباس افتح يوتيوب، شغل كروم، "
            "نبهني بعد عشر دقايق، اكتب، ابحث عن، علي الصوت، وطي الصوت، "
            "خد سكرين شوت، الساعة كام."
        ),
    },
    "tts": {
        # auto  = edge once, then the offline voice if the network is bad
        # piper = offline only (no network at all), sapi = Windows voices only
        # none  = text only
        "engine": "auto",
        "voice": "ar-EG-ShakirNeural",
        "rate": "+0%",
        "volume": "+0%",
        "cache": True,
        "edge_timeout_seconds": 8,
        "edge_retry_seconds": 30,      # first retry after a failure
        "edge_cooldown_seconds": 900,  # ceiling for the backoff
        "piper_voice": "",
        "piper_length_scale": 1.0,
        "sapi_voice": "",
        "azure_key": "",
        "azure_region": "westeurope",
        "azure_voice": "",
        "gtts_lang": "ar",
        "http_timeout_seconds": 6,
    },
    "llm": {
        "provider": "none",
        "base_url": "",
        "model": "",
        "api_key": "",
        "api_key_env": "ABBAS_LLM_KEY",
        "timeout_seconds": 30,
        "max_tokens": 1500,
        "allow_actions": True,
    },
    "ui": {
        "tray": True,
        "hotkey": "ctrl+alt+a",
        # He hears "لحظة" the moment he stops talking, so the wait for the
        # transcript is covered by a human answer. That is why the tone at
        # speech start is off: a spoken acknowledgement is strictly better.
        "ack_phrase": "لحظة",
        "ack_min_seconds": 2.5,   # never twice in a row for one command
        "beep_on_speech_start": False,
        "beep_on_missed": True,   # two low blips: I heard the name, not the command
        # a shorter, higher tick when an action fires, so "heard you" and
        # "done" are never the same sound
        "beep_on_action": True,
    },
    "behavior": {
        "confirm_destructive": True,
        "listen_timeout_seconds": 7.0,
        "confirm_timeout_seconds": 9.0,
        "max_utterance_seconds": 15.0,
        "silence_ms": 500,
        "min_speech_ms": 250,
        "volume_step": 10,
        "timer_sound": True,
    },
    "audio": {
        # "" = whatever Windows calls the default microphone. A number picks a
        # device by its index in --list-devices, or part of its name.
        "input_device": "",
    },
    "paths": {
        "screenshot_dir": "",
        "log_dir": "",
    },
}

# Ready-made endpoints so "paste a key" is the only thing the user has to do.
LLM_PRESETS: dict[str, dict[str, str]] = {
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "model": "qwen2.5:3b-instruct",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "google/gemini-2.0-flash-001",
    },
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        # the free-tier Gemini model as of December 2026 (see ai.google.dev pricing)
        "model": "gemini-helium",
    },
    "together": {
        "base_url": "https://api.together.xyz/v1",
        "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    },
}


def config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_NAME


def config_path() -> Path:
    override = os.environ.get("ABBAS_CONFIG")
    return Path(override) if override else config_dir() / "config.json"


def data_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / APP_NAME


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Config:
    """A dict with dotted access, backed by a JSON file."""

    def __init__(self, data: dict | None = None, path: Path | None = None):
        self.path = Path(path) if path else config_path()
        self.data = _merge(DEFAULTS, data or {})

    # -- loading ---------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        target = Path(path) if path else config_path()
        raw: dict = {}
        if target.exists():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
        return cls(raw, target)

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return self.path

    # -- access ----------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            nxt = node.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                node[part] = nxt
            node = nxt
        node[parts[-1]] = value

    # -- helpers ---------------------------------------------------------
    def llm_api_key(self) -> str:
        env_name = self.get("llm.api_key_env") or "ABBAS_LLM_KEY"
        return os.environ.get(env_name) or self.get("llm.api_key") or ""

    def screenshot_dir(self) -> Path:
        configured = self.get("paths.screenshot_dir") or ""
        if configured:
            return Path(os.path.expandvars(os.path.expanduser(configured)))
        pictures = Path.home() / "Pictures"
        return (pictures if pictures.parent.exists() else Path.home()) / "Abbas Screenshots"

    def log_dir(self) -> Path:
        configured = self.get("paths.log_dir") or ""
        return Path(configured) if configured else data_dir() / "logs"

    def problems(self) -> list[str]:
        """Human readable problems, used by the self-check."""
        issues: list[str] = []
        model = str(self.get("stt.model", ""))
        if model not in {"tiny", "base", "small", "medium", "large-v3", "distil-large-v3"}:
            issues.append(f"stt.model مش معروف: {model}")
        if self.get("tts.engine") not in {"auto", "edge", "azure", "gtts", "piper", "sapi", "none"}:
            issues.append(f"tts.engine مش معروف: {self.get('tts.engine')}")
        provider = str(self.get("llm.provider", "none"))
        if provider not in {"none", *LLM_PRESETS}:
            issues.append(f"llm.provider مش معروف: {provider}")
        if provider not in {"none", "ollama"} and not self.llm_api_key():
            issues.append(f"{provider} محتاج مفتاح: حطه في ABBAS_LLM_KEY أو llm.api_key")
        if provider == "ollama" and not self.get("llm.base_url"):
            issues.append("ollama محتاج llm.base_url (الافتراضي http://localhost:11434/v1)")
        return issues


def apply_llm_preset(cfg: Config, provider: str, model: str | None = None) -> Config:
    """Point the config at a known provider (ollama/openai/groq/...)."""
    provider = provider.lower().strip()
    if provider != "none" and provider not in LLM_PRESETS:
        raise ValueError(f"مزود غير معروف: {provider}")
    cfg.set("llm.provider", provider)
    if provider != "none":
        preset = LLM_PRESETS[provider]
        cfg.set("llm.base_url", preset["base_url"])
        cfg.set("llm.model", model or preset["model"])
    return cfg
