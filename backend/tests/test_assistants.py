"""Assistants: AI calling set up from the portal, never in Vapi's dashboard.

The client's requirement: a new assistant — system prompt, purpose, the
structured outputs it must collect — is created by them, without new
development each time and without opening the voice engine's own dashboard.

What these tests hold: an assistant is validated and stored; saving it builds
the complete Vapi assistant (and its structured output and transfer tool) and
saving again replaces it, so an edit made inside Vapi is detected and undone;
a Vapi failure never loses the assistant; one in use cannot be deleted; a
campaign, a single call and an inbound number all run the chosen assistant,
or the default; the contact's details — including columns kept from an
import — reach the system prompt; and what the agent collects comes back
from either engine, held to the structured output types, and is offered to
rules.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.core.config import settings
from app.models import (
    Assistant,
    Call,
    CallStatus,
    Campaign,
    CampaignStatus,
    Customer,
    NumberStatus,
    PhoneNumber,
    Provider,
    TenantSettings,
)
from app.providers.base import CallSnapshot
from app.services import assistants, automations, calls as call_service, contacts, dialer

SYSTEM_PROMPT = "You are calling {{first_name}} about invoice {{invoice_number}} for {{amount_owed}}. Be brief and polite."


# ---------------------------------------------------------------- helpers
def _register(client, email="owner@assistant.example", organisation="Assistant Co") -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Thunder-Valley-42", "full_name": "Owner", "organisation_name": organisation},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _assistant_body(**overrides) -> dict:
    body = {
        "name": "Payment reminder",
        "purpose": "Get a date the customer will pay the overdue invoice.",
        "system_prompt": SYSTEM_PROMPT,
        "first_message": "Hi {{first_name}}, it's Aussie Green Marks about your invoice.",
        "structured_outputs": [
            {"key": "promised_to_pay", "label": "Promised to pay", "type": "yes_no"},
            {"key": "pay_date", "label": "Date they will pay", "type": "date"},
            {"key": "amount", "label": "Amount they will pay", "type": "number"},
            {"key": "mood", "label": "Customer mood", "type": "choice", "options": ["Happy", "Upset"]},
        ],
    }
    body.update(overrides)
    return body


class StubVapi:
    """Vapi with only its transport replaced: records every write."""

    def __init__(self):
        self.assistants: dict[str, dict] = {}
        self.outputs: dict[str, dict] = {}
        self.tools: dict[str, dict] = {}
        self.deleted: list[str] = []
        self.updated_at = "2026-10-08T10:00:00.000Z"
        self.fail_with = None
        self._n = 0

    async def save_assistant(self, body, *, assistant_id=None):
        if self.fail_with:
            from app.core.errors import ProviderError

            raise ProviderError(self.fail_with, provider="Vapi")
        if assistant_id is None:
            self._n += 1
            assistant_id = f"asst-{self._n}"
        self.assistants[assistant_id] = dict(body)
        return {"id": assistant_id, "updatedAt": self.updated_at}

    async def save_structured_output(self, *, name, description, schema, output_id=None):
        output_id = output_id or f"so-{len(self.outputs) + 1}"
        self.outputs[output_id] = {"name": name, "description": description, "schema": schema}
        return output_id

    async def ensure_transfer_tool(self, transfer, *, tool_id=None):
        tool_id = tool_id or f"tool-{len(self.tools) + 1}"
        self.tools[tool_id] = {"destinations": [item.target for item in transfer.destinations]}
        return tool_id

    async def fetch_assistant(self, assistant_id):
        return {"id": assistant_id, "updatedAt": self.updated_at}

    async def delete_assistant(self, ident):
        self.deleted.append(ident)

    async def delete_structured_output(self, ident):
        self.deleted.append(ident)

    async def delete_tool(self, ident):
        self.deleted.append(ident)


@pytest.fixture
def vapi(monkeypatch):
    stub = StubVapi()
    monkeypatch.setattr(assistants, "get_voice_provider", lambda db, tenant_id, provider: stub)
    monkeypatch.setattr(settings, "public_base_url", "https://api.example.com")
    return stub


def _connect_vapi(client, auth):
    response = client.put("/api/v1/settings", headers=auth, json={"vapi_api_key": "vapi_test_key"})
    assert response.status_code == 200, response.text


# =============================================================== the editor
def test_an_assistant_is_created_from_the_portal_without_vapi(api):
    auth = _register(api.client)
    response = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "Payment reminder"
    assert [field["key"] for field in body["structured_outputs"]] == ["promised_to_pay", "pay_date", "amount", "mood"]
    assert body["engine_sync_status"] == "not_synced", "no Vapi key: it runs on SignalWire, nothing to sync"

    listed = api.client.get("/api/v1/assistants", headers=auth).json()
    assert [item["name"] for item in listed] == ["Payment reminder"]

    clash = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body())
    assert clash.status_code == 409


def test_structured_outputs_are_validated(api):
    auth = _register(api.client)
    bad = [
        [{"key": "Bad Key", "label": "x"}],
        [{"key": "summary", "label": "Summary"}],
        [{"key": "mood", "label": "Mood", "type": "choice", "options": ["Only one"]}],
        [{"key": "a", "label": "A"}, {"key": "a", "label": "Again"}],
    ]
    for fields in bad:
        response = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body(structured_outputs=fields))
        assert response.status_code == 422, fields


def test_variables_offer_built_ins_and_imported_columns(api):
    auth = _register(api.client)
    tenant_id = api.db.query(TenantSettings).first().tenant_id
    api.db.add(
        Customer(
            tenant_id=tenant_id, external_id="c1", first_name="Priya", last_name="Nair",
            phone_raw="0491570156", phone_e164="+61491570156", source="import", status="new",
            attributes={"invoice_number": "INV-204", "amount_owed": "$340"},
        )
    )
    api.db.commit()
    names = [item["name"] for item in api.client.get("/api/v1/assistants/variables", headers=auth).json()]
    assert names[:2] == ["first_name", "last_name"]
    assert {"invoice_number", "amount_owed"} <= set(names)


# ============================================================ Vapi mirror
def test_saving_builds_the_complete_vapi_assistant(api, vapi):
    auth = _register(api.client)
    _connect_vapi(api.client, auth)
    body = _assistant_body(
        transfer_settings={"destinations": [{"label": "Accounts", "target": "+61370101111", "description": "The customer disputes the invoice."}]}
    )
    created = api.client.post("/api/v1/assistants", headers=auth, json=body).json()
    assert created["engine_sync_status"] == "synced"

    assistant = vapi.assistants["asst-1"]
    system = assistant["model"]["messages"][0]["content"]
    assert system.startswith("Purpose of this call: Get a date")
    assert "{{invoice_number}}" in system, "placeholders are left for Vapi to fill per call"
    assert assistant["model"]["provider"] == settings.vapi_assistant_model_provider
    assert assistant["firstMessage"].startswith("Hi {{first_name}}")
    assert assistant["firstMessageMode"] == "assistant-speaks-first"
    assert assistant["model"]["toolIds"] == ["tool-1"]
    assert assistant["artifactPlan"]["structuredOutputIds"] == ["so-1"]
    assert assistant["server"]["url"] == "https://api.example.com/api/v1/webhooks/vapi/report"
    assert assistant["server"]["headers"]["x-vapi-secret"], "callbacks are authenticated"
    assert assistant["metadata"]["platform_assistant_id"] == created["id"]

    schema = vapi.outputs["so-1"]["schema"]
    assert schema["properties"]["promised_to_pay"]["type"] == "boolean"
    assert schema["properties"]["pay_date"] == {"type": "string", "format": "date", "description": "Date they will pay"}
    assert schema["properties"]["mood"]["enum"] == ["Happy", "Upset"]

    # Editing replaces the same assistant rather than creating another.
    edited = api.client.put(f"/api/v1/assistants/{created['id']}", headers=auth, json=_assistant_body(system_prompt=SYSTEM_PROMPT + " Never threaten.")).json()
    assert edited["engine_sync_status"] == "synced"
    assert list(vapi.assistants) == ["asst-1"]
    assert "Never threaten." in vapi.assistants["asst-1"]["model"]["messages"][0]["content"]
    # Transfers removed in the portal are removed from Vapi.
    assert "tool-1" in vapi.deleted and vapi.assistants["asst-1"]["model"]["toolIds"] == []


def test_an_edit_made_inside_vapi_is_detected_and_undone_by_sync(api, vapi):
    auth = _register(api.client)
    _connect_vapi(api.client, auth)
    created = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body()).json()

    vapi.updated_at = "2026-10-08T11:30:00.000Z"  # someone edited it in Vapi
    detail = api.client.get(f"/api/v1/assistants/{created['id']}", headers=auth).json()
    assert detail["engine_sync_status"] == "changed_in_engine"

    synced = api.client.post(f"/api/v1/assistants/{created['id']}/sync", headers=auth).json()
    assert synced["engine_sync_status"] == "synced"


def test_a_vapi_failure_keeps_the_assistant_and_says_why(api, vapi):
    auth = _register(api.client)
    _connect_vapi(api.client, auth)
    vapi.fail_with = "The Vapi API key was rejected. Check it under Settings."
    response = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body())
    assert response.status_code == 201
    body = response.json()
    assert body["engine_sync_status"] == "error"
    assert "rejected" in body["engine_sync_error"]

    vapi.fail_with = None
    retried = api.client.post(f"/api/v1/assistants/{body['id']}/sync", headers=auth).json()
    assert retried["engine_sync_status"] == "synced" and retried["engine_sync_error"] is None


def test_an_assistant_in_use_cannot_be_deleted_and_an_unused_one_leaves_vapi_clean(api, vapi):
    auth = _register(api.client)
    _connect_vapi(api.client, auth)
    used = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body()).json()
    api.client.put("/api/v1/settings", headers=auth, json={"default_assistant_id": used["id"]})

    refused = api.client.delete(f"/api/v1/assistants/{used['id']}", headers=auth)
    assert refused.status_code == 409
    assert "default assistant" in refused.json()["error"]["message"]

    spare = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body(name="Spare")).json()
    assert api.client.delete(f"/api/v1/assistants/{spare['id']}", headers=auth).status_code == 200
    assert {"asst-2", "so-2"} <= set(vapi.deleted)


# ========================================================= using an assistant
def _tenant_with_assistant(db, tenant_factory, *, vapi_assistant="asst-9") -> SimpleNamespace:
    tenant = tenant_factory()
    assistant = Assistant(
        tenant_id=tenant.id, name="Reminder", purpose="Collect a payment date.", system_prompt=SYSTEM_PROMPT,
        first_message="Hello {{first_name}}", structured_outputs=[{"key": "promised_to_pay", "label": "Promised", "type": "yes_no"}],
        vapi_assistant_id=vapi_assistant,
    )
    db.add(assistant)
    db.flush()
    db.add(TenantSettings(tenant_id=tenant.id, default_assistant_id=assistant.id, ai_agent_prompt="Legacy prompt"))
    customer = Customer(
        tenant_id=tenant.id, external_id="c1", first_name="Priya", last_name="Nair",
        phone_raw="0491570156", phone_e164="+61491570156", email="priya@example.com",
        source="import", status="new", attributes={"Invoice Number": "INV-204", "phone": "should not win"},
    )
    db.add(customer)
    db.flush()
    return SimpleNamespace(tenant=tenant, assistant=assistant, customer=customer)


def test_a_campaign_runs_its_assistant_or_the_default(db, tenant_factory):
    world = _tenant_with_assistant(db, tenant_factory)
    other = Assistant(tenant_id=world.tenant.id, name="Survey", system_prompt=SYSTEM_PROMPT, structured_outputs=[])
    db.add(other)
    db.flush()

    with_own = Campaign(tenant_id=world.tenant.id, name="A", provider=Provider.VAPI, assistant_id=other.id, status=CampaignStatus.DRAFT)
    without = Campaign(tenant_id=world.tenant.id, name="B", provider=Provider.VAPI, status=CampaignStatus.DRAFT)
    by_hand = Campaign(tenant_id=world.tenant.id, name="C", provider=Provider.SIGNALWIRE, agent_prompt="Old style prompt", status=CampaignStatus.DRAFT)
    db.add_all([with_own, without, by_hand])
    db.flush()

    assert dialer.resolve_agent(db, with_own).assistant_id == other.id
    default = dialer.resolve_agent(db, without)
    assert default.assistant_id == world.assistant.id
    assert default.agent_id == "asst-9"
    assert default.first_message == "Hello {{first_name}}"
    assert default.prompt.startswith("Purpose of this call: Collect a payment date.")
    assert default.structured_outputs == ({"key": "promised_to_pay", "label": "Promised", "type": "yes_no"},)
    # A campaign configured the old way keeps working exactly as it did.
    legacy = dialer.resolve_agent(db, by_hand)
    assert legacy.assistant_id is None and legacy.prompt == "Old style prompt"


def test_the_contact_reaches_the_system_prompt_including_imported_columns(db, tenant_factory):
    world = _tenant_with_assistant(db, tenant_factory)
    campaign = Campaign(tenant_id=world.tenant.id, name="March reminders", provider=Provider.VAPI, status=CampaignStatus.DRAFT)
    variables = assistants.call_variables(world.customer, campaign=campaign)
    assert variables["first_name"] == "Priya"
    assert variables["invoice_number"] == "INV-204", "an imported column, under its placeholder name"
    assert variables["phone"] == "+61491570156", "a built-in is never replaced by a column of the same name"
    assert variables["campaign_name"] == "March reminders"
    assert variables["contact_first_name"] == "Priya", "prompts written before assistants still work"


def test_a_vapi_campaign_will_not_start_on_an_assistant_not_yet_in_vapi(api):
    auth = _register(api.client)
    api.client.put("/api/v1/settings", headers=auth, json={"vapi_api_key": "vapi_test_key"})
    assistant = api.client.post("/api/v1/assistants", headers=auth, json=_assistant_body()).json()
    tenant_id = api.db.query(TenantSettings).first().tenant_id
    from tests.conftest import pay_from_credit

    pay_from_credit(api.db, tenant_id)               # a plan that includes campaigns
    campaign = Campaign(tenant_id=tenant_id, name="Run", provider=Provider.VAPI, assistant_id=assistant["id"], status=CampaignStatus.DRAFT, created_by_user_id=1)
    api.db.add(campaign)
    api.db.flush()
    customer = Customer(tenant_id=tenant_id, external_id="x", first_name="A", last_name="B", phone_raw="0491570156", phone_e164="+61491570156", source="import", status="new")
    api.db.add(customer)
    api.db.flush()
    from app.models import CampaignLead

    api.db.add(CampaignLead(campaign_id=campaign.id, customer_id=customer.id, tenant_id=tenant_id))
    api.db.commit()

    response = api.client.post(f"/api/v1/campaigns/{campaign.id}/start", headers=auth)
    assert response.status_code == 409
    assert "not on the Studio engine yet" in response.json()["error"]["message"]


# ================================================================ answers
def test_vapi_answers_land_on_the_call_held_to_the_field_types(db, tenant_factory):
    from app.providers.vapi import VapiProvider
    from app.providers.base import ProviderCredentials

    world = _tenant_with_assistant(db, tenant_factory)
    world.assistant.structured_outputs = _assistant_body()["structured_outputs"]
    call = Call(tenant_id=world.tenant.id, provider=Provider.VAPI, to_number="+61491570156", provider_call_id="v-1", status=CallStatus.IN_PROGRESS, assistant_id=world.assistant.id)
    db.add(call)
    db.flush()

    report = {
        "message": {
            "type": "end-of-call-report",
            "endedReason": "customer-ended-call",
            "call": {"id": "v-1", "status": "ended"},
            "artifact": {
                "structuredOutputs": {
                    "so-1": {"name": "Payment reminder", "result": {
                        "promised_to_pay": "yes", "pay_date": "2026-10-20T00:00:00Z", "amount": "$1,200",
                        "mood": "upset", "invented_key": "dropped",
                    }}
                }
            },
        }
    }
    snapshot = VapiProvider(ProviderCredentials(api_key="k")).parse_webhook(report)
    call_service.apply_snapshot(db, call=call, snapshot=snapshot)

    assert call.answers == {"promised_to_pay": True, "pay_date": "2026-10-20", "amount": 1200, "mood": "Upset"}


def test_signalwire_answers_come_from_the_post_prompt(db, tenant_factory, monkeypatch):
    from app.providers.registry import platform_credentials
    from app.providers.signalwire import SignalWireProvider

    world = _tenant_with_assistant(db, tenant_factory)
    call = Call(tenant_id=world.tenant.id, provider=Provider.SIGNALWIRE, to_number="+61491570156", provider_call_id="sw-1", status=CallStatus.IN_PROGRESS, assistant_id=world.assistant.id)
    db.add(call)
    db.flush()

    payload = {
        "action": "post_conversation", "call_id": "sw-1",
        "call_log": [{"role": "assistant", "content": "Hi"}, {"role": "user", "content": "I'll pay Friday"}],
        "post_prompt_data": {"raw": '```json\n{"summary": "Agreed to pay Friday.", "promised_to_pay": true}\n```'},
    }
    snapshot = SignalWireProvider(platform_credentials(Provider.SIGNALWIRE)).parse_webhook(payload)
    assert snapshot.summary == "Agreed to pay Friday."
    call_service.apply_snapshot(db, call=call, snapshot=snapshot)
    assert call.answers == {"promised_to_pay": True}


def test_a_call_without_an_assistant_ignores_stray_answers(db, tenant_factory):
    tenant = tenant_factory()
    call = Call(tenant_id=tenant.id, provider=Provider.VAPI, to_number="+61491570156", provider_call_id="v-2", status=CallStatus.IN_PROGRESS)
    db.add(call)
    db.flush()
    call_service.apply_snapshot(db, call=call, snapshot=CallSnapshot(provider_call_id="v-2", status=CallStatus.IN_PROGRESS, answers={"x": 1}))
    assert call.answers is None


def test_rules_can_test_the_answers_an_assistant_collects(db, tenant_factory):
    world = _tenant_with_assistant(db, tenant_factory)
    events = {item["event"]: item for item in automations.catalogue(db, world.tenant.id)}
    from app.models.enums import WebhookEvent

    fields = {field["path"]: field["type"] for field in events[WebhookEvent.CALL_COMPLETED]["fields"]}
    assert fields["answers.promised_to_pay"] == "boolean"
    assert "answers.promised_to_pay" not in {f["path"] for f in events[WebhookEvent.CONTACT_CREATED]["fields"]}


# ================================================================ engines
def test_signalwire_runs_the_assistant_inline():
    from app.providers.markup import swml_ai_agent

    document = swml_ai_agent(
        "Purpose of this call: x\n\nHi {{first_name}}",
        answer_first=False,
        first_message="Hello {{first_name}}",
        structured_outputs=[{"key": "promised_to_pay", "label": "Promised", "type": "yes_no"}],
        context={"first_name": "Priya"},
    )
    steps = document["sections"]["main"]
    assert steps[0] == {"set": {"first_name": "Priya"}}
    ai = steps[-1]["ai"]
    assert ai["prompt"]["text"].endswith("Hi ${vars.first_name}")
    assert ai["params"]["static_greeting"] == "Hello ${vars.first_name}"
    assert '"promised_to_pay": Promised, true or false.' in ai["post_prompt"]["text"]


def test_an_inbound_signalwire_call_runs_the_numbers_assistant_with_the_callers_details(api, monkeypatch):
    signing_key = "PSK_assistant_test"
    monkeypatch.setattr(settings, "signalwire_signing_key", SecretStr(signing_key))
    monkeypatch.setattr(settings, "public_base_url", "https://api.example.com")
    from app.models import Tenant, TenantStatus

    db = api.db
    tenant = Tenant(name="Inbound Assistant Co", slug="iac", status=TenantStatus.ACTIVE)
    db.add(tenant)
    db.flush()
    assistant = Assistant(tenant_id=tenant.id, name="Reception", system_prompt="Greet {{first_name}} warmly and take a message.", structured_outputs=[{"key": "reason", "label": "Reason for calling", "type": "text"}])
    db.add(assistant)
    db.flush()
    db.add(TenantSettings(tenant_id=tenant.id))
    db.add(PhoneNumber(tenant_id=tenant.id, provider=Provider.SIGNALWIRE, phone_number="+61355508350", country="AU", status=NumberStatus.ACTIVE, assistant_id=assistant.id))
    db.add(Customer(tenant_id=tenant.id, external_id="known", first_name="Priya", last_name="Nair", phone_raw="+61491570156", phone_e164="+61491570156", source="import", status="new"))
    db.commit()

    body = json.dumps({"call": {"call_id": "sw-in-9", "from": "+61491570156", "to": "+61355508350"}}).encode()
    signature = hmac.new(signing_key.encode(), body, hashlib.sha256).hexdigest()
    response = api.client.post(
        "/api/v1/webhooks/signalwire/inbound", content=body,
        headers={"x-signalwire-signature": f"sha256={signature}", "content-type": "application/json"},
    )
    assert response.status_code == 200, response.text
    steps = response.json()["sections"]["main"]
    assert steps[0]["set"]["first_name"] == "Priya"
    ai = steps[-1]["ai"]
    assert ai["prompt"]["text"] == "Greet ${vars.first_name} warmly and take a message."
    assert '"reason"' in ai["post_prompt"]["text"]

    db.expire_all()
    assert db.query(Call).filter(Call.provider_call_id == "sw-in-9").one().assistant_id == assistant.id


def test_a_bridged_number_answers_with_its_assistants_vapi_assistant(db, tenant_factory):
    from app.services.carriers import inbound_assistant_id

    world = _tenant_with_assistant(db, tenant_factory, vapi_assistant="asst-default")
    own = Assistant(tenant_id=world.tenant.id, name="Own", system_prompt=SYSTEM_PROMPT, structured_outputs=[], vapi_assistant_id="asst-own")
    db.add(own)
    db.flush()
    settings_row = db.query(TenantSettings).filter_by(tenant_id=world.tenant.id).one()
    number = PhoneNumber(tenant_id=world.tenant.id, provider=Provider.CRAZYTEL, phone_number="+61370109710", status=NumberStatus.ACTIVE)
    db.add(number)
    db.flush()

    assert inbound_assistant_id(db, number, settings_row) == "asst-default"
    number.assistant_id = own.id
    assert inbound_assistant_id(db, number, settings_row) == "asst-own"


# ================================================================= imports
def test_an_import_keeps_the_columns_it_does_not_recognise(db, tenant_factory):
    tenant = tenant_factory()
    rows = [{"First Name": "Priya", "Phone": "+61491570156", "Invoice Number": "INV-204", "Amount Owed": "$340", "Notes": " "}]
    mapping = contacts.map_columns(list(rows[0]))
    contacts.import_rows(db, tenant_id=tenant.id, rows=rows, mapping=mapping, default_region="AU")
    customer = db.query(Customer).filter_by(tenant_id=tenant.id).one()
    assert customer.attributes == {"invoice_number": "INV-204", "amount_owed": "$340"}

    rows[0]["Amount Owed"] = "$120"
    rows[0]["external_id"] = customer.external_id
    contacts.import_rows(db, tenant_id=tenant.id, rows=rows, mapping=contacts.map_columns(list(rows[0])), default_region="AU")
    db.refresh(customer)
    assert customer.attributes["amount_owed"] == "$120"
    assert customer.attributes["invoice_number"] == "INV-204"


# ============================================================= recordings
def test_a_vapi_report_keeps_the_combined_recording():
    from app.providers.base import ProviderCredentials
    from app.providers.vapi import VapiProvider

    report = {
        "message": {
            "type": "end-of-call-report",
            "call": {"id": "v-rec", "status": "ended"},
            "artifact": {
                "recording": {
                    "stereoUrl": "https://storage.vapi.ai/stereo.wav",
                    "mono": {"combinedUrl": "https://storage.vapi.ai/mono.wav"},
                }
            },
        }
    }
    snapshot = VapiProvider(ProviderCredentials(api_key="k")).parse_webhook(report)
    assert snapshot.recording_url == "https://storage.vapi.ai/mono.wav"


def _call_whose_recording_is_private(api, email):
    """A finished Vapi call whose audio lives in the provider's private bucket."""
    from app.models import User

    auth = _register(api.client, email=email, organisation="Recordings Co")
    saved = api.client.put("/api/v1/settings", headers=auth, json={"vapi_api_key": "vapi_test_key"})
    assert saved.status_code == 200, saved.text
    api.db.expire_all()
    user = api.db.query(User).filter(User.email == email).one()
    call = Call(
        tenant_id=user.tenant_id,
        provider=Provider.VAPI,
        to_number="+61491570156",
        provider_call_id="call-rec-1",
        status=CallStatus.COMPLETED,
        provider_payload={
            "id": "call-rec-1",
            "artifact": {
                "recording": {
                    "stereoUrl": "https://storage.vapi.ai/private/stereo.wav",
                    "mono": {"combinedUrl": "https://storage.vapi.ai/private/mono.wav"},
                }
            },
        },
    )
    api.db.add(call)
    api.db.commit()
    return auth, call


def test_a_vapi_recording_plays_without_exposing_the_private_url(api, monkeypatch):
    import httpx

    from app.providers import vapi as vapi_module

    auth, call = _call_whose_recording_is_private(api, "recordings@assistant.example")
    detail = api.client.get(f"/api/v1/calls/{call.id}", headers=auth)
    assert detail.status_code == 200, detail.text
    link = detail.json()["recording_url"]
    assert link.startswith(f"/api/v1/calls/{call.id}/recording?")
    assert "storage.vapi.ai" not in link
    assert "vapi_test_key" not in link

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers.get("authorization")))
        if request.url.path.endswith("/mono-recording"):
            return httpx.Response(
                302, headers={"location": "https://storage.vapi.ai/signed.wav?token=short"}
            )
        if request.url.host == "storage.vapi.ai":
            return httpx.Response(
                200,
                content=b"RIFFaudio",
                headers={"content-type": "audio/wav", "content-length": "9"},
            )
        return httpx.Response(404)

    real_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(**kwargs)

    monkeypatch.setattr(vapi_module.httpx, "AsyncClient", factory)
    played = api.client.get(link)
    assert played.status_code == 200, played.text
    assert played.content == b"RIFFaudio"
    assert played.headers["content-type"].startswith("audio/wav")
    assert seen == [("api.vapi.ai", "Bearer vapi_test_key"), ("storage.vapi.ai", None)]


def test_a_recording_redirect_onto_a_private_host_is_not_fetched(api, monkeypatch):
    import httpx

    from app.providers import vapi as vapi_module

    auth, call = _call_whose_recording_is_private(api, "recordings-private@assistant.example")
    link = api.client.get(f"/api/v1/calls/{call.id}", headers=auth).json()["recording_url"]
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        if request.url.path.endswith("/mono-recording"):
            return httpx.Response(302, headers={"location": "https://127.0.0.1/secret"})
        return httpx.Response(200, content=b"nope")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        vapi_module.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    played = api.client.get(link)
    assert played.status_code == 404
    assert played.content != b"nope"
    assert seen == ["api.vapi.ai"]
