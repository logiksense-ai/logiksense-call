"""Sessions on the platform's own voice engine.

The control-plane side of ``agent-runtime/``: everything a worker needs to
run a conversation is decided here, written down before the worker is told
the session exists, and handed over only through the authenticated runtime
API. What the worker reports back is folded into the session and, for a
phone call, into the call row through the same path every other engine's
callbacks take.

Three entry points open a session — :func:`open_outbound`,
:func:`open_inbound`, :func:`open_test` — and they share one shape, so a
browser test runs exactly the agent a phone call would.
"""
from __future__ import annotations

import logging
import re
import secrets
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, PaymentRequiredError, ProviderNotConfiguredError
from app.core.security import decrypt_secret
from app.models.calling import Assistant, Call
from app.models.enums import (
    CallStatus,
    NumberInboundPolicy,
    Provider,
    RuntimeSessionKind,
    RuntimeSessionState,
)
from app.models.runtime import RuntimeSession
from app.models.telephony import CarrierTrunk, PhoneNumber
from app.models.tenancy import User
from app.providers.base import AgentSpec, CallSnapshot, OutboundCallRequest
from app.services import billing, recordings

logger = logging.getLogger(__name__)

#: Bumped when the document a worker receives changes incompatibly, so a
#: worker can refuse a shape it does not understand instead of misreading it.
CONFIG_VERSION = 1

#: How long a dispatched session waits for a worker before it is abandoned.
#: Long enough to absorb a worker restart; short enough that nobody is rung
#: minutes after the call was meant to be made.
CLAIM_WINDOW = timedelta(seconds=90)

#: How long the carrier lets a phone ring before the attempt is a no-answer.
RINGING_TIMEOUT_SECONDS = 30

#: How long past its maximum duration a running session may stay silent
#: before it is presumed lost with its worker.
LOST_SESSION_GRACE = timedelta(minutes=2)

#: A test session's claim window: the person opens the test, then connects.
TEST_CLAIM_WINDOW = timedelta(minutes=5)

_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_WHITESPACE = re.compile(r"\s+")

#: Values spliced into a prompt are one line and short: a contact field is a
#: name or a date, never a paragraph, and a paragraph is where an instruction
#: smuggled into an imported spreadsheet would live.
MAX_VARIABLE_LENGTH = 200

_REFERENCE_PREFIX = {
    RuntimeSessionKind.OUTBOUND: "out",
    RuntimeSessionKind.INBOUND: "in",
    RuntimeSessionKind.TEST: "test",
}


def new_reference(kind: RuntimeSessionKind) -> str:
    """Unguessable, because presenting it is how a worker fetches the job."""
    return f"{_REFERENCE_PREFIX[kind]}_{secrets.token_urlsafe(18)}"


# ------------------------------------------------------------ the document
def _clean_value(value: Any) -> str:
    return _WHITESPACE.sub(" ", str(value)).strip()[:MAX_VARIABLE_LENGTH]


def render_placeholders(text: Optional[str], variables: Mapping[str, str]) -> Optional[str]:
    """Fill ``{{name}}`` from the call's variables.

    Prompts are written once in that notation for every engine. A placeholder
    the call has no value for is dropped rather than spoken as braces.
    """
    if text is None:
        return None
    return _PLACEHOLDER.sub(lambda match: variables.get(match.group(1), ""), text)


def agent_document(agent: AgentSpec) -> dict[str, Any]:
    """The agent, in the neutral shape a worker runs.

    Placeholders are filled here, once, so every worker renders a prompt the
    same way. The variables also travel separately as ``context``: the worker
    presents them to the model as facts about the call, marked as data.
    """
    if not (agent.prompt or "").strip():
        raise ProviderNotConfiguredError(
            "This assistant has no system prompt yet. Write one before it can take calls.",
            provider="Voice engine",
        )
    variables = {str(key): _clean_value(value) for key, value in agent.context.items() if str(value).strip()}
    return {
        "prompt": render_placeholders(agent.prompt, variables).strip(),
        "first_message": (render_placeholders(agent.first_message, variables) or "").strip() or None,
        "context": variables,
        "voice": asdict(agent.voice) if agent.voice else None,
        "transfer_destinations": [asdict(item) for item in agent.transfer.destinations] if agent.transfer else [],
        "structured_outputs": [dict(item) for item in agent.structured_outputs],
        "assistant_id": agent.assistant_id,
    }


def _trunk_for(db: Session, tenant_id: int, from_number: Optional[str]) -> dict[str, Any]:
    """How the call reaches the public network.

    A number on one of the organisation's own carrier trunks dials through
    that trunk; anything else dials through the platform's trunk. Only the
    trunk's id is stored; its secret is read when a worker fetches the job.
    """
    if from_number:
        row = db.execute(
            select(PhoneNumber).where(
                PhoneNumber.tenant_id == tenant_id, PhoneNumber.phone_number == from_number
            )
        ).scalar_one_or_none()
        if row is not None and row.trunk_id is not None:
            trunk = db.get(CarrierTrunk, row.trunk_id)
            if trunk is not None and trunk.enabled and trunk.tenant_id == tenant_id:
                return {"kind": "carrier", "id": trunk.id}
    if settings.livekit_sip_outbound_trunk_id:
        return {"kind": "platform", "id": settings.livekit_sip_outbound_trunk_id}
    raise ProviderNotConfiguredError(
        "This number cannot place calls through the built-in voice engine yet: it is not on a "
        "connected carrier trunk.",
        provider="Voice engine",
    )


# ------------------------------------------------------------- opening
def _open(
    db: Session,
    *,
    tenant_id: int,
    kind: RuntimeSessionKind,
    config: dict[str, Any],
    claim_window: timedelta,
    call_id: Optional[int] = None,
    assistant_id: Optional[int] = None,
    user_id: Optional[int] = None,
    state: RuntimeSessionState = RuntimeSessionState.PENDING,
    reference: Optional[str] = None,
) -> RuntimeSession:
    reference = reference or new_reference(kind)
    session = RuntimeSession(
        tenant_id=tenant_id,
        reference=reference,
        kind=kind,
        state=state,
        call_id=call_id,
        assistant_id=assistant_id,
        user_id=user_id,
        config={"version": CONFIG_VERSION, "kind": kind.value, **config},
        claim_expires_at=datetime.now(timezone.utc) + claim_window,
    )
    db.add(session)
    db.flush()
    return session


def open_outbound(db: Session, *, tenant_id: int, request: OutboundCallRequest) -> RuntimeSession:
    """Write down an outbound call before any worker hears of it.

    Committed here, deliberately: the dispatch that follows can reach a worker
    within milliseconds, and the worker's first act is to fetch this row.
    """
    if not request.from_number:
        raise ProviderNotConfiguredError(
            "Choose a number to call from before dialling.", provider="Voice engine"
        )
    agent = request.agent
    if request.caller_name and "contact_name" not in agent.context:
        agent = replace(agent, context={**agent.context, "contact_name": request.caller_name})
    config = {
        "agent": agent_document(agent),
        "dial": {
            "to": request.to_number,
            "from": request.from_number,
            "trunk": _trunk_for(db, tenant_id, request.from_number),
            "ringing_timeout_seconds": RINGING_TIMEOUT_SECONDS,
        },
        "max_duration_seconds": _call_limit(db, tenant_id, request.max_duration_seconds),
        "recording": recordings.plan(db, tenant_id),
    }
    session = _open(
        db,
        tenant_id=tenant_id,
        kind=RuntimeSessionKind.OUTBOUND,
        config=config,
        claim_window=CLAIM_WINDOW,
        call_id=request.call_id,
        assistant_id=agent.assistant_id,
    )
    db.commit()
    return session


def open_test(db: Session, *, assistant: Assistant, user: User) -> RuntimeSession:
    """A conversation with an agent from the browser, no phone involved.

    It runs the assistant exactly as a call would, so what the person hears is
    what a customer will hear.
    """
    from app.services import assistants as assistant_service

    agent = assistant_service.agent_for(db, assistant)
    config = {
        "agent": agent_document(agent),
        "dial": None,
        "max_duration_seconds": settings.runtime_test_session_seconds,
    }
    session = _open(
        db,
        tenant_id=assistant.tenant_id,
        kind=RuntimeSessionKind.TEST,
        config=config,
        claim_window=TEST_CLAIM_WINDOW,
        assistant_id=assistant.id,
        user_id=user.id,
    )
    db.commit()
    return session


def open_inbound(
    db: Session, *, called: str, caller: str, worker_id: str
) -> tuple[RuntimeSession, Call]:
    """Someone rang one of our numbers and the engine answered.

    The worker asks rather than being told, because nothing of ours started
    the call: the carrier sent it to the engine and the engine dispatched it.
    The number decides everything else — which organisation, which agent.
    """
    from app.core.phone import normalise_phone
    from app.services import calls as call_service
    from app.services import assistants as assistant_service, dialer

    parsed = normalise_phone(called)
    number = db.execute(
        select(PhoneNumber).where(PhoneNumber.phone_number == (parsed.e164 or called))
    ).scalar_one_or_none()
    if number is None:
        raise NotFoundError("That number is not in service.")
    if number.inbound_policy is not NumberInboundPolicy.AI:
        raise ConflictError("That number is not set up for the assistant to answer.")
    if (refusal := billing.inbound_refusal(db, tenant_id=number.tenant_id)) is not None:
        logger.info("inbound_refused tenant_id=%s reason=billing", number.tenant_id)
        raise PaymentRequiredError(refusal)

    reference = new_reference(RuntimeSessionKind.INBOUND)
    call = call_service.record_inbound(
        db, number=number, caller=caller, provider_call_id=reference, engine=Provider.PLATFORM
    )
    agent = dialer.resolve_tenant_agent(db, number.tenant_id, assistant_id=number.assistant_id)
    customer = call.customer
    agent = replace(agent, context=assistant_service.call_variables(customer))
    # What the agent collects is held to this assistant's structured outputs.
    call.assistant_id = agent.assistant_id
    config = {
        "agent": agent_document(agent),
        "dial": None,
        "max_duration_seconds": _call_limit(db, number.tenant_id, None),
        "recording": recordings.plan(db, number.tenant_id),
    }
    session = _open(
        db,
        tenant_id=number.tenant_id,
        kind=RuntimeSessionKind.INBOUND,
        config=config,
        claim_window=CLAIM_WINDOW,
        call_id=call.id,
        assistant_id=agent.assistant_id,
        state=RuntimeSessionState.ACTIVE,
        reference=reference,
    )
    session.worker_id = worker_id[:128]
    session.claimed_at = datetime.now(timezone.utc)
    db.commit()
    return session, call


def _call_limit(db: Session, tenant_id: int, requested: Optional[int]) -> int:
    """How long a call may run: what was asked for, the platform's ceiling,
    and the organisation's plan, whichever is shortest."""
    limits = [requested or settings.runtime_max_call_seconds, settings.runtime_max_call_seconds]
    if (plan_limit := billing.max_call_seconds(db, tenant_id=tenant_id)) is not None:
        limits.append(plan_limit)
    return min(limits)


# ------------------------------------------------------- the worker's view
def get_by_reference(db: Session, reference: str) -> RuntimeSession:
    session = db.execute(
        select(RuntimeSession).where(RuntimeSession.reference == reference)
    ).scalar_one_or_none()
    if session is None:
        raise NotFoundError("No such session.")
    return session


def claim(db: Session, *, reference: str, worker_id: str) -> RuntimeSession:
    """Hand a session to the worker that was dispatched to run it.

    The same worker may fetch again (it reconnected); a different one may not
    take over a session that is already running, and nobody may start one
    whose window has passed or that has already finished.
    """
    session = get_by_reference(db, reference)
    now = datetime.now(timezone.utc)
    if session.state.is_terminal:
        raise ConflictError("This session has already finished.")
    if session.state is RuntimeSessionState.ACTIVE:
        if session.worker_id and session.worker_id != worker_id:
            raise ConflictError("This session is being run by another worker.")
        return session
    if session.claim_expires_at <= now:
        _fail(db, session, reason="runtime-unavailable", error="No worker took the session in time.")
        db.commit()
        raise ConflictError("This session expired before a worker took it.")
    session.state = RuntimeSessionState.ACTIVE
    session.worker_id = worker_id[:128]
    session.claimed_at = now
    db.commit()
    return session


def worker_view(db: Session, session: RuntimeSession) -> dict[str, Any]:
    """The job as the worker receives it: the stored document, plus the
    carrier credential it needs to dial, decrypted only into this response."""
    document = dict(session.config)
    dial = document.get("dial")
    if dial:
        trunk_ref = dict(dial.get("trunk") or {})
        if trunk_ref.get("kind") == "carrier":
            trunk = db.get(CarrierTrunk, trunk_ref.get("id"))
            if trunk is None or not trunk.enabled or trunk.tenant_id != session.tenant_id:
                raise ConflictError("The carrier trunk for this call is no longer available.")
            trunk_ref = {
                "kind": "carrier",
                "hostname": trunk.host,
                "username": trunk.username,
                "password": decrypt_secret(trunk.secret),
            }
        document["dial"] = {**dial, "trunk": trunk_ref}
    document["reference"] = session.reference
    return document


# ------------------------------------------------------------ what happened
#: Event types a worker reports, in lifecycle order.
EVENT_TYPES = ("ringing", "answered", "transfer", "ended", "failed")


def _turns_text(turns: list[Mapping[str, Any]]) -> Optional[str]:
    """The transcript as the call log shows it: one ``Speaker: text`` line a turn."""
    lines = []
    for turn in turns:
        text = str(turn.get("text") or "").strip()
        if not text:
            continue
        speaker = "Agent" if turn.get("role") == "agent" else "Contact"
        lines.append(f"{speaker}: {text}")
    return "\n".join(lines) or None


def snapshot_from_event(reference: str, event: Mapping[str, Any]) -> Optional[CallSnapshot]:
    """A worker's report as a call snapshot, for the shared call pipeline."""
    kind = event.get("type")
    at = event.get("at")
    raw = {"runtime_event": kind}
    if kind == "ringing":
        return CallSnapshot(provider_call_id=reference, status=CallStatus.RINGING, raw=raw)
    if kind in ("answered", "transfer"):
        return CallSnapshot(
            provider_call_id=reference,
            status=CallStatus.IN_PROGRESS,
            answered=True,
            answered_at=event.get("answered_at") or at,
            raw={**raw, **({"transfer": event.get("transfer")} if kind == "transfer" else {})},
        )
    if kind in ("ended", "failed"):
        turns = list(event.get("transcript") or [])
        sentiment = event.get("sentiment") or {}
        return CallSnapshot(
            provider_call_id=reference,
            status=CallStatus.COMPLETED if kind == "ended" else CallStatus.FAILED,
            ended_reason=event.get("ended_reason") or ("runtime-error" if kind == "failed" else None),
            answered=event.get("answered"),
            answered_at=event.get("answered_at"),
            ended_at=at,
            duration_seconds=event.get("duration_seconds"),
            transcript=_turns_text(turns),
            summary=event.get("summary"),
            sentiment_label=sentiment.get("label"),
            sentiment_score=sentiment.get("score"),
            answers=event.get("answers"),
            raw={**raw, "transcript_turns": turns},
        )
    return None


def _fail(db: Session, session: RuntimeSession, *, reason: str, error: Optional[str]) -> None:
    session.state = RuntimeSessionState.FAILED
    session.ended_reason = reason[:64]
    session.error = (error or "")[:2000] or None
    session.ended_at = session.ended_at or datetime.now(timezone.utc)


def record_event(db: Session, session: RuntimeSession, event: Mapping[str, Any]) -> None:
    """Fold one worker report into the session and, for a call, the call.

    Terminal reports are idempotent: a worker that retries an "ended" it is
    not sure was received changes nothing the second time, because the call
    pipeline settles a call once.
    """
    kind = event.get("type")
    if session.state.is_terminal and kind not in ("ended", "failed"):
        return

    if kind in ("ended", "failed"):
        if event.get("transcript") is not None:
            session.transcript = list(event["transcript"])
        if event.get("usage") is not None:
            session.usage = list(event["usage"])
        if event.get("metrics") is not None:
            session.metrics = dict(event["metrics"])
        if kind == "failed":
            _fail(db, session, reason=event.get("ended_reason") or "runtime-error", error=event.get("error"))
        elif not session.state.is_terminal:
            session.state = RuntimeSessionState.ENDED
            session.ended_reason = (event.get("ended_reason") or "completed")[:64]
            session.ended_at = event.get("at") or datetime.now(timezone.utc)

    if session.call_id is None:
        db.flush()
        return

    from app.services import calls as call_service

    call = db.get(Call, session.call_id)
    snapshot = snapshot_from_event(session.reference, event)
    if call is not None and snapshot is not None:
        call_service.apply_snapshot(db, call=call, snapshot=snapshot)
    db.flush()


def call_snapshot(session: RuntimeSession) -> CallSnapshot:
    """The engine's current view of a call, for reconciliation and sync.

    A session no worker claimed before its window closed is reported as
    failed: the call never happened, and the shared pipeline releases the
    credit hold rather than waiting on a report that will never come.
    """
    now = datetime.now(timezone.utc)
    if session.state is RuntimeSessionState.PENDING:
        if session.claim_expires_at <= now:
            return CallSnapshot(
                provider_call_id=session.reference,
                status=CallStatus.FAILED,
                ended_reason="runtime-unavailable",
                answered=False,
                ended_at=session.claim_expires_at,
            )
        return CallSnapshot(provider_call_id=session.reference, status=CallStatus.QUEUED)
    if session.state is RuntimeSessionState.ACTIVE:
        # A worker that died mid-call never reports the end. Past the longest
        # the call could have run, it is over whatever the row says.
        limit = int(session.config.get("max_duration_seconds") or settings.runtime_max_call_seconds)
        started = session.claimed_at or session.created_at
        if started + timedelta(seconds=limit) + LOST_SESSION_GRACE <= now:
            return CallSnapshot(
                provider_call_id=session.reference,
                status=CallStatus.FAILED,
                ended_reason="runtime-lost",
                ended_at=started + timedelta(seconds=limit),
            )
        return CallSnapshot(provider_call_id=session.reference, status=CallStatus.IN_PROGRESS)
    return CallSnapshot(
        provider_call_id=session.reference,
        status=CallStatus.COMPLETED if session.state is RuntimeSessionState.ENDED else CallStatus.FAILED,
        ended_reason=session.ended_reason,
        ended_at=session.ended_at,
    )


# ------------------------------------------------------------- test results
#: What a person is told about a test that did not run. Never the engine's
#: own error text: that can name a provider, and it is for the platform team.
TEST_FAILURE_MESSAGES = {
    "runtime-unavailable": "The voice engine did not pick up this test in time. Try again in a moment.",
    "runtime-error": "The voice engine could not run this conversation. Try again; if it keeps happening, contact support.",
}


def test_result(db: Session, *, tenant_id: int, assistant_id: int, reference: str) -> dict[str, Any]:
    session = get_by_reference(db, reference)
    if (
        session.tenant_id != tenant_id
        or session.kind is not RuntimeSessionKind.TEST
        or session.assistant_id != assistant_id
    ):
        raise NotFoundError("No such test.")
    message = None
    if session.state is RuntimeSessionState.FAILED:
        message = TEST_FAILURE_MESSAGES.get(session.ended_reason or "", TEST_FAILURE_MESSAGES["runtime-error"])
    return {
        "reference": session.reference,
        "state": session.state.value,
        "ended_reason": session.ended_reason,
        "message": message,
        "transcript": session.transcript or [],
    }
