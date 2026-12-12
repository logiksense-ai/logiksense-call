"""Shapes exchanged with the platform's own agent workers, and the browser
test session they serve."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

#: Bounds on what a worker may report. Generous for any real conversation;
#: they exist so a faulty worker cannot write unbounded rows.
MAX_TURNS = 2000
MAX_TURN_TEXT = 4000


class TranscriptTurn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: Literal["agent", "contact"]
    text: Annotated[str, Field(max_length=MAX_TURN_TEXT)]
    #: Seconds from the start of the session, where the worker knows it.
    offset_seconds: Optional[float] = None


class Sentiment(BaseModel):
    label: Optional[Annotated[str, Field(max_length=32)]] = None
    score: Optional[Annotated[float, Field(ge=-1, le=1)]] = None


class Transfer(BaseModel):
    label: Annotated[str, Field(max_length=120)]
    target: Annotated[str, Field(max_length=255)]


class RuntimeEventIn(BaseModel):
    """One lifecycle report from a worker."""

    model_config = ConfigDict(extra="ignore")

    type: Literal["ringing", "answered", "transfer", "ended", "failed"]
    at: Optional[datetime] = None
    answered: Optional[bool] = None
    answered_at: Optional[datetime] = None
    duration_seconds: Optional[Annotated[int, Field(ge=0, le=86_400)]] = None
    ended_reason: Optional[Annotated[str, Field(max_length=64)]] = None
    error: Optional[Annotated[str, Field(max_length=2000)]] = None
    transcript: Optional[Annotated[list[TranscriptTurn], Field(max_length=MAX_TURNS)]] = None
    summary: Optional[Annotated[str, Field(max_length=4000)]] = None
    answers: Optional[dict[str, Any]] = None
    sentiment: Optional[Sentiment] = None
    transfer: Optional[Transfer] = None
    usage: Optional[Annotated[list[dict[str, Any]], Field(max_length=50)]] = None
    metrics: Optional[dict[str, Any]] = None


class InboundSessionRequest(BaseModel):
    """The engine answered a call to one of our numbers."""

    called: Annotated[str, Field(min_length=3, max_length=64)]
    caller: Annotated[str, Field(max_length=64)] = ""


class TestSessionOut(BaseModel):
    """What the browser needs to talk to an agent."""

    reference: str
    server_url: str
    token: str
    expires_at: datetime
    max_duration_seconds: int


class TestSessionResultOut(BaseModel):
    """How a browser test went, as the person who ran it may see it.

    ``message`` is written for them; what went wrong inside the engine stays
    in the session's own record for the platform team.
    """

    reference: str
    state: Literal["pending", "active", "ended", "failed"]
    ended_reason: Optional[str] = None
    message: Optional[str] = None
    transcript: list[TranscriptTurn] = []
