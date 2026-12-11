"""What calls cost, and what an organisation has to pay with.

Money belongs to the organisation: one billing account and one prepaid wallet
per tenant, whoever started the call.

**Managed** accounts are invoiced outside the platform. Their calls are never
refused for money; each one is priced for the invoice when it ends.

**Self-serve** accounts are on a plan. A call is checked before it is placed:

1. Calling is paused while a renewal is unpaid past the grace period.
2. Minutes the plan includes this period are used first, at no extra charge.
3. Past them, a plan with an overage rate draws on prepaid credit: a few
   minutes are held when the call starts and the real length settled when
   it ends. A plan without one stops at its included minutes.

Ledger rules carried over from the wallet this replaces (SCL-03 in the
audit): every balance change is a compare-and-set ``UPDATE`` guarded by the
row's ``version``, so concurrent calls cannot drive it negative; a call is
billed once, keyed on ``call:<id>``, however many times its end is reported;
and a call that never connected costs nothing.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from dateutil.relativedelta import relativedelta
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import ConflictError, PaymentRequiredError
from app.models.billing import BillingAccount, Plan, Transaction, Wallet
from app.models.calling import Call
from app.models.enums import (
    AccountStatus,
    BillingMode,
    CallOutcome,
    TransactionStatus,
    TransactionType,
    WebhookEvent,
)
from app.models.tenancy import TenantSettings
from app.services import events

logger = logging.getLogger(__name__)

CENTS = Decimal("0.0001")
MAX_CAS_ATTEMPTS = 5


def _q(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(CENTS, rounding=ROUND_HALF_UP)


def call_reference(call_id: int) -> str:
    """The idempotency key for a call's ledger entry.

    A provider that delivers its end-of-call webhook three times — which they
    do — cannot bill the call three times.
    """
    return f"call:{call_id}"


# ------------------------------------------------------------------ plans
def default_plan(db: Session) -> Plan:
    plan = db.execute(select(Plan).where(Plan.is_default.is_(True)).order_by(Plan.id)).scalars().first()
    if plan is None:
        raise ConflictError("No default plan is configured.")
    return plan


def public_plans(db: Session) -> list[Plan]:
    return list(
        db.execute(select(Plan).where(Plan.is_public.is_(True)).order_by(Plan.sort_order, Plan.id)).scalars()
    )


# ---------------------------------------------------------------- accounts
def open_account(db: Session, *, tenant_id: int) -> BillingAccount:
    """A new organisation starts self-serve on the default plan."""
    account = BillingAccount(
        tenant_id=tenant_id, mode=BillingMode.SELF_SERVE, plan_id=default_plan(db).id
    )
    db.add(account)
    db.flush()
    return account


def get_account(db: Session, *, tenant_id: int) -> BillingAccount:
    account = db.execute(
        select(BillingAccount).where(BillingAccount.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if account is not None:
        return account
    try:
        with db.begin_nested():
            return open_account(db, tenant_id=tenant_id)
    except IntegrityError:
        # Opened by a concurrent request.
        return db.execute(select(BillingAccount).where(BillingAccount.tenant_id == tenant_id)).scalar_one()


def current_period(account: BillingAccount, *, at: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """The period whose minutes ``at`` counts against.

    A paid plan's period is the subscription's. Otherwise periods are calendar
    months counted from when the account opened, so a free allowance renews on
    the same day each month.
    """
    moment = at or datetime.now(timezone.utc)
    if account.period_start and account.period_end and account.period_start <= moment < account.period_end:
        return account.period_start, account.period_end
    anchor = account.created_at or moment
    months = (moment.year - anchor.year) * 12 + (moment.month - anchor.month)
    start = anchor + relativedelta(months=months)
    if start > moment:
        start = anchor + relativedelta(months=months - 1)
    return start, start + relativedelta(months=1)


def included_minutes(account: BillingAccount) -> int:
    if account.included_minutes_override is not None:
        return max(account.included_minutes_override, 0)
    return account.plan.included_minutes if account.plan else 0


def minutes_used(
    db: Session, *, tenant_id: int, start: datetime, end: datetime, excluding_call_id: Optional[int] = None
) -> int:
    query = select(func.coalesce(func.sum(Call.billable_minutes), 0)).where(
        Call.tenant_id == tenant_id,
        Call.billable_minutes.is_not(None),
        Call.ended_at >= start,
        Call.ended_at < end,
    )
    if excluding_call_id is not None:
        query = query.where(Call.id != excluding_call_id)
    return int(db.execute(query).scalar_one())


def paused_reason(account: BillingAccount, *, now: Optional[datetime] = None) -> Optional[str]:
    """Why this organisation cannot call at all right now, if it cannot."""
    if account.mode is not BillingMode.SELF_SERVE:
        return None
    moment = now or datetime.now(timezone.utc)
    if account.status is AccountStatus.UNPAID:
        return "Calling is paused because the last invoice wasn't paid. Pay it in Billing to resume."
    if account.status is AccountStatus.PAST_DUE and account.payment_failed_at is not None:
        if moment >= account.payment_failed_at + timedelta(days=settings.billing_grace_days):
            return "Calling is paused because the last payment didn't go through. Update the card in Billing to resume."
    return None


def max_call_seconds(db: Session, *, tenant_id: int) -> Optional[int]:
    """The longest call this organisation's plan allows, if it sets one."""
    account = get_account(db, tenant_id=tenant_id)
    if account.mode is BillingMode.SELF_SERVE and account.plan is not None:
        return account.plan.max_call_seconds
    return None


def campaign_refusal(account: BillingAccount) -> Optional[str]:
    """Why this organisation cannot run an outbound campaign, if it cannot."""
    if (reason := paused_reason(account)) is not None:
        return reason
    plan = account.plan
    if account.mode is BillingMode.SELF_SERVE and plan is not None and not plan.outbound_campaigns:
        return f"Outbound campaigns aren't part of the {plan.name} plan. Upgrade in Billing to run them."
    return None


@dataclass(frozen=True)
class Usage:
    period_start: datetime
    period_end: datetime
    included: int
    used: int

    @property
    def remaining(self) -> int:
        return max(self.included - self.used, 0)


def usage(db: Session, account: BillingAccount, *, at: Optional[datetime] = None) -> Usage:
    start, end = current_period(account, at=at)
    return Usage(
        period_start=start,
        period_end=end,
        included=included_minutes(account),
        used=minutes_used(db, tenant_id=account.tenant_id, start=start, end=end),
    )


# ------------------------------------------------------------------ pricing
def billable_minutes(*, outcome: Optional[CallOutcome], duration_seconds: Optional[int]) -> int:
    """Whole minutes, rounded up, for a call that connected; else none.

    The platform does not bill an organisation for a carrier failure or an
    unanswered ring.
    """
    if outcome is None or not outcome.is_connected:
        return 0
    seconds = max(int(duration_seconds or 0), 0)
    return max(1, math.ceil(seconds / 60)) if seconds > 0 else 0


def managed_rate() -> Decimal:
    return _q(settings.call_credit_cost)


# -------------------------------------------------------------------- wallet
def get_wallet(db: Session, *, tenant_id: int) -> Wallet:
    wallet = db.execute(select(Wallet).where(Wallet.tenant_id == tenant_id)).scalar_one_or_none()
    if wallet is not None:
        return wallet
    try:
        with db.begin_nested():
            wallet = Wallet(tenant_id=tenant_id, balance=Decimal("0"))
            db.add(wallet)
            db.flush()
            return wallet
    except IntegrityError:
        # Two concurrent first requests for the same organisation; the other won.
        return db.execute(select(Wallet).where(Wallet.tenant_id == tenant_id)).scalar_one()


def _notify_if_low(db: Session, wallet: Wallet, *, before: Decimal, after: Decimal) -> None:
    """Raise ``wallet.low`` once, when the balance crosses the threshold.

    Crossing, not "is below": a balance that sits under the line for a week of
    calls would otherwise raise the event on every one of them. Topping back
    up re-arms it by construction.
    """
    row = db.execute(
        select(TenantSettings.low_balance_threshold).where(
            TenantSettings.tenant_id == wallet.tenant_id
        )
    ).scalar_one_or_none()
    threshold = _q(row) if row is not None else Decimal("0")
    if threshold <= 0 or not (before > threshold >= after):
        return
    events.emit(
        db,
        tenant_id=wallet.tenant_id,
        event=WebhookEvent.WALLET_LOW,
        data={
            "wallet_id": wallet.id,
            "balance": str(after),
            "threshold": str(threshold),
            "currency": wallet.currency,
        },
    )


def _apply_delta(db: Session, wallet_id: int, delta: Decimal) -> Decimal:
    """Move a balance by ``delta``, refusing to go negative.

    Compare-and-set on ``version``: concurrent writers do not interleave, and a
    lost race is retried against the current value rather than overwriting it.
    """
    for _ in range(MAX_CAS_ATTEMPTS):
        wallet = db.execute(select(Wallet).where(Wallet.id == wallet_id)).scalar_one()
        current = _q(wallet.balance)
        new_balance = _q(current + delta)
        if new_balance < 0:
            raise PaymentRequiredError(
                f"Not enough credit. Balance is {current:.2f}; this needs "
                f"{abs(delta):.2f}. Add credit in Billing to continue calling."
            )

        result = db.execute(
            update(Wallet)
            .where(Wallet.id == wallet_id, Wallet.version == wallet.version)
            .values(balance=new_balance, version=Wallet.version + 1)
        )
        if result.rowcount == 1:
            db.expire(wallet)
            if delta < 0:
                _notify_if_low(db, wallet, before=current, after=new_balance)
            return new_balance
        db.expire(wallet)

    raise ConflictError(
        "The wallet is being updated by another request. Try again in a moment."
    )


def _take_up_to(db: Session, wallet_id: int, amount: Decimal) -> Decimal:
    """Take as much of ``amount`` as the balance holds; returns what was taken."""
    for _ in range(MAX_CAS_ATTEMPTS):
        balance = _q(db.execute(select(Wallet.balance).where(Wallet.id == wallet_id)).scalar_one())
        taken = min(_q(amount), balance)
        if taken <= 0:
            return Decimal("0.0000")
        try:
            _apply_delta(db, wallet_id, -taken)
            return taken
        except PaymentRequiredError:
            continue  # spent concurrently; take what is left now
    return Decimal("0.0000")


def add_credit(
    db: Session,
    *,
    tenant_id: int,
    amount: Decimal,
    reference: str,
    description: str,
    user_id: Optional[int] = None,
    kind: TransactionType = TransactionType.TOPUP,
) -> Transaction:
    """Credit the organisation's wallet, once per ``reference``."""
    wallet = get_wallet(db, tenant_id=tenant_id)
    existing = db.execute(
        select(Transaction).where(Transaction.wallet_id == wallet.id, Transaction.reference == reference)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    value = _q(amount)
    if value <= 0:
        raise ConflictError("A credit must be a positive amount.")
    balance_after = _apply_delta(db, wallet.id, value)
    transaction = Transaction(
        tenant_id=tenant_id,
        wallet_id=wallet.id,
        user_id=user_id,
        amount=value,
        balance_after=balance_after,
        type=kind,
        status=TransactionStatus.COMPLETED,
        description=description[:255],
        reference=reference[:128],
    )
    db.add(transaction)
    db.flush()
    return transaction


# --------------------------------------------------------------------- calls
def authorise_call(db: Session, *, call: Call, user_id: Optional[int]) -> Optional[Transaction]:
    """Allow an outbound call, holding credit when it will be paid from it.

    Raises :class:`PaymentRequiredError`, before any provider is contacted,
    when the organisation's plan and credit cannot pay for the call.
    """
    account = get_account(db, tenant_id=call.tenant_id)
    if account.mode is BillingMode.MANAGED:
        return None

    if (reason := paused_reason(account)) is not None:
        raise PaymentRequiredError(reason)
    if call.campaign_id is not None and (reason := campaign_refusal(account)) is not None:
        raise PaymentRequiredError(reason)
    plan = account.plan

    wallet = get_wallet(db, tenant_id=call.tenant_id)
    reference = call_reference(call.id)
    existing = db.execute(
        select(Transaction).where(Transaction.wallet_id == wallet.id, Transaction.reference == reference)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    if usage(db, account).remaining > 0:
        return None
    if plan is None or plan.overage_per_minute is None:
        raise PaymentRequiredError(
            "This period's included minutes are used up. Upgrade your plan in Billing to keep calling."
        )

    hold = _q(plan.overage_per_minute * settings.billing_overage_hold_minutes)
    try:
        balance_after = _apply_delta(db, wallet.id, -hold)
    except PaymentRequiredError:
        raise PaymentRequiredError(
            "Your plan's minutes are used and there isn't enough credit for more. "
            "Add credit or upgrade in Billing to keep calling."
        )
    transaction = Transaction(
        tenant_id=call.tenant_id,
        wallet_id=wallet.id,
        user_id=user_id,
        amount=-hold,
        balance_after=balance_after,
        type=TransactionType.USAGE,
        status=TransactionStatus.PENDING,
        description="Call beyond the plan's minutes (held)",
        reference=reference,
        call_id=call.id,
    )
    db.add(transaction)
    db.flush()
    return transaction


def _ledger_entry(db: Session, call: Call) -> Optional[Transaction]:
    """The call's one ledger entry, held or settled, if it has one."""
    transaction = db.execute(
        select(Transaction).where(
            Transaction.reference == call_reference(call.id), Transaction.call_id == call.id
        )
    ).scalar_one_or_none()
    return transaction


def settle_call(db: Session, *, call: Call) -> Optional[Transaction]:
    """Count the call's minutes and charge what they cost.

    Idempotent: a call already settled keeps its ledger entry unchanged.
    """
    existing = _ledger_entry(db, call)
    if existing is not None and existing.status is not TransactionStatus.PENDING:
        return existing

    minutes = billable_minutes(outcome=call.outcome, duration_seconds=call.duration_seconds)
    account = get_account(db, tenant_id=call.tenant_id)

    if account.mode is BillingMode.MANAGED:
        call.billable_minutes = minutes
        call.cost_credits = _q(managed_rate() * minutes)
        if existing is not None:
            # A hold taken before the account was managed goes back.
            _close(db, existing, charge=Decimal("0"), description="Invoiced call")
        db.flush()
        return existing

    period_start, period_end = current_period(account, at=call.ended_at)
    used_before = minutes_used(
        db, tenant_id=call.tenant_id, start=period_start, end=period_end, excluding_call_id=call.id
    )
    over = max(minutes - max(included_minutes(account) - used_before, 0), 0)
    rate = account.plan.overage_per_minute if account.plan else None
    charge = _q(rate * over) if rate is not None else Decimal("0.0000")
    call.billable_minutes = minutes
    call.cost_credits = charge

    description = (
        f"Call, {over} minute{'s' if over != 1 else ''} beyond the plan" if charge > 0
        else ("Call within the plan's minutes" if minutes else "Call not connected, not charged")
    )
    if existing is not None:
        transaction = _close(db, existing, charge=charge, description=description)
    elif charge > 0:
        # Not held at the start (an inbound call, or one that began inside the
        # included minutes): charged from whatever credit there is.
        wallet = get_wallet(db, tenant_id=call.tenant_id)
        taken = _take_up_to(db, wallet.id, charge)
        transaction = Transaction(
            tenant_id=call.tenant_id,
            wallet_id=wallet.id,
            amount=-taken,
            balance_after=_q(db.execute(select(Wallet.balance).where(Wallet.id == wallet.id)).scalar_one()),
            type=TransactionType.USAGE,
            status=TransactionStatus.COMPLETED,
            description=description,
            reference=call_reference(call.id),
            call_id=call.id,
        )
        db.add(transaction)
        _record_shortfall(call, charge=charge, taken=taken)
    else:
        transaction = None
    db.flush()
    return transaction


def _close(db: Session, transaction: Transaction, *, charge: Decimal, description: str) -> Transaction:
    """Settle a hold at the real charge: return the rest, or take the extra."""
    held = _q(-transaction.amount)
    taken = held
    if charge < held:
        transaction.balance_after = _apply_delta(db, transaction.wallet_id, held - charge)
        taken = charge
    elif charge > held:
        taken = held + _take_up_to(db, transaction.wallet_id, charge - held)
        transaction.balance_after = _q(
            db.execute(select(Wallet.balance).where(Wallet.id == transaction.wallet_id)).scalar_one()
        )
    transaction.amount = -taken
    transaction.status = TransactionStatus.COMPLETED if taken > 0 else TransactionStatus.REVERSED
    transaction.description = description[:255]
    if transaction.call_id is not None and charge > taken:
        call = db.get(Call, transaction.call_id)
        if call is not None:
            _record_shortfall(call, charge=charge, taken=taken)
    return transaction


def _record_shortfall(call: Call, *, charge: Decimal, taken: Decimal) -> None:
    if charge > taken:
        logger.warning(
            "call_charge_short call_id=%s tenant_id=%s charge=%s taken=%s",
            call.id, call.tenant_id, charge, taken,
        )


def release_authorisation(db: Session, *, call: Call, reason: str) -> None:
    """Return the full hold when a call never got placed."""
    transaction = _ledger_entry(db, call)
    if transaction is None or transaction.status is not TransactionStatus.PENDING:
        return
    held = _q(-transaction.amount)
    if held > 0:
        transaction.balance_after = _apply_delta(db, transaction.wallet_id, held)
    transaction.amount = Decimal("0.0000")
    transaction.status = TransactionStatus.REVERSED
    transaction.description = f"Call not placed ({reason})"
    call.cost_credits = Decimal("0.0000")
    db.flush()


def inbound_refusal(db: Session, *, tenant_id: int) -> Optional[str]:
    """Why an incoming call cannot be answered on this account, if it cannot.

    Incoming calls are not held for: they are answered while the account is
    in good standing, and charged from credit when they end. They stop where
    outbound calls stop for good: an unpaid account, or a plan with no minutes
    left and no way to buy more.
    """
    account = get_account(db, tenant_id=tenant_id)
    if (reason := paused_reason(account)) is not None:
        return reason
    if account.mode is BillingMode.SELF_SERVE and (account.plan is None or account.plan.overage_per_minute is None):
        if usage(db, account).remaining <= 0:
            return "This period's included minutes are used up."
    return None
