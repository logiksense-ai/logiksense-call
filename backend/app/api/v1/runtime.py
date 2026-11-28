"""The API the platform's own agent workers call.

Internal, but reachable over the network like any other service, so every
request is signed with the shared runtime secret (see
:func:`app.providers.webhook_auth.verify_runtime`) and bound to its method,
path and body. Nothing here is reachable with a user's session or API key,
and nothing a user holds can call it.

A worker's life with a session: fetch the job (:func:`get_session`), report
as the conversation moves (:func:`post_event`), and for an inbound call, ask
which agent should answer (:func:`open_inbound`).
"""
from __future__ import annotations

import json
import logging
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, Header, Request
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.session import get_db
from app.providers import webhook_auth
from app.schemas.runtime import InboundSessionRequest, RuntimeEventIn
from app.services import recordings, runtime_sessions

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/runtime", tags=["runtime"], include_in_schema=False)

DbSession = Annotated[Session, Depends(get_db)]


async def _verified_worker(
    request: Request,
    x_runtime_signature: Annotated[Optional[str], Header()] = None,
    x_runtime_timestamp: Annotated[Optional[str], Header()] = None,
    x_runtime_worker: Annotated[Optional[str], Header()] = None,
) -> str:
    """The calling worker's id, once its signature checks out."""
    body = await request.body()
    webhook_auth.verify_runtime(
        signature=x_runtime_signature,
        timestamp=x_runtime_timestamp,
        method=request.method,
        path=request.url.path,
        body=body,
    )
    return (x_runtime_worker or "unknown").strip()[:128] or "unknown"


Worker = Annotated[str, Depends(_verified_worker)]


async def _payload(request: Request, model: type) -> Any:
    try:
        return model.model_validate(json.loads(await request.body() or b"{}"))
    except (json.JSONDecodeError, PydanticValidationError) as exc:
        raise ValidationError("The request body is not a valid runtime message.") from exc


@router.get("/sessions/{reference}")
def get_session(reference: str, worker: Worker, db: DbSession) -> dict:
    """Claim a session and receive what to run."""
    session = runtime_sessions.claim(db, reference=reference, worker_id=worker)
    logger.info("runtime_session_claimed reference=%s worker=%s", reference, worker)
    return runtime_sessions.worker_view(db, session)


@router.post("/sessions/{reference}/events")
async def post_event(reference: str, request: Request, worker: Worker, db: DbSession) -> dict:
    """Report what happened on a session."""
    event: RuntimeEventIn = await _payload(request, RuntimeEventIn)
    session = runtime_sessions.get_by_reference(db, reference)
    if session.worker_id and session.worker_id != worker:
        logger.warning(
            "runtime_event_foreign_worker reference=%s worker=%s owner=%s",
            reference, worker, session.worker_id,
        )
        raise ValidationError("This session belongs to another worker.")
    runtime_sessions.record_event(db, session, event.model_dump(mode="python", exclude_none=True))
    db.commit()
    if event.type == "answered":
        await recordings.start(db, session)
    return {"received": True, "state": session.state.value}


@router.post("/inbound")
async def open_inbound(request: Request, worker: Worker, db: DbSession) -> dict:
    """The engine answered a call to one of our numbers: which agent takes it."""
    data: InboundSessionRequest = await _payload(request, InboundSessionRequest)
    session, _call = runtime_sessions.open_inbound(
        db, called=data.called, caller=data.caller, worker_id=worker
    )
    logger.info("runtime_inbound_opened reference=%s worker=%s", session.reference, worker)
    return runtime_sessions.worker_view(db, session)
