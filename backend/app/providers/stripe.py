"""Stripe: how self-serve organisations pay for plans and prepaid credit.

Payment details never touch this platform. A customer is sent to Stripe's own
hosted pages (Checkout to buy, the customer portal to change card, plan or
cancel), and what they bought reaches us only as a signed webhook. That is
also the only path by which money is credited: a browser returning from
Checkout proves nothing.

The HTTP API is called directly, as every other provider here is: a handful
of form-encoded requests does not justify a vendored SDK.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Any, Mapping, Optional

import httpx

from app.core.config import settings
from app.core.errors import AuthenticationError, ProviderError, ProviderNotConfiguredError, ValidationError

logger = logging.getLogger(__name__)

API_BASE = "https://api.stripe.com/v1"
#: Shown to customers instead of the provider's name.
_PROVIDER = "payments"
_UNAVAILABLE = "Payments are unavailable right now. Try again in a few minutes."
#: How old a signed webhook may be before it is treated as a replay.
SIGNATURE_TOLERANCE_SECONDS = 300


def _form(data: Mapping[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    """Stripe's bracketed form encoding: ``{"a": {"b": 1}}`` -> ``a[b]=1``."""
    pairs: list[tuple[str, str]] = []
    for key, value in data.items():
        name = f"{prefix}[{key}]" if prefix else str(key)
        if value is None:
            continue
        if isinstance(value, Mapping):
            pairs.extend(_form(value, name))
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                if isinstance(item, Mapping):
                    pairs.extend(_form(item, f"{name}[{index}]"))
                else:
                    pairs.append((f"{name}[{index}]", str(item)))
        elif isinstance(value, bool):
            pairs.append((name, "true" if value else "false"))
        else:
            pairs.append((name, str(value)))
    return pairs


class StripeClient:
    def __init__(self, secret_key: str, *, timeout: float = 20.0):
        if not secret_key:
            raise ProviderNotConfiguredError(_UNAVAILABLE, provider=_PROVIDER)
        self._key = secret_key
        self._timeout = timeout

    @classmethod
    def from_settings(cls) -> "StripeClient":
        if not settings.stripe_configured:
            raise ProviderNotConfiguredError(_UNAVAILABLE, provider=_PROVIDER)
        return cls(settings.stripe_secret_key.get_secret_value())

    async def _post(self, path: str, data: Mapping[str, Any], *, idempotency_key: Optional[str] = None) -> dict:
        headers = {"Authorization": f"Bearer {self._key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.post(f"{API_BASE}{path}", data=_form(data), headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("stripe_unreachable path=%s error=%s", path, type(exc).__name__)
            raise ProviderError(_UNAVAILABLE, provider=_PROVIDER) from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("error", {}).get("message", "")
            except ValueError:
                detail = response.text[:300]
            logger.warning("stripe_refused path=%s status=%s", path, response.status_code)
            raise ProviderError(_UNAVAILABLE, provider=_PROVIDER, upstream=detail[:300])
        return response.json()

    # ------------------------------------------------------------- customers
    async def create_customer(self, *, tenant_id: int, name: str, email: Optional[str]) -> str:
        customer = await self._post(
            "/customers",
            {"name": name[:255], "email": email, "metadata": {"tenant_id": tenant_id}},
            # One customer per organisation, however many times this races.
            idempotency_key=f"customer-tenant-{tenant_id}",
        )
        return customer["id"]

    # --------------------------------------------------------------- buying
    async def subscription_checkout(
        self, *, customer: str, price: str, tenant_id: int, success_url: str, cancel_url: str
    ) -> str:
        session = await self._post(
            "/checkout/sessions",
            {
                "mode": "subscription",
                "customer": customer,
                "client_reference_id": tenant_id,
                "line_items": [{"price": price, "quantity": 1}],
                "subscription_data": {"metadata": {"tenant_id": tenant_id}},
                "metadata": {"tenant_id": tenant_id, "purpose": "plan"},
                "success_url": success_url,
                "cancel_url": cancel_url,
            },
        )
        return session["url"]

    async def credit_checkout(
        self,
        *,
        customer: str,
        amount_minor: int,
        currency: str,
        description: str,
        tenant_id: int,
        user_id: int,
        success_url: str,
        cancel_url: str,
    ) -> str:
        session = await self._post(
            "/checkout/sessions",
            {
                "mode": "payment",
                "customer": customer,
                "client_reference_id": tenant_id,
                "line_items": [
                    {
                        "quantity": 1,
                        "price_data": {
                            "currency": currency.lower(),
                            "unit_amount": amount_minor,
                            "product_data": {"name": description},
                        },
                    }
                ],
                "invoice_creation": {"enabled": True},
                "metadata": {"tenant_id": tenant_id, "user_id": user_id, "purpose": "credit"},
                "success_url": success_url,
                "cancel_url": cancel_url,
            },
        )
        return session["url"]

    async def portal(self, *, customer: str, return_url: str) -> str:
        session = await self._post("/billing_portal/sessions", {"customer": customer, "return_url": return_url})
        return session["url"]

    # -------------------------------------------------------------- catalogue
    async def create_monthly_price(
        self, *, plan_code: str, name: str, description: Optional[str], amount_minor: int, currency: str
    ) -> str:
        """A product and its recurring monthly price, for a plan sold here."""
        product = await self._post(
            "/products",
            {"name": name, "description": description, "metadata": {"plan_code": plan_code}},
            idempotency_key=f"product-{plan_code}-{amount_minor}-{currency}",
        )
        price = await self._post(
            "/prices",
            {
                "product": product["id"],
                "currency": currency.lower(),
                "unit_amount": amount_minor,
                "recurring": {"interval": "month"},
                # Australian prices are quoted with GST included.
                "tax_behavior": "inclusive",
                "metadata": {"plan_code": plan_code},
            },
            idempotency_key=f"price-{plan_code}-{amount_minor}-{currency}",
        )
        return price["id"]


# ---------------------------------------------------------------- webhooks
def verify_webhook(payload: bytes, signature_header: Optional[str], *, now: Optional[float] = None) -> dict:
    """The event, if Stripe signed it with our endpoint's secret recently.

    The header is ``t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<payload>">``,
    possibly with several ``v1`` entries while a secret is being rolled.
    """
    secret = settings.stripe_webhook_secret.get_secret_value()
    if not secret:
        raise ProviderNotConfiguredError(_UNAVAILABLE, provider=_PROVIDER)
    parts: dict[str, list[str]] = {}
    for item in (signature_header or "").split(","):
        key, _, value = item.strip().partition("=")
        if key and value:
            parts.setdefault(key, []).append(value)
    try:
        timestamp = int(parts.get("t", [""])[0])
    except ValueError:
        raise AuthenticationError("Invalid signature.")
    if abs((now or time.time()) - timestamp) > SIGNATURE_TOLERANCE_SECONDS:
        raise AuthenticationError("Invalid signature.")
    expected = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, candidate) for candidate in parts.get("v1", [])):
        raise AuthenticationError("Invalid signature.")
    try:
        return json.loads(payload)
    except ValueError:
        raise ValidationError("The payment notification could not be read.")

