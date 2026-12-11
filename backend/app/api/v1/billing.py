"""The organisation's plan, minutes, credit and ledger, and the way to pay.

Nothing here adds credit. Buying goes through the payment provider's hosted
checkout, and money is credited only from its signed webhook
(``/webhooks/stripe``). The previous ``POST /billing/topup`` incremented a
balance on request while the UI claimed payments were processed.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.core.config import settings
from app.core.deps import AdminScope, Scope
from app.models.billing import BillingAccount, Plan, Transaction
from app.models.enums import AccountStatus, BillingMode
from app.schemas.common import Page, PageParams
from app.schemas.models import (
    BillingAccountOut,
    CreditCheckoutRequest,
    PlanCheckoutRequest,
    PlanOut,
    RedirectOut,
    TransactionOut,
    UsageOut,
)
from app.services import billing as billing_service
from app.services import payments

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])


def _plan_out(plan: Plan) -> PlanOut:
    return PlanOut(
        code=plan.code,
        name=plan.name,
        description=plan.description,
        monthly_price=plan.monthly_price,
        currency=plan.currency,
        included_minutes=plan.included_minutes,
        overage_per_minute=plan.overage_per_minute,
        max_call_minutes=plan.max_call_seconds // 60,
        outbound_campaigns=plan.outbound_campaigns,
        purchasable=bool(plan.stripe_price_id and settings.stripe_configured),
    )


def _account_out(scope, account: BillingAccount) -> BillingAccountOut:
    usage = billing_service.usage(scope.db, account)
    wallet = billing_service.get_wallet(scope.db, tenant_id=account.tenant_id)
    self_serve = account.mode is BillingMode.SELF_SERVE
    in_grace = (
        self_serve
        and account.status is AccountStatus.PAST_DUE
        and account.payment_failed_at is not None
        and billing_service.paused_reason(account) is None
    )
    return BillingAccountOut(
        mode=account.mode,
        status=account.status,
        paused_reason=billing_service.paused_reason(account),
        grace_ends_at=(
            account.payment_failed_at + timedelta(days=settings.billing_grace_days) if in_grace else None
        ),
        plan=_plan_out(account.plan) if self_serve and account.plan else None,
        usage=UsageOut(
            period_start=usage.period_start,
            period_end=usage.period_end,
            included_minutes=usage.included,
            used_minutes=usage.used,
            remaining_minutes=usage.remaining,
        ),
        credit_balance=wallet.balance,
        currency=wallet.currency,
        invoiced_rate_per_minute=None if self_serve else billing_service.managed_rate(),
        plans=[_plan_out(plan) for plan in billing_service.public_plans(scope.db)] if self_serve else [],
        topup_amounts=settings.topup_amounts if self_serve else [],
        payments_available=self_serve and settings.stripe_configured,
        can_manage_billing=self_serve and settings.stripe_configured and bool(account.stripe_customer_id),
        subscribed=self_serve and bool(account.stripe_subscription_id),
    )


@router.get("/account", response_model=BillingAccountOut)
def get_account(scope: Scope) -> BillingAccountOut:
    """Plan, this period's minutes and the credit balance, for everyone on the team."""
    account = billing_service.get_account(scope.db, tenant_id=scope.tenant_id)
    out = _account_out(scope, account)
    scope.commit()
    return out


@router.post("/checkout/plan", response_model=RedirectOut)
async def plan_checkout(data: PlanCheckoutRequest, scope: AdminScope) -> RedirectOut:
    return RedirectOut(url=await payments.plan_checkout(scope.db, user=scope.user, plan_code=data.plan_code))


@router.post("/checkout/credit", response_model=RedirectOut)
async def credit_checkout(data: CreditCheckoutRequest, scope: AdminScope) -> RedirectOut:
    return RedirectOut(url=await payments.credit_checkout(scope.db, user=scope.user, amount=data.amount))


@router.post("/portal", response_model=RedirectOut)
async def billing_portal(scope: AdminScope) -> RedirectOut:
    return RedirectOut(url=await payments.portal(scope.db, user=scope.user))


@router.get("/transactions", response_model=Page[TransactionOut])
def list_transactions(
    scope: Scope, params: Annotated[PageParams, Depends()]
) -> Page[TransactionOut]:
    """The organisation's ledger, newest first, paginated."""
    query = scope.query(Transaction)
    total = scope.db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = (
        scope.db.execute(
            query.order_by(Transaction.created_at.desc(), Transaction.id.desc())
            .offset(params.offset)
            .limit(params.limit)
        )
        .scalars()
        .all()
    )
    return Page.of(
        [TransactionOut.model_validate(row) for row in rows], total=total, params=params
    )
