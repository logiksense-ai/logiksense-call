"""Plans, one billing account and one wallet per organisation.

* ``plans``: the self-serve catalogue, seeded with the launch prices (AUD,
  GST included). Rows, so prices change without a release.
* ``billing_accounts``: how each organisation pays. Every organisation that
  exists today is ``managed`` (invoiced as before), so nothing that works now
  is blocked by a plan it never chose. Only new sign-ups start self-serve.
* ``wallets`` become the organisation's: balances a team held per person are
  summed into one, and their ledger entries follow.
* ``calls.billable_minutes``: the minutes each call counted, so a period's
  usage is one indexed sum.
"""
from __future__ import annotations

from decimal import Decimal

import sqlalchemy as sa
from alembic import op

revision = "0016_plans_and_billing_accounts"
down_revision = "0015_call_recordings"
branch_labels = None
depends_on = None

#: Launch catalogue. Edited afterwards in the database, not here.
_PLANS = (
    # code, name, description, price, minutes, overage, max call s, campaigns, default, order
    ("free", "Free", "Try it on your own number.", Decimal("0"), 15, None, 300, False, True, 0),
    ("starter", "Starter", "An agent that answers every call.", Decimal("59"), 250, Decimal("0.25"), 900, False, False, 1),
    ("growth", "Growth", "Answering plus outbound campaigns.", Decimal("159"), 1000, Decimal("0.20"), 1200, True, False, 2),
    ("pro", "Pro", "Higher volume, longer calls.", Decimal("309"), 1500, Decimal("0.18"), 1800, True, False, 3),
    ("enterprise", "Enterprise", "Volume pricing and a dedicated contact.", None, 5000, Decimal("0.15"), 3600, True, False, 4),
)


def upgrade() -> None:
    plans = op.create_table(
        "plans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("monthly_price", sa.Numeric(14, 4), nullable=True),
        sa.Column("currency", sa.String(3), server_default="AUD", nullable=False),
        sa.Column("included_minutes", sa.Integer(), nullable=False),
        sa.Column("overage_per_minute", sa.Numeric(14, 4), nullable=True),
        sa.Column("max_call_seconds", sa.Integer(), nullable=False),
        sa.Column("outbound_campaigns", sa.Boolean(), nullable=False),
        sa.Column("is_public", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("stripe_price_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("code", name="uq_plans_code"),
        sa.UniqueConstraint("stripe_price_id", name="uq_plans_stripe_price_id"),
        sa.CheckConstraint("included_minutes >= 0", name="ck_plans_included_minutes_non_negative"),
        sa.CheckConstraint("max_call_seconds > 0", name="ck_plans_max_call_seconds_positive"),
    )
    op.create_index("ix_plans_created_at", "plans", ["created_at"])
    op.bulk_insert(
        plans,
        [
            {
                "code": code, "name": name, "description": description, "monthly_price": price,
                "included_minutes": minutes, "overage_per_minute": overage,
                "max_call_seconds": max_seconds, "outbound_campaigns": campaigns,
                "is_default": default, "sort_order": order,
            }
            for code, name, description, price, minutes, overage, max_seconds, campaigns, default, order in _PLANS
        ],
    )

    op.create_table(
        "billing_accounts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE", name="fk_billing_accounts_tenant_id_tenants"), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans.id", ondelete="RESTRICT", name="fk_billing_accounts_plan_id_plans"), nullable=True),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("included_minutes_override", sa.Integer(), nullable=True),
        sa.Column("stripe_customer_id", sa.String(64), nullable=True),
        sa.Column("stripe_subscription_id", sa.String(64), nullable=True),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payment_failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", name="uq_billing_accounts_tenant_id"),
        sa.UniqueConstraint("stripe_customer_id", name="uq_billing_accounts_stripe_customer_id"),
        sa.UniqueConstraint("stripe_subscription_id", name="uq_billing_accounts_stripe_subscription_id"),
    )
    op.create_index("ix_billing_accounts_created_at", "billing_accounts", ["created_at"])
    # Everyone already here keeps working exactly as before.
    op.execute(
        "INSERT INTO billing_accounts (tenant_id, mode, status) "
        "SELECT id, 'managed', 'active' FROM tenants"
    )

    op.create_table(
        "stripe_events",
        sa.Column("id", sa.String(255), primary_key=True),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.add_column("calls", sa.Column("billable_minutes", sa.Integer(), nullable=True))
    op.create_index("ix_calls_tenant_id_ended_at", "calls", ["tenant_id", "ended_at"])

    _merge_wallets_per_organisation()


def _merge_wallets_per_organisation() -> None:
    # The lowest wallet of each organisation keeps the money of the others.
    op.execute(
        """
        CREATE TEMPORARY TABLE wallet_merge AS
        SELECT w.id AS wallet_id, k.keeper
        FROM wallets w
        JOIN (SELECT tenant_id, MIN(id) AS keeper FROM wallets GROUP BY tenant_id) k
          ON k.tenant_id = w.tenant_id
        WHERE w.id <> k.keeper
        """
    )
    # A reference can repeat across a person's wallets; keep each unique.
    op.execute(
        """
        UPDATE transactions t SET reference = t.reference || '-w' || t.wallet_id
        FROM wallet_merge m
        WHERE t.wallet_id = m.wallet_id
          AND EXISTS (SELECT 1 FROM transactions o WHERE o.wallet_id = m.keeper AND o.reference = t.reference)
        """
    )
    op.execute(
        """
        UPDATE wallets k SET balance = k.balance + s.total, version = k.version + 1
        FROM (SELECT m.keeper, SUM(w.balance) AS total
              FROM wallet_merge m JOIN wallets w ON w.id = m.wallet_id GROUP BY m.keeper) s
        WHERE k.id = s.keeper
        """
    )
    op.execute("UPDATE transactions t SET wallet_id = m.keeper FROM wallet_merge m WHERE t.wallet_id = m.wallet_id")
    op.execute("DELETE FROM wallets WHERE id IN (SELECT wallet_id FROM wallet_merge)")
    op.execute("DROP TABLE wallet_merge")

    op.drop_constraint("uq_wallets_tenant_id_user_id", "wallets", type_="unique")
    op.drop_constraint("fk_wallets_user_id_users", "wallets", type_="foreignkey")
    op.drop_index("ix_wallets_user_id", table_name="wallets")
    op.drop_index("ix_wallets_tenant_id", table_name="wallets")
    op.drop_column("wallets", "user_id")
    op.create_unique_constraint("uq_wallets_tenant_id", "wallets", ["tenant_id"])

    # A ledger entry outlives the person who caused it.
    op.drop_constraint("fk_transactions_user_id_users", "transactions", type_="foreignkey")
    op.alter_column("transactions", "user_id", existing_type=sa.Integer(), nullable=True)
    op.create_foreign_key(
        "fk_transactions_user_id_users", "transactions", "users", ["user_id"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    op.drop_constraint("fk_transactions_user_id_users", "transactions", type_="foreignkey")
    # Entries with no person are attributed to the organisation's first admin.
    op.execute(
        """
        UPDATE transactions t SET user_id = (
            SELECT MIN(u.id) FROM users u WHERE u.tenant_id = t.tenant_id
        ) WHERE t.user_id IS NULL
        """
    )
    op.alter_column("transactions", "user_id", existing_type=sa.Integer(), nullable=False)
    op.create_foreign_key(
        "fk_transactions_user_id_users", "transactions", "users", ["user_id"], ["id"], ondelete="CASCADE"
    )

    op.drop_constraint("uq_wallets_tenant_id", "wallets", type_="unique")
    op.add_column("wallets", sa.Column("user_id", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE wallets w SET user_id = (SELECT MIN(u.id) FROM users u WHERE u.tenant_id = w.tenant_id)"
    )
    op.alter_column("wallets", "user_id", existing_type=sa.Integer(), nullable=False)
    op.create_foreign_key("fk_wallets_user_id_users", "wallets", "users", ["user_id"], ["id"], ondelete="CASCADE")
    op.create_index("ix_wallets_user_id", "wallets", ["user_id"])
    op.create_index("ix_wallets_tenant_id", "wallets", ["tenant_id"])
    op.create_unique_constraint("uq_wallets_tenant_id_user_id", "wallets", ["tenant_id", "user_id"])

    op.drop_index("ix_calls_tenant_id_ended_at", table_name="calls")
    op.drop_column("calls", "billable_minutes")
    op.drop_table("stripe_events")
    op.drop_index("ix_billing_accounts_created_at", table_name="billing_accounts")
    op.drop_table("billing_accounts")
    op.drop_index("ix_plans_created_at", table_name="plans")
    op.drop_table("plans")
