"""protect canceled storage selection history inside PostgreSQL

Revision ID: 0117_storage_cancel_history
Revises: 0116_retention_scan_maintenance
Create Date: 2026-12-12

The confirmation e-mail for a canceled storage selection is built from one
``billing_operations`` row of ``kind = 'storage_selection_cancel'``. Its
identity and historical fields must not change after the row is written, no
matter which runtime role (``twobrain_rec_app`` or ``twobrain_rec_maintenance``)
holds the connection. Only these rows are protected; every other operation kind
keeps its ordinary lifecycle.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0117_storage_cancel_history"
down_revision: str | None = "0116_retention_scan_maintenance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROTECTED_KIND = "storage_selection_cancel"
FUNCTION = "rec_guard_storage_selection_cancel"
TRIGGER = "billing_operations_storage_cancel_history"
TABLE = "billing_operations"
# Columns frozen for a protected row. ``state``, ``provider_id``,
# ``provider_key_expires_at`` and ``updated_at`` stay writable.
FROZEN_COLUMNS = (
    "id",
    "workspace_id",
    "kind",
    "idempotency_key",
    "request_snapshot",
    "created_at",
)

FUNCTION_BODY = f"""
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.kind = '{PROTECTED_KIND}' THEN
            RAISE EXCEPTION 'storage selection cancel history is immutable: delete refused'
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.kind = '{PROTECTED_KIND}' THEN
        IF NEW.id IS DISTINCT FROM OLD.id
            OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
            OR NEW.kind IS DISTINCT FROM OLD.kind
            OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
            OR NEW.request_snapshot::jsonb IS DISTINCT FROM OLD.request_snapshot::jsonb
            OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'storage selection cancel history is immutable: update refused'
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSIF NEW.kind = '{PROTECTED_KIND}' THEN
        RAISE EXCEPTION 'storage selection cancel history is immutable: kind cannot be assigned by update'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
"""


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        f"""
        CREATE FUNCTION public.{FUNCTION}() RETURNS trigger
        LANGUAGE plpgsql
        SECURITY INVOKER
        SET search_path = pg_catalog, pg_temp
        AS $function${FUNCTION_BODY}$function$
        """
    )
    op.execute(f"REVOKE ALL ON FUNCTION public.{FUNCTION}() FROM PUBLIC")
    op.execute(
        f"""
        CREATE TRIGGER {TRIGGER}
        BEFORE UPDATE OR DELETE ON public.{TABLE}
        FOR EACH ROW EXECUTE FUNCTION public.{FUNCTION}()
        """
    )
    # The runtime roles must not be able to bypass the guard through
    # ``session_replication_role = replica``.
    op.execute(f"ALTER TABLE public.{TABLE} ENABLE ALWAYS TRIGGER {TRIGGER}")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(f"DROP TRIGGER IF EXISTS {TRIGGER} ON public.{TABLE}")
    op.execute(f"DROP FUNCTION IF EXISTS public.{FUNCTION}()")
