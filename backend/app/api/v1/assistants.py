"""Assistants: the AI calling configurations an organisation sets up itself.

Everything about how an AI call runs — purpose, system prompt, opening line,
voice, transfers and structured outputs — is managed here. Saving an assistant
keeps its Vapi mirror in step, so nobody needs Vapi's dashboard.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, status
from sqlalchemy import select

from datetime import datetime, timedelta, timezone

from app.core.config import settings
from app.core.deps import Scope, SupervisorScope
from app.core.ratelimit import TEST_SESSION_PER_USER, limiter
from app.models.calling import Assistant
from app.providers import livekit_server
from app.schemas.common import Acknowledged
from app.schemas.models import AssistantIn, AssistantOut, AssistantVariableOut
from app.schemas.runtime import TestSessionOut, TestSessionResultOut
from app.services import (
    assistants as assistant_service,
    carriers as carrier_service,
    runtime_sessions,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/assistants", tags=["assistants"])


@router.get("", response_model=list[AssistantOut])
async def list_assistants(scope: Scope) -> list[AssistantOut]:
    """Every assistant, for the assistants screen and every assistant picker."""
    rows = scope.db.execute(scope.query(Assistant).order_by(Assistant.name)).scalars().all()
    return [await assistant_service.to_out(scope.db, row) for row in rows]


@router.get("/variables", response_model=list[AssistantVariableOut])
def list_variables(scope: Scope) -> list[AssistantVariableOut]:
    """The ``{{placeholders}}`` a system prompt may use."""
    return assistant_service.available_variables(scope.db, scope.tenant_id)


@router.post("", response_model=AssistantOut, status_code=status.HTTP_201_CREATED)
async def create_assistant(data: AssistantIn, scope: SupervisorScope) -> AssistantOut:
    fields = await assistant_service.validate(scope.db, scope.tenant_id, data)
    assistant_service.ensure_unique_name(scope.db, scope.tenant_id, fields["name"])
    assistant = Assistant(tenant_id=scope.tenant_id, created_by_user_id=scope.user_id, **fields)
    scope.add(assistant)
    scope.db.flush()
    # Saved first: a Vapi failure must never lose what was written.
    scope.commit()
    await assistant_service.sync_to_vapi(scope.db, assistant)
    scope.commit()
    logger.info("assistant_created tenant_id=%s assistant_id=%s", scope.tenant_id, assistant.id)
    return await assistant_service.to_out(scope.db, assistant)


@router.get("/{assistant_id}", response_model=AssistantOut)
async def get_assistant(assistant_id: int, scope: Scope) -> AssistantOut:
    """One assistant, with a live check that nobody has changed it inside Vapi."""
    assistant = assistant_service.get(scope.db, scope.tenant_id, assistant_id)
    return await assistant_service.to_out(scope.db, assistant, check_drift=True)


@router.put("/{assistant_id}", response_model=AssistantOut)
async def update_assistant(assistant_id: int, data: AssistantIn, scope: SupervisorScope) -> AssistantOut:
    assistant = assistant_service.get(scope.db, scope.tenant_id, assistant_id)
    fields = await assistant_service.validate(scope.db, scope.tenant_id, data)
    assistant_service.ensure_unique_name(scope.db, scope.tenant_id, fields["name"], exclude_id=assistant.id)
    for key, value in fields.items():
        setattr(assistant, key, value)
    scope.commit()
    await _sync_and_repoint(scope, assistant)
    logger.info("assistant_updated tenant_id=%s assistant_id=%s", scope.tenant_id, assistant.id)
    return await assistant_service.to_out(scope.db, assistant)


@router.post("/{assistant_id}/sync", response_model=AssistantOut)
async def sync_assistant(assistant_id: int, scope: SupervisorScope) -> AssistantOut:
    """Push the assistant to Vapi again: after a failure, or to undo an edit made in Vapi."""
    assistant = assistant_service.get(scope.db, scope.tenant_id, assistant_id)
    await _sync_and_repoint(scope, assistant)
    return await assistant_service.to_out(scope.db, assistant, check_drift=True)


@router.post(
    "/{assistant_id}/test-session", response_model=TestSessionOut, status_code=status.HTTP_201_CREATED
)
def start_test_session(assistant_id: int, scope: SupervisorScope) -> TestSessionOut:
    """Talk to this agent from the browser, exactly as a caller would hear it.

    Returns a short-lived token for one room; the agent is dispatched when the
    browser connects, so an abandoned test costs nothing.
    """
    limiter.check("test_session", str(scope.user_id), TEST_SESSION_PER_USER)
    assistant = assistant_service.get(scope.db, scope.tenant_id, assistant_id)
    session = runtime_sessions.open_test(scope.db, assistant=assistant, user=scope.user)
    lifetime = settings.runtime_test_session_seconds
    token = livekit_server.participant_token(
        reference=session.reference,
        identity=f"tester-{scope.user_id}",
        name=scope.user.display_name,
        # The token outlives the session cap slightly so the person is not
        # disconnected before the agent closes the conversation itself.
        ttl_seconds=lifetime + 60,
    )
    logger.info(
        "test_session_started tenant_id=%s assistant_id=%s reference=%s",
        scope.tenant_id, assistant.id, session.reference,
    )
    return TestSessionOut(
        reference=session.reference,
        server_url=livekit_server.public_url(),
        token=token,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=lifetime),
        max_duration_seconds=lifetime,
    )


@router.get("/{assistant_id}/test-session/{reference}", response_model=TestSessionResultOut)
def get_test_session(assistant_id: int, reference: str, scope: SupervisorScope) -> TestSessionResultOut:
    """How a browser test went: its state, transcript, and why it ended."""
    return TestSessionResultOut(
        **runtime_sessions.test_result(
            scope.db, tenant_id=scope.tenant_id, assistant_id=assistant_id, reference=reference
        )
    )


@router.delete("/{assistant_id}", response_model=Acknowledged)
async def delete_assistant(assistant_id: int, scope: SupervisorScope) -> Acknowledged:
    assistant = assistant_service.get(scope.db, scope.tenant_id, assistant_id)
    assistant_service.ensure_unused(scope.db, assistant)
    await assistant_service.remove_from_vapi(scope.db, assistant)
    scope.db.delete(assistant)
    scope.commit()
    logger.info("assistant_deleted tenant_id=%s assistant_id=%s", scope.tenant_id, assistant_id)
    return Acknowledged(message=f"'{assistant.name}' deleted.")


async def _sync_and_repoint(scope: SupervisorScope, assistant: Assistant) -> None:
    """Sync, and point inbound numbers at the Vapi assistant if it is a new one.

    The Vapi assistant id changes only when Vapi lost the old one and it was
    recreated; numbers answering with this assistant must then follow it.
    """
    before = assistant.vapi_assistant_id
    await assistant_service.sync_to_vapi(scope.db, assistant)
    scope.commit()
    if assistant.vapi_assistant_id and assistant.vapi_assistant_id != before:
        await carrier_service.repoint_inbound_assistants(scope.db, tenant_id=scope.tenant_id)
        scope.commit()
