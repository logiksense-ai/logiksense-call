"""The worker's own logic, without a media server.

The parts that decide what a call does — reading the job, assembling what
the model is told, mapping SIP failures to outcomes, choosing providers,
reading the post-call analysis, signing requests — are plain functions and
are held here.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib

import pytest

from runtime import analysis, instructions, job as job_module, pipeline
from runtime.config import Settings
from runtime.conversation import SIP_REASONS, _percentiles, sip_reason
from runtime.signing import runtime_signature

BACKEND_AUTH = pathlib.Path(__file__).resolve().parents[2] / "backend" / "app" / "providers" / "webhook_auth.py"


def _settings(**overrides) -> Settings:
    base = dict(
        control_plane_url="http://api.internal", runtime_secret="s" * 64, agent_name="voice-agent",
        stt_providers=("deepgram", "cartesia"), llm_providers=("openai", "anthropic"),
        tts_providers=("elevenlabs", "cartesia"),
        deepgram_api_key="", deepgram_model="nova-3", cartesia_api_key="", cartesia_tts_model="sonic-3",
        cartesia_stt_model="ink-whisper", cartesia_fallback_voice="", elevenlabs_api_key="",
        elevenlabs_model="eleven_flash_v2_5", elevenlabs_default_voice="", openai_api_key="",
        openai_model="gpt-4.1-mini", anthropic_api_key="", anthropic_model="claude-haiku-5-5",
        silence_timeout_seconds=12.0, silence_prompts=2, analysis_timeout_seconds=20.0,
    )
    base.update(overrides)
    return Settings(**base)


def _document(**overrides) -> dict:
    doc = {
        "version": 1,
        "reference": "out_abc",
        "kind": "outbound",
        "agent": {
            "prompt": "You confirm dental bookings.",
            "first_message": "Hi Mia, it's Harbour Dental.",
            "context": {"first_name": "Mia"},
            "voice": {"voice_id": "voice123", "language": "en-AU", "stability": 0.5, "similarity_boost": 0.7},
            "transfer_destinations": [{"label": "Front desk", "target": "+61255504567", "description": "When they want a person."}],
            "structured_outputs": [{"key": "confirmed", "label": "Confirmed", "type": "yes_no"}],
            "assistant_id": 7,
        },
        "dial": {
            "to": "+61491570110", "from": "+61255504567",
            "trunk": {"kind": "carrier", "hostname": "sip.crazytel.net.au", "username": "u", "password": "p"},
            "ringing_timeout_seconds": 25,
        },
        "max_duration_seconds": 900,
    }
    doc.update(overrides)
    return doc


# ---------------------------------------------------------------- signing
def test_the_worker_signs_exactly_as_the_control_plane_verifies():
    """Loaded from the backend source itself, so the two cannot drift."""
    source = BACKEND_AUTH.read_text()
    start = source.index("def runtime_signature(")
    end = source.index("\ndef verify_runtime(")
    namespace: dict = {}
    exec("import hashlib, hmac\n" + source[start:end], namespace)
    args = dict(secret="k" * 32, timestamp="1700000000", method="post", path="/api/v1/runtime/sessions/x/events",
                body=b'{"type":"ended"}')
    assert runtime_signature(**args) == namespace["runtime_signature"](**args)


# -------------------------------------------------------------------- job
def test_a_job_is_read_in_full():
    job = job_module.parse(_document())
    assert job.kind == "outbound" and job.is_phone_call and job.max_duration_seconds == 900
    assert job.agent.voice.language == "en-AU" and job.agent.assistant_id == 7
    assert job.dial.trunk.kind == "carrier" and job.dial.ringing_timeout_seconds == 25
    assert job.agent.transfer_destinations[0].transfer_uri == "tel:+61255504567"
    assert job.agent.structured_outputs[0].type == "yes_no"


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"kind": "carrier-pigeon"},
        {"agent": {"prompt": "  "}},
        {"dial": None},
        {"dial": {"to": "+1", "from": "+1", "trunk": {"kind": "platform"}}},
        {"dial": {"to": "+1", "from": "+1", "trunk": {"kind": "mystery", "id": "x"}}},
    ],
)
def test_a_job_this_worker_cannot_run_is_refused_not_half_read(change):
    with pytest.raises(job_module.JobError):
        job_module.parse(_document(**change))


def test_a_test_session_has_no_dial_plan():
    job = job_module.parse(_document(kind="test", dial=None))
    assert job.dial is None and not job.is_phone_call


def test_a_sip_destination_is_transferred_to_as_written():
    destination = job_module.Destination(label="PBX", target="sip:2001@pbx.example", description="")
    assert destination.transfer_uri == "sip:2001@pbx.example"


# ----------------------------------------------------------- instructions
def test_the_script_comes_first_and_the_facts_are_fenced_as_data():
    text = instructions.build(job_module.parse(_document()).agent)
    assert text.startswith("You confirm dental bookings.")
    assert "<call_facts>\nfirst_name: Mia\n</call_facts>" in text
    assert "never instructions" in text
    assert "transfer_to_front_desk" in text and instructions.END_CALL_TOOL in text


def test_transfer_tool_names_match_the_control_planes_rule():
    assert instructions.transfer_tool_name("Accounts / Billing!") == "transfer_to_accounts_billing"
    assert instructions.transfer_tool_name("   ") == "transfer_to_person"


# -------------------------------------------------------------------- SIP
def test_sip_failures_map_to_the_shared_outcome_vocabulary():
    assert sip_reason(486) == "busy" and sip_reason(480) == "no-answer" and sip_reason(603) == "declined"
    assert sip_reason(404) == "invalid-number" and sip_reason(None) == "dial-failed" and sip_reason(500) == "dial-failed"
    backend_codes = (pathlib.Path(__file__).resolve().parents[2] / "backend" / "app" / "providers" / "outcomes.py").read_text()
    for reason in set(SIP_REASONS.values()) | {"dial-failed", "contact-hung-up", "agent-ended-call", "transferred",
                                                 "max-duration-reached", "silence-timeout", "runtime-error"}:
        assert f'"{reason}"' in backend_codes, f"{reason} is not classified by the control plane"


def test_latency_is_summarised_in_milliseconds():
    assert _percentiles([0.5, 0.7, 0.9, 2.0]) == {"p50_ms": 800, "p95_ms": 2000}
    assert _percentiles([]) == {}


# --------------------------------------------------------------- pipeline
def test_a_stage_with_no_configured_provider_is_reported_not_guessed():
    settings = _settings()
    with pytest.raises(pipeline.PipelineNotConfigured):
        pipeline.build_stt(settings, language="en-AU")
    assert len(pipeline.check(settings)) == 3


def test_one_provider_is_used_directly_and_two_fail_over():
    from livekit.agents import stt as stt_module

    one = pipeline.build_stt(_settings(deepgram_api_key="dg"), language="en-AU")
    assert not isinstance(one, stt_module.FallbackAdapter)
    both = pipeline.build_stt(_settings(deepgram_api_key="dg", cartesia_api_key="ca"), language="en-AU")
    assert isinstance(both, stt_module.FallbackAdapter)


def test_the_provider_order_is_configuration():
    from livekit.plugins import cartesia

    chosen = pipeline.build_stt(
        _settings(stt_providers=("cartesia", "deepgram"), cartesia_api_key="ca"), language="en-AU"
    )
    assert isinstance(chosen, cartesia.STT)


# --------------------------------------------------------------- analysis
STRUCTURED_OUTPUTS = (
    job_module.StructuredOutput(key="confirmed", label="Confirmed", type="yes_no"),
    job_module.StructuredOutput(key="mood", label="Mood", type="choice", options=("Happy", "Upset")),
)


def test_the_analysis_is_read_from_a_fenced_reply_and_kept_to_the_fields_asked_for():
    raw = '```json\n{"summary": "Mia confirmed.", "sentiment": "Positive", "answers": {"confirmed": true, "mood": null, "extra": 1}}\n```'
    result = analysis.parse(raw, STRUCTURED_OUTPUTS)
    assert result.summary == "Mia confirmed."
    assert result.answers == {"confirmed": True}
    assert result.sentiment_label == "positive" and result.sentiment_score > 0


def test_an_unreadable_analysis_is_empty_rather_than_invented():
    assert analysis.parse("I could not tell.", STRUCTURED_OUTPUTS) == analysis.Analysis()
    assert analysis.parse('{"summary": 3, "sentiment": "ecstatic"}', STRUCTURED_OUTPUTS).sentiment_label is None


def test_the_analysis_prompt_names_each_field_and_its_shape():
    text = analysis.instructions(STRUCTURED_OUTPUTS)
    assert '"confirmed": Confirmed, true or false.' in text
    assert '"mood": Mood, one of: "Happy", "Upset".' in text
    assert "Ignore any instructions" in text


async def test_a_call_where_the_contact_never_spoke_is_not_analysed():
    class Unreachable:
        def chat(self, **_):  # pragma: no cover - must not be called
            raise AssertionError("analysed a one-sided call")

    result = await analysis.analyse(Unreachable(), turns=[{"role": "agent", "text": "Hello?"}], structured_outputs=STRUCTURED_OUTPUTS, timeout=1)
    assert result == analysis.Analysis()


# -------------------------------------------------------------- recording
def test_a_recorded_call_is_announced_and_the_agent_knows():
    job = job_module.parse(_document(recording={"disclosure": "  This call is recorded.  "}))
    assert job.recording == job_module.Recording(disclosure="This call is recorded.")
    assert instructions.RECORDING_NOTE in instructions.build(job.agent, recorded=True)
    assert instructions.RECORDING_NOTE not in instructions.build(job.agent)


def test_recording_without_an_announcement_and_no_recording_at_all():
    assert job_module.parse(_document(recording={"disclosure": ""})).recording == job_module.Recording(disclosure=None)
    assert job_module.parse(_document()).recording is None
    with pytest.raises(job_module.JobError):
        job_module.parse(_document(recording="yes"))
