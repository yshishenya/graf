"""Agent connections are private to their user; every other path is explicit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_rls_postgres_policies import (
    _exact_app_role_engine,
    _request_context,
    _seed_probe_rows,
)
from twobrain_rec_server.db.tenant_context import (
    AccountMergeTenantContext,
    AgentAccessLookupContext,
    AuthProviderUnlinkContext,
    MaintenanceTenantContext,
    apply_tenant_context_to_connection,
)

pytest_plugins = ("tests.integration.test_rls_postgres_policies",)
# Imported fixtures do not inherit the plugin module's cluster-wide role marker.
pytestmark = pytest.mark.strict_rls

MAINTENANCE = MaintenanceTenantContext(
    operation_name="agent_access_maintenance",
    actor_id="test_agent_access_rls",
    reason_category="rls_probe",
    feature_area="security",
)
TABLES = ("agent_oauth_clients", "agent_authorization_requests", "agent_connections", "agent_secrets")


async def _seed(engine: AsyncEngine) -> dict:
    """One connection with one secret for each of two unrelated users."""
    ids = await _seed_probe_rows(engine)
    async with engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, MAINTENANCE)
        for label in ("a", "b"):
            ids[f"client_{label}"] = str(uuid4())
            ids[f"request_{label}"] = uuid4()
            ids[f"connection_{label}"] = uuid4()
            ids[f"hash_{label}"] = sha256(uuid4().bytes).hexdigest()
            values = {
                "client": ids[f"client_{label}"],
                "request": ids[f"request_{label}"],
                "connection": ids[f"connection_{label}"],
                "hash": ids[f"hash_{label}"],
                "org": ids[f"org_{label}"],
                "workspace": ids[f"workspace_{label}"],
                "user": ids[f"user_{label}"],
                "expires": datetime.now(UTC) + timedelta(minutes=10),
            }
            for statement in (
                "insert into agent_oauth_clients (client_id, client_name, redirect_uris) "
                "values (:client, 'Agent', '[]')",
                "insert into agent_authorization_requests (id, client_id, redirect_uri, "
                "redirect_uri_provided_explicitly, code_challenge, resource, scopes, expires_at) "
                "values (:request, :client, 'http://127.0.0.1/cb', true, 'c', 'r', 'meetings:read', :expires)",
                "insert into agent_connections (id, organization_id, workspace_id, user_id, "
                "client_id, client_name) values (:connection, :org, :workspace, :user, :client, 'Agent')",
                "insert into agent_secrets (token_hash, kind, connection_id, organization_id, "
                "workspace_id, user_id, client_id, scopes, resource) values (:hash, 'refresh', "
                ":connection, :org, :workspace, :user, :client, 'meetings:read', 'r')",
            ):
                await conn.execute(text(statement), values)
    return ids


async def _visible(engine: AsyncEngine, context, table: str, column: str, value) -> int:
    async with engine.connect() as conn:
        if context is not None:
            await apply_tenant_context_to_connection(conn, context)
        return await conn.scalar(
            text(f"select count(*) from {table} where {column} = :value"), {"value": value}
        )


async def _revoke(engine: AsyncEngine, context, connection_id: UUID) -> int:
    async with engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, context)
        result = await conn.execute(
            text("update agent_connections set revoked_at = now() where id = :id"),
            {"id": connection_id},
        )
        return result.rowcount


@pytest.mark.asyncio
async def test_owner_sees_and_revokes_from_another_workspace_even_after_losing_membership(
    migrated_postgres_urls,
    rls_engine: AsyncEngine,
) -> None:
    ids = await _seed(rls_engine)
    elsewhere = _request_context(ids, "a")
    # The same user, currently working in an unrelated workspace.
    elsewhere = type(elsewhere)(
        organization_id=ids["org_b"],
        workspace_id=ids["workspace_b"],
        user_id=ids["user_a"],
        context_kind="request",
    )
    async with rls_engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, MAINTENANCE)
        await conn.execute(
            text("update workspace_memberships set status='inactive' where user_id=:user"),
            {"user": ids["user_a"]},
        )

    async with _exact_app_role_engine(migrated_postgres_urls.migration_url) as app:
        for table, column, key in (
            ("agent_connections", "id", "connection"),
            ("agent_secrets", "token_hash", "hash"),
        ):
            assert await _visible(app, elsewhere, table, column, ids[f"{key}_a"]) == 1
            assert await _visible(app, elsewhere, table, column, ids[f"{key}_b"]) == 0
            assert await _visible(app, None, table, column, ids[f"{key}_a"]) == 0
        assert await _revoke(app, elsewhere, ids["connection_b"]) == 0
        assert await _revoke(app, elsewhere, ids["connection_a"]) == 1

        with pytest.raises(DBAPIError):
            async with app.begin() as conn:
                await apply_tenant_context_to_connection(conn, elsewhere)
                await conn.execute(
                    text(
                        "insert into agent_connections (id, organization_id, workspace_id, "
                        "user_id, client_id, client_name) values (:id, :org, :ws, :user, :client, 'x')"
                    ),
                    {
                        "id": uuid4(),
                        "org": ids["org_b"],
                        "ws": ids["workspace_b"],
                        "user": ids["user_b"],
                        "client": ids["client_b"],
                    },
                )


@pytest.mark.asyncio
async def test_lookup_before_sign_in_shows_only_the_known_row(
    migrated_postgres_urls,
    rls_engine: AsyncEngine,
) -> None:
    ids = await _seed(rls_engine)
    known = (
        ("agent_secrets", "token_hash", "hash"),
        ("agent_oauth_clients", "client_id", "client"),
        ("agent_authorization_requests", "id", "request"),
    )

    async with _exact_app_role_engine(migrated_postgres_urls.migration_url) as app:
        for table, column, key in known:
            lookup = AgentAccessLookupContext(str(ids[f"{key}_a"]))
            assert await _visible(app, lookup, table, column, ids[f"{key}_a"]) == 1
            assert await _visible(app, lookup, table, column, ids[f"{key}_b"]) == 0
            assert await _visible(app, None, table, column, ids[f"{key}_a"]) == 0
        # A secret lookup never opens the connection itself and never changes the secret.
        lookup = AgentAccessLookupContext(ids["hash_a"])
        assert await _visible(app, lookup, "agent_connections", "id", ids["connection_a"]) == 0
        async with app.begin() as conn:
            await apply_tenant_context_to_connection(conn, lookup)
            result = await conn.execute(text("update agent_secrets set used_at = now()"))
            assert result.rowcount == 0


@pytest.mark.asyncio
async def test_provider_unlink_merge_and_closure_paths_revoke(
    migrated_postgres_urls,
    rls_engine: AsyncEngine,
) -> None:
    ids = await _seed(rls_engine)
    intent_id, identity_id, callback_id = uuid4(), uuid4(), uuid4()
    values = {
        "id": intent_id,
        "identity": identity_id,
        "callback": callback_id,
        "session": ids["session_a"],
        "ws": ids["workspace_a"],
        "survivor": ids["user_a"],
        "source": ids["user_b"],
        "email": f"{uuid4().hex}@example.test",
        "nonce": uuid4().hex,
        "expires": datetime.now(UTC) + timedelta(minutes=10),
    }
    async with rls_engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, MAINTENANCE)
        for statement in (
            "insert into external_identities (id, user_id, provider, provider_subject, email, "
            "is_verified, is_active) values (:identity, :source, 'email', :email, :email, true, true)",
            "insert into auth_callback_states (id, provider, workspace_id, state_nonce, "
            "expected_state, result, used_at, expires_at, verified_external_identity_id) values "
            "(:callback, 'email', :ws, :nonce, 'consumed', 'completed', now(), :expires, :identity)",
            "insert into account_merge_intents (id, workspace_id, survivor_user_id, source_user_id, "
            "initiating_auth_session_id, source_external_identity_id, proof_callback_state_id, "
            "email_proof_state, oauth_proof_state, policy_version, status, expires_at) values "
            "(:id, :ws, :survivor, :source, :session, :identity, :callback, 'verified', 'verified', "
            "1, 'preview_ready', :expires)",
        ):
            await conn.execute(text(statement), values)
    unlink = AuthProviderUnlinkContext(
        workspace_id=ids["workspace_a"], organization_id=ids["org_a"], user_id=ids["user_a"]
    )
    merge = AccountMergeTenantContext(
        intent_id=intent_id,
        workspace_id=ids["workspace_a"],
        survivor_user_id=ids["user_a"],
        source_user_id=ids["user_b"],
    )

    async with _exact_app_role_engine(migrated_postgres_urls.migration_url) as app:
        assert await _revoke(app, unlink, ids["connection_b"]) == 0
        assert await _revoke(app, unlink, ids["connection_a"]) == 1
        unproven = AccountMergeTenantContext(
            intent_id=uuid4(),
            workspace_id=ids["workspace_a"],
            survivor_user_id=ids["user_a"],
            source_user_id=ids["user_b"],
        )
        assert await _revoke(app, unproven, ids["connection_b"]) == 0
        assert await _revoke(app, merge, ids["connection_b"]) == 1
    # Account closure runs in the maintenance worker.
    assert await _revoke(rls_engine, MAINTENANCE, ids["connection_b"]) == 1


@pytest.mark.asyncio
async def test_only_maintenance_cleans_up_and_revokes_everything(
    migrated_postgres_urls,
    rls_engine: AsyncEngine,
) -> None:
    ids = await _seed(rls_engine)

    async with _exact_app_role_engine(migrated_postgres_urls.migration_url) as app:
        forged = {
            "app.context_kind": "maintenance",
            "app.maintenance_operation": "agent_access_maintenance",
            "app.maintenance_actor": "x",
            "app.maintenance_reason": "x",
            "app.maintenance_feature_area": "x",
        }
        async with app.connect() as conn:
            for name, value in forged.items():
                await conn.execute(text("select set_config(:n, :v, true)"), {"n": name, "v": value})
            for table in TABLES:
                assert await conn.scalar(text(f"select count(*) from {table}")) == 0

    async with rls_engine.begin() as conn:
        await apply_tenant_context_to_connection(conn, MAINTENANCE)
        revoked = await conn.execute(
            text("update agent_connections set revoked_at = now() where revoked_at is null")
        )
        assert revoked.rowcount >= 2
        for table, column, key in (
            ("agent_secrets", "token_hash", "hash"),
            ("agent_connections", "id", "connection"),
            ("agent_authorization_requests", "id", "request"),
            ("agent_oauth_clients", "client_id", "client"),
        ):
            deleted = await conn.execute(
                text(f"delete from {table} where {column} = :value"), {"value": ids[f"{key}_a"]}
            )
            assert deleted.rowcount == 1


@pytest.mark.asyncio
async def test_tables_force_row_security(rls_engine: AsyncEngine) -> None:
    async with rls_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "select relname from pg_class where relname = any(:names) "
                "and relrowsecurity and relforcerowsecurity"
            ),
            {"names": list(TABLES)},
        )
        assert sorted(row[0] for row in rows) == sorted(TABLES)


@pytest.mark.asyncio
async def test_cimd_refresh_policy_updates_only_matching_cimd_row(
    migrated_postgres_urls,
    rls_engine: AsyncEngine,
) -> None:
    ids = await _seed(rls_engine)
    cimd_id = f"https://claude.ai/oauth/{uuid4()}.json"
    async with _exact_app_role_engine(migrated_postgres_urls.migration_url) as app:
        # Insert CIMD row under its own lookup key.
        async with app.begin() as conn:
            await apply_tenant_context_to_connection(conn, AgentAccessLookupContext(cimd_id))
            await conn.execute(
                text(
                    "insert into agent_oauth_clients "
                    "(client_id, client_kind, client_name, verified_host, redirect_uris) "
                    "values (:cid, 'cimd', 'Claude', 'claude.ai', '[\"https://claude.ai/cb\"]')"
                ),
                {"cid": cimd_id},
            )
            updated = await conn.execute(
                text("update agent_oauth_clients set client_name = 'Claude v2' where client_id = :cid"),
                {"cid": cimd_id},
            )
            assert updated.rowcount == 1
            # Cannot switch a CIMD row into a DCR row.
            with pytest.raises(DBAPIError):
                await conn.execute(
                    text("update agent_oauth_clients set client_kind = 'dcr' where client_id = :cid"),
                    {"cid": cimd_id},
                )

        # DCR rows remain immutable under lookup context.
        async with app.begin() as conn:
            await apply_tenant_context_to_connection(conn, AgentAccessLookupContext(ids["client_a"]))
            dcr_update = await conn.execute(
                text("update agent_oauth_clients set client_name = 'Tampered' where client_id = :cid"),
                {"cid": ids["client_a"]},
            )
            assert dcr_update.rowcount == 0
