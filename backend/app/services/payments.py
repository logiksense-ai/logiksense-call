"""Buying plans and credit, and what the payment provider tells us afterwards.

Nothing here trusts the browser. Sending someone to checkout changes nothing;
only a signed event does, and each event is applied exactly once.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.billing import BillingAccount, Plan, StripeEvent
from app.models.enums import AccountStatus, BillingMode
from app.models.tenancy import Tenant, User
from app.providers.stripe import StripeClient
from app.services import billing

logger = logging.getLogger(__name__)

#: The provider's subscription states, in ours. Absent: nothing to change yet
#: (``incomplete`` is a first payment still in progress).
_STATUSES = {
    "active": AccountStatus.ACTIVE,
    "trialing": AccountStatus.ACTIVE,
    "past_due": AccountStatus.PAST_DUE,
    "unpaid": AccountStatus.UNPAID,
}
#: States after which the subscription is over for good.
_ENDED = {"canceled", "incomplete_expired"}


def _return_url(outcome: str) -> str:
    return f"{settings.frontend_base_url}/billing?checkout={outcome}"


def _self_serve(account: BillingAccount) -> None:
    if account.mode is not BillingMode.SELF_SERVE:
        raise ConflictError("This organisation is invoiced directly. Contact us to change how you pay.")


async def _customer(db: Session, account: BillingAccount, *, user: User, client: StripeClient) -> str:
    if account.stripe_customer_id:
        return account.stripe_customer_id
    tenant = db.get(Tenant, account.tenant_id)
    account.stripe_customer_id = await client.create_customer(
        tenant_id=account.tenant_id, name=tenant.name if tenant else user.email, email=user.email
    )
    db.commit()
    return account.stripe_customer_id


# ------------------------------------------------------------------ buying
async def plan_checkout(db: Session, *, user: User, plan_code: str) -> str:
    """Where to send someone to subscribe to a plan."""
    account = billing.get_account(db, tenant_id=user.tenant_id)
    _self_serve(account)
    plan = db.execute(select(Plan).where(Plan.code == plan_code, Plan.is_public.is_(True))).scalar_one_or_none()
    if plan is None:
        raise NotFoundError("That plan isn't available.")
    if not plan.stripe_price_id:
        raise ConflictError(f"The {plan.name} plan can't be bought online. Contact us to arrange it.")
    if account.stripe_subscription_id:
        # Changes to an existing subscription happen in the portal, which
        # prorates them; a second checkout would bill twice.
        raise ConflictError("Change or cancel your plan from Manage billing.")
    client = StripeClient.from_settings()
    customer = await _customer(db, account, user=user, client=client)
    return await client.subscription_checkout(
        customer=customer,
        price=plan.stripe_price_id,
        tenant_id=account.tenant_id,
        success_url=_return_url("plan"),
        cancel_url=_return_url("cancelled"),
    )


async def credit_checkout(db: Session, *, user: User, amount: int) -> str:
    """Where to send someone to buy prepaid credit."""
    account = billing.get_account(db, tenant_id=user.tenant_id)
    _self_serve(account)
    if amount not in settings.topup_amounts:
        raise ValidationError("Choose one of the credit amounts offered.")
    wallet = billing.get_wallet(db, tenant_id=account.tenant_id)
    client = StripeClient.from_settings()
    customer = await _customer(db, account, user=user, client=client)
    return await client.credit_checkout(
        customer=customer,
        amount_minor=amount * 100,
        currency=wallet.currency,
        description=f"Calling credit ({wallet.currency} {amount})",
        tenant_id=account.tenant_id,
        user_id=user.id,
        success_url=_return_url("credit"),
        cancel_url=_return_url("cancelled"),
    )


async def portal(db: Session, *, user: User) -> str:
    """Where to change card, plan or cancel, and see invoices."""
    account = billing.get_account(db, tenant_id=user.tenant_id)
    _self_serve(account)
    if not account.stripe_customer_id:
        raise ConflictError("There's nothing to manage yet. Choose a plan or add credit first.")
    client = StripeClient.from_settings()
    return await client.portal(customer=account.stripe_customer_id, return_url=_return_url("portal"))


# ----------------------------------------------------------------- events
def apply_event(db: Session, event: Mapping[str, Any]) -> bool:
    """Apply one verified event. Returns False when it was already applied."""
    event_id, kind = str(event.get("id", "")), str(event.get("type", ""))
    if not event_id:
        raise ValidationError("The payment notification has no id.")
    try:
        with db.begin_nested():
            db.add(StripeEvent(id=event_id, type=kind[:64]))
            db.flush()
    except IntegrityError:
        return False

    data = (event.get("data") or {}).get("object") or {}
    handler = _HANDLERS.get(kind)
    if handler is not None:
        handler(db, data)
    db.commit()
    return True


def _account_for(db: Session, data: Mapping[str, Any]) -> Optional[BillingAccount]:
    customer = data.get("customer")
    if isinstance(customer, Mapping):
        customer = customer.get("id")
    if customer:
        account = db.execute(
            select(BillingAccount).where(BillingAccount.stripe_customer_id == customer)
        ).scalar_one_or_none()
        if account is not None:
            return account
    tenant_id = (data.get("metadata") or {}).get("tenant_id") or data.get("client_reference_id")
    if tenant_id and str(tenant_id).isdigit():
        account = db.execute(
            select(BillingAccount).where(BillingAccount.tenant_id == int(tenant_id))
        ).scalar_one_or_none()
        if account is not None and customer and not account.stripe_customer_id:
            account.stripe_customer_id = customer
        return account
    return None


def _checkout_completed(db: Session, session: Mapping[str, Any]) -> None:
    account = _account_for(db, session)
    if account is None:
        logger.warning("stripe_checkout_unmatched session=%s", session.get("id"))
        return
    purpose = (session.get("metadata") or {}).get("purpose")
    if purpose == "credit":
        _credit_from(db, account, session)
    elif purpose == "plan" and session.get("subscription"):
        account.stripe_subscription_id = str(session["subscription"])


def _credit_from(db: Session, account: BillingAccount, session: Mapping[str, Any]) -> None:
    # Bank debits settle later; they arrive again as async_payment_succeeded.
    if session.get("payment_status") != "paid":
        return
    wallet = billing.get_wallet(db, tenant_id=account.tenant_id)
    currency = str(session.get("currency") or "").upper()
    if currency != wallet.currency:
        logger.error("stripe_credit_currency_mismatch session=%s currency=%s", session.get("id"), currency)
        return
    amount = Decimal(int(session.get("amount_total") or 0)) / 100
    user_id = (session.get("metadata") or {}).get("user_id")
    billing.add_credit(
        db,
        tenant_id=account.tenant_id,
        amount=amount,
        reference=f"checkout:{session['id']}",
        description="Credit added",
        user_id=int(user_id) if user_id and str(user_id).isdigit() and db.get(User, int(user_id)) else None,
    )
    logger.info("credit_added tenant_id=%s amount=%s", account.tenant_id, amount)


def _async_payment_succeeded(db: Session, session: Mapping[str, Any]) -> None:
    account = _account_for(db, session)
    if account is not None and (session.get("metadata") or {}).get("purpose") == "credit":
        _credit_from(db, account, session)


def _timestamp(value: Any) -> Optional[datetime]:
    return datetime.fromtimestamp(int(value), tz=timezone.utc) if value else None


def _subscription_changed(db: Session, subscription: Mapping[str, Any]) -> None:
    account = _account_for(db, subscription)
    if account is None:
        logger.warning("stripe_subscription_unmatched subscription=%s", subscription.get("id"))
        return
    state = str(subscription.get("status") or "")
    if state in _ENDED:
        _subscription_ended(db, subscription)
        return
    if state not in _STATUSES:
        return

    items = ((subscription.get("items") or {}).get("data")) or []
    item = items[0] if items else {}
    price = ((item.get("price") or {}).get("id")) if item else None
    plan = db.execute(select(Plan).where(Plan.stripe_price_id == price)).scalar_one_or_none() if price else None
    if plan is None:
        logger.error("stripe_price_unknown subscription=%s price=%s", subscription.get("id"), price)
        return

    account.plan_id = plan.id
    account.stripe_subscription_id = str(subscription["id"])
    # The period moved onto the item in newer API versions.
    account.period_start = _timestamp(item.get("current_period_start") or subscription.get("current_period_start"))
    account.period_end = _timestamp(item.get("current_period_end") or subscription.get("current_period_end"))
    status = _STATUSES[state]
    if status is AccountStatus.ACTIVE:
        account.payment_failed_at = None
    elif account.payment_failed_at is None:
        account.payment_failed_at = datetime.now(timezone.utc)
    account.status = status


def _subscription_ended(db: Session, subscription: Mapping[str, Any]) -> None:
    account = _account_for(db, subscription)
    if account is None or account.stripe_subscription_id not in (None, subscription.get("id")):
        return
    account.plan_id = billing.default_plan(db).id
    account.stripe_subscription_id = None
    account.period_start = account.period_end = None
    account.status = AccountStatus.ACTIVE
    account.payment_failed_at = None
    logger.info("subscription_ended tenant_id=%s", account.tenant_id)


def _invoice_failed(db: Session, invoice: Mapping[str, Any]) -> None:
    account = _account_for(db, invoice)
    if account is None or not account.stripe_subscription_id:
        return
    if account.status is AccountStatus.ACTIVE:
        account.status = AccountStatus.PAST_DUE
    if account.payment_failed_at is None:
        account.payment_failed_at = datetime.now(timezone.utc)


def _invoice_paid(db: Session, invoice: Mapping[str, Any]) -> None:
    account = _account_for(db, invoice)
    if account is None or not account.stripe_subscription_id:
        return
    account.status = AccountStatus.ACTIVE
    account.payment_failed_at = None


_HANDLERS = {
    "checkout.session.completed": _checkout_completed,
    "checkout.session.async_payment_succeeded": _async_payment_succeeded,
    "customer.subscription.created": _subscription_changed,
    "customer.subscription.updated": _subscription_changed,
    "customer.subscription.deleted": _subscription_ended,
    "invoice.payment_failed": _invoice_failed,
    "invoice.paid": _invoice_paid,
}
