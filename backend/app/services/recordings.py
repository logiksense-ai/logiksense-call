"""Call recordings made by the platform's own voice engine.

The media server's recorder writes each answered call straight to the
object store (Cloudflare R2 in production); nothing passes through this API
on the way in. This module decides whether a call is recorded and what the
other party is told, starts the recorder when the call is answered, attaches
the file to the call once the recorder reports it complete, signs short
playback links, and deletes recordings whose retention period has lapsed.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ProviderError
from app.models.calling import Call
from app.models.enums import RuntimeSessionKind
from app.models.runtime import RuntimeSession
from app.models.tenancy import TenantSettings
from app.providers import livekit_server

logger = logging.getLogger(__name__)

#: Said after the greeting when an organisation has not written its own.
DEFAULT_DISCLOSURE = "Just so you know, this call is recorded for quality and training."

#: Sessions with a phone call on them; tests in the browser are not recorded.
RECORDED_KINDS = (RuntimeSessionKind.OUTBOUND, RuntimeSessionKind.INBOUND)

#: The recorder's final state for a file that was written in full.
_EGRESS_COMPLETE = "EGRESS_COMPLETE"

#: How many recordings one retention pass deletes; the next pass continues.
PURGE_BATCH = 500

PLAYBACK_LINK_SECONDS = 300


# ---------------------------------------------------------------- policy
def plan(db: Session, tenant_id: int) -> Optional[dict[str, Any]]:
    """Whether this organisation's next call is recorded, and what is said.

    Decided when the session is opened and stored with it, so the
    announcement the worker makes and the recorder the API starts always
    agree, whatever changes in settings mid-call.
    """
    if not settings.recordings_configured:
        return None
    row = db.execute(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if row is not None and not row.record_calls:
        return None
    disclosure = DEFAULT_DISCLOSURE if row is None or row.recording_disclosure is None else row.recording_disclosure
    return {"disclosure": disclosure.strip() or None}


def object_key(session: RuntimeSession) -> str:
    """Where a session's recording lives: by organisation, then month, so a
    bucket lifecycle rule or an export can address either."""
    opened = session.created_at or datetime.now(timezone.utc)
    return f"recordings/{session.tenant_id}/{opened:%Y/%m}/{session.reference}.mp4"


# --------------------------------------------------------------- capture
async def start(db: Session, session: RuntimeSession) -> None:
    """Start recording a call that has just been answered.

    Never raises: a recorder that will not start costs the recording, not
    the call. Idempotent, because "answered" can be reported more than once.
    """
    if session.kind not in RECORDED_KINDS or session.egress_id or not session.config.get("recording"):
        return
    key = object_key(session)
    try:
        egress_id = await livekit_server.start_recording(reference=session.reference, key=key)
    except ProviderError:
        logger.warning("recording_not_started reference=%s", session.reference)
        return
    session.egress_id = egress_id[:64]
    session.recording_key = key
    db.commit()
    logger.info("recording_started reference=%s egress_id=%s", session.reference, egress_id)


def on_recorder_finished(db: Session, *, egress_id: str, status: str, error: str = "") -> None:
    """The recorder has stopped: attach the file to the call if it is whole."""
    session = db.execute(
        select(RuntimeSession).where(RuntimeSession.egress_id == egress_id)
    ).scalar_one_or_none()
    if session is None:
        logger.info("recording_unknown egress_id=%s", egress_id)
        return
    if status != _EGRESS_COMPLETE:
        logger.warning(
            "recording_failed reference=%s status=%s error=%s", session.reference, status, error[:300]
        )
        return
    call = db.get(Call, session.call_id) if session.call_id else None
    if call is not None and session.recording_key:
        call.recording_key = session.recording_key
    db.commit()
    logger.info("recording_saved reference=%s", session.reference)


# ---------------------------------------------------------------- store
@lru_cache(maxsize=1)
def _store():
    """One client per process: it is thread-safe and pools its connections."""
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=settings.recording_storage_endpoint,
        region_name=settings.recording_storage_region or "auto",
        aws_access_key_id=settings.recording_storage_access_key,
        aws_secret_access_key=settings.recording_storage_secret_key.get_secret_value(),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=5,
            read_timeout=30,
        ),
    )


def playback_url(key: str) -> str:
    """A link the API itself fetches the file through; never sent to a browser,
    which is given a link to this API instead."""
    return _store().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.recording_storage_bucket, "Key": key},
        ExpiresIn=PLAYBACK_LINK_SECONDS,
    )


# ------------------------------------------------------------- retention
@dataclass(frozen=True)
class PurgeOutcome:
    deleted: int = 0
    failed: int = 0


def purge_expired(db: Session, *, now: Optional[datetime] = None) -> PurgeOutcome:
    """Delete recordings older than their organisation keeps them.

    Bounded per pass; the transcript and the call itself stay. A file the
    store refuses to delete keeps its key and is tried again next pass.
    """
    if not settings.recordings_configured:
        return PurgeOutcome()
    now = now or datetime.now(timezone.utc)
    policies = db.execute(
        select(TenantSettings.tenant_id, TenantSettings.recording_retention_days).where(
            TenantSettings.recording_retention_days.is_not(None)
        )
    ).all()

    deleted = failed = 0
    budget = PURGE_BATCH
    for tenant_id, days in policies:
        if budget <= 0:
            break
        cutoff = now - timedelta(days=max(int(days), 0))
        calls = (
            db.execute(
                select(Call)
                .where(
                    Call.tenant_id == tenant_id,
                    Call.recording_key.is_not(None),
                    Call.ended_at < cutoff,
                )
                .order_by(Call.ended_at)
                .limit(budget)
            )
            .scalars()
            .all()
        )
        if not calls:
            continue
        refused = _delete_objects([call.recording_key for call in calls])
        for call in calls:
            if call.recording_key in refused:
                failed += 1
                continue
            call.recording_key = None
            deleted += 1
        db.commit()
        budget -= len(calls)
    if deleted or failed:
        logger.info("recordings_purged deleted=%s failed=%s", deleted, failed)
    return PurgeOutcome(deleted=deleted, failed=failed)


def _delete_objects(keys: list[str]) -> set[str]:
    """Delete in one request; returns the keys the store refused."""
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        response = _store().delete_objects(
            Bucket=settings.recording_storage_bucket,
            Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True},
        )
    except (BotoCoreError, ClientError):
        logger.warning("recordings_purge_unreachable count=%s", len(keys))
        return set(keys)
    return {item["Key"] for item in response.get("Errors", [])}
