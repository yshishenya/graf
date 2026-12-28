"""PostgreSQL proof that canceled storage selection history is immutable (F140 SSN8).

Real LOGIN roles ``twobrain_rec_app`` and ``twobrain_rec_maintenance`` run
against the migrated schema with FORCE RLS. Only synthetic rows are used.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from scripts import bootstrap_runtime_database_roles as bootstrap
from tests.integration import test_billing_fair_use_operator as operator_fixtures
from tests.integration.test_rls_postgres_policies import _request_context
from twobrain_rec_server.db.tenant_context import apply_tenant_context_to_connection

# Reuse the real-LOGIN cluster, bootstrap and migration fixtures of the operator suite.
CONTEXT = operator_fixtures.CONTEXT
operator_db = operator_fixtures.operator_db
operator_case = operator_fixtures.operator_case
operator_migrations = operator_fixtures.operator_migrations
MIGRATION = import_module("twobrain_rec_server.db.migrations.versions.0117_storage_cancel_history")
HEAD_REVISION = "0126_bilingual_language_support"
PREVIOUS_REVISION = "0116_retention_scan_maintenance"
CANCEL = "storage_selection_cancel"
REFUSED = "storage selection cancel history is immutable"
RESTRICT_VIOLATION = "23001"
SERVER_ROOT = Path(__file__).resolve().parents[2]

INSERT = """
    INSERT INTO public.billing_operations
        (id, workspace_id, kind, idempotency_key, state, request_snapshot, created_at)
    VALUES (:id, :workspace, :kind, :key, 'succeeded', CAST(:snapshot AS json), :created)
"""
SELECT = "SELECT * FROM public.billing_operations WHERE id = :id"
STATEMENTS = {
    "id": "UPDATE public.billing_operations SET id = :other_id WHERE id = :id",
    "workspace_id": "UPDATE public.billing_operations SET workspace_id = :other_workspace WHERE id = :id",
    "kind": "UPDATE public.billing_operations SET kind = 'storage_schedule' WHERE id = :id",
    "idempotency_key": "UPDATE public.billing_operations SET idempotency_key = :other_key WHERE id = :id",
    "request_snapshot": (
        "UPDATE public.billing_operations SET request_snapshot = CAST(:other_snapshot AS json) WHERE id = :id"
    ),
    "created_at": "UPDATE public.billing_operations SET created_at = :other_created WHERE id = :id",
    "delete": "DELETE FROM public.billing_operations WHERE id = :id",
}


def _roles(case):
    return {
        "app": (case.app, _request_context(case.ids, "a")),
        "maintenance": (case.maintenance, CONTEXT),
    }


def _row(case, kind=CANCEL, *, suffix=None):
    suffix = suffix or uuid4().hex
    created = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    snapshot = {
        "storage_selection_schema": 1,
        "owner_user_id": case.ids["user_a"].hex,
        "selection_version": 3,
        "canceled_capacity_bytes": 10_000_000_000,
    }
    return {
        "id": uuid4(),
        "workspace": case.ids["workspace_a"],
        "kind": kind,
        "key": f"storage-cancel:{case.ids['workspace_a'].hex}:{suffix}",
        "snapshot": json.dumps(snapshot),
        "created": created,
        "other_id": uuid4(),
        "other_workspace": case.ids["workspace_b"],
        "other_key": f"changed:{suffix}",
        "other_snapshot": json.dumps({**snapshot, "canceled_capacity_bytes": 5_000_000_000}),
        "other_created": created + timedelta(days=1),
    }


async def _insert(engine, context, values):
    async with engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, context)
        await conn.execute(text(INSERT), values)


async def _owner_row(case, row_id):
    async with case.owner.connect() as conn:
        found = (await conn.execute(text(SELECT), {"id": row_id})).mappings().one_or_none()
        return dict(found) if found else None


async def _run(engine, context, sql, values):
    async with engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, context)
        return await conn.execute(text(sql), values)


async def _refused(engine, context, sql, values):
    with pytest.raises(DBAPIError) as rejected:
        await _run(engine, context, sql, values)
    assert rejected.value.orig.sqlstate == RESTRICT_VIOLATION
    assert REFUSED in str(rejected.value.orig)


@pytest.mark.strict_rls
@pytest.mark.asyncio
async def test_runtime_roles_cannot_change_or_delete_canceled_selection_source(operator_case):
    c = operator_case
    for label, (engine, context) in _roles(c).items():
        values = _row(c, suffix=label)
        await _insert(engine, context, values)  # INSERT stays allowed for both roles.
        before = await _owner_row(c, values["id"])
        assert before is not None and before["kind"] == CANCEL
        for name, sql in STATEMENTS.items():
            await _refused(engine, context, sql, values)
            assert await _owner_row(c, values["id"]) == before, (label, name)

        # Writing the same values and a semantically equal JSON text is not a change.
        await _run(
            engine,
            context,
            "UPDATE public.billing_operations SET kind = kind, created_at = created_at"
            " WHERE id = :id",
            values,
        )
        reordered = json.dumps(
            dict(reversed(list(json.loads(values["snapshot"]).items()))), indent=2
        )
        await _run(
            engine,
            context,
            "UPDATE public.billing_operations"
            " SET request_snapshot = CAST(:reordered AS json) WHERE id = :id",
            {**values, "reordered": reordered},
        )

        # Legitimate lifecycle columns stay writable.
        expires = datetime(2026, 12, 2, tzinfo=UTC)
        await _run(
            engine,
            context,
            """
            UPDATE public.billing_operations
            SET state = 'unknown', provider_id = 'synthetic-provider',
                provider_key_expires_at = :expires, updated_at = :expires
            WHERE id = :id
        """,
            {**values, "expires": expires},
        )
        after = await _owner_row(c, values["id"])
        assert (after["state"], after["provider_id"], after["updated_at"]) == (
            "unknown",
            "synthetic-provider",
            expires,
        )
        for column in MIGRATION.FROZEN_COLUMNS:
            if column != "request_snapshot":
                assert after[column] == before[column], (label, column)
        assert json.loads(json.dumps(after["request_snapshot"])) == json.loads(values["snapshot"])


@pytest.mark.strict_rls
@pytest.mark.asyncio
async def test_other_operation_kinds_keep_their_lifecycle_and_cannot_become_cancel_source(
    operator_case,
):
    c = operator_case
    for label, (engine, context) in _roles(c).items():
        for kind in ("storage_schedule", "renewal", "initial_checkout"):
            values = _row(c, kind, suffix=f"{label}-{kind}")
            await _insert(engine, context, values)
            await _run(
                engine,
                context,
                """
                UPDATE public.billing_operations
                SET kind = 'storage_upgrade', idempotency_key = :other_key, created_at = :other_created,
                    request_snapshot = CAST(:other_snapshot AS json), state = 'canceled'
                WHERE id = :id
            """,
                values,
            )
            # Entering the protected class by UPDATE is refused; the row stays what it was.
            before = await _owner_row(c, values["id"])
            await _refused(
                engine,
                context,
                f"UPDATE public.billing_operations SET kind = '{CANCEL}' WHERE id = :id",
                values,
            )
            assert await _owner_row(c, values["id"]) == before
            await _run(engine, context, STATEMENTS["delete"], values)
            assert await _owner_row(c, values["id"]) is None


@pytest.mark.strict_rls
@pytest.mark.asyncio
async def test_schema_owner_and_replica_mode_cannot_bypass_the_guard(operator_case):
    c = operator_case
    values = _row(c)
    await _insert(c.app, _request_context(c.ids, "a"), values)
    before = await _owner_row(c, values["id"])
    async with c.owner.connect() as conn:
        assert (
            await conn.scalar(
                text(
                    "SELECT tgenabled::text || ',' || tgtype::text FROM pg_trigger"
                    " WHERE tgname = :name AND tgrelid = 'public.billing_operations'::regclass"
                ),
                {"name": MIGRATION.TRIGGER},
            )
            == "A,27"
        )  # ENABLE ALWAYS, ROW BEFORE UPDATE OR DELETE
    for engine, _context in ((c.owner, None),):
        for name in ("delete", "request_snapshot"):
            with pytest.raises(DBAPIError) as rejected:
                async with engine.begin() as conn:
                    await conn.execute(text("SET LOCAL session_replication_role = replica"))
                    await conn.execute(text(STATEMENTS[name]), values)
            assert REFUSED in str(rejected.value.orig)
    for engine, _context in _roles(c).values():
        async with engine.connect() as conn:
            with pytest.raises(DBAPIError):  # The runtime roles may not switch triggers off.
                await conn.execute(text("SET session_replication_role = replica"))
    assert await _owner_row(c, values["id"]) == before


@pytest.mark.strict_rls
@pytest.mark.asyncio
async def test_bootstrap_rejects_a_weakened_or_missing_guard(operator_case):
    c = operator_case
    trigger, function = MIGRATION.TRIGGER, MIGRATION.FUNCTION
    table = "public.billing_operations"
    enable = f"ALTER TABLE {table} ENABLE ALWAYS TRIGGER {trigger}"
    create_function = (
        "CREATE OR REPLACE FUNCTION public.{name}() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER "
        "SET search_path = pg_catalog, pg_temp AS $function${body}$function$"
    )
    create_trigger = (
        f"CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW "
        f"EXECUTE FUNCTION public.{function}()"
    )
    damages = [
        ([f"ALTER TABLE {table} DISABLE TRIGGER {trigger}"], [enable], "guard is unsafe"),
        ([f"ALTER TABLE {table} ENABLE TRIGGER {trigger}"], [enable], "guard is unsafe"),
        ([f"DROP TRIGGER {trigger} ON {table}"], [create_trigger, enable], "guard is missing"),
        (
            [create_function.format(name=function, body=" BEGIN RETURN NEW; END ")],
            [create_function.format(name=function, body=MIGRATION.FUNCTION_BODY)],
            "guard function is unsafe",
        ),
        (
            [f"GRANT TRIGGER ON {table} TO twobrain_rec_app"],
            [f"REVOKE TRIGGER ON {table} FROM twobrain_rec_app"],
            "runtime privilege is unsafe",
        ),
    ]
    await bootstrap._bootstrap()  # The undamaged guard passes the bootstrap proof.
    for damage, repair, expected in damages:
        async with c.owner.begin() as conn:
            for statement in damage:
                await conn.execute(text(statement))
        with pytest.raises(RuntimeError, match=expected):
            await bootstrap._bootstrap()
        async with c.owner.begin() as conn:
            for statement in repair:
                await conn.execute(text(statement))
        await bootstrap._bootstrap()


@pytest.mark.strict_rls
@pytest.mark.asyncio
async def test_migration_round_trip_removes_and_restores_the_guard_without_touching_rows(
    operator_case,
    operator_migrations,
):
    c = operator_case
    values = _row(c)
    await _insert(c.maintenance, CONTEXT, values)
    before = await _owner_row(c, values["id"])
    catalog = """
        SELECT
            (SELECT count(*) FROM pg_trigger WHERE tgname = :trigger AND NOT tgisinternal),
            (SELECT count(*) FROM pg_proc WHERE proname = :function AND pronamespace = 'public'::regnamespace),
            (SELECT version_num FROM public.alembic_version)
    """
    names = {"trigger": MIGRATION.TRIGGER, "function": MIGRATION.FUNCTION}

    async def state():
        async with c.owner.connect() as conn:
            return tuple((await conn.execute(text(catalog), names)).one())

    assert await state() == (1, 1, HEAD_REVISION)
    for _ in range(2):  # Repeating the round trip must be stable.
        await operator_migrations("downgrade", PREVIOUS_REVISION)
        assert await state() == (0, 0, PREVIOUS_REVISION)
        assert await _owner_row(c, values["id"]) == before
        await operator_migrations("upgrade", "head")
        assert await state() == (1, 1, HEAD_REVISION)
        assert await _owner_row(c, values["id"]) == before
        await _refused(c.app, _request_context(c.ids, "a"), STATEMENTS["request_snapshot"], values)
        await _refused(c.maintenance, CONTEXT, STATEMENTS["delete"], values)
    assert await _owner_row(c, values["id"]) == before


def test_there_is_a_single_migration_head_and_it_is_the_cancel_history_guard() -> None:
    config = Config(str(SERVER_ROOT / "alembic.ini"))
    config.set_main_option(
        "script_location", str(SERVER_ROOT / "src/twobrain_rec_server/db/migrations")
    )
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == [HEAD_REVISION]
    current = scripts.get_revision(HEAD_REVISION)
    walked: list[str] = []
    while current is not None and current.revision != MIGRATION.revision:
        walked.append(current.revision)
        current = scripts.get_revision(current.down_revision) if isinstance(current.down_revision, str) else None
    assert current is not None and current.revision == MIGRATION.revision, (
        f"{HEAD_REVISION} must descend linearly from {MIGRATION.revision} (walked {walked})"
    )
    assert MIGRATION.down_revision == PREVIOUS_REVISION
    assert scripts.get_revision(MIGRATION.revision).down_revision == PREVIOUS_REVISION
