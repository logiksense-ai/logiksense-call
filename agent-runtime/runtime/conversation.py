"""One conversation, from dial (or answer) to the final report.

The runner owns the parts of a call the SDK leaves to the application:
placing the outbound leg and reading why it failed, greeting, checking in
when the line goes quiet, enforcing the maximum duration, handing the caller
to a person, hanging up, and reporting each step to the control plane —
exactly one final report per session, whatever ends it.
"""
from __future__ import annotations

import asyncio
import logging
import statistics
import time
from datetime import datetime, timezone
from typing import Any, Optional

from livekit import api, rtc
from livekit.agents import (
    Agent,
    AgentSession,
    CloseEvent,
    CloseReason,
    JobContext,
    RunContext,
    UserStateChangedEvent,
    function_tool,
    room_io,
)

from runtime import analysis, instructions, pipeline
from runtime.config import Settings
from runtime.control_plane import ControlPlane
from runtime.job import Destination, Job

logger = logging.getLogger("runtime.conversation")

#: The phone leg's identity in the room, for an outbound call we dial.
CONTACT_IDENTITY = "contact"

#: SIP final responses, as the call log's reason codes (shared vocabulary with
#: the control plane's outcome classifier).
SIP_REASONS = {
    408: "no-answer",
    480: "no-answer",
    487: "no-answer",
    486: "busy",
    600: "busy",
    603: "declined",
    404: "invalid-number",
    410: "invalid-number",
    484: "invalid-number",
    604: "invalid-number",
}

#: What the agent says when it checks in on a silent line.
SILENCE_PROMPT = "Are you still there?"


def sip_reason(status_code: Optional[int]) -> str:
    return SIP_REASONS.get(status_code or 0, "dial-failed")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _percentiles(values: list[float]) -> dict[str, int]:
    """p50 and p95 in milliseconds, for values measured in seconds."""
    if not values:
        return {}
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    return {"p50_ms": int(statistics.median(ordered) * 1000), "p95_ms": int(p95 * 1000)}


def turns_and_metrics(session: AgentSession, started: float) -> tuple[list[dict], dict]:
    """The conversation as turns, and its latency measurements."""
    turns: list[dict] = []
    measured: dict[str, list[float]] = {
        "e2e_latency": [],
        "llm_node_ttft": [],
        "tts_node_ttfb": [],
        "end_of_turn_delay": [],
        "transcription_delay": [],
    }
    for item in session.history.items:
        if getattr(item, "type", None) != "message" or item.role not in ("assistant", "user"):
            continue
        text = (item.text_content or "").strip()
        if not text:
            continue
        if getattr(item, "interrupted", False) and item.role == "assistant":
            text = f"{text} —"
        turns.append(
            {
                "role": "agent" if item.role == "assistant" else "contact",
                "text": text[:4000],
                "offset_seconds": round(max(0.0, item.created_at - started), 2),
            }
        )
        for key, values in measured.items():
            value = (item.metrics or {}).get(key)
            if isinstance(value, (int, float)) and value >= 0:
                values.append(float(value))
    metrics = {key: summary for key, values in measured.items() if (summary := _percentiles(values))}
    metrics["turns"] = len(turns)
    return turns, metrics


class Conversation:
    def __init__(
        self,
        ctx: JobContext,
        job: Job,
        control: ControlPlane,
        settings: Settings,
        *,
        contact_identity: Optional[str] = None,
    ):
        self.ctx = ctx
        self.job = job
        self.control = control
        self.settings = settings
        self.contact_identity = contact_identity or (CONTACT_IDENTITY if job.kind == "outbound" else None)
        self.started = time.time()
        self.answered_at: Optional[datetime] = None
        self.reason: Optional[str] = None
        self.error: Optional[str] = None
        self.silence_prompts = 0
        self.session: Optional[AgentSession] = None
        self.model = None
        self._final_sent = asyncio.Event()
        self._closing = False
        self._timers: list[asyncio.Task] = []

    # --------------------------------------------------------------- tools
    def _tools(self) -> list:
        conversation = self

        @function_tool(name=instructions.END_CALL_TOOL)
        async def end_call(context: RunContext) -> None:
            """End the call. Use only after saying goodbye, once the conversation is complete."""
            await context.wait_for_playout()
            await conversation.hang_up("agent-ended-call")

        tools: list = [end_call]
        for destination in self.job.agent.transfer_destinations:
            tools.append(self._transfer_tool(destination))
        return tools

    def _transfer_tool(self, destination: Destination):
        conversation = self

        async def transfer(raw_arguments: dict[str, Any], context: RunContext) -> Optional[str]:
            if not conversation.job.is_phone_call or not conversation.contact_identity:
                return (
                    "This is a test conversation, so nobody is actually connected. Tell the person "
                    f"that on a real call you would now put them through to {destination.label}, then carry on."
                )
            spoken = destination.message or f"One moment, I'll put you through to {destination.label}."
            await context.session.say(spoken, allow_interruptions=False).wait_for_playout()
            try:
                await conversation.ctx.transfer_sip_participant(
                    conversation.contact_identity, destination.transfer_uri
                )
            except Exception as exc:
                logger.warning("transfer_failed reference=%s error=%s", conversation.job.reference, exc)
                return (
                    f"The transfer to {destination.label} did not go through. Apologise, offer to take "
                    "a message instead, and carry on."
                )
            conversation.reason = "transferred"
            await conversation.control.report(
                conversation.job.reference,
                {
                    "type": "transfer",
                    "at": _now(),
                    "transfer": {"label": destination.label, "target": destination.target},
                },
            )
            return None

        return function_tool(
            transfer,
            raw_schema={
                "name": instructions.transfer_tool_name(destination.label),
                "description": (destination.description or f"Put the caller through to {destination.label}.")[:500],
                "parameters": {"type": "object", "properties": {}},
            },
        )

    # ------------------------------------------------------------ lifecycle
    async def run(self, vad) -> None:
        language = (self.job.agent.voice.language if self.job.agent.voice else None) or self.settings.default_language
        try:
            stt = pipeline.build_stt(self.settings, language=language)
            self.model = pipeline.build_llm(self.settings)
            tts = pipeline.build_tts(self.settings, voice=self.job.agent.voice, language=language)
        except pipeline.PipelineNotConfigured as exc:
            await self._fail("runtime-error", str(exc))
            return

        from livekit.plugins.turn_detector.multilingual import MultilingualModel

        session = AgentSession(
            stt=stt,
            llm=self.model,
            tts=tts,
            vad=vad,
            turn_handling={"turn_detection": MultilingualModel()},
            user_away_timeout=self.settings.silence_timeout_seconds,
            # Start thinking while the contact is still finishing their turn.
            preemptive_generation=True,
        )
        self.session = session
        session.on("user_state_changed", self._on_user_state)
        session.on("close", lambda event: asyncio.create_task(self._on_close(event)))
        self.ctx.add_shutdown_callback(self._on_shutdown)

        agent = Agent(
            instructions=instructions.build(self.job.agent, recorded=self.job.recording is not None),
            tools=self._tools(),
        )
        # An outbound call listens to the phone leg it dials, not whoever joins
        # first; inbound and test sessions have exactly one other participant.
        room_options = (
            room_io.RoomOptions(participant_identity=self.contact_identity)
            if self.contact_identity
            else room_io.RoomOptions()
        )

        await session.start(agent, room=self.ctx.room, room_options=room_options, record=False)
        self._timers.append(asyncio.create_task(self._enforce_max_duration()))

        if self.job.kind == "outbound":
            if not await self._dial():
                return
        else:
            self.answered_at = _now()
            if self.job.kind == "inbound":
                await self.control.report(self.job.reference, {"type": "answered", "at": self.answered_at})
        self._greet()

    async def _dial(self) -> bool:
        dial = self.job.dial
        assert dial is not None
        request = api.CreateSIPParticipantRequest(
            room_name=self.ctx.room.name,
            sip_call_to=dial.to,
            sip_number=dial.caller_id,
            participant_identity=CONTACT_IDENTITY,
            participant_name="Contact",
            wait_until_answered=True,
            ringing_timeout=_duration(dial.ringing_timeout_seconds),
            max_call_duration=_duration(self.job.max_duration_seconds),
        )
        trunk_config = None
        if dial.trunk.kind == "platform":
            request.sip_trunk_id = str(dial.trunk.id)
        else:
            trunk_config = api.SIPOutboundConfig(
                hostname=dial.trunk.hostname or "",
                auth_username=dial.trunk.username or "",
                auth_password=dial.trunk.password or "",
            )
        await self.control.report(self.job.reference, {"type": "ringing", "at": _now()})
        try:
            await self.ctx.api.sip.create_sip_participant(request, outbound_trunk_config=trunk_config)
        except api.SipCallError as exc:
            await self._finish_unanswered(sip_reason(exc.sip_status_code), str(exc))
            return False
        except api.ServerError as exc:
            await self._finish_unanswered("dial-failed", str(exc))
            return False
        self.answered_at = _now()
        await self.control.report(self.job.reference, {"type": "answered", "at": self.answered_at})
        return True

    def _greet(self) -> None:
        assert self.session is not None
        if self.job.agent.first_message:
            self.session.say(self.job.agent.first_message, allow_interruptions=True)
        else:
            self.session.generate_reply(
                instructions="Open the conversation as your instructions describe: greet the person and say who you are."
            )
        # Said once, straight after the greeting, before the conversation proper.
        if self.job.recording and self.job.recording.disclosure:
            self.session.say(self.job.recording.disclosure, allow_interruptions=False)

    def _on_user_state(self, event: UserStateChangedEvent) -> None:
        if event.new_state != "away" or self.session is None or self._closing:
            return
        if self.silence_prompts >= self.settings.silence_prompts:
            asyncio.create_task(self.hang_up("silence-timeout"))
            return
        self.silence_prompts += 1
        self.session.say(SILENCE_PROMPT, allow_interruptions=True)

    async def _enforce_max_duration(self) -> None:
        await asyncio.sleep(self.job.max_duration_seconds)
        await self.hang_up("max-duration-reached")

    async def hang_up(self, reason: str) -> None:
        """End the call for everyone: deleting the room drops the phone leg."""
        if self._closing:
            return
        self._closing = True
        self.reason = self.reason or reason
        try:
            await self.ctx.delete_room()
        except Exception:
            logger.exception("hang_up_failed reference=%s", self.job.reference)
        await self._finalise()

    async def _on_close(self, event: CloseEvent) -> None:
        if event.reason is CloseReason.ERROR:
            self.error = str(event.error) if event.error else "The conversation failed."
            self.reason = self.reason or "runtime-error"
        elif event.reason is CloseReason.PARTICIPANT_DISCONNECTED:
            self.reason = self.reason or "contact-hung-up"
        await self._finalise()

    async def _on_shutdown(self, reason: str = "") -> None:
        self.reason = self.reason or "contact-hung-up"
        await self._finalise()

    async def wait_until_reported(self) -> None:
        """Returns once the session's final report has been sent."""
        await self._final_sent.wait()

    # -------------------------------------------------------------- reports
    async def _finish_unanswered(self, reason: str, error: str) -> None:
        logger.info("dial_unanswered reference=%s reason=%s", self.job.reference, reason)
        self.reason = reason
        self._closing = True
        await self._send_final(
            {"type": "ended", "at": _now(), "answered": False, "ended_reason": reason, "error": error[:2000]}
        )
        self.ctx.shutdown(reason=reason)

    async def _fail(self, reason: str, error: str) -> None:
        logger.error("conversation_failed reference=%s reason=%s error=%s", self.job.reference, reason, error)
        await self._send_final({"type": "failed", "at": _now(), "ended_reason": reason, "error": error[:2000]})
        self.ctx.shutdown(reason=reason)

    async def _finalise(self) -> None:
        if self._final_sent.is_set():
            return
        self._final_sent.set()
        for timer in self._timers:
            timer.cancel()
        session = self.session
        turns: list[dict] = []
        metrics: dict = {}
        usage: list[dict] = []
        if session is not None:
            turns, metrics = turns_and_metrics(session, self.started)
            try:
                usage = [model.model_dump(mode="json") for model in session.usage.model_usage]
            except Exception:
                logger.exception("usage_unreadable reference=%s", self.job.reference)
        ended_at = _now()
        result = await analysis.analyse(
            self.model,
            turns=turns,
            structured_outputs=self.job.agent.structured_outputs,
            timeout=self.settings.analysis_timeout_seconds,
        ) if self.model is not None else analysis.Analysis()

        answered = self.answered_at is not None
        event: dict = {
            "type": "failed" if self.reason == "runtime-error" else "ended",
            "at": ended_at,
            "answered": answered,
            "ended_reason": self.reason or "contact-hung-up",
            "transcript": turns,
            "usage": usage,
            "metrics": metrics,
        }
        if answered:
            event["answered_at"] = self.answered_at
            event["duration_seconds"] = max(0, int((ended_at - self.answered_at).total_seconds()))
        if self.error:
            event["error"] = self.error[:2000]
        if result.summary:
            event["summary"] = result.summary
        if result.answers:
            event["answers"] = result.answers
        if result.sentiment_label:
            event["sentiment"] = {"label": result.sentiment_label, "score": result.sentiment_score}
        await self.control.report(self.job.reference, event)
        logger.info(
            "conversation_ended reference=%s reason=%s turns=%s", self.job.reference, event["ended_reason"], len(turns)
        )

    async def _send_final(self, event: dict) -> None:
        if self._final_sent.is_set():
            return
        self._final_sent.set()
        await self.control.report(self.job.reference, event)


def _duration(seconds: int):
    from google.protobuf.duration_pb2 import Duration

    return Duration(seconds=int(seconds))
