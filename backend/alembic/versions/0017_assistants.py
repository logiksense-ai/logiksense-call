"""Assistants: one vocabulary from the database to the screen.

The product calls its AI configurations *assistants*; the schema called them
call processes. This renames in place, nothing added or dropped:

* ``call_processes`` → ``assistants``, with its sequence, primary key, unique
  constraint, foreign keys and indexes.
* Every ``process_id`` → ``assistant_id`` (campaigns, calls, phone numbers,
  runtime sessions) and ``tenant_settings.default_process_id`` →
  ``default_assistant_id``, with the foreign keys and indexes on them.
* Assistant columns: ``script`` → ``system_prompt``, ``capture_fields`` →
  ``structured_outputs``. ``handoff_settings`` → ``transfer_settings`` and
  ``handoff_tool_id`` → ``transfer_tool_id`` wherever they exist.
* Stored values that carry the old words: the ``call.handed_off`` webhook
  event (subscriptions, rules, rule runs, deliveries) becomes
  ``call.transferred``; the voice engine's ``handed-off`` end reason becomes
  ``transferred``; and the agent document of each runtime session uses the
  worker contract's new keys.

Every step is a rename or a value rewrite, so the downgrade is exact.
"""
from __future__ import annotations

from alembic import op

revision = "0017_assistants"
down_revision = "0016_plans_and_billing_accounts"
branch_labels = None
depends_on = None

OLD_TABLE, NEW_TABLE = "call_processes", "assistants"

#: (table, old column, new column). ``table`` is the name after the table
#: rename, which is the name it has whenever these run.
COLUMNS: tuple[tuple[str, str, str], ...] = (
    (NEW_TABLE, "script", "system_prompt"),
    (NEW_TABLE, "capture_fields", "structured_outputs"),
    (NEW_TABLE, "handoff_settings", "transfer_settings"),
    (NEW_TABLE, "vapi_handoff_tool_id", "vapi_transfer_tool_id"),
    ("campaigns", "process_id", "assistant_id"),
    ("campaigns", "handoff_settings", "transfer_settings"),
    ("campaigns", "handoff_tool_id", "transfer_tool_id"),
    ("calls", "process_id", "assistant_id"),
    ("phone_numbers", "process_id", "assistant_id"),
    ("runtime_sessions", "process_id", "assistant_id"),
    ("tenant_settings", "default_process_id", "default_assistant_id"),
    ("tenant_settings", "handoff_settings", "transfer_settings"),
    ("tenant_settings", "handoff_tool_id", "transfer_tool_id"),
)

#: (table, old constraint, new constraint): primary key, unique and foreign
#: keys. Renaming a primary key or unique constraint renames its index too.
CONSTRAINTS: tuple[tuple[str, str, str], ...] = (
    (NEW_TABLE, "pk_call_processes", "pk_assistants"),
    (NEW_TABLE, "uq_call_processes_tenant_id_name", "uq_assistants_tenant_id_name"),
    (NEW_TABLE, "fk_call_processes_tenant_id_tenants", "fk_assistants_tenant_id_tenants"),
    (NEW_TABLE, "fk_call_processes_created_by_user_id_users", "fk_assistants_created_by_user_id_users"),
    ("campaigns", "fk_campaigns_process_id_call_processes", "fk_campaigns_assistant_id_assistants"),
    ("calls", "fk_calls_process_id_call_processes", "fk_calls_assistant_id_assistants"),
    ("phone_numbers", "fk_phone_numbers_process_id_call_processes", "fk_phone_numbers_assistant_id_assistants"),
    (
        "runtime_sessions",
        "fk_runtime_sessions_process_id_call_processes",
        "fk_runtime_sessions_assistant_id_assistants",
    ),
    (
        "tenant_settings",
        "fk_tenant_settings_default_process_id_call_processes",
        "fk_tenant_settings_default_assistant_id_assistants",
    ),
)

#: (old index, new index): the plain indexes, not backing a constraint.
INDEXES: tuple[tuple[str, str], ...] = (
    ("ix_call_processes_tenant_id", "ix_assistants_tenant_id"),
    ("ix_call_processes_created_at", "ix_assistants_created_at"),
    ("ix_campaigns_process_id", "ix_campaigns_assistant_id"),
    ("ix_calls_process_id", "ix_calls_assistant_id"),
)

SEQUENCE = ("call_processes_id_seq", "assistants_id_seq")

#: The customer webhook event, as stored: the enum's value.
EVENT = ("call.handed_off", "call.transferred")
#: Tables whose ``event`` column holds a webhook event.
EVENT_COLUMNS = ("webhook_deliveries", "automation_rules", "automation_runs")

#: Why a call on the platform's own voice engine ended, when the agent
#: transferred it.
ENDED_REASON = ("handed-off", "transferred")

#: The agent document's keys in ``runtime_sessions.config``: old → new.
AGENT_KEYS: tuple[tuple[str, str], ...] = (
    ("handoff", "transfer_destinations"),
    ("capture", "structured_outputs"),
    ("process_id", "assistant_id"),
)


def upgrade() -> None:
    op.rename_table(OLD_TABLE, NEW_TABLE)
    op.execute(f"ALTER SEQUENCE {SEQUENCE[0]} RENAME TO {SEQUENCE[1]}")
    for table, old, new in COLUMNS:
        op.alter_column(table, old, new_column_name=new)
    for table, old, new in CONSTRAINTS:
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}")
    for old, new in INDEXES:
        op.execute(f"ALTER INDEX {old} RENAME TO {new}")
    _rewrite_values(EVENT, ENDED_REASON, AGENT_KEYS)


def downgrade() -> None:
    _rewrite_values(
        tuple(reversed(EVENT)),
        tuple(reversed(ENDED_REASON)),
        tuple((new, old) for old, new in AGENT_KEYS),
    )
    for old, new in reversed(INDEXES):
        op.execute(f"ALTER INDEX {new} RENAME TO {old}")
    for table, old, new in reversed(CONSTRAINTS):
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}")
    for table, old, new in reversed(COLUMNS):
        op.alter_column(table, new, new_column_name=old)
    op.execute(f"ALTER SEQUENCE {SEQUENCE[1]} RENAME TO {SEQUENCE[0]}")
    op.rename_table(NEW_TABLE, OLD_TABLE)


def _rewrite_values(
    event: tuple[str, str],
    ended_reason: tuple[str, str],
    agent_keys: tuple[tuple[str, str], ...],
) -> None:
    """Move stored values from one vocabulary to the other.

    Written for both directions: each argument is (from, to).
    """
    old_event, new_event = event
    for table in EVENT_COLUMNS:
        op.execute(f"UPDATE {table} SET event = '{new_event}' WHERE event = '{old_event}'")
    # Deliveries carry the event name in the payload they send, too.
    op.execute(
        f"""
        UPDATE webhook_deliveries
        SET payload = jsonb_set(payload, '{{event}}', to_jsonb('{new_event}'::text))
        WHERE payload->>'event' = '{old_event}'
        """
    )
    # Each organisation's chosen events: a JSON array of event names.
    op.execute(
        f"""
        UPDATE tenant_settings
        SET webhook_events = (
            SELECT jsonb_agg(
                CASE WHEN item = to_jsonb('{old_event}'::text) THEN to_jsonb('{new_event}'::text) ELSE item END
                ORDER BY position
            )
            FROM jsonb_array_elements(webhook_events) WITH ORDINALITY AS listed(item, position)
        )
        WHERE jsonb_typeof(webhook_events) = 'array'
          AND webhook_events @> jsonb_build_array('{old_event}'::text)
        """
    )

    old_reason, new_reason = ended_reason
    op.execute(
        f"UPDATE calls SET provider_ended_reason = '{new_reason}' "
        f"WHERE provider = 'platform' AND provider_ended_reason = '{old_reason}'"
    )
    op.execute(f"UPDATE runtime_sessions SET ended_reason = '{new_reason}' WHERE ended_reason = '{old_reason}'")

    for old_key, new_key in agent_keys:
        op.execute(
            f"""
            UPDATE runtime_sessions
            SET config = jsonb_set(
                config, '{{agent}}',
                (config->'agent') - '{old_key}' || jsonb_build_object('{new_key}', config->'agent'->'{old_key}')
            )
            WHERE jsonb_typeof(config->'agent') = 'object' AND config->'agent' ? '{old_key}'
            """
        )
