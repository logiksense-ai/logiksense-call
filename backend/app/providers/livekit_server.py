"""The media server the platform's own voice engine runs on.

LiveKit carries audio between callers, carriers (through LiveKit SIP) and our
agent workers. This module is the only place the API talks to it: starting a
session (a room with our agent dispatched into it), ending one, and minting
the short-lived token a browser uses to join a test.

Customers never see the name: errors are raised under :data:`ENGINE_LABEL`.
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Mapping, Optional

from livekit import api as lk

from app.core.config import settings
from app.core.errors import ProviderError, ProviderNotConfiguredError

logger = logging.getLogger(__name__)

#: What an operator reads when the engine itself is at fault.
ENGINE_LABEL = "Voice engine"

#: A room nobody ever joins is closed after this long, so a dispatch that no
#: worker picks up does not hold resources indefinitely.
EMPTY_ROOM_TIMEOUT_SECONDS = 60
#: Once the last participant leaves, the room closes this quickly.
DEPARTURE_TIMEOUT_SECONDS = 10
#: Caller, agent, and room for one person to be handed the call or listen in.
MAX_PARTICIPANTS = 4


def _require_configured() -> None:
    if not settings.platform_voice_configured:
        raise ProviderNotConfiguredError(
            "The built-in voice engine is not set up on this deployment.",
            provider=ENGINE_LABEL,
        )


def public_url() -> str:
    """The address a browser connects to.

    Defaults to the server address with a WebSocket scheme, which is right for
    a single host; set ``LIVEKIT_PUBLIC_URL`` when browsers reach the server
    by another name (a load balancer, TLS terminator, or tunnel).
    """
    explicit = (settings.livekit_public_url or "").strip()
    if explicit:
        return explicit
    base = settings.livekit_url.strip()
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):]
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):]
    return base


def _client() -> lk.LiveKitAPI:
    return lk.LiveKitAPI(
        settings.livekit_url,
        settings.livekit_api_key,
        settings.livekit_api_secret.get_secret_value(),
    )


def _storage() -> lk.S3Upload:
    """Where the recorder writes. Path-style, which R2 and every S3 API accept."""
    return lk.S3Upload(
        access_key=settings.recording_storage_access_key,
        secret=settings.recording_storage_secret_key.get_secret_value(),
        region=settings.recording_storage_region or "auto",
        endpoint=settings.recording_storage_recorder_endpoint or settings.recording_storage_endpoint,
        bucket=settings.recording_storage_bucket,
        force_path_style=True,
    )


async def start_recording(*, reference: str, key: str) -> str:
    """Record the session's room to the object store; returns the job id.

    Audio only (AAC in MP4, which every browser plays), two channels: the
    agent on one, everyone else on the other, so either side can be heard or
    transcribed on its own. The recorder stops by itself when the room closes.
    """
    _require_configured()
    request = lk.RoomCompositeEgressRequest(
        room_name=reference,
        audio_only=True,
        audio_mixing=lk.AudioMixing.DUAL_CHANNEL_AGENT,
        file_outputs=[
            lk.EncodedFileOutput(
                file_type=lk.EncodedFileType.MP4,
                filepath=key,
                s3=_storage(),
                # The recorder's own JSON beside each file: nothing reads it,
                # and retention would leave it behind.
                disable_manifest=True,
            )
        ],
    )
    try:
        async with _client() as client:
            info = await client.egress.start_room_composite_egress(request)
    except lk.ServerError as exc:
        logger.warning("recording_start_failed reference=%s code=%s", reference, exc.code)
        raise ProviderError(
            "The call could not be recorded.", provider=ENGINE_LABEL, upstream=str(exc)[:500]
        ) from exc
    except OSError as exc:
        logger.warning("recording_start_unreachable reference=%s", reference)
        raise ProviderError(
            "The call could not be recorded.", provider=ENGINE_LABEL, upstream=str(exc)[:500]
        ) from exc
    return info.egress_id


def parse_webhook(body: str, authorization: Optional[str]) -> lk.WebhookEvent:
    """A notification from the media server, once its signature checks out.

    The server signs each one with our API secret and a hash of the body.
    """
    _require_configured()
    receiver = lk.WebhookReceiver(
        lk.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
    )
    return receiver.receive(body, authorization or "")


def dispatch_metadata(reference: str) -> str:
    """What a worker is told about the session it has been given.

    Only the reference: the configuration itself — prompt, contact details,
    trunk credentials — is fetched over the authenticated runtime API, so it
    never sits in the media server and is not bounded by its metadata limits.
    """
    return json.dumps({"session": reference}, separators=(",", ":"))


async def start_session(*, reference: str) -> None:
    """Open the session's room with our agent dispatched into it.

    The room and the dispatch are created in one request, so there is no
    window in which a room exists with nobody coming to run it.
    """
    _require_configured()
    request = lk.CreateRoomRequest(
        name=reference,
        empty_timeout=EMPTY_ROOM_TIMEOUT_SECONDS,
        departure_timeout=DEPARTURE_TIMEOUT_SECONDS,
        max_participants=MAX_PARTICIPANTS,
        agents=[
            lk.RoomAgentDispatch(
                agent_name=settings.livekit_agent_name,
                metadata=dispatch_metadata(reference),
            )
        ],
    )
    try:
        async with _client() as client:
            await client.room.create_room(request)
    except lk.ServerError as exc:
        logger.warning("runtime_session_start_failed reference=%s code=%s", reference, exc.code)
        raise ProviderError(
            "The voice engine could not start the call.", provider=ENGINE_LABEL, upstream=str(exc)[:500]
        ) from exc
    except OSError as exc:
        logger.warning("runtime_session_start_unreachable reference=%s", reference)
        raise ProviderError(
            "The voice engine is unreachable.", provider=ENGINE_LABEL, upstream=str(exc)[:500]
        ) from exc


async def end_session(*, reference: str) -> bool:
    """Close the session's room, which hangs up every leg in it.

    Returns False when the engine could not be reached or refused; a room that
    no longer exists counts as ended.
    """
    _require_configured()
    try:
        async with _client() as client:
            await client.room.delete_room(lk.DeleteRoomRequest(room=reference))
        return True
    except lk.ServerError as exc:
        if exc.status == 404 or exc.code == "not_found":
            return True
        logger.warning("runtime_session_end_failed reference=%s code=%s", reference, exc.code)
        return False
    except OSError:
        logger.warning("runtime_session_end_unreachable reference=%s", reference)
        return False


def participant_token(
    *,
    reference: str,
    identity: str,
    name: str,
    ttl_seconds: int,
    attributes: Optional[Mapping[str, str]] = None,
) -> str:
    """A token that admits one person to one session's room, for a while.

    It carries the agent dispatch in its room configuration, so the room and
    our agent come into being only when the person actually connects: a test
    that is opened and abandoned costs nothing.
    """
    _require_configured()
    grants = lk.VideoGrants(
        room_join=True,
        room=reference,
        can_publish=True,
        can_subscribe=True,
        can_publish_data=True,
        can_publish_sources=["microphone"],
    )
    token = (
        lk.AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
        .with_identity(identity)
        .with_name(name)
        .with_grants(grants)
        .with_ttl(timedelta(seconds=ttl_seconds))
        .with_room_config(
            lk.RoomConfiguration(
                name=reference,
                empty_timeout=EMPTY_ROOM_TIMEOUT_SECONDS,
                departure_timeout=DEPARTURE_TIMEOUT_SECONDS,
                max_participants=MAX_PARTICIPANTS,
                agents=[
                    lk.RoomAgentDispatch(
                        agent_name=settings.livekit_agent_name,
                        metadata=dispatch_metadata(reference),
                    )
                ],
            )
        )
    )
    if attributes:
        token = token.with_attributes(dict(attributes))
    return token.to_jwt()
