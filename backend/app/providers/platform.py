"""The platform's own voice engine, as a :class:`VoiceProvider`.

Calls run on our agent workers (``agent-runtime/``) over our media server;
carriers only carry audio. To the rest of the backend this is one more
engine: campaigns, single calls, reconciliation and billing reach it through
the registry exactly as they reach any other.

What makes it different is that we hold the session record ourselves, so
"what is happening on this call" is answered from our own database rather
than by asking a third party.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models.enums import CallStatus, Provider
from app.providers import livekit_server
from app.providers.base import CallSnapshot, OutboundCallRequest, PlacedCall

logger = logging.getLogger(__name__)


class PlatformVoiceEngine:
    name = Provider.PLATFORM
    #: Dials from a caller ID we hold, on a carrier trunk we know.
    uses_owned_caller_id = True
    #: Speaks the voices of the platform's own speech accounts. A voice that
    #: exists only in an organisation's private library is not one of them.
    supports_custom_voices = False
    #: Cold transfer only, for now: the worker hands the SIP leg over with a
    #: REFER. A warm destination is refused at save time, never downgraded.
    supports_warm_transfer = False

    def __init__(self, db: Session, tenant_id: int):
        self._db = db
        self._tenant_id = tenant_id

    async def place_call(self, request: OutboundCallRequest) -> PlacedCall:
        from app.services import runtime_sessions

        session = runtime_sessions.open_outbound(self._db, tenant_id=self._tenant_id, request=request)
        try:
            await livekit_server.start_session(reference=session.reference)
        except Exception as exc:
            runtime_sessions.record_event(
                self._db,
                session,
                {"type": "failed", "ended_reason": "runtime-unavailable", "error": str(exc)[:500]},
            )
            self._db.commit()
            raise
        return PlacedCall(
            provider_call_id=session.reference,
            status=CallStatus.QUEUED,
            raw={"session": session.reference},
        )

    async def fetch_call(self, provider_call_id: str) -> CallSnapshot:
        from app.services import runtime_sessions

        try:
            session = runtime_sessions.get_by_reference(self._db, provider_call_id)
        except NotFoundError:
            return CallSnapshot(
                provider_call_id=provider_call_id,
                status=CallStatus.FAILED,
                ended_reason="runtime-unavailable",
                answered=False,
            )
        return runtime_sessions.call_snapshot(session)

    async def cancel_call(self, provider_call_id: str) -> bool:
        return await livekit_server.end_session(reference=provider_call_id)

    def parse_webhook(self, payload: Mapping[str, Any]) -> Optional[CallSnapshot]:
        from app.services import runtime_sessions

        reference = payload.get("reference")
        if not isinstance(reference, str) or not reference:
            return None
        return runtime_sessions.snapshot_from_event(reference, payload)
