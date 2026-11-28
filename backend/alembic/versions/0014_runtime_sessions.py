"""Sessions run by the platform's own voice engine.

Additive: a new table, and a new value for the existing ``provider`` columns
(stored as strings, so no type change).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

JSON_COLUMN = postgresql.JSONB(astext_type=sa.Text()).with_variant(sa.JSON(), "sqlite")

revision = "0014_runtime_sessions"
down_revision = "0013_call_processes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runtime_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("call_id", sa.Integer(), nullable=True),
        sa.Column("process_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("config", JSON_COLUMN, nullable=False),
        sa.Column("usage", JSON_COLUMN, nullable=True),
        sa.Column("metrics", JSON_COLUMN, nullable=True),
        sa.Column("transcript", JSON_COLUMN, nullable=True),
        sa.Column("ended_reason", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claim_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["call_id"], ["calls.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["process_id"], ["call_processes.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference", name="uq_runtime_sessions_reference"),
    )
    op.create_index("ix_runtime_sessions_tenant_id", "runtime_sessions", ["tenant_id"])
    op.create_index("ix_runtime_sessions_call_id", "runtime_sessions", ["call_id"])
    op.create_index("ix_runtime_sessions_created_at", "runtime_sessions", ["created_at"])
    op.create_index(
        "ix_runtime_sessions_tenant_id_created_at", "runtime_sessions", ["tenant_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_runtime_sessions_tenant_id_created_at", table_name="runtime_sessions")
    op.drop_index("ix_runtime_sessions_created_at", table_name="runtime_sessions")
    op.drop_index("ix_runtime_sessions_call_id", table_name="runtime_sessions")
    op.drop_index("ix_runtime_sessions_tenant_id", table_name="runtime_sessions")
    op.drop_table("runtime_sessions")
