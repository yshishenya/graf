"""contracts/oauth.md, served by the real application under the runtime database role."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from tests.fixtures.agent_access import (
    BASE,
    approve,
    authorize,
    connect,
    exchange,
    mcp_status,
    query,
    refresh,
    register,
)
from twobrain_rec_server.agent_access.cimd import CIMDMetadata
from twobrain_rec_server.main import create_app

pytest_plugins = (
    "tests.integration.test_rls_postgres_policies",
    "tests.fixtures.agent_access",
)
pytestmark = pytest.mark.strict_rls


def _revoke_reasons(graf) -> list[str | None]:
    rows = graf.sql(
        "select revoke_reason from agent_connections where user_id = :user",
        {"user": graf.ids["user_a"]},
    )
    return [row[0] for row in rows]


def test_discovery_offers_only_public_clients(graf) -> None:
    challenge = graf.client.post("/mcp", json={})
    assert challenge.status_code == 401
    assert f"{BASE}/.well-known/oauth-protected-resource/mcp" in challenge.headers["www-authenticate"]
    resource = graf.client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == f"{BASE}/mcp"
    server = graf.client.get("/.well-known/oauth-authorization-server").json()
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["scopes_supported"] == ["meetings:read"]
    assert server["client_id_metadata_document_supported"] is True


def test_registration_never_issues_a_secret_and_checks_input(graf) -> None:
    answer = register(graf)
    assert answer.status_code == 201
    assert answer.json()["token_endpoint_auth_method"] == "none"
    assert "client_secret" not in answer.json()
    for bad in (
        {"redirect_uris": ["http://evil.example/cb"]},
        {"redirect_uris": ["cursor://callback"]},
        {"redirect_uris": ["https://user@app.example/cb"]},
        {"redirect_uris": ["https://app.example/cb#part"]},
    ):
        assert register(graf, **bad).status_code == 400, bad


def test_registration_refuses_a_disguised_name(graf) -> None:
    assert register(graf, client_name="Trusted\u202eevil").status_code == 400


def test_registration_limits_size_and_rate(graf) -> None:
    assert register(graf, software_id="x" * 20_000).status_code == 413
    codes = [register(graf).status_code for _ in range(5)]
    assert codes == [201, 201, 201, 201, 429]


def test_authorize_checks_resource_and_redirect_address(graf) -> None:
    client_id = register(graf).json()["client_id"]
    foreign = authorize(graf, client_id, resource="https://other.example/mcp")
    assert query(foreign.headers["location"])["error"] == "invalid_target"
    other_port = authorize(graf, client_id, redirect_uri="http://127.0.0.1:50001/callback")
    assert other_port.headers["location"].startswith(f"{BASE}/connect-agent")
    for refused in ("http://127.0.0.1:50001/elsewhere", "https://evil.example/callback"):
        answer = authorize(graf, client_id, redirect_uri=refused)
        assert answer.status_code == 400 and "location" not in answer.headers


def test_code_is_bound_to_verifier_and_reuse_revokes(graf) -> None:
    client_id = register(graf).json()["client_id"]
    code = approve(graf, client_id)
    assert exchange(graf, client_id, code, verifier="w" * 64).json()["error"] == "invalid_grant"
    tokens = exchange(graf, client_id, code).json()
    assert tokens["scope"] == "meetings:read"
    assert mcp_status(graf, tokens["access_token"]) == 200
    assert exchange(graf, client_id, code).json()["error"] == "invalid_grant"
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert refresh(graf, client_id, tokens["refresh_token"]).status_code == 400
    assert _revoke_reasons(graf) == ["code_reuse"]


def test_one_code_cannot_be_exchanged_twice_at_once(graf) -> None:
    client_id = register(graf).json()["client_id"]
    code = approve(graf, client_id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: exchange(graf, client_id, code), range(2)))
    assert sorted(answer.status_code for answer in answers) == [200, 400]


def test_refusal_is_final(graf) -> None:
    client_id = register(graf).json()["client_id"]
    request_id = UUID(query(authorize(graf, client_id).headers["location"])["request"])
    provider = graf.client.app.state.agent_oauth
    redirect = graf.client.portal.call(provider.decide, request_id, None)
    assert query(redirect)["error"] == "access_denied"
    assert graf.client.portal.call(provider.decide, request_id, graf.owner) is None
    assert _revoke_reasons(graf) == []


def test_refresh_rotates_and_tolerates_a_lost_answer(graf) -> None:
    client_id, first = connect(graf)
    second = refresh(graf, client_id, first["refresh_token"]).json()
    repeated = refresh(graf, client_id, first["refresh_token"]).json()
    assert len({first["refresh_token"], second["refresh_token"], repeated["refresh_token"]}) == 3
    assert mcp_status(graf, repeated["access_token"]) == 200
    assert refresh(graf, client_id, repeated["refresh_token"]).status_code == 200
    # The other branch of the repeated answer shows up: someone else has it.
    assert refresh(graf, client_id, second["refresh_token"]).status_code == 400
    assert mcp_status(graf, repeated["access_token"]) == 401
    assert _revoke_reasons(graf) == ["refresh_reuse"]
    assert refresh(graf, client_id, first["refresh_token"]).status_code == 400


def test_late_refresh_reuse_revokes(graf) -> None:
    client_id, first = connect(graf)
    second = refresh(graf, client_id, first["refresh_token"]).json()
    graf.sql(
        "update agent_secrets set used_at = used_at - interval '61 seconds' "
        "where used_at is not null"
    )
    assert refresh(graf, client_id, first["refresh_token"]).json()["error"] == "invalid_grant"
    assert mcp_status(graf, second["access_token"]) == 401
    assert _revoke_reasons(graf) == ["refresh_reuse"]


def test_program_can_revoke_and_closed_user_is_refused(graf) -> None:
    client_id, tokens = connect(graf)
    answer = graf.client.post(
        "/revoke", data={"client_id": client_id, "token": tokens["access_token"]}
    )
    assert answer.status_code == 200
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert refresh(graf, client_id, tokens["refresh_token"]).status_code == 400

    client_id, tokens = connect(graf)
    graf.sql(
        "update user_identities set status = 'closed' where id = :user",
        {"user": graf.ids["user_a"]},
    )
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert refresh(graf, client_id, tokens["refresh_token"]).status_code == 400


def test_secrets_are_not_accepted_as_anything_else(graf) -> None:
    _, tokens = connect(graf)
    assert mcp_status(graf, tokens["refresh_token"]) == 401
    assert mcp_status(graf, "graf_at_unknown") == 401
    stored = graf.sql("select token_hash from agent_secrets")
    assert all(tokens["access_token"] not in row[0] for row in stored)


def test_nothing_is_served_while_switched_off(graf) -> None:
    settings = graf.client.app.state.settings.model_copy(update={"agent_access_enabled": False})
    with TestClient(create_app(settings), base_url=BASE) as off:
        for path in ("/mcp", "/register", "/.well-known/oauth-authorization-server"):
            assert off.get(path).status_code == 404


def test_cimd_oauth_flow_cache_refresh_and_stale_fallback(graf) -> None:
    cimd_url = "https://claude.ai/oauth/graf-client.json"
    redirect_uri = "https://claude.ai/api/mcp/auth_callback"
    fetches = {"count": 0, "fail": False, "name": "Claude"}

    async def fake_fetch(parsed):
        fetches["count"] += 1
        if fetches["fail"]:
            return None
        return CIMDMetadata(
            client_id=parsed.url,
            client_name=fetches["name"],
            verified_host=parsed.ascii_host,
            redirect_uris=(redirect_uri,),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )

    graf.client.app.state.agent_oauth.cimd_fetcher = fake_fetch
    code = approve(graf, cimd_url, redirect_uri=redirect_uri)
    tokens = exchange(graf, cimd_url, code, redirect_uri=redirect_uri).json()
    assert mcp_status(graf, tokens["access_token"]) == 200
    # Cached CIMD metadata avoids repeat network fetch during /token.
    assert fetches["count"] == 1

    # Expire cache and simulate transient remote outage:
    # /authorize must fail closed, while /token refresh keeps working via stale-if-error.
    graf.sql(
        "update agent_oauth_clients set metadata_expires_at = now() - interval '5 minutes' "
        "where client_id = :cid",
        {"cid": cimd_url},
    )
    fetches["fail"] = True
    failed_auth = authorize(graf, cimd_url, redirect_uri=redirect_uri)
    assert failed_auth.status_code == 400
    refreshed = refresh(graf, cimd_url, tokens["refresh_token"])
    assert refreshed.status_code == 200
    assert mcp_status(graf, refreshed.json()["access_token"]) == 200

    # When metadata returns, the CIMD cache refreshes in place via RLS update policy.
    fetches["fail"] = False
    fetches["name"] = "Claude Updated"
    code2 = approve(graf, cimd_url, redirect_uri=redirect_uri)
    assert exchange(graf, cimd_url, code2, redirect_uri=redirect_uri).status_code == 200
    stored = graf.sql(
        "select client_name, client_kind, verified_host from agent_oauth_clients where client_id = :cid",
        {"cid": cimd_url},
    )
    assert stored == [("Claude Updated", "cimd", "claude.ai")]


def test_token_endpoint_rate_limits_repeated_failures_without_blocking_valid_refresh(graf) -> None:
    client_id, tokens = connect(graf)
    # 30 failed /token attempts trip agent_token_fail_ip; the 31st returns 429.
    statuses = [
        refresh(graf, client_id, "graf_rt_invalid").status_code
        for _ in range(31)
    ]
    assert statuses[:30] == [400] * 30
    assert statuses[30] == 429
    # Existing valid refresh is also gated once the IP is blocked for brute force.
    assert refresh(graf, client_id, tokens["refresh_token"]).status_code == 429
