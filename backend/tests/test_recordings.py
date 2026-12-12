"""Recordings on the platform's own voice engine.

What these tests hold:

* whether a call is recorded, and what the other party is told, is decided
  when the session opens and travels with the job, so the announcement and
  the recorder always agree;
* the recorder starts when the call is answered — once — and a recorder that
  will not start costs the recording, never the call;
* a recording is attached to the call only when the media server, with a
  valid signature, reports the file complete;
* playback goes through this API on a signed link, with the file's type
  fixed and a download offered, so the store is never exposed;
* retention deletes the file and keeps the call; a file the store refuses
  to delete is kept and retried.
"""
from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
import pytest
from botocore.stub import Stubber
from google.protobuf.json_format import MessageToJson
from livekit import api as lk
from pydantic import SecretStr

from app.api.v1 import calls as calls_api
from app.core.config import settings
from app.core.errors import ProviderError
from app.models import Call, RuntimeSession, TenantSettings
from app.providers import livekit_server
from app.services import recordings, runtime_sessions
from tests.test_runtime import _place, _report, _world, dispatched, engine_configured  # noqa: F401

BUCKET = "call-recordings"


@pytest.fixture(autouse=True)
def store_configured(engine_configured, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "recording_storage_endpoint", "https://store.example")
    monkeypatch.setattr(settings, "recording_storage_bucket", BUCKET)
    monkeypatch.setattr(settings, "recording_storage_region", "auto")
    monkeypatch.setattr(settings, "recording_storage_access_key", "store-key")
    monkeypatch.setattr(settings, "recording_storage_secret_key", SecretStr("store-secret"))
    recordings._store.cache_clear()
    yield
    recordings._store.cache_clear()


@pytest.fixture
def recorder(monkeypatch):
    """Records each recording the media server was asked to start."""
    started: list[tuple[str, str]] = []

    async def _start(*, reference, key):
        started.append((reference, key))
        return f"EG_{len(started)}"

    monkeypatch.setattr(livekit_server, "start_recording", _start)
    return started


def _engine_webhook(client, event: lk.WebhookEvent, *, secret=None):
    body = MessageToJson(event)
    digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    token = (
        lk.AccessToken("APIkey", secret or settings.livekit_api_secret.get_secret_value())
        .with_sha256(digest)
        .to_jwt()
    )
    return client.post(
        "/api/v1/webhooks/engine",
        content=body,
        headers={"Authorization": token, "Content-Type": "application/webhook+json"},
    )


def _headers(user) -> dict:
    from app.core.security import create_access_token

    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role="admin", email=user.email)
    return {"Authorization": f"Bearer {token}"}


def _finished(egress_id: str, status=lk.EgressStatus.EGRESS_COMPLETE) -> lk.WebhookEvent:
    return lk.WebhookEvent(event="egress_ended", egress_info=lk.EgressInfo(egress_id=egress_id, status=status))


async def _answered_call(api, recorder):
    tenant, owner, number, assistant, _trunk = _world(api.db)
    call = await _place(api.db, tenant, owner, number, assistant, first_name="Mia")
    reference = call.provider_call_id
    assert _report(api.client, reference, {"type": "answered", "at": datetime.now(timezone.utc).isoformat()}).status_code == 200
    return tenant, owner, call, reference


# ------------------------------------------------------------- policy
async def test_a_call_carries_the_standard_announcement_unless_the_organisation_words_its_own(api, dispatched):  # noqa: F811
    tenant, owner, number, assistant, _trunk = _world(api.db)
    call = await _place(api.db, tenant, owner, number, assistant)
    session = api.db.query(RuntimeSession).filter_by(reference=call.provider_call_id).one()
    assert session.config["recording"] == {"disclosure": recordings.DEFAULT_DISCLOSURE}

    api.db.add(TenantSettings(tenant_id=tenant.id, recording_disclosure=""))
    api.db.commit()
    assert recordings.plan(api.db, tenant.id) == {"disclosure": None}

    row = api.db.query(TenantSettings).filter_by(tenant_id=tenant.id).one()
    row.record_calls = False
    api.db.commit()
    assert recordings.plan(api.db, tenant.id) is None


def test_nothing_is_recorded_without_a_store(api, monkeypatch):
    tenant, *_ = _world(api.db)
    monkeypatch.setattr(settings, "recording_storage_bucket", "")
    assert recordings.plan(api.db, tenant.id) is None


def test_a_browser_test_is_never_recorded(api):
    tenant, owner, _number, assistant, _trunk = _world(api.db)
    session = runtime_sessions.open_test(api.db, assistant=assistant, user=owner)
    assert "recording" not in session.config


# ------------------------------------------------------------ capture
async def test_the_recorder_starts_once_when_the_call_is_answered(api, dispatched, recorder):  # noqa: F811
    tenant, _owner, call, reference = await _answered_call(api, recorder)
    # A repeated report starts nothing new.
    _report(api.client, reference, {"type": "answered", "at": datetime.now(timezone.utc).isoformat()})

    assert len(recorder) == 1
    assert recorder[0][0] == reference
    key = recorder[0][1]
    assert key.startswith(f"recordings/{tenant.id}/") and key.endswith(f"/{reference}.mp4")
    session = api.db.query(RuntimeSession).filter_by(reference=reference).one()
    api.db.refresh(session)
    assert session.egress_id == "EG_1" and session.recording_key == key
    # Not the call's until the file is complete.
    api.db.refresh(call)
    assert call.recording_key is None


async def test_a_recorder_that_will_not_start_costs_the_recording_not_the_call(api, dispatched, monkeypatch):  # noqa: F811
    async def _refuse(**_kwargs):
        raise ProviderError("no recorder", provider="Voice engine")

    monkeypatch.setattr(livekit_server, "start_recording", _refuse)
    tenant, owner, number, assistant, _trunk = _world(api.db)
    call = await _place(api.db, tenant, owner, number, assistant)
    response = _report(api.client, call.provider_call_id, {"type": "answered", "at": datetime.now(timezone.utc).isoformat()})
    assert response.status_code == 200
    api.db.refresh(call)
    assert call.answered_at is not None and call.recording_key is None


async def test_the_file_is_attached_only_when_the_signed_report_says_it_is_complete(api, dispatched, recorder):  # noqa: F811
    _tenant, _owner, call, reference = await _answered_call(api, recorder)
    key = recorder[0][1]

    assert _engine_webhook(api.client, _finished("EG_1"), secret="w" * 40).status_code == 401
    assert _engine_webhook(api.client, _finished("EG_1", lk.EgressStatus.EGRESS_FAILED)).status_code == 200
    api.db.refresh(call)
    assert call.recording_key is None

    assert _engine_webhook(api.client, _finished("EG_1")).status_code == 200
    api.db.refresh(call)
    assert call.recording_key == key
    # Unknown recorder jobs are acknowledged and ignored.
    assert _engine_webhook(api.client, _finished("EG_unknown")).status_code == 200


# ------------------------------------------------------------ playback
async def test_a_stored_recording_plays_through_this_api_and_can_be_downloaded(api, dispatched, recorder, monkeypatch):  # noqa: F811
    _tenant, owner, call, _reference = await _answered_call(api, recorder)
    _engine_webhook(api.client, _finished("EG_1"))
    api.db.refresh(call)

    detail = api.client.get(f"/api/v1/calls/{call.id}", headers=_headers(owner))
    assert detail.status_code == 200, detail.text
    link = detail.json()["recording_url"]
    assert link.startswith(f"/api/v1/calls/{call.id}/recording?") and "store.example" not in link

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, urlparse(str(request.url)).path, request.headers.get("range")))
        return httpx.Response(
            206, content=b"\x00\x00\x00\x18ftypM4A ", headers={"content-type": "application/octet-stream",
                                                              "content-range": "bytes 0-11/12"},
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        calls_api.httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)
    )
    played = api.client.get(link, headers={"Range": "bytes=0-"})
    assert played.status_code == 206
    assert played.headers["content-type"].startswith("audio/mp4")
    assert "content-disposition" not in played.headers
    assert seen == [("store.example", f"/{BUCKET}/{call.recording_key}", "bytes=0-")]

    downloaded = api.client.get(link + "&download=true")
    assert downloaded.headers["content-disposition"] == f'attachment; filename="call-{call.id}.m4a"'

    # The link is bound to the call it was issued for.
    other = link.replace(f"/calls/{call.id}/", f"/calls/{call.id + 1}/")
    assert api.client.get(other).status_code == 404


# ----------------------------------------------------------- retention
def _held_call(db, tenant, *, ended_days_ago: int, key: str) -> Call:
    from app.models import Provider
    from app.services import calls as call_service

    call = call_service.create_call(
        db, tenant_id=tenant.id, provider=Provider.PLATFORM, to_number="+61491570110", from_number=None
    )
    call.ended_at = datetime.now(timezone.utc) - timedelta(days=ended_days_ago)
    call.recording_key = key
    call.transcript = "Agent: Hello"
    db.commit()
    return call


def test_retention_deletes_old_files_keeps_the_call_and_retries_what_the_store_refused(api):
    tenant, *_ = _world(api.db)
    api.db.add(TenantSettings(tenant_id=tenant.id, recording_retention_days=30))
    api.db.commit()
    old = _held_call(api.db, tenant, ended_days_ago=40, key="recordings/a.mp4")
    stuck = _held_call(api.db, tenant, ended_days_ago=35, key="recordings/b.mp4")
    recent = _held_call(api.db, tenant, ended_days_ago=5, key="recordings/c.mp4")

    with Stubber(recordings._store()) as store:
        store.add_response(
            "delete_objects",
            {"Errors": [{"Key": "recordings/b.mp4", "Code": "InternalError", "Message": "try later"}]},
            {"Bucket": BUCKET, "Delete": {"Objects": [{"Key": "recordings/a.mp4"}, {"Key": "recordings/b.mp4"}], "Quiet": True}},
        )
        outcome = recordings.purge_expired(api.db)
        store.assert_no_pending_responses()

    assert outcome == recordings.PurgeOutcome(deleted=1, failed=1)
    for call in (old, stuck, recent):
        api.db.refresh(call)
    assert old.recording_key is None and old.transcript == "Agent: Hello"
    assert stuck.recording_key == "recordings/b.mp4"
    assert recent.recording_key == "recordings/c.mp4"


def test_an_organisation_without_a_retention_period_keeps_everything(api):
    tenant, *_ = _world(api.db)
    call = _held_call(api.db, tenant, ended_days_ago=4000, key="recordings/z.mp4")
    with Stubber(recordings._store()):
        assert recordings.purge_expired(api.db) == recordings.PurgeOutcome()
    api.db.refresh(call)
    assert call.recording_key == "recordings/z.mp4"


# ------------------------------------------------------------ settings
def test_recording_settings_round_trip(api):
    _tenant, owner, *_ = _world(api.db)
    headers = _headers(owner)
    current = api.client.get("/api/v1/settings", headers=headers).json()
    assert current["record_calls"] is True and current["recordings_available"] is True
    assert current["recording_disclosure"] == recordings.DEFAULT_DISCLOSURE

    saved = api.client.put(
        "/api/v1/settings",
        headers=headers,
        json={"record_calls": False, "recording_disclosure": "  This call\n is recorded. ", "recording_retention_days": 90},
    ).json()
    assert saved["record_calls"] is False
    assert saved["recording_disclosure"] == "This call is recorded."
    assert saved["recording_retention_days"] == 90

    restored = api.client.put(
        "/api/v1/settings", headers=headers, json={"recording_disclosure": None, "recording_retention_days": None}
    ).json()
    assert restored["recording_disclosure"] == recordings.DEFAULT_DISCLOSURE
    assert restored["recording_retention_days"] is None

    assert api.client.put("/api/v1/settings", headers=headers, json={"recording_retention_days": 0}).status_code == 422
