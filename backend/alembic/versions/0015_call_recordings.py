"""Recordings made by the platform's own voice engine.

Additive only: nullable columns, defaults on the new tenant settings, and a
partial index that keeps the retention sweep to calls that still hold a file.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_call_recordings"
down_revision = "0014_runtime_sessions"
branch_labels = None
depends_on = None

_HELD = sa.text("recording_key IS NOT NULL")


def upgrade() -> None:
    op.add_column("runtime_sessions", sa.Column("egress_id", sa.String(length=64), nullable=True))
    op.add_column("runtime_sessions", sa.Column("recording_key", sa.String(length=255), nullable=True))
    op.create_unique_constraint("uq_runtime_sessions_egress_id", "runtime_sessions", ["egress_id"])

    op.add_column("calls", sa.Column("recording_key", sa.String(length=255), nullable=True))
    op.create_index(
        "ix_calls_held_recordings",
        "calls",
        ["tenant_id", "ended_at"],
        postgresql_where=_HELD,
        sqlite_where=_HELD,
    )

    op.add_column(
        "tenant_settings",
        sa.Column("record_calls", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.add_column("tenant_settings", sa.Column("recording_disclosure", sa.Text(), nullable=True))
    op.add_column("tenant_settings", sa.Column("recording_retention_days", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenant_settings", "recording_retention_days")
    op.drop_column("tenant_settings", "recording_disclosure")
    op.drop_column("tenant_settings", "record_calls")
    op.drop_index("ix_calls_held_recordings", table_name="calls")
    op.drop_column("calls", "recording_key")
    op.drop_constraint("uq_runtime_sessions_egress_id", "runtime_sessions", type_="unique")
    op.drop_column("runtime_sessions", "recording_key")
    op.drop_column("runtime_sessions", "egress_id")
