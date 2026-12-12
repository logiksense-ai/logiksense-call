"""Australian numbers move to the platform's carrier account.

Organisations no longer bring their own Crazytel key: the platform's account,
configured as ``CRAZYTEL_API_KEY``, buys every number and holds every
organisation's trunk and emergency-services registration. The per-organisation
key column goes.

The downgrade restores the column empty. The keys it held are not recoverable,
and are not wanted: the platform account replaces them.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018_platform_carrier_account"
down_revision = "0017_assistants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("tenant_settings", "crazytel_api_key")


def downgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column("crazytel_api_key", sa.Text(), server_default="", nullable=False),
    )
