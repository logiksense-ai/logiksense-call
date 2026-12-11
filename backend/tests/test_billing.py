"""Plans, minutes and credit.

SCL-03: the balance was a float mutated in Python (`wallet.balance -= cost`)
with no lock, so concurrent dialling read a stale value; the charge was taken
at dial time and never reconciled; and a flat rate applied whether the call
rang out in two seconds or ran twelve minutes.

What is asserted here: the ledger is exact, concurrency-safe and idempotent;
a call that did not connect costs nothing; an organisation invoiced directly
is never stopped for money; and one on a plan gets exactly the minutes it
pays for, then pays for more from credit or is stopped before a provider is
contacted.
"""
from __future__ import annotations

import itertools
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.errors import PaymentRequiredError
from app.models import (
    AccountStatus,
    BillingMode,
    Call,
    CallDirection,
    CallOutcome,
    CallStatus,
    Campaign,
    Plan,
    Provider,
    Role,
    Transaction,
    TransactionStatus,
    Wallet,
)
from app.services import billing

_ids = itertools.count(1)


@pytest.fixture
def world(db, tenant_factory, user_factory):
    tenant = tenant_factory()
    user = user_factory(tenant, Role.ADMIN)
    wallet = billing.get_wallet(db, tenant_id=tenant.id)
    wallet.balance = Decimal("100.0000")
    db.flush()
    return tenant, user, wallet


def _on_plan(db, tenant, code: str, **changes):
    account = billing.get_account(db, tenant_id=tenant.id)
    account.mode = BillingMode.SELF_SERVE
    account.plan_id = db.execute(select(Plan.id).where(Plan.code == code)).scalar_one()
    for name, value in changes.items():
        setattr(account, name, value)
    db.flush()
    db.refresh(account)
    return account


def _call(db, tenant, user, *, campaign_id=None, direction=CallDirection.OUTBOUND) -> Call:
    call = Call(
        tenant_id=tenant.id,
        provider=Provider.PLATFORM,
        provider_call_id=f"billing-{next(_ids)}",
        to_number="+61491570156",
        status=CallStatus.QUEUED,
        direction=direction,
        initiated_by_user_id=user.id,
        campaign_id=campaign_id,
    )
    db.add(call)
    db.flush()
    return call


def _used(db, tenant, user, minutes: int) -> None:
    """Minutes already spent this period, by an earlier call."""
    call = _call(db, tenant, user)
    call.status = CallStatus.COMPLETED
    call.ended_at = datetime.now(timezone.utc)
    call.billable_minutes = minutes
    db.flush()


def _end(db, call, *, outcome=CallOutcome.ANSWERED_HUMAN, seconds=60):
    call.outcome = outcome
    call.duration_seconds = seconds
    call.ended_at = datetime.now(timezone.utc)
    return billing.settle_call(db, call=call)


def _balance(db, wallet) -> Decimal:
    db.refresh(wallet)
    return wallet.balance


# ============================================================ exact arithmetic
def test_balances_are_decimal_not_float(db, world):
    """Ten three-cent debits must leave exactly 99.70, not 99.69999999."""
    tenant, user, wallet = world
    for _ in range(10):
        billing._apply_delta(db, wallet.id, Decimal("-0.03"))

    assert _balance(db, wallet) == Decimal("99.7000")
    assert isinstance(wallet.balance, Decimal)


def test_a_debit_cannot_take_a_balance_negative(db, world):
    tenant, user, wallet = world
    wallet.balance = Decimal("0.25")
    db.flush()

    with pytest.raises(PaymentRequiredError):
        billing._apply_delta(db, wallet.id, Decimal("-0.50"))

    assert _balance(db, wallet) == Decimal("0.2500"), "a refused debit must change nothing"


@pytest.mark.parametrize(
    ("outcome", "seconds", "minutes"),
    [
        (CallOutcome.ANSWERED_HUMAN, 30, 1),   # part minute rounds up
        (CallOutcome.ANSWERED_HUMAN, 60, 1),
        (CallOutcome.ANSWERED_HUMAN, 61, 2),   # into the second minute
        (CallOutcome.VOICEMAIL, 20, 1),
        (CallOutcome.CONNECTED, 125, 3),
        # Never reached the recipient: not counted.
        (CallOutcome.NO_ANSWER, 0, 0),
        (CallOutcome.BUSY, 0, 0),
        (CallOutcome.PROVIDER_ERROR, 0, 0),
        (CallOutcome.CARRIER_BLOCKED, 0, 0),
        (None, None, 0),
    ],
)
def test_minutes_track_real_connected_time(outcome, seconds, minutes):
    assert billing.billable_minutes(outcome=outcome, duration_seconds=seconds) == minutes


# ========================================================= invoiced directly
def test_an_invoiced_organisation_is_never_stopped_for_credit(db, world):
    tenant, user, wallet = world
    wallet.balance = Decimal("0")
    db.flush()

    assert billing.authorise_call(db, call=_call(db, tenant, user), user_id=user.id) is None
    assert db.query(Transaction).count() == 0


def test_an_invoiced_call_is_priced_for_the_invoice_not_taken_from_credit(db, world):
    tenant, user, wallet = world
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    _end(db, call, seconds=125)

    assert call.billable_minutes == 3
    assert call.cost_credits == billing.managed_rate() * 3
    assert _balance(db, wallet) == Decimal("100.0000")
    assert db.query(Transaction).count() == 0


# ======================================================= within the minutes
def test_calls_inside_the_plans_minutes_take_no_credit(db, world):
    tenant, user, wallet = world
    account = _on_plan(db, tenant, "starter")
    call = _call(db, tenant, user)

    assert billing.authorise_call(db, call=call, user_id=user.id) is None
    _end(db, call, seconds=12 * 60)

    assert call.billable_minutes == 12
    assert call.cost_credits == Decimal("0.0000")
    assert _balance(db, wallet) == Decimal("100.0000")
    assert billing.usage(db, account).used == 12


def test_a_call_that_runs_past_the_minutes_pays_only_for_the_excess(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")                      # 250 included, 0.25 after
    _used(db, tenant, user, 248)
    call = _call(db, tenant, user)
    assert billing.authorise_call(db, call=call, user_id=user.id) is None

    transaction = _end(db, call, seconds=5 * 60)        # 2 included, 3 over

    assert call.cost_credits == Decimal("0.7500")
    assert transaction.amount == Decimal("-0.7500")
    assert transaction.status is TransactionStatus.COMPLETED
    assert _balance(db, wallet) == Decimal("99.2500")


def test_minutes_renew_with_the_period(db, world):
    tenant, user, wallet = world
    account = _on_plan(db, tenant, "free")
    old = _call(db, tenant, user)
    old.ended_at = datetime.now(timezone.utc) - timedelta(days=40)
    old.billable_minutes = 15
    db.flush()

    assert billing.usage(db, account).used == 0


def test_a_paid_plans_period_is_the_subscriptions(db, world):
    tenant, user, wallet = world
    now = datetime.now(timezone.utc)
    account = _on_plan(
        db, tenant, "starter", period_start=now - timedelta(days=3), period_end=now + timedelta(days=27)
    )

    assert billing.current_period(account) == (account.period_start, account.period_end)


# ============================================================ beyond minutes
def test_past_the_minutes_a_hold_is_taken_before_the_call(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)

    transaction = billing.authorise_call(db, call=call, user_id=user.id)

    hold = Decimal("0.25") * settings.billing_overage_hold_minutes
    assert transaction.status is TransactionStatus.PENDING
    assert transaction.reference == f"call:{call.id}"
    assert _balance(db, wallet) == Decimal("100") - hold


def test_authorising_twice_holds_credit_once(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)

    billing.authorise_call(db, call=call, user_id=user.id)
    billing.authorise_call(db, call=call, user_id=user.id)

    assert db.query(Transaction).count() == 1


def test_without_credit_a_call_past_the_minutes_is_refused(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    wallet.balance = Decimal("0.10")
    db.flush()

    with pytest.raises(PaymentRequiredError, match="Add credit or upgrade"):
        billing.authorise_call(db, call=_call(db, tenant, user), user_id=user.id)
    assert _balance(db, wallet) == Decimal("0.1000")


def test_a_plan_without_overage_stops_at_its_minutes(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "free")
    _used(db, tenant, user, 15)

    with pytest.raises(PaymentRequiredError, match="Upgrade"):
        billing.authorise_call(db, call=_call(db, tenant, user), user_id=user.id)
    assert _balance(db, wallet) == Decimal("100.0000"), "credit is not spent on a plan that does not allow it"


def test_settling_returns_the_unused_hold(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    transaction = _end(db, call, seconds=30)

    assert transaction.amount == Decimal("-0.2500")
    assert transaction.status is TransactionStatus.COMPLETED
    assert _balance(db, wallet) == Decimal("99.7500")


def test_a_long_call_costs_more_than_the_hold(db, world):
    """The defect: a twelve-minute call cost the same as a two-second ring-out."""
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    _end(db, call, seconds=12 * 60)

    assert call.cost_credits == Decimal("3.0000")
    assert _balance(db, wallet) == Decimal("97.0000")


def test_an_unanswered_call_is_refunded_in_full(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    transaction = _end(db, call, outcome=CallOutcome.NO_ANSWER, seconds=0)

    assert _balance(db, wallet) == Decimal("100.0000")
    assert transaction.status is TransactionStatus.REVERSED
    assert "not charged" in transaction.description
    assert call.billable_minutes == 0


def test_settling_twice_charges_once(db, world):
    """Providers redeliver end-of-call webhooks; billing must be idempotent."""
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    _end(db, call, seconds=120)
    after_first = _balance(db, wallet)
    for _ in range(4):
        billing.settle_call(db, call=call)

    assert _balance(db, wallet) == after_first
    assert db.query(Transaction).count() == 1


def test_a_call_that_ran_past_the_credit_takes_what_there_is(db, world):
    """The call already happened; the charge is capped at the balance, never negative."""
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    wallet.balance = Decimal("2.00")
    db.flush()
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    transaction = _end(db, call, seconds=20 * 60)        # 5.00 owed

    assert _balance(db, wallet) == Decimal("0.0000")
    assert transaction.amount == Decimal("-2.0000")


def test_a_call_that_never_reached_the_provider_releases_its_hold(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user)
    billing.authorise_call(db, call=call, user_id=user.id)

    billing.release_authorisation(db, call=call, reason="provider refused the call")

    assert _balance(db, wallet) == Decimal("100.0000")
    assert call.cost_credits == Decimal("0.0000")


# ============================================================ what plans allow
def test_campaigns_need_a_plan_that_includes_them(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    campaign = Campaign(
        tenant_id=tenant.id, name="Outreach", provider=Provider.PLATFORM,
        created_by_user_id=user.id, agent_prompt="Book a visit.",
    )
    db.add(campaign)
    db.flush()
    call = _call(db, tenant, user, campaign_id=campaign.id)

    with pytest.raises(PaymentRequiredError, match="aren't part of the Starter plan"):
        billing.authorise_call(db, call=call, user_id=user.id)

    _on_plan(db, tenant, "growth")
    assert billing.authorise_call(db, call=call, user_id=user.id) is None


def test_the_plan_caps_how_long_a_call_may_run(db, world):
    tenant, user, wallet = world
    assert billing.max_call_seconds(db, tenant_id=tenant.id) is None
    _on_plan(db, tenant, "free")
    assert billing.max_call_seconds(db, tenant_id=tenant.id) == 300


# ================================================================ unpaid plans
def test_a_failed_renewal_keeps_calling_open_through_the_grace_period(db, world):
    tenant, user, wallet = world
    failed = datetime.now(timezone.utc) - timedelta(hours=1)
    _on_plan(db, tenant, "starter", status=AccountStatus.PAST_DUE, payment_failed_at=failed)

    assert billing.authorise_call(db, call=_call(db, tenant, user), user_id=user.id) is None


def test_after_the_grace_period_calling_pauses(db, world):
    tenant, user, wallet = world
    failed = datetime.now(timezone.utc) - timedelta(days=settings.billing_grace_days, minutes=1)
    _on_plan(db, tenant, "starter", status=AccountStatus.PAST_DUE, payment_failed_at=failed)

    with pytest.raises(PaymentRequiredError, match="paused"):
        billing.authorise_call(db, call=_call(db, tenant, user), user_id=user.id)
    assert billing.inbound_refusal(db, tenant_id=tenant.id) is not None


def test_an_unpaid_account_cannot_call(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter", status=AccountStatus.UNPAID)

    with pytest.raises(PaymentRequiredError, match="paused"):
        billing.authorise_call(db, call=_call(db, tenant, user), user_id=user.id)


# ==================================================================== inbound
def test_incoming_calls_are_answered_while_the_account_can_pay(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 400)
    assert billing.inbound_refusal(db, tenant_id=tenant.id) is None   # overage pays

    _on_plan(db, tenant, "free")
    assert billing.inbound_refusal(db, tenant_id=tenant.id) is not None


def test_an_incoming_call_past_the_minutes_is_charged_from_credit(db, world):
    tenant, user, wallet = world
    _on_plan(db, tenant, "starter")
    _used(db, tenant, user, 250)
    call = _call(db, tenant, user, direction=CallDirection.INBOUND)

    transaction = _end(db, call, seconds=4 * 60)

    assert transaction.amount == Decimal("-1.0000")
    assert _balance(db, wallet) == Decimal("99.0000")


# ===================================================================== credit
def test_credit_is_added_once_per_payment(db, world):
    tenant, user, wallet = world
    for _ in range(3):
        billing.add_credit(
            db, tenant_id=tenant.id, amount=Decimal("50"), reference="checkout:cs_1", description="Credit added"
        )

    assert _balance(db, wallet) == Decimal("150.0000")


def test_the_ledger_rejects_a_duplicate_reference(db, world):
    """The database constraint behind idempotent billing."""
    from sqlalchemy.exc import IntegrityError

    tenant, user, wallet = world
    for _ in range(2):
        db.add(
            Transaction(
                tenant_id=tenant.id,
                wallet_id=wallet.id,
                user_id=user.id,
                amount=Decimal("-0.5"),
                type="usage",
                reference="call:999",
            )
        )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_an_organisation_has_one_wallet_whoever_spends_from_it(db, world, user_factory):
    tenant, user, wallet = world
    user_factory(tenant, Role.AGENT)

    assert billing.get_wallet(db, tenant_id=tenant.id).id == wallet.id
    assert db.query(Wallet).filter(Wallet.tenant_id == tenant.id).count() == 1


# ================================================================ concurrency
def test_concurrent_debits_cannot_oversell_a_balance(tmp_path):
    """The original race: two requests read the same balance and both debited it.

    Runs against a real file-backed database with independent sessions, because
    the defect only appears when two connections interleave.
    """
    from app.db.base import Base
    from app.models import Tenant, TenantStatus

    url = f"sqlite:///{tmp_path/'billing.sqlite3'}"
    engine = create_engine(url, future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)

    with Session() as setup:
        tenant = Tenant(name="Alpha", slug="alpha", status=TenantStatus.ACTIVE)
        setup.add(tenant)
        setup.flush()
        wallet = Wallet(tenant_id=tenant.id, balance=Decimal("5.0000"))
        setup.add(wallet)
        setup.commit()
        wallet_id = wallet.id

    # Ten workers each try to take 1.00 from a balance of 5.00.
    def debit() -> bool:
        with Session() as session:
            try:
                billing._apply_delta(session, wallet_id, Decimal("-1.00"))
                session.commit()
                return True
            except Exception:
                session.rollback()
                return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda _: debit(), range(10)))

    with Session() as check:
        final = check.get(Wallet, wallet_id).balance

    assert final >= 0, "the balance must never go negative"
    assert final == Decimal("5.0000") - Decimal(sum(results)), (
        "the balance must equal the starting amount less exactly the debits that "
        "reported success"
    )
    engine.dispose()
