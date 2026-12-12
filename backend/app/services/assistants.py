"""Assistants: the AI calling configurations the organisation sets up itself.

The client's requirement: once the system is built, a new assistant — a system
prompt, a purpose, the structured outputs it must collect — is set up from the
portal, with no development and no visit to the voice engine's dashboard.

An assistant is one definition used everywhere an AI agent speaks: campaigns,
single calls and inbound numbers. On Vapi it is mirrored as a Vapi assistant
(and a Vapi structured output for its answers) that the platform creates and
keeps in step on every save; on SignalWire it is sent inline with each call.
Either way the portal is the source of truth.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import brand
from app.core.errors import ConflictError, NotFoundError, ProviderError, ValidationError
from app.models.calling import Assistant, Campaign
from app.models.crm import Customer
from app.models.enums import Provider
from app.models.telephony import PhoneNumber
from app.models.tenancy import TenantSettings
from app.providers.base import AgentSpec
from app.providers.registry import configured_voice_providers, get_voice_provider, strictest_voice_engine
from app.schemas.models import AssistantIn, AssistantOut, AssistantVariableOut, StructuredOutputType
from app.services import transfers as transfer_service, voices as voice_service
from app.services.contacts import attribute_key

logger = logging.getLogger(__name__)

#: Variables every call has, whatever the contact data holds. Attribute names
#: from imported columns are offered alongside these.
BUILT_IN_VARIABLES: tuple[tuple[str, str], ...] = (
    ("first_name", "The contact's first name."),
    ("last_name", "The contact's last name."),
    ("full_name", "The contact's full name."),
    ("phone", "The number being called."),
    ("email", "The contact's email address."),
    ("campaign_name", "The campaign the call belongs to, when it has one."),
)

#: How many contacts are read to list the imported column names a prompt may
#: use. A help list, not an inventory, so a bounded sample is enough.
ATTRIBUTE_SAMPLE = 500

# ------------------------------------------------------------------ lookup
def get(db: Session, tenant_id: int, assistant_id: int) -> Assistant:
    assistant = db.get(Assistant, assistant_id)
    if assistant is None or assistant.tenant_id != tenant_id:
        raise NotFoundError("Assistant not found.")
    return assistant


def default_for(db: Session, tenant_id: int) -> Optional[Assistant]:
    row = db.execute(select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)).scalar_one_or_none()
    if row is None or row.default_assistant_id is None:
        return None
    return db.get(Assistant, row.default_assistant_id)


# -------------------------------------------------------------- validation
async def validate(db: Session, tenant_id: int, data: AssistantIn) -> dict[str, Any]:
    """The stored form of an assistant, checked against what will run it.

    An assistant can run on any engine the organisation has, so its voice and
    transfers are checked against the least capable of them, the same rule the
    organisation default follows.
    """
    engine = strictest_voice_engine(db, tenant_id)
    voice = None
    if data.voice_settings is not None:
        await voice_service.validate(db, tenant_id, provider=engine, choice=data.voice_settings)
        voice = data.voice_settings.model_dump(exclude_none=True)
    transfer = None
    if data.transfer_settings is not None:
        transfer = transfer_service.validate(provider=engine, choice=data.transfer_settings).model_dump(
            exclude_none=True
        )
    return {
        "name": data.name.strip(),
        "purpose": (data.purpose or "").strip() or None,
        "system_prompt": data.system_prompt.strip(),
        "first_message": (data.first_message or "").strip() or None,
        "voice_settings": voice,
        "transfer_settings": transfer,
        "structured_outputs": [field.model_dump(mode="json") for field in data.structured_outputs],
    }


def ensure_unique_name(db: Session, tenant_id: int, name: str, *, exclude_id: Optional[int] = None) -> None:
    query = select(Assistant.id).where(Assistant.tenant_id == tenant_id, Assistant.name == name)
    if exclude_id is not None:
        query = query.where(Assistant.id != exclude_id)
    if db.execute(query).first() is not None:
        raise ConflictError("An assistant with that name already exists.")


# --------------------------------------------------------------- the agent
def compose_prompt(assistant: Assistant) -> str:
    """What the agent is told: the purpose as its goal, then the system prompt."""
    if assistant.purpose:
        return f"Purpose of this call: {assistant.purpose}\n\n{assistant.system_prompt}"
    return assistant.system_prompt


def agent_for(db: Session, assistant: Assistant) -> AgentSpec:
    """The agent a call runs when it uses this assistant."""
    return AgentSpec(
        agent_id=assistant.vapi_assistant_id,
        prompt=compose_prompt(assistant),
        first_message=assistant.first_message,
        voice=voice_service._spec(assistant.voice_settings),
        transfer=transfer_service._spec(assistant.transfer_settings),
        structured_outputs=tuple(assistant.structured_outputs or ()),
        assistant_id=assistant.id,
    )


def resolve(
    db: Session,
    tenant_id: int,
    *,
    assistant_id: Optional[int] = None,
    fall_back_to_default: bool = True,
) -> Optional[Assistant]:
    """The assistant a call should run: the one chosen, else the default."""
    if assistant_id is not None:
        return get(db, tenant_id, assistant_id)
    return default_for(db, tenant_id) if fall_back_to_default else None


def require_ready(assistant: Assistant, engine: Provider) -> None:
    """Refuse to dial an assistant the engine cannot run yet, saying why."""
    if engine is Provider.VAPI and not assistant.vapi_assistant_id:
        raise ConflictError(
            f"'{assistant.name}' is not on the {brand.engine_name(engine)} yet"
            + (f": {assistant.vapi_sync_error}" if assistant.vapi_sync_error else ".")
            + " Open it under Assistants and press Update engine."
        )


# --------------------------------------------------------------- variables
def variable_name(raw: str) -> str:
    """An imported column name as a prompt placeholder: ``Due date`` → ``due_date``."""
    return attribute_key(raw)


def call_variables(customer: Optional[Customer], *, campaign: Optional[Campaign] = None) -> dict[str, str]:
    """Everything a prompt may say about the person being called.

    Imported columns come first so a built-in name always wins: a column that
    happens to be called "phone" cannot replace the number being dialled. The
    ``contact_*`` names are kept for prompts written before assistants existed.
    """
    values: dict[str, str] = {}
    if customer is not None:
        for key, value in (customer.attributes or {}).items():
            name = variable_name(str(key))
            if name and value is not None and str(value).strip():
                values[name] = str(value)[:500]
        values.update(
            {
                "first_name": customer.first_name or "",
                "last_name": customer.last_name or "",
                "full_name": customer.full_name or "",
                "phone": customer.phone_e164 or "",
                "email": customer.email or "",
                "contact_first_name": customer.first_name or "",
                "contact_last_name": customer.last_name or "",
            }
        )
    if campaign is not None:
        values["campaign_name"] = campaign.name
    return {key: value for key, value in values.items() if value != ""}


def available_variables(db: Session, tenant_id: int) -> list[AssistantVariableOut]:
    """The placeholders a prompt can use, for the editor's help list."""
    seen = {name for name, _ in BUILT_IN_VARIABLES}
    out = [AssistantVariableOut(name=name, description=text) for name, text in BUILT_IN_VARIABLES]
    rows = db.execute(
        select(Customer.attributes)
        .where(Customer.tenant_id == tenant_id, Customer.attributes.isnot(None))
        .order_by(Customer.id.desc())
        .limit(ATTRIBUTE_SAMPLE)
    ).scalars()
    columns: set[str] = set()
    for attributes in rows:
        if isinstance(attributes, Mapping):
            columns.update(variable_name(str(key)) for key in attributes)
    for name in sorted(columns - seen - {""}):
        out.append(AssistantVariableOut(name=name, description="From your imported contact data."))
    return out


# ----------------------------------------------------------------- answers
def answer_schema(fields: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The assistant's structured outputs as JSON Schema, for engines that take one."""
    properties: dict[str, Any] = {}
    for item in fields:
        kind = item.get("type")
        spec: dict[str, Any]
        if kind == StructuredOutputType.YES_NO.value:
            spec = {"type": "boolean"}
        elif kind == StructuredOutputType.NUMBER.value:
            spec = {"type": "number"}
        elif kind == StructuredOutputType.DATE.value:
            spec = {"type": "string", "format": "date"}
        elif kind == StructuredOutputType.CHOICE.value:
            spec = {"type": "string", "enum": list(item.get("options") or [])}
        else:
            spec = {"type": "string"}
        spec["description"] = " ".join(part for part in (item.get("label"), item.get("description")) if part)
        properties[item["key"]] = spec
    return {"type": "object", "properties": properties}


def normalise_answers(fields: Iterable[Mapping[str, Any]], raw: Optional[Mapping[str, Any]]) -> Optional[dict]:
    """What the engine captured, held to the assistant's own field types.

    Unknown keys are dropped and an answer of the wrong shape becomes null:
    rules, webhooks and reports read these values, and they must be able to
    trust that a yes/no is a boolean and a date is a date.
    """
    if not raw:
        return None
    answers: dict[str, Any] = {}
    for item in fields:
        key = item["key"]
        answers[key] = _coerce(item, raw.get(key))
    return answers if any(value is not None for value in answers.values()) else None


def _coerce(item: Mapping[str, Any], value: Any) -> Any:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    kind = item.get("type")
    try:
        if kind == StructuredOutputType.YES_NO.value:
            if isinstance(value, bool):
                return value
            text = str(value).strip().lower()
            return True if text in ("yes", "true", "y", "1") else False if text in ("no", "false", "n", "0") else None
        if kind == StructuredOutputType.NUMBER.value:
            number = float(str(value).replace(",", "").replace("$", "").strip())
            return int(number) if number.is_integer() else number
        if kind == StructuredOutputType.DATE.value:
            return date.fromisoformat(str(value).strip()[:10]).isoformat()
        if kind == StructuredOutputType.CHOICE.value:
            options = {option.lower(): option for option in item.get("options") or []}
            return options.get(str(value).strip().lower())
    except (TypeError, ValueError):
        return None
    return str(value).strip()[:2000]


# -------------------------------------------------------------------- Vapi
def vapi_connected(db: Session, tenant_id: int) -> bool:
    return Provider.VAPI in configured_voice_providers(db, tenant_id)


async def sync_to_vapi(db: Session, assistant: Assistant) -> bool:
    """Create or update the assistant's mirror in the organisation's Vapi.

    Never raises for a Vapi failure: the assistant is the organisation's work and
    is kept; the reason is stored for the screen, and Sync can be pressed again.
    Returns whether the Vapi assistant now matches the portal.
    """
    if not vapi_connected(db, assistant.tenant_id):
        return False
    from app.providers.vapi import assistant_payload
    from app.services.calls import callback_url
    from app.services.carriers import ensure_vapi_server_secret

    vapi = get_voice_provider(db, assistant.tenant_id, Provider.VAPI)
    try:
        transfer = transfer_service._spec(assistant.transfer_settings)
        if transfer is not None:
            assistant.vapi_transfer_tool_id = await vapi.ensure_transfer_tool(
                transfer, tool_id=assistant.vapi_transfer_tool_id
            )
        elif assistant.vapi_transfer_tool_id:
            await vapi.delete_tool(assistant.vapi_transfer_tool_id)
            assistant.vapi_transfer_tool_id = None

        if assistant.structured_outputs:
            assistant.vapi_structured_output_id = await vapi.save_structured_output(
                name=assistant.name,
                description=assistant.purpose or f"Answers captured by {assistant.name}.",
                schema=answer_schema(assistant.structured_outputs),
                output_id=assistant.vapi_structured_output_id,
            )
        elif assistant.vapi_structured_output_id:
            await vapi.delete_structured_output(assistant.vapi_structured_output_id)
            assistant.vapi_structured_output_id = None

        settings_row = db.execute(
            select(TenantSettings).where(TenantSettings.tenant_id == assistant.tenant_id)
        ).scalar_one()
        server_url = callback_url("/api/v1/webhooks/vapi/report")
        remote = await vapi.save_assistant(
            assistant_payload(
                name=assistant.name,
                system_prompt=compose_prompt(assistant),
                first_message=assistant.first_message,
                voice=voice_service._spec(assistant.voice_settings),
                tool_ids=[assistant.vapi_transfer_tool_id] if assistant.vapi_transfer_tool_id else [],
                structured_output_ids=[assistant.vapi_structured_output_id] if assistant.vapi_structured_output_id else [],
                server_url=server_url,
                server_secret=ensure_vapi_server_secret(db, settings_row) if server_url else None,
                metadata={"platform_assistant_id": assistant.id, "tenant_id": assistant.tenant_id},
            ),
            assistant_id=assistant.vapi_assistant_id,
        )
    except ProviderError as exc:
        assistant.vapi_sync_error = exc.message[:500]
        db.flush()
        logger.warning("assistant_vapi_sync_failed assistant_id=%s reason=%s", assistant.id, exc.message)
        return False

    assistant.vapi_assistant_id = str(remote.get("id") or assistant.vapi_assistant_id)
    assistant.vapi_synced_at = _vapi_time(remote.get("updatedAt")) or datetime.now(timezone.utc)
    assistant.vapi_sync_error = None
    db.flush()
    logger.info("assistant_vapi_synced assistant_id=%s assistant=%s", assistant.id, assistant.vapi_assistant_id)
    return True


async def vapi_status(db: Session, assistant: Assistant, *, check_drift: bool) -> str:
    """Where the Vapi mirror stands, as the screen reports it."""
    if assistant.vapi_sync_error:
        return "error"
    if not assistant.vapi_assistant_id or not vapi_connected(db, assistant.tenant_id):
        return "not_synced"
    if check_drift and assistant.vapi_synced_at:
        try:
            remote = await get_voice_provider(db, assistant.tenant_id, Provider.VAPI).fetch_assistant(
                assistant.vapi_assistant_id
            )
        except ProviderError:
            return "not_synced"
        updated = _vapi_time(remote.get("updatedAt"))
        if updated and (updated - assistant.vapi_synced_at).total_seconds() > 1:
            return "changed_in_engine"
    return "synced"


async def remove_from_vapi(db: Session, assistant: Assistant) -> None:
    """Delete the assistant's Vapi assistant, structured output and transfer tool."""
    if not vapi_connected(db, assistant.tenant_id):
        return
    vapi = get_voice_provider(db, assistant.tenant_id, Provider.VAPI)
    for remover, ident in (
        (vapi.delete_assistant, assistant.vapi_assistant_id),
        (vapi.delete_structured_output, assistant.vapi_structured_output_id),
        (vapi.delete_tool, assistant.vapi_transfer_tool_id),
    ):
        if ident:
            try:
                await remover(ident)
            except ProviderError as exc:
                logger.warning("assistant_vapi_remove_failed assistant_id=%s reason=%s", assistant.id, exc.message)


def _vapi_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


# ------------------------------------------------------------------- usage
def usage(db: Session, assistant: Assistant) -> tuple[int, int, bool]:
    """How many campaigns and numbers use it, and whether it is the default."""
    campaigns = db.execute(select(func.count(Campaign.id)).where(Campaign.assistant_id == assistant.id)).scalar_one()
    numbers = db.execute(
        select(func.count(PhoneNumber.id)).where(PhoneNumber.assistant_id == assistant.id)
    ).scalar_one()
    default = default_for(db, assistant.tenant_id)
    return campaigns, numbers, bool(default and default.id == assistant.id)


def ensure_unused(db: Session, assistant: Assistant) -> None:
    campaigns, numbers, is_default = usage(db, assistant)
    reasons = []
    if is_default:
        reasons.append("it is the default assistant")
    if campaigns:
        reasons.append(f"{campaigns} campaign{'s use' if campaigns != 1 else ' uses'} it")
    if numbers:
        reasons.append(f"{numbers} number{'s answer' if numbers != 1 else ' answers'} with it")
    if reasons:
        raise ConflictError(f"'{assistant.name}' cannot be deleted: " + "; ".join(reasons) + ".")


async def to_out(db: Session, assistant: Assistant, *, check_drift: bool = False) -> AssistantOut:
    campaigns, numbers, is_default = usage(db, assistant)
    out = AssistantOut.model_validate(assistant)
    out.engine_sync_status = await vapi_status(db, assistant, check_drift=check_drift)
    out.campaign_count, out.number_count, out.is_default = campaigns, numbers, is_default
    return out
