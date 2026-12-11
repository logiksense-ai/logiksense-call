"""Paying for plans and credit.

The browser is never trusted with money: a checkout link changes nothing, and
only a notification signed with the endpoint's secret does — once per event,
however many times it is delivered.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import settings
from app.models import AccountStatus, BillingAccount, Plan, StripeEvent, Transaction, Wallet
from app.providers.stripe import StripeClient, _form

WEBHOOK = "/api/v1/webhooks/stripe"
SECRET = "whsec_test_fixture"


@pytest.fixture(autouse=True)
def stripe_keys(monkeypatch):
    monkeypatch.setattr(settings, "stripe_secret_key", SecretStr("sk_test_fixture"))
    monkeypatch.setattr(settings, "stripe_webhook_secret", SecretStr(SECRET))


@pytest.fixture
def stripe_api(monkeypatch):
    """The payment provider's API, at the boundary: records what was asked."""
    requests: list[tuple[str, dict, str | None]] = []

    async def _post(self, path, data, *, idempotency_key=None):
        requests.append((path, data, idempotency_key))
        if path == "/customers":
            return {"id": "cus_fixture"}
        if path == "/checkout/sessions":
            return {"id": "cs_fixture", "url": "https://checkout.stripe.com/c/pay/cs_fixture"}
        if path == "/billing_portal/sessions":
            return {"url": "https://billing.stripe.com/p/session/fixture"}
        raise AssertionError(f"unexpected call {path}")

    monkeypatch.setattr(StripeClient, "_post", _post)
    return requests


@pytest.fixture
def org(api):
    response = api.client.post(
        "/api/v1/auth/register",
        json={"email": "owner@pay.example", "password": "Thunder-Valley-42",
              "full_name": "Owner", "organisation_name": "Pay Co"},
    )
    assert response.status_code == 201, response.text
    session = response.json()
    api.headers = {"Authorization": f"Bearer {session['access_token']}"}
    api.tenant_id = session["user"]["tenant_id"]
    api.db.execute(select(Plan).where(Plan.code == "starter")).scalar_one().stripe_price_id = "price_starter"
    api.db.execute(select(Plan).where(Plan.code == "growth")).scalar_one().stripe_price_id = "price_growth"
    api.db.commit()
    return api


def _account(org) -> BillingAccount:
    org.db.expire_all()
    return org.db.execute(select(BillingAccount).where(BillingAccount.tenant_id == org.tenant_id)).scalar_one()


def _sign(payload: bytes, *, secret: str = SECRET, at: int | None = None) -> str:
    timestamp = at or int(time.time())
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def _deliver(org, event: dict, **sign):
    payload = json.dumps(event).encode()
    return org.client.post(
        WEBHOOK, content=payload,
        headers={"Stripe-Signature": _sign(payload, **sign), "Content-Type": "application/json"},
    )


def _event(kind: str, data: dict, event_id: str = "evt_1") -> dict:
    return {"id": event_id, "type": kind, "data": {"object": data}}


def _credit_paid(org, *, session_id="cs_1", amount_minor=5000, event_id="evt_credit", **extra):
    return _deliver(org, _event("checkout.session.completed", {
        "id": session_id, "object": "checkout.session", "customer": "cus_fixture",
        "payment_status": "paid", "amount_total": amount_minor, "currency": "aud",
        "metadata": {"tenant_id": str(org.tenant_id), "purpose": "credit"}, **extra,
    }, event_id))


def _subscription(org, *, status="active", price="price_starter", event="customer.subscription.updated",
                  event_id="evt_sub", subscription_id="sub_1"):
    now = int(time.time())
    return _deliver(org, _event(event, {
        "id": subscription_id, "object": "subscription", "customer": "cus_fixture", "status": status,
        "metadata": {"tenant_id": str(org.tenant_id)},
        "items": {"data": [{"price": {"id": price}, "current_period_start": now - 3600,
                            "current_period_end": now + 30 * 86400}]},
    }, event_id))


# ================================================================== signature
def test_an_unsigned_or_forged_notification_changes_nothing(org):
    event = _event("checkout.session.completed", {"id": "cs_x"})
    payload = json.dumps(event).encode()
    for header in (None, "t=1,v1=00", _sign(payload, secret="whsec_someone_else")):
        headers = {"Content-Type": "application/json"} | ({"Stripe-Signature": header} if header else {})
        assert org.client.post(WEBHOOK, content=payload, headers=headers).status_code == 401
    assert org.db.query(StripeEvent).count() == 0


def test_a_replayed_old_notification_is_refused(org):
    stale = int(time.time()) - 3600
    event = _event("invoice.paid", {"customer": "cus_fixture"})
    assert _deliver(org, event, at=stale).status_code == 401


def test_a_rolled_secret_is_accepted_alongside_the_old_one(org):
    payload = json.dumps(_event("invoice.paid", {"customer": "cus_none"})).encode()
    timestamp = int(time.time())
    good = hmac.new(SECRET.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    header = f"t={timestamp},v1={'0' * 64},v1={good}"
    response = org.client.post(WEBHOOK, content=payload, headers={"Stripe-Signature": header})
    assert response.status_code == 200


# ===================================================================== credit
def test_paid_credit_reaches_the_wallet_once_however_often_it_is_reported(org):
    for _ in range(3):
        assert _credit_paid(org).status_code == 200
    # A different event for the same payment is still the same payment.
    assert _credit_paid(org, event_id="evt_credit_again").status_code == 200

    org.db.expire_all()
    wallet = org.db.execute(select(Wallet).where(Wallet.tenant_id == org.tenant_id)).scalar_one()
    assert wallet.balance == Decimal("50.0000")
    entry = org.db.execute(select(Transaction).where(Transaction.wallet_id == wallet.id)).scalar_one()
    assert entry.reference == "checkout:cs_1"


def test_an_unsettled_payment_adds_nothing_until_it_clears(org):
    _credit_paid(org, payment_status="unpaid")
    org.db.expire_all()
    assert org.db.query(Transaction).count() == 0

    _deliver(org, _event("checkout.session.async_payment_succeeded", {
        "id": "cs_1", "customer": "cus_fixture", "payment_status": "paid", "amount_total": 5000,
        "currency": "aud", "metadata": {"tenant_id": str(org.tenant_id), "purpose": "credit"},
    }, "evt_cleared"))
    org.db.expire_all()
    assert org.db.query(Transaction).one().amount == Decimal("50.0000")


def test_credit_in_another_currency_is_not_added(org):
    _credit_paid(org, currency="usd")
    org.db.expire_all()
    assert org.db.query(Transaction).count() == 0


# ====================================================================== plans
def test_a_subscription_moves_the_organisation_onto_its_plan_and_period(org):
    _subscription(org)

    account = _account(org)
    assert account.plan.code == "starter"
    assert account.stripe_subscription_id == "sub_1"
    assert account.status is AccountStatus.ACTIVE
    assert account.period_end > datetime.now(timezone.utc) + timedelta(days=29)

    body = org.client.get("/api/v1/billing/account", headers=org.headers).json()
    assert body["plan"]["code"] == "starter"
    assert body["usage"]["included_minutes"] == 250


def test_an_unknown_price_changes_nothing(org):
    _subscription(org, price="price_someone_elses")
    assert _account(org).plan.code == "free"


def test_a_failed_renewal_starts_the_grace_period_and_paying_ends_it(org):
    _subscription(org)
    _deliver(org, _event("invoice.payment_failed", {"customer": "cus_fixture"}, "evt_failed"))

    account = _account(org)
    assert account.status is AccountStatus.PAST_DUE
    assert account.payment_failed_at is not None
    body = org.client.get("/api/v1/billing/account", headers=org.headers).json()
    assert body["paused_reason"] is None, "inside the grace period calling continues"
    assert body["grace_ends_at"] is not None

    _deliver(org, _event("invoice.paid", {"customer": "cus_fixture"}, "evt_paid"))
    account = _account(org)
    assert account.status is AccountStatus.ACTIVE and account.payment_failed_at is None


def test_a_cancelled_subscription_returns_the_organisation_to_the_default_plan(org):
    _subscription(org)
    _subscription(org, status="canceled", event="customer.subscription.deleted", event_id="evt_end")

    account = _account(org)
    assert account.plan.code == "free"
    assert account.stripe_subscription_id is None
    assert account.period_start is None


# =================================================================== checkout
def test_buying_a_plan_sends_the_admin_to_checkout_with_the_organisation_attached(org, stripe_api):
    response = org.client.post("/api/v1/billing/checkout/plan", headers=org.headers, json={"plan_code": "growth"})

    assert response.status_code == 200, response.text
    assert response.json()["url"].startswith("https://checkout.stripe.com/")
    (customer_path, customer, customer_key), (path, session, _) = stripe_api
    assert customer_path == "/customers" and customer_key == f"customer-tenant-{org.tenant_id}"
    assert path == "/checkout/sessions"
    assert session["mode"] == "subscription"
    assert session["line_items"][0]["price"] == "price_growth"
    assert session["metadata"] == {"tenant_id": org.tenant_id, "purpose": "plan"}
    assert _account(org).plan.code == "free", "nothing changes until the payment is confirmed"


def test_buying_credit_only_offers_the_configured_amounts(org, stripe_api):
    refused = org.client.post("/api/v1/billing/checkout/credit", headers=org.headers, json={"amount": 7})
    assert refused.status_code == 422

    amount = settings.topup_amounts[0]
    response = org.client.post("/api/v1/billing/checkout/credit", headers=org.headers, json={"amount": amount})
    assert response.status_code == 200, response.text
    session = stripe_api[-1][1]
    assert session["mode"] == "payment"
    assert session["line_items"][0]["price_data"]["unit_amount"] == amount * 100
    assert session["metadata"]["purpose"] == "credit"


def test_a_plan_not_sold_online_cannot_be_bought(org, stripe_api):
    response = org.client.post("/api/v1/billing/checkout/plan", headers=org.headers, json={"plan_code": "free"})
    assert response.status_code == 409
    assert stripe_api == []


def test_without_payment_keys_buying_is_unavailable_and_says_so(org, monkeypatch):
    monkeypatch.setattr(settings, "stripe_secret_key", SecretStr(""))
    body = org.client.get("/api/v1/billing/account", headers=org.headers).json()
    assert body["payments_available"] is False
    assert all(plan["purchasable"] is False for plan in body["plans"])

    response = org.client.post("/api/v1/billing/checkout/plan", headers=org.headers, json={"plan_code": "starter"})
    assert response.status_code == 503


def test_the_portal_needs_something_to_manage(org, stripe_api):
    assert org.client.post("/api/v1/billing/portal", headers=org.headers).status_code == 409
    _subscription(org)
    _account(org).stripe_customer_id = "cus_fixture"
    org.db.commit()

    response = org.client.post("/api/v1/billing/portal", headers=org.headers)
    assert response.status_code == 200
    assert response.json()["url"].startswith("https://billing.stripe.com/")


# ================================================================ the encoding
def test_nested_values_are_sent_in_the_bracketed_form_stripe_reads():
    assert _form({"line_items": [{"price": "p", "quantity": 1}], "metadata": {"a": 1}, "skip": None}) == [
        ("line_items[0][price]", "p"),
        ("line_items[0][quantity]", "1"),
        ("metadata[a]", "1"),
    ]
