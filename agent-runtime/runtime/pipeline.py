"""Speech-to-text, language model and text-to-speech, each as a chain.

Each chain is built from the configured provider order, skipping providers
with no key, and wrapped in the SDK's fallback adapter when there is more
than one: if the first provider errors or stalls mid-call, the next takes
over without the caller hearing more than a moment's pause. Which providers
exist is the deployment's business; customers only ever hear the result.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional

from livekit.agents import llm, stt, tts

from runtime.config import Settings
from runtime.job import Voice

logger = logging.getLogger("runtime.pipeline")


class PipelineNotConfigured(RuntimeError):
    """No provider for one stage of the pipeline has a key on this worker."""


def _base_language(tag: str) -> str:
    return (tag or "en").split("-")[0].lower()


def _chain(kind: str, order: tuple[str, ...], settings: Settings, builders: dict[str, Callable[[], object]]):
    built = []
    for name in order:
        builder = builders.get(name)
        if builder is None:
            logger.warning("unknown_provider stage=%s provider=%s", kind, name)
            continue
        if not settings.key_for(name):
            continue
        built.append(builder())
    if not built:
        raise PipelineNotConfigured(f"No {kind} provider is configured on this worker.")
    return built


def build_stt(settings: Settings, *, language: str) -> stt.STT:
    def deepgram():
        from livekit.plugins import deepgram as plugin

        return plugin.STT(
            model=settings.deepgram_model,
            language=language,
            api_key=settings.deepgram_api_key,
            smart_format=True,
            # Spoken numbers come back as digits, which the model reads reliably.
            numerals=True,
        )

    def cartesia():
        from livekit.plugins import cartesia as plugin

        return plugin.STT(
            model=settings.cartesia_stt_model, language=_base_language(language), api_key=settings.cartesia_api_key
        )

    chain = _chain("speech-to-text", settings.stt_providers, settings, {"deepgram": deepgram, "cartesia": cartesia})
    return chain[0] if len(chain) == 1 else stt.FallbackAdapter(chain)


def build_llm(settings: Settings) -> llm.LLM:
    def openai():
        from livekit.plugins import openai as plugin

        return plugin.LLM(model=settings.openai_model, api_key=settings.openai_api_key, temperature=0.4)

    def anthropic():
        from livekit.plugins import anthropic as plugin

        return plugin.LLM(model=settings.anthropic_model, api_key=settings.anthropic_api_key, temperature=0.4)

    chain = _chain("language model", settings.llm_providers, settings, {"openai": openai, "anthropic": anthropic})
    return chain[0] if len(chain) == 1 else llm.FallbackAdapter(chain)


def build_tts(settings: Settings, *, voice: Optional[Voice], language: str) -> tts.TTS:
    def elevenlabs():
        from livekit.plugins import elevenlabs as plugin

        kwargs: dict = {
            "model": (voice.model if voice and voice.model else settings.elevenlabs_model),
            "api_key": settings.elevenlabs_api_key,
            "language": _base_language(language),
        }
        voice_id = voice.voice_id if voice else settings.elevenlabs_default_voice
        if voice_id:
            kwargs["voice_id"] = voice_id
        if voice and voice.stability is not None and voice.similarity_boost is not None:
            settings_kwargs: dict = {"stability": voice.stability, "similarity_boost": voice.similarity_boost}
            if voice.style is not None:
                settings_kwargs["style"] = voice.style
            if voice.speaker_boost is not None:
                settings_kwargs["use_speaker_boost"] = voice.speaker_boost
            kwargs["voice_settings"] = plugin.VoiceSettings(**settings_kwargs)
        return plugin.TTS(**kwargs)

    def cartesia():
        from livekit.plugins import cartesia as plugin

        kwargs: dict = {
            "model": settings.cartesia_tts_model,
            "api_key": settings.cartesia_api_key,
            "language": _base_language(language),
        }
        if settings.cartesia_fallback_voice:
            kwargs["voice"] = settings.cartesia_fallback_voice
        return plugin.TTS(**kwargs)

    chain = _chain("text-to-speech", settings.tts_providers, settings, {"elevenlabs": elevenlabs, "cartesia": cartesia})
    return chain[0] if len(chain) == 1 else tts.FallbackAdapter(chain)


def check(settings: Settings) -> list[str]:
    """What is missing for this worker to hold a conversation, in words."""
    problems = []
    for stage, order in (
        ("speech-to-text", settings.stt_providers),
        ("language model", settings.llm_providers),
        ("text-to-speech", settings.tts_providers),
    ):
        if not any(settings.key_for(name) for name in order):
            problems.append(f"No {stage} provider has a key (tried: {', '.join(order) or 'none'}).")
    return problems
