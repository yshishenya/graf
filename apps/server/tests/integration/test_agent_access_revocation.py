"""Account-wide exits also disconnect agents, under the runtime database role.

Row-level security turns a revocation in the wrong context into a silent no-op, so every
case checks the stored row. Account merge is covered in test_agent_access_rls.
"""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.fixtures.agent_access import connect, mcp_status
from twobrain_rec_server.auth.account_closure import finalize_account_close
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.cli import agent_access as cli
from twobrain_rec_server.config import Settings
from twobrain_rec_server.db.session import create_engine, create_sessionmaker
from twobrain_rec_server.db.tenant_context import (
    MaintenanceTenantContext,
    TenantDatabaseContext,
    apply_tenant_context,
)

pytest_plugins = (
    "tests.integration.test_rls_postgres_policies",
    "tests.fixtures.agent_access",
)
pytestmark = pytest.mark.strict_rls


def _csrf(graf) -> dict[str, str]:
    graf.client.cookies.set(AUTH_SESSION_COOKIE_NAME, graf.ids["web_token"])
    page = graf.client.get("/settings/agents", headers={"accept": "text/html"}).text
    return {"csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)}


def _reasons(graf) -> list[str | None]:
    rows = graf.sql(
        "select revoke_reason from agent_connections where user_id = :user order by created_at",
        {"user": graf.ids["user_a"]},
    )
    return [row[0] for row in rows]


def _as_someone_else(graf, statement: str, values: dict, *, ended: str | None = None) -> int:
    """One statement as the runtime role, in the request context of another user."""

    async def run() -> int:
        async with graf.sessionmaker() as db:
            await apply_tenant_context(
                db,
                TenantDatabaseContext(
                    organization_id=graf.ids["org_a"],
                    workspace_id=graf.ids["workspace_a"],
                    user_id=uuid4(),
                ),
            )
            if ended:
                await db.execute(
                    text("select set_config('app.agent_ended_membership', :ended, true)"),
                    {"ended": ended},
                )
            result = await db.execute(text(statement), values)
            await db.commit()
            return result.rowcount

    return graf.client.portal.call(run)


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("/settings/account/sessions/revoke-others", "other_sessions_revoked"),
        ("/settings/account/devices/revoke-others", "other_devices_revoked"),
    ],
)
def test_signing_out_everywhere_disconnects_agents(graf, path: str, reason: str) -> None:
    _, tokens = connect(graf)
    form = _csrf(graf)
    assert _reasons(graf) == [None]
    answer = graf.client.post(path, data={**form, "confirm": "1"})
    assert answer.status_code == 303, answer.text
    assert _reasons(graf) == [reason]
    assert mcp_status(graf, tokens["access_token"]) == 401


def test_unlinking_a_sign_in_method_disconnects_agents(graf) -> None:
    identities = [uuid4(), uuid4()]
    for identity_id, provider in zip(identities, ("yandex", "vk"), strict=True):
        graf.sql(
            "insert into external_identities (id, user_id, provider, provider_subject, "
            "is_verified, is_active) values (:id, :user, :provider, :subject, true, true)",
            {
                "id": identity_id,
                "user": graf.ids["user_a"],
                "provider": provider,
                "subject": identity_id.hex,
            },
        )
    connect(graf)
    answer = graf.client.post(
        f"/settings/account/providers/{identities[1]}/unlink", data=_csrf(graf)
    )
    assert answer.headers["location"].endswith("provider_unlink=success"), answer.text
    assert _reasons(graf) == ["sign_in_method_unlinked"]


def test_closing_the_account_disconnects_agents(graf, migrated_postgres_urls) -> None:
    owner = {"ws": graf.ids["workspace_a"], "user": graf.ids["user_a"]}
    # Only the sole owner of a personal workspace may close the account.
    graf.sql("update workspaces set kind = 'personal', owner_user_id = :user where id = :ws", owner)
    graf.sql("delete from workspace_memberships where workspace_id = :ws and user_id <> :user", owner)
    graf.sql(
        "update workspace_memberships set role = 'owner', status = 'active' "
        "where workspace_id = :ws and user_id = :user",
        owner,
    )
    connect(graf)
    answer = graf.client.post(
        "/settings/account/close", data={**_csrf(graf), "confirm_close": "Закрыть аккаунт"}
    )
    assert answer.headers["location"].endswith("account_close=scheduled"), answer.text
    assert _reasons(graf) == ["account_closure"]
    # A program connected during the cooling window goes when the account does.
    connect(graf)
    ((request_id,),) = graf.sql(
        "update account_closure_requests set finalize_at = now() - interval '1 second' "
        "where requested_by_user_id = :user returning id",
        {"user": graf.ids["user_a"]},
    )

    async def finalize() -> None:
        # The probe URL is the maintenance role that the closure reconciler runs under.
        settings = Settings(database_url=migrated_postgres_urls.probe_url)
        engine = create_engine(settings)
        try:
            async with create_sessionmaker(engine, settings)() as db:
                # The same context as workflows/worker.py.
                await apply_tenant_context(
                    db,
                    MaintenanceTenantContext(
                        operation_name="billing_reconciliation",
                        actor_id="graf-maintenance",
                        reason_category="account_close_finalization",
                        feature_area="account",
                    ),
                )
                await finalize_account_close(db, request_id=request_id, now=datetime.now(UTC))
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(finalize())
    assert _reasons(graf) == ["account_closure", "account_closure"]


def test_cleanup_and_revoke_all_from_the_command_line(
    graf, migrated_postgres_urls, monkeypatch
) -> None:
    _, tokens = connect(graf)
    connect(graf)
    old = {"user": graf.ids["user_a"]}
    # One connection was revoked long ago, and one registration was never used.
    graf.sql(
        "update agent_connections set revoked_at = now() - interval '31 days', "
        "revoke_reason = 'user' where id = (select id from agent_connections "
        "where user_id = :user order by created_at desc limit 1)",
        old,
    )
    graf.sql(
        "insert into agent_oauth_clients (client_id, client_name, redirect_uris, created_at) "
        "values ('stale-client', 'Stale', '[]', now() - interval '31 days')"
    )
    graf.sql(
        "update agent_authorization_requests set expires_at = now() - interval '2 days'"
    )

    settings = Settings(database_url=migrated_postgres_urls.probe_url)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)

    def run(command: str) -> dict[str, int]:
        return asyncio.run(cli._run(command))

    removed = run("cleanup")
    assert removed["unused_clients"] >= 1
    assert removed["requests"] >= 2
    assert removed["revoked_secrets"] >= 2
    # The live connection keeps working.
    assert mcp_status(graf, tokens["access_token"]) == 200

    assert run("revoke-all")["revoked_connections"] >= 1
    assert mcp_status(graf, tokens["access_token"]) == 401


@pytest.mark.parametrize(
    "ending",
    [
        "update workspace_memberships set status = 'inactive'",
        "delete from workspace_memberships",
    ],
)
def test_ending_a_membership_ends_the_agents_for_good(graf, ending: str) -> None:
    member = {"ws": graf.ids["workspace_a"], "user": graf.ids["user_a"]}
    where = " where workspace_id = :ws and user_id = :user"
    _, tokens = connect(graf)
    graf.sql(ending + where, member)
    assert _reasons(graf) == ["membership_ended"]
    graf.sql("delete from workspace_memberships" + where, member)
    graf.sql(
        "insert into workspace_memberships (workspace_id, user_id, role, status) "
        "values (:ws, :user, 'member', 'active')",
        member,
    )
    assert mcp_status(graf, tokens["access_token"]) == 401


@pytest.mark.parametrize(
    "ending",
    [
        "update workspace_memberships set status = 'inactive'",
        "delete from workspace_memberships",
    ],
)
def test_ending_someone_elses_membership_ends_their_agents(
    graf, migrated_postgres_urls, ending: str
) -> None:
    """Whoever ends it works in their own context and cannot see the member's connections.
    Today no rule lets an administrator change another member, so the test adds one."""

    async def owner_sql(statement: str) -> None:
        engine = create_engine(Settings(database_url=migrated_postgres_urls.migration_url))
        try:
            async with engine.begin() as conn:
                await conn.execute(text(statement))
        finally:
            await engine.dispose()

    asyncio.run(
        owner_sql(
            "create policy test_admin_changes on workspace_memberships "
            "using (true) with check (true)"
        )
    )
    try:
        connect(graf)
        changed = _as_someone_else(
            graf,
            ending + " where workspace_id = :ws and user_id = :user",
            {"ws": graf.ids["workspace_a"], "user": graf.ids["user_a"]},
        )
        assert changed == 1
        assert _reasons(graf) == ["membership_ended"]
    finally:
        asyncio.run(owner_sql("drop policy test_admin_changes on workspace_memberships"))


def test_no_one_else_can_touch_connections_directly(graf) -> None:
    connect(graf)
    named = f"{graf.ids['workspace_a']}:{graf.ids['user_a']}"
    revoke = "update agent_connections set revoked_at = now()"
    assert _as_someone_else(graf, revoke, {}) == 0
    # Naming the member by hand opens nothing outside the trigger.
    assert _as_someone_else(graf, revoke, {}, ended=named) == 0
    assert _reasons(graf) == [None]


def test_revoke_all_refuses_a_role_that_cannot_see_everyone(graf, monkeypatch) -> None:
    _, tokens = connect(graf)
    monkeypatch.setattr(cli, "get_settings", lambda: graf.client.app.state.settings)
    with pytest.raises(SystemExit, match="maintenance database role"):
        asyncio.run(cli._run("revoke-all"))
    assert mcp_status(graf, tokens["access_token"]) == 200
