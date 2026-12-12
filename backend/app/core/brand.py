"""What customers call the vendors behind the platform.

Customers see the product, never the third parties it runs on. Internally a
call, campaign or number records its :class:`Provider` (``vapi``,
``crazytel``…); everything that leaves the API — field values, error text,
labels — uses the names here instead. Renaming a tier is a change to this
file and its twin in ``src/lib/format.js``.

Inputs accept both spellings, so an integration written against the old
values keeps working; outputs only ever carry the public one.
"""
from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

from app.models.enums import Provider

#: The public value of each provider, as the API reads and writes it.
PUBLIC_VALUES: dict[Provider, str] = {
    Provider.PLATFORM: "native",
    Provider.VAPI: "studio",
    Provider.SIGNALWIRE: "express",
    Provider.TWILIO: "international",
    Provider.TELNYX: "wholesale",
    Provider.CRAZYTEL: "australian",
}
_BY_PUBLIC = {value: provider for provider, value in PUBLIC_VALUES.items()}

#: Shown wherever the provider runs the conversation.
_ENGINE_NAMES: dict[Provider, str] = {
    Provider.PLATFORM: "Native engine",
    Provider.VAPI: "Studio engine",
    Provider.SIGNALWIRE: "Express engine",
}
#: Shown wherever the provider carries the call or holds the number.
_NETWORK_NAMES: dict[Provider, str] = {
    Provider.SIGNALWIRE: "Express network",
    Provider.TWILIO: "International network",
    Provider.TELNYX: "Wholesale network",
    Provider.CRAZYTEL: "Australian network",
    Provider.PLATFORM: "Native network",
    Provider.VAPI: "Studio network",
}


def public_value(provider: Provider | str) -> str:
    return PUBLIC_VALUES[Provider(provider)]


def parse(value: Any) -> Provider:
    """A provider from its public value, or (for older clients) its internal one."""
    if isinstance(value, Provider):
        return value
    text = str(value).strip().lower()
    if text in _BY_PUBLIC:
        return _BY_PUBLIC[text]
    try:
        return Provider(text)
    except ValueError:
        raise ValueError(f"must be one of: {', '.join(PUBLIC_VALUES.values())}") from None


def engine_name(provider: Provider | str) -> str:
    """``"Studio engine"`` — the voice engine a campaign or assistant runs on."""
    provider = Provider(provider)
    return _ENGINE_NAMES.get(provider) or _NETWORK_NAMES[provider]


def network_name(provider: Provider | str) -> str:
    """``"Australian network"`` — where a number lives or a call is carried."""
    return _NETWORK_NAMES[Provider(provider)]


def name(provider: Provider | str) -> str:
    """The engine name for an engine, otherwise the network name."""
    provider = Provider(provider)
    return _ENGINE_NAMES.get(provider) or _NETWORK_NAMES[provider]


#: A provider as the API exposes it: public value out, either value in.
PublicProvider = Annotated[
    Provider,
    BeforeValidator(parse),
    PlainSerializer(public_value, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "enum": list(PUBLIC_VALUES.values())}),
]
