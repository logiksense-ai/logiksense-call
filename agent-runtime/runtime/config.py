"""Worker configuration, read once from the environment.

Provider order is configuration, not code: ``STT_PROVIDERS=deepgram,cartesia``
means Deepgram first and Cartesia if Deepgram fails. A provider is used only
when its key is present, so a deployment opts into each one by configuring it.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _list(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(part.strip().lower() for part in raw.split(",") if part.strip())


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    #: Where the control plane (the backend API) is reachable from the worker.
    control_plane_url: str
    #: Shared with the control plane; signs every request the worker makes.
    runtime_secret: str
    agent_name: str

    stt_providers: tuple[str, ...]
    llm_providers: tuple[str, ...]
    tts_providers: tuple[str, ...]

    deepgram_api_key: str
    deepgram_model: str
    cartesia_api_key: str
    cartesia_tts_model: str
    cartesia_stt_model: str
    #: Cartesia voice used when the agent's voice belongs to another provider
    #: and Cartesia is speaking as the fallback.
    cartesia_fallback_voice: str
    elevenlabs_api_key: str
    elevenlabs_model: str
    #: Voice for an agent that has not chosen one.
    elevenlabs_default_voice: str
    openai_api_key: str
    openai_model: str
    anthropic_api_key: str
    anthropic_model: str

    #: Seconds of silence from the contact before the agent checks in, and
    #: how many check-ins before it ends the call.
    silence_timeout_seconds: float
    silence_prompts: int
    #: Seconds the post-call analysis may take before the report goes without it.
    analysis_timeout_seconds: float

    #: The default language when the agent's voice does not name one.
    default_language: str = "en-AU"

    def key_for(self, provider: str) -> str:
        return {
            "deepgram": self.deepgram_api_key,
            "cartesia": self.cartesia_api_key,
            "elevenlabs": self.elevenlabs_api_key,
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
        }.get(provider, "")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        control_plane_url=os.getenv("CONTROL_PLANE_URL", "").rstrip("/"),
        runtime_secret=os.getenv("RUNTIME_SHARED_SECRET", ""),
        agent_name=os.getenv("LIVEKIT_AGENT_NAME", "voice-agent"),
        stt_providers=_list("STT_PROVIDERS", "deepgram,cartesia"),
        llm_providers=_list("LLM_PROVIDERS", "openai,anthropic"),
        tts_providers=_list("TTS_PROVIDERS", "elevenlabs,cartesia"),
        deepgram_api_key=os.getenv("DEEPGRAM_API_KEY", ""),
        deepgram_model=os.getenv("DEEPGRAM_MODEL", "nova-3"),
        cartesia_api_key=os.getenv("CARTESIA_API_KEY", ""),
        cartesia_tts_model=os.getenv("CARTESIA_TTS_MODEL", "sonic-3"),
        cartesia_stt_model=os.getenv("CARTESIA_STT_MODEL", "ink-whisper"),
        cartesia_fallback_voice=os.getenv("CARTESIA_FALLBACK_VOICE", ""),
        elevenlabs_api_key=os.getenv("ELEVEN_API_KEY", "") or os.getenv("ELEVENLABS_API_KEY", ""),
        elevenlabs_model=os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5"),
        elevenlabs_default_voice=os.getenv("ELEVENLABS_DEFAULT_VOICE", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"),
        silence_timeout_seconds=_float("SILENCE_TIMEOUT_SECONDS", 12.0),
        silence_prompts=_int("SILENCE_PROMPTS", 2),
        analysis_timeout_seconds=_float("ANALYSIS_TIMEOUT_SECONDS", 20.0),
        default_language=os.getenv("DEFAULT_LANGUAGE", "en-AU"),
    )
