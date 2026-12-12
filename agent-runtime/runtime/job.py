"""The job a worker runs, as the control plane describes it.

Parsed strictly: a document of a version this worker does not understand is
refused rather than half-read, because half-reading an agent is how a call
goes out with the wrong system prompt.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

SUPPORTED_VERSION = 1


class JobError(ValueError):
    """The control plane sent something this worker cannot run."""


@dataclass(frozen=True)
class Voice:
    voice_id: str
    model: Optional[str] = None
    language: Optional[str] = None
    stability: Optional[float] = None
    similarity_boost: Optional[float] = None
    style: Optional[float] = None
    speaker_boost: Optional[bool] = None


@dataclass(frozen=True)
class Destination:
    label: str
    target: str
    description: str
    warm: bool = False
    message: Optional[str] = None

    @property
    def transfer_uri(self) -> str:
        """What the SIP layer is told to REFER the caller to."""
        lowered = self.target.lower()
        if lowered.startswith(("sip:", "sips:", "tel:")):
            return self.target
        return f"tel:{self.target}"


@dataclass(frozen=True)
class StructuredOutput:
    key: str
    label: str
    type: str = "text"
    options: tuple[str, ...] = ()
    description: Optional[str] = None


@dataclass(frozen=True)
class Trunk:
    kind: str  # "carrier" (inline credentials) or "platform" (pre-provisioned id)
    id: Optional[str] = None
    hostname: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


@dataclass(frozen=True)
class Dial:
    to: str
    caller_id: str
    trunk: Trunk
    ringing_timeout_seconds: int = 30


@dataclass(frozen=True)
class Agent:
    prompt: str
    first_message: Optional[str]
    context: Mapping[str, str]
    voice: Optional[Voice]
    transfer_destinations: tuple[Destination, ...]
    structured_outputs: tuple[StructuredOutput, ...]
    assistant_id: Optional[int] = None


@dataclass(frozen=True)
class Recording:
    """The call is recorded; ``disclosure`` is said after the greeting."""

    disclosure: Optional[str]


@dataclass(frozen=True)
class Job:
    reference: str
    kind: str  # outbound | inbound | test
    agent: Agent
    dial: Optional[Dial]
    max_duration_seconds: int
    recording: Optional[Recording] = None

    @property
    def is_phone_call(self) -> bool:
        return self.kind in ("outbound", "inbound")


def _optional(data: Mapping[str, Any], key: str, kind: type) -> Any:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, kind):
        raise JobError(f"{key} has the wrong type")
    return value


def parse(document: Mapping[str, Any]) -> Job:
    if document.get("version") != SUPPORTED_VERSION:
        raise JobError(f"Unsupported job version {document.get('version')!r}")
    reference = document.get("reference")
    kind = document.get("kind")
    if not isinstance(reference, str) or not reference:
        raise JobError("The job has no reference")
    if kind not in ("outbound", "inbound", "test"):
        raise JobError(f"Unknown job kind {kind!r}")

    agent_doc = document.get("agent")
    if not isinstance(agent_doc, Mapping) or not str(agent_doc.get("prompt") or "").strip():
        raise JobError("The job has no agent prompt")

    voice_doc = agent_doc.get("voice")
    voice = None
    if isinstance(voice_doc, Mapping) and voice_doc.get("voice_id"):
        voice = Voice(
            voice_id=str(voice_doc["voice_id"]),
            model=_optional(voice_doc, "model", str),
            language=_optional(voice_doc, "language", str),
            stability=voice_doc.get("stability"),
            similarity_boost=voice_doc.get("similarity_boost"),
            style=voice_doc.get("style"),
            speaker_boost=voice_doc.get("speaker_boost"),
        )

    transfer_destinations = tuple(
        Destination(
            label=str(item["label"]),
            target=str(item["target"]),
            description=str(item.get("description") or ""),
            warm=bool(item.get("warm")),
            message=item.get("message"),
        )
        for item in agent_doc.get("transfer_destinations") or ()
        if isinstance(item, Mapping) and item.get("label") and item.get("target")
    )
    structured_outputs = tuple(
        StructuredOutput(
            key=str(item["key"]),
            label=str(item.get("label") or item["key"]),
            type=str(item.get("type") or "text"),
            options=tuple(str(option) for option in item.get("options") or ()),
            description=item.get("description"),
        )
        for item in agent_doc.get("structured_outputs") or ()
        if isinstance(item, Mapping) and item.get("key")
    )
    agent = Agent(
        prompt=str(agent_doc["prompt"]).strip(),
        first_message=(str(agent_doc.get("first_message") or "").strip() or None),
        context={str(k): str(v) for k, v in (agent_doc.get("context") or {}).items()},
        voice=voice,
        transfer_destinations=transfer_destinations,
        structured_outputs=structured_outputs,
        assistant_id=agent_doc.get("assistant_id"),
    )

    dial = None
    dial_doc = document.get("dial")
    if kind == "outbound":
        if not isinstance(dial_doc, Mapping):
            raise JobError("An outbound job has no dial plan")
        trunk_doc = dial_doc.get("trunk") or {}
        trunk = Trunk(
            kind=str(trunk_doc.get("kind") or ""),
            id=trunk_doc.get("id"),
            hostname=trunk_doc.get("hostname"),
            username=trunk_doc.get("username"),
            password=trunk_doc.get("password"),
        )
        if trunk.kind == "platform" and not trunk.id:
            raise JobError("The platform trunk has no id")
        if trunk.kind == "carrier" and not trunk.hostname:
            raise JobError("The carrier trunk has no host")
        if trunk.kind not in ("platform", "carrier"):
            raise JobError(f"Unknown trunk kind {trunk.kind!r}")
        dial = Dial(
            to=str(dial_doc["to"]),
            caller_id=str(dial_doc["from"]),
            trunk=trunk,
            ringing_timeout_seconds=int(dial_doc.get("ringing_timeout_seconds") or 30),
        )

    return Job(
        reference=reference,
        kind=kind,
        agent=agent,
        dial=dial,
        max_duration_seconds=int(document.get("max_duration_seconds") or 1800),
        recording=_recording(document.get("recording")),
    )


def _recording(data: Any) -> Optional[Recording]:
    if data is None:
        return None
    if not isinstance(data, Mapping):
        raise JobError("recording must be an object")
    disclosure = _optional(data, "disclosure", str)
    return Recording(disclosure=disclosure.strip() if disclosure and disclosure.strip() else None)
