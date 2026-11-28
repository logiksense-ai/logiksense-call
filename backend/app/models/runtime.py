"""Sessions run by the platform's own voice engine.

One row per conversation an agent worker runs: an outbound call, an inbound
call, or a test from someone's browser. It is three things at once, each of
which needs a durable home:

* **The job.** What the worker should run (``config``) is written here before
  the worker is told the session exists, so the worker never races the
  database to find it.
* **The ledger of what it cost us.** Speech-to-text seconds, model tokens and
  characters of speech (``usage``) are captured per session, so margin per
  call can be measured rather than estimated.
* **The record of a test.** A browser test has no call row and no carrier, but
  its transcript and failures still need to be found afterwards.

Outbound and inbound sessions point at the :class:`Call` they carry; the call
row stays the customer-facing record and this one is the engine's.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.enum_type import enum_column
from app.db.types import JSONType, UTCDateTime
from app.models.enums import RuntimeSessionKind, RuntimeSessionState
from app.models.tenancy import Tenant


class RuntimeSession(TimestampMixin, Base):
    __tablename__ = "runtime_sessions"
    __table_args__ = (
        Index("ix_runtime_sessions_tenant_id_created_at", "tenant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Our handle for the session, and the LiveKit room's name. Unguessable,
    #: because it is what a worker presents to fetch the configuration.
    reference: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    kind: Mapped[RuntimeSessionKind] = mapped_column(
        enum_column(RuntimeSessionKind, length=16), nullable=False
    )
    state: Mapped[RuntimeSessionState] = mapped_column(
        enum_column(RuntimeSessionState, length=16),
        nullable=False,
        default=RuntimeSessionState.PENDING,
    )

    call_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("calls.id", ondelete="SET NULL"), nullable=True, index=True
    )
    process_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("call_processes.id", ondelete="SET NULL"), nullable=True
    )
    #: Who started a test session. Null for calls, which have their own record
    #: of who initiated them.
    user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    #: What the worker runs: the agent and, for a phone call, how to dial it.
    #: Secrets are never stored here; a trunk is referenced by id and its
    #: credential decrypted only into the response the worker receives.
    config: Mapped[dict] = mapped_column(JSONType, nullable=False)
    #: Per-model usage the worker reported: ``[{type, provider, model, ...}]``.
    usage: Mapped[Optional[list]] = mapped_column(JSONType, nullable=True)
    #: Conversation-quality measurements: turn latency and the like.
    metrics: Mapped[Optional[dict]] = mapped_column(JSONType, nullable=True)
    #: The conversation, as ``[{role, text}]`` turns. Calls also keep it on the
    #: call row; a test has nowhere else to keep it.
    transcript: Mapped[Optional[list]] = mapped_column(JSONType, nullable=True)
    ended_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    #: The worker that claimed the session, for tracing a fault to a host.
    worker_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    #: After this a worker may no longer claim the session: a dispatch that
    #: arrives late (a worker restarted, a queue backed up) must not dial
    #: someone minutes after the call was meant to happen.
    claim_expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    #: The recording of the conversation, while the media server is making it:
    #: the recorder's job id and where the file will land. The call is given
    #: the key only once the recorder reports the file complete.
    egress_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, unique=True)
    recording_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    tenant: Mapped[Tenant] = relationship()
