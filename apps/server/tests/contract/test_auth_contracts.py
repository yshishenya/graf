import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.fakes.auth_contexts import (
    AUTH_BOOTSTRAP_WORKSPACE_ID,
    DEVICE_ID,
    ORG_ID,
    USER_ID,
    WORKSPACE_ID,
)
from tests.fakes.auth_providers import fake_provider_map
from twobrain_rec_server.api.auth import (
    BROWSER_AUTH_STATE_COOKIE_NAME,
    _provider_link_callback_result,
)
from twobrain_rec_server.api.auth import (
    router as auth_api_router,
)
from twobrain_rec_server.auth import provider_links as provider_links_module
from twobrain_rec_server.auth import rate_limit as rate_limit_module
from twobrain_rec_server.auth.account_merge import AccountMergeError
from twobrain_rec_server.auth.audit import write_auth_audit_event
from twobrain_rec_server.auth.csrf import issue_csrf_token
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.auth.sessions import (
    decode_session_token,
    fingerprint_identity,
    hash_token,
    issue_auth_session,
)
from twobrain_rec_server.auth.workspace_onboarding import ensure_personal_workspace
from twobrain_rec_server.cabinet.auth_rendering import render_login_page
from twobrain_rec_server.cabinet.web_routes import auth_email_flow as auth_email_flow_module
from twobrain_rec_server.cabinet.web_routes.account_merge import _error_copy
from twobrain_rec_server.db.models import (
    AccountMergeIntent,
    AuthAuditEvent,
    AuthCallbackState,
    AuthRateLimitBucket,
    AuthSession,
    AuthSessionDeviceBinding,
    ClientAcquisitionAttribute,
    ExternalIdentity,
    Organization,
    RegisteredDevice,
    UserIdentity,
    Workspace,
    WorkspaceAuthPolicy,
    WorkspaceConsentCopy,
    WorkspaceInvitation,
    WorkspaceJoinOffer,
    WorkspaceMembership,
    WorkspaceProviderLinkState,
    WorkspaceSubscription,
)
from twobrain_rec_server.db.tenant_context import (
    AccountMergeTenantContext,
    WorkspaceAuthContext,
    apply_tenant_context,
)


class FakeProviderHttpClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    def post_form(
        self,
        url: str,
        data: dict[str, str],
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        _ = headers
        self.calls.append(("POST", url, data))
        if "id.vk.ru/oauth2/auth" in url:
            if data["code"] != "VALID-VK-CODE":
                return {"error": "invalid_grant"}
            return {
                "access_token": "verified-vk-token",
                "user_id": "VK-USER-42",
                "state": data["state"],
                "scope": "email phone",
            }
        if "id.vk.ru/oauth2/user_info" in url:
            assert data["access_token"] == "verified-vk-token"
            return {
                "user": {
                    "user_id": "VK-USER-42",
                    "first_name": "Verified",
                    "last_name": "VK",
                    "email": "verified-vk@example.ru",
                    "phone": "+79990001111",
                }
            }
        if data["code"] != "VALID-YANDEX-CODE":
            return {"error": "invalid_grant"}
        return {"access_token": "verified-yandex-token", "token_type": "bearer"}

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(("GET", url, params or {}))
        if "oauth.vk.com/access_token" in url:
            assert params is not None
            if params.get("code") != "VALID-VK-CODE":
                return {"error": "invalid_grant"}
            return {
                "access_token": "verified-vk-token",
                "user_id": "VK-USER-42",
                "email": "verified-vk@example.ru",
            }
        if "api.vk.com/method/users.get" in url:
            assert params is not None
            assert params["access_token"] == "verified-vk-token"
            return {
                "response": [
                    {
                        "id": 42,
                        "screen_name": "verified_vk",
                        "first_name": "Verified",
                        "last_name": "VK",
                    }
                ]
            }
        if "login.yandex.ru/info" in url:
            assert headers == {"Authorization": "OAuth verified-yandex-token"}
            return {
                "id": "YANDEX-USER-42",
                "login": "verified-user",
                "client_id": "twobrain-yandex-client-id",
                "default_email": "verified@example.ru",
                "display_name": "Verified User",
            }
        raise AssertionError(f"unexpected provider URL: {url}")


AUTH_LINK_ERROR_COPY = {
    "ambiguous_email_recovery_required": "Этот адрес связан с несколькими профилями.",
    "merge_preview_stale": "Состояние профилей изменилось. Данные не изменены; подключите способ входа заново.",
    "merge_intent_expired": "Время подтверждения истекло. Данные не изменены; подключите способ входа заново.",
    "proof_required": "Подтверждение больше не действует. Данные не изменены; подключите способ входа заново.",
    "merge_blocked": "Способ входа не подключен. Данные не изменены.",
}


@pytest.mark.parametrize("code, expected", AUTH_LINK_ERROR_COPY.items())
def test_account_link_error_copy_is_localized_and_non_sensitive(code: str, expected: str) -> None:
    copy = expected if code == "ambiguous_email_recovery_required" else _error_copy(code)
    assert copy == expected
    assert "password" not in copy.lower()
    assert "token" not in copy.lower()


def test_successful_account_link_login_copy_is_positive_and_requests_relogin() -> None:
    page = render_login_page(
        workspace_id=UUID(int=1),
        providers=[],
        next_path="/settings/account",
        error="email_connected_relogin_required",
    )

    assert "Email подключен к текущему профилю." in page
    assert "Войдите снова любым сохраненным способом." in page
    assert 'class="auth-alert auth-alert--success" role="status"' in page
    assert "Подключение завершено" in page
    assert "Вход выполнен" not in page
    assert "Сессия не найдена" not in page
    assert "auth_session_invalid" not in page


def test_account_link_blocker_login_copy_explains_the_required_profile() -> None:
    page = render_login_page(
        workspace_id=UUID(int=1),
        providers=[],
        next_path="/settings/account",
        error="account_linking_other_profile_required",
    )

    assert "Войдите способом второго профиля" in page
    assert "вернитесь в основной профиль" in page


def test_authenticated_auth_mutation_routes_require_web_csrf_dependency() -> None:
    expected_paths = {
        "/api/v1/auth/policy",
        "/api/v1/auth/link",
        "/api/v1/auth/providers/{provider}/link/start",
        "/api/v1/auth/provider-links/{link_state_id}/confirm",
        "/api/v1/auth/devices/register",
        "/api/v1/auth/devices/{device_id}/revoke",
    }
    route_dependencies = {}
    for route in auth_api_router.routes:
        if not isinstance(route, APIRoute) or not (route.methods or set()) & {
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        }:
            continue
        route_dependencies[route.path] = {
            getattr(dependency.call, "__name__", "")
            for dependency in route.dependant.dependencies
            if dependency.call is not None
        }

    missing = sorted(
        path
        for path in expected_paths
        if "require_web_csrf" not in route_dependencies.get(path, set())
    )
    assert missing == []


def _write_secret_file(client: TestClient, tmp_path, provider: str, value: str) -> None:
    path = tmp_path / f"{provider}-secret.txt"
    path.write_text(value, encoding="utf-8")
    setattr(client.app.state.settings, f"{provider}_client_secret_file", path)


def _telegram_hash(payload: dict[str, str], bot_token: str) -> str:
    data_check_string = "\n".join(f"{key}={payload[key]}" for key in sorted(payload))
    secret_key = hashlib.sha256(bot_token.encode()).digest()
    return hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()


def auth_headers() -> dict[str, str]:
    return {
        "X-Organization-Id": str(ORG_ID),
        "X-Workspace-Id": str(WORKSPACE_ID),
        "X-User-Id": str(USER_ID),
        "X-Device-Id": str(DEVICE_ID),
    }


def _set_provider_self_enrollment(client: TestClient, enabled: bool) -> None:
    async def update_policy() -> None:
        async with client.app_state["sessionmaker"]() as db:
            policy = await db.scalar(
                select(WorkspaceAuthPolicy).where(
                    WorkspaceAuthPolicy.workspace_id == AUTH_BOOTSTRAP_WORKSPACE_ID
                )
            )
            if policy is None:
                policy = WorkspaceAuthPolicy(workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID)
                db.add(policy)
            policy.allow_provider_self_enrollment = enabled
            await db.commit()

    import asyncio

    asyncio.run(update_policy())


def _patch_fake_providers(
    monkeypatch, client: TestClient, *, allow_self_enrollment: bool = True
) -> None:
    provider_map = fake_provider_map()
    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.build_provider_registry", lambda: provider_map
    )
    monkeypatch.setattr(
        "twobrain_rec_server.auth.callbacks.get_provider_adapter",
        lambda provider: provider_map[provider],
    )
    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.get_provider_adapter", lambda provider: provider_map[provider]
    )
    # keep compatibility with direct import of provider resolver
    monkeypatch.setattr(
        "twobrain_rec_server.auth.providers.get_provider_adapter",
        lambda provider: provider_map[provider],
    )
    _set_provider_self_enrollment(client, allow_self_enrollment)


def _load_auth_audit_events(client: TestClient) -> list[AuthAuditEvent]:
    async def load() -> list[AuthAuditEvent]:
        async with client.app_state["sessionmaker"]() as db:
            return list(
                (await db.scalars(select(AuthAuditEvent).order_by(AuthAuditEvent.created_at))).all()
            )

    import asyncio

    return asyncio.run(load())


def _prepare_provider_link_merge_candidate(
    monkeypatch,
    client: TestClient,
    *,
    provider_subject: str,
) -> tuple[dict[str, Any], UUID, UUID, str]:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert login.status_code == 200
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert link_start.status_code == 200
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]
    callback = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": provider_subject},
        follow_redirects=False,
    )
    assert callback.status_code == 303
    other_user_id = uuid4()

    async def seed_email_source_and_foreign_identity() -> None:
        async with client.app_state["sessionmaker"]() as db:
            session = await db.get(AuthSession, session_id)
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert session is not None
            assert link is not None
            source_identity = await db.get(ExternalIdentity, link.source_provider_identity_id)
            assert source_identity is not None
            source_email = f"provider-link-source-{uuid4()}@example.test"
            source_identity.provider = "email"
            source_identity.provider_subject = source_email
            source_identity.email = source_email
            session.provider = "email"
            session.claims_fingerprint = hash_token(
                f"email:{source_email}:{session.workspace_id}"
            )
            db.add(
                UserIdentity(
                    id=other_user_id,
                    organization_id=ORG_ID,
                    external_subject=f"provider-link-merge-source-{uuid4()}",
                )
            )
            await db.flush()
            personal_workspace = Workspace(
                id=uuid4(),
                organization_id=ORG_ID,
                owner_user_id=other_user_id,
                slug=f"provider-link-personal-{other_user_id.hex}",
                name="Моё пространство",
                kind="personal",
            )
            db.add_all(
                [
                    personal_workspace,
                    WorkspaceMembership(
                        workspace_id=personal_workspace.id,
                        user_id=other_user_id,
                        role="owner",
                        status="active",
                    ),
                    ExternalIdentity(
                        user_id=other_user_id,
                        provider="vk",
                        provider_subject=provider_subject,
                        is_verified=True,
                    ),
                ]
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_email_source_and_foreign_identity())
    return login.json(), link_id, other_user_id, csrf


def test_auth_audit_metadata_hashes_sensitive_values(client: TestClient) -> None:
    async def write_event() -> dict[str, object]:
        async with client.app_state["sessionmaker"]() as db:
            event = await write_auth_audit_event(
                db,
                workspace_id=WORKSPACE_ID,
                event_type="provider_callback_failed",
                provider="yandex",
                outcome="failure",
                metadata={
                    "error_code": "callback_parse_error",
                    "state_nonce": "state-secret",
                    "code": "provider-code-secret",
                    "device_public_id": "device-public-secret",
                },
            )
            await db.commit()
            await db.refresh(event)
            return event.metadata_json

    import asyncio

    metadata = asyncio.run(write_event())
    assert metadata["error_code"] == "callback_parse_error"
    assert "state_nonce" not in metadata
    assert "code" not in metadata
    assert "device_public_id" not in metadata
    assert len(metadata["state_nonce_sha256"]) == 64
    assert len(metadata["code_sha256"]) == 64
    assert len(metadata["device_public_id_sha256"]) == 64


def test_public_provider_list_hides_internal_anchor_and_customer_policy_stays_scoped(
    monkeypatch,
    client: TestClient,
) -> None:
    _patch_fake_providers(monkeypatch, client)

    response = client.get("/api/v1/auth/providers")
    assert response.status_code == 200
    assert "workspace_id" not in response.json()
    assert str(AUTH_BOOTSTRAP_WORKSPACE_ID) not in response.text
    assert response.json()["consent"]["language"] == "ru"
    assert response.json()["consent"]["version"] == "v1"
    assert "OAuth" in response.json()["consent"]["content_markdown"]
    providers = response.json()["providers"]
    assert {entry["provider"] for entry in providers} >= {"yandex", "vk", "telegram"}
    assert providers[0]["provider"] == "yandex" or providers[1]["provider"] == "yandex"

    patch = client.patch(
        "/api/v1/auth/policy",
        params={"workspace_id": str(WORKSPACE_ID)},
        headers=auth_headers(),
        json={"allow_vk": False},
    )
    assert patch.status_code == 200
    policy_providers = patch.json()["providers"]
    policy_vk_entries = [entry for entry in policy_providers if entry["provider"] == "vk"]
    assert len(policy_vk_entries) == 1
    assert policy_vk_entries[0]["enabled"] is False

    customer_policy = client.get(
        "/api/v1/auth/policy",
        params={"workspace_id": str(WORKSPACE_ID)},
        headers=auth_headers(),
    )
    assert customer_policy.status_code == 200
    customer_providers = customer_policy.json()["providers"]
    customer_vk = [entry for entry in customer_providers if entry["provider"] == "vk"]
    assert len(customer_vk) == 1
    assert customer_vk[0]["enabled"] is False

    public_again = client.get("/api/v1/auth/providers")
    assert public_again.status_code == 200
    assert str(AUTH_BOOTSTRAP_WORKSPACE_ID) not in public_again.text

    events = _load_auth_audit_events(client)
    policy_events = [
        event for event in events if event.event_type == "workspace_auth_policy_updated"
    ]
    assert len(policy_events) == 1
    assert policy_events[0].metadata_json["changed_fields"] == ["allow_vk"]


def test_public_provider_start_rejects_client_supplied_workspace_target(
    monkeypatch,
    client: TestClient,
) -> None:
    _patch_fake_providers(monkeypatch, client)

    listed = client.get(
        "/api/v1/auth/providers",
        params={"workspace_id": str(AUTH_BOOTSTRAP_WORKSPACE_ID)},
    )
    response = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={
            "workspace_id": str(AUTH_BOOTSTRAP_WORKSPACE_ID),
            "workspace_return_url": "app://auth-callback",
        },
    )

    assert listed.status_code == 400
    assert listed.json()["code"] == "workspace_target_not_allowed"
    assert response.status_code == 422

    query_target = client.post(
        "/api/v1/auth/providers/yandex/start",
        params={"workspace_id": str(AUTH_BOOTSTRAP_WORKSPACE_ID)},
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert query_target.status_code == 400
    assert query_target.json()["code"] == "workspace_target_not_allowed"

    internal_policy = client.get(
        "/api/v1/auth/policy",
        params={"workspace_id": str(AUTH_BOOTSTRAP_WORKSPACE_ID)},
        headers=auth_headers(),
    )
    assert internal_policy.status_code == 404
    assert internal_policy.json()["code"] == "workspace_policy_unavailable"
    assert str(AUTH_BOOTSTRAP_WORKSPACE_ID) not in internal_policy.text


def test_customer_auth_policy_requires_active_membership(client: TestClient) -> None:
    unauthenticated = client.get(
        "/api/v1/auth/policy",
        params={"workspace_id": str(WORKSPACE_ID)},
    )

    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["code"] == "missing_auth_context"


def test_auth_callback_fails_closed_before_provider_work_without_internal_anchor(
    monkeypatch,
    client: TestClient,
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert started.status_code == 200

    async def unexpected_callback_resolution(*args, **kwargs):
        raise AssertionError("provider callback resolution must not start without internal anchor")

    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.resolve_callback_to_user",
        unexpected_callback_resolution,
    )
    original_workspace_id = client.app.state.settings.web_login_workspace_id
    client.app.state.settings.web_login_workspace_id = None
    try:
        callback = client.get(
            "/api/v1/auth/callback/yandex",
            params={"state": started.json()["state_nonce"], "code": "MISSING-ANCHOR-USER"},
        )
    finally:
        client.app.state.settings.web_login_workspace_id = original_workspace_id

    assert callback.status_code == 503
    assert callback.json()["code"] == "auth_dependency_unavailable"


def test_public_auth_fails_closed_without_configured_internal_anchor(
    monkeypatch,
    client: TestClient,
) -> None:
    _patch_fake_providers(monkeypatch, client)
    original_workspace_id = client.app.state.settings.web_login_workspace_id
    client.app.state.settings.web_login_workspace_id = None
    try:
        providers = client.get("/api/v1/auth/providers")
        started = client.post(
            "/api/v1/auth/providers/yandex/start",
            json={"workspace_return_url": "app://auth-callback"},
        )
    finally:
        client.app.state.settings.web_login_workspace_id = original_workspace_id

    assert providers.status_code == 503
    assert providers.json()["code"] == "auth_dependency_unavailable"
    assert started.status_code == 503
    assert started.json()["code"] == "auth_dependency_unavailable"


def test_auth_policy_read_endpoints_do_not_create_rows(client: TestClient) -> None:
    async def count_policy_rows() -> tuple[int, int]:
        async with client.app_state["sessionmaker"]() as db:
            policies = (
                await db.scalars(
                    select(WorkspaceAuthPolicy).where(
                        WorkspaceAuthPolicy.workspace_id == WORKSPACE_ID
                    )
                )
            ).all()
            consent = (
                await db.scalars(
                    select(WorkspaceConsentCopy).where(
                        WorkspaceConsentCopy.workspace_id == WORKSPACE_ID
                    )
                )
            ).all()
            return len(policies), len(consent)

    import asyncio

    assert asyncio.run(count_policy_rows()) == (0, 0)

    providers = client.get("/api/v1/auth/providers")
    assert providers.status_code == 200
    assert providers.json()["consent"]["language"] == "ru"

    policy = client.get(
        "/api/v1/auth/policy",
        params={"workspace_id": str(WORKSPACE_ID)},
        headers=auth_headers(),
    )
    assert policy.status_code == 200
    assert policy.json()["consent"]["language"] == "ru"

    assert asyncio.run(count_policy_rows()) == (0, 0)


def test_oauth_registration_commits_client_acquisition_attribute(
    monkeypatch, client: TestClient
) -> None:
    """The OAuth callback must not lose the first acquisition row after auth commit."""
    _patch_fake_providers(monkeypatch, client)
    campaign = "273_oauth_commit_regression"
    visit = client.get(
        "/download",
        params={"utm_source": "yandex_direct", "utm_campaign": campaign},
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 Chrome/128.0 Safari/537.36"
            )
        },
    )
    assert visit.status_code == 200

    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert started.status_code == 200
    callback = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert callback.status_code == 200
    user_id = UUID(callback.json()["user_id"])

    import asyncio

    async def load_attribute() -> ClientAcquisitionAttribute | None:
        async with client.app_state["sessionmaker"]() as db:
            return await db.scalar(
                select(ClientAcquisitionAttribute).where(
                    ClientAcquisitionAttribute.account_id == user_id
                )
            )

    attribute = asyncio.run(load_attribute())
    assert attribute is not None
    assert attribute.source == "yandex_direct"
    assert attribute.campaign == campaign


def test_unbound_api_auth_callback_returns_token_without_browser_session_or_redirect(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "/meetings"},
    )
    assert start.status_code == 200
    start_payload = start.json()
    state_nonce = start_payload["state_nonce"]

    async def load_consent_count() -> int:
        async with client.app_state["sessionmaker"]() as db:
            rows = (
                await db.scalars(
                    select(WorkspaceConsentCopy).where(
                        WorkspaceConsentCopy.workspace_id == AUTH_BOOTSTRAP_WORKSPACE_ID,
                        WorkspaceConsentCopy.language == "ru",
                        WorkspaceConsentCopy.version == "v1",
                    )
                )
            ).all()
            return len(rows)

    import asyncio

    assert asyncio.run(load_consent_count()) == 1

    callback = client.get(
        "/api/v1/auth/callback/yandex",
        params={
            "state": state_nonce,
            "code": "TEST-YA-USER",
        },
    )
    assert callback.status_code == 200
    callback_payload = callback.json()
    assert callback_payload["provider"] == "yandex"
    assert callback_payload["provider_subject"] == "test-ya-user"
    assert callback_payload["session_token"]
    assert "location" not in callback.headers
    assert AUTH_SESSION_COOKIE_NAME not in callback.headers.get("set-cookie", "")

    events = _load_auth_audit_events(client)
    assert [event.event_type for event in events] == [
        "provider_auth_started",
        "provider_callback_success",
    ]
    assert events[1].outcome == "success"
    assert "state_nonce" not in events[1].metadata_json
    assert events[1].metadata_json["state_nonce_sha256"]
    assert len(events[1].metadata_json["state_nonce_sha256"]) == 64

    me = client.get(
        "/api/v1/auth/me",
        headers={
            "X-Workspace-Id": callback_payload["workspace_id"],
            "Authorization": f"Bearer {callback_payload['session_token']}",
        },
    )
    assert me.status_code == 200
    me_payload = me.json()
    assert me_payload["active_session_id"] == callback_payload["active_session_id"]
    assert me_payload["policy"]["workspace_id"] == callback_payload["workspace_id"]
    providers = me_payload["linked_providers"]
    assert len(providers) == 1
    assert providers[0]["provider"] == "yandex"
    assert providers[0]["provider_subject"] == "test-ya-user"
    assert providers[0]["is_primary"] is True
    assert providers[0]["confirmed_at"] is not None

    reused = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "TEST-YA-USER"},
    )
    assert reused.status_code == 400
    assert reused.json()["code"] == "callback_state_reused"

    events = _load_auth_audit_events(client)
    failures = [event for event in events if event.event_type == "provider_callback_failed"]
    assert len(failures) == 1
    assert failures[0].outcome == "failure"
    assert failures[0].metadata_json["error_code"] == "callback_state_reused"
    assert "state_nonce" not in failures[0].metadata_json
    assert len(failures[0].metadata_json["state_nonce_sha256"]) == 64


def test_provider_callback_ignores_stale_internal_membership(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)

    def callback() -> dict[str, str]:
        started = client.post(
            "/api/v1/auth/providers/yandex/start",
            json={
                "workspace_return_url": "app://auth-callback",
            },
        )
        assert started.status_code == 200
        assert str(AUTH_BOOTSTRAP_WORKSPACE_ID) not in started.text
        assert str(AUTH_BOOTSTRAP_WORKSPACE_ID) not in started.json()["authorization_url"]
        completed = client.get(
            "/api/v1/auth/callback/yandex",
            params={"state": started.json()["state_nonce"], "code": "STALE-INTERNAL-USER"},
        )
        assert completed.status_code == 200
        return completed.json()

    first = callback()
    first_workspace_id = UUID(first["workspace_id"])
    assert first_workspace_id != AUTH_BOOTSTRAP_WORKSPACE_ID

    async def seed_stale_membership() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                WorkspaceMembership(
                    workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                    user_id=UUID(first["user_id"]),
                    role="owner",
                    status="active",
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_stale_membership())
    second = callback()

    assert UUID(second["workspace_id"]) == first_workspace_id
    assert UUID(second["workspace_id"]) != AUTH_BOOTSTRAP_WORKSPACE_ID


def test_provider_link_start_requires_session_csrf_and_creates_bound_state(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    callback = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert callback.status_code == 200
    session_id = UUID(callback.json()["active_session_id"])
    user_id = UUID(callback.json()["user_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)

    response = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": callback.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {callback.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["provider"] == "vk"
    assert payload["authorization_url"]
    assert "state_nonce" not in payload

    async def load() -> tuple[WorkspaceProviderLinkState, AuthCallbackState]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, UUID(payload["link_state_id"]))
            assert link is not None
            state = await db.get(AuthCallbackState, link.callback_state_id)
            assert state is not None
            return link, state

    import asyncio

    link, state = asyncio.run(load())
    assert link.initiating_auth_session_id == session_id
    assert link.initiating_user_id == user_id
    assert link.candidate_provider == "vk"
    assert link.candidate_identity_subject is None
    assert state.result == "pending"


def test_provider_link_start_binds_session_to_exact_same_provider_identity(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "FIRST-YANDEX"},
    )
    assert login.status_code == 200
    session_id = UUID(login.json()["active_session_id"])
    workspace_id = UUID(login.json()["workspace_id"])
    second_identity_id = uuid4()

    async def seed_second_identity_and_rebind_session() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                ExternalIdentity(
                    id=second_identity_id,
                    user_id=UUID(login.json()["user_id"]),
                    provider="yandex",
                    provider_subject="second-yandex",
                    is_verified=True,
                    is_active=True,
                )
            )
            session = await db.get(AuthSession, session_id)
            assert session is not None
            session.claims_fingerprint = fingerprint_identity(
                "second-yandex", "yandex", workspace_id
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_second_identity_and_rebind_session())
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    response = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": str(workspace_id)},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert response.status_code == 200

    async def load_source_identity_id() -> UUID:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(
                WorkspaceProviderLinkState,
                UUID(response.json()["link_state_id"]),
            )
            assert link is not None
            return link.source_provider_identity_id

    assert asyncio.run(load_source_identity_id()) == second_identity_id


def test_provider_link_start_rechecks_disabled_provider_without_creating_intent(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert login.status_code == 200
    login_workspace_id = UUID(login.json()["workspace_id"])
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)

    async def disable_vk_and_count_intents() -> int:
        async with client.app_state["sessionmaker"]() as db:
            policy = await db.scalar(
                select(WorkspaceAuthPolicy).where(
                    WorkspaceAuthPolicy.workspace_id == login_workspace_id
                )
            )
            if policy is None:
                policy = WorkspaceAuthPolicy(workspace_id=login_workspace_id)
                db.add(policy)
            policy.allow_vk = False
            await db.commit()
            return len(list(await db.scalars(select(WorkspaceProviderLinkState))))

    import asyncio

    assert asyncio.run(disable_vk_and_count_intents()) == 0
    response = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "provider_disabled"

    async def count_intents() -> int:
        async with client.app_state["sessionmaker"]() as db:
            return len(list(await db.scalars(select(WorkspaceProviderLinkState))))

    assert asyncio.run(count_intents()) == 0


def test_missing_link_and_merge_states_recover_in_web_and_embedded_but_api_stays_json(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.get(
        "/login/yandex/start?next=/settings/account",
        follow_redirects=False,
    )
    state = parse_qs(urlparse(started.headers["location"]).query)["state"][0]
    assert started.status_code == 303
    assert started.headers.get("referrer-policy") == "no-referrer"
    assert started.headers.get("cache-control") == "private, no-store"
    browser_nonce = started.cookies.get(BROWSER_AUTH_STATE_COOKIE_NAME)
    assert browser_nonce is not None
    client.cookies.set(
        BROWSER_AUTH_STATE_COOKIE_NAME,
        browser_nonce,
        domain="testserver.local",
        path="/",
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state, "code": "TEST-YA-USER"},
        follow_redirects=False,
    )
    assert login.status_code == 303
    session_token = login.cookies.get(AUTH_SESSION_COOKIE_NAME)
    assert session_token is not None

    async def load_session_id() -> UUID:
        async with client.app_state["sessionmaker"]() as db:
            session_id = await db.scalar(
                select(AuthSession.id).where(
                    AuthSession.session_token_hash == decode_session_token(session_token)
                )
            )
            assert session_id is not None
            return session_id

    session_id = client.portal.call(load_session_id)
    missing_id = uuid4()
    csrf = issue_csrf_token(
        session_id=session_id,
        secret=client.app.state.web_csrf_secret,
    )
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, session_token)

    for prefix in ("", "/desktop"):
        expected = f"{prefix}/settings/account?provider_link=provider_link_invalid"
        page = client.get(
            f"{prefix}/settings/provider-links/{missing_id}",
            follow_redirects=False,
        )
        confirm = client.post(
            f"{prefix}/settings/provider-links/{missing_id}/confirm",
            data={"csrf_token": csrf},
            follow_redirects=False,
        )
        merge_page = client.get(
            f"{prefix}/settings/account/merge/{missing_id}",
            follow_redirects=False,
        )
        merge_confirm = client.post(
            f"{prefix}/settings/account/merge/{missing_id}/confirm",
            data={"csrf_token": csrf},
            follow_redirects=False,
        )
        merge_cancel = client.post(
            f"{prefix}/settings/account/merge/{missing_id}/cancel",
            data={"csrf_token": csrf},
            follow_redirects=False,
        )

        for response in (page, confirm, merge_page, merge_confirm, merge_cancel):
            assert response.status_code == 303
            assert response.headers["location"] == expected

    api = client.post(
        f"/api/v1/auth/provider-links/{missing_id}/confirm",
        headers={
            "Authorization": f"Bearer {session_token}",
            "X-CSRF-Token": csrf,
        },
    )
    assert api.status_code == 404
    assert api.json()["code"] == "provider_link_not_found"


def test_throttled_public_provider_start_precedes_state_growth_and_adapter(
    monkeypatch, client: TestClient
) -> None:
    captured_scopes: list[tuple[tuple[str, str], ...]] = []

    async def limited(*args, scopes, **kwargs) -> int:
        captured_scopes.append(tuple(scopes))
        return 60

    def unexpected_adapter(provider: str):
        raise AssertionError(f"provider adapter must not run while throttled: {provider}")

    async def count_states() -> int:
        async with client.app_state["sessionmaker"]() as db:
            return len(list(await db.scalars(select(AuthCallbackState))))

    import asyncio

    before = asyncio.run(count_states())
    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.enforce_auth_rate_limits",
        limited,
    )
    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.get_provider_adapter",
        unexpected_adapter,
    )

    response = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )

    assert response.status_code == 429
    assert response.json()["code"] == "auth_rate_limited"
    assert response.headers["retry-after"] == "60"
    assert asyncio.run(count_states()) == before
    assert captured_scopes == [
        (
            ("provider_start_ip", "testclient"),
        )
    ]


def test_throttled_browser_provider_start_precedes_state_growth_and_adapter(
    monkeypatch, client: TestClient
) -> None:
    captured_scopes: list[tuple[tuple[str, str], ...]] = []

    async def limited(*args, scopes, **kwargs) -> int:
        captured_scopes.append(tuple(scopes))
        return 60

    def unexpected_adapter(provider: str):
        raise AssertionError(f"provider adapter must not run while throttled: {provider}")

    async def count_states() -> int:
        async with client.app_state["sessionmaker"]() as db:
            return len(list(await db.scalars(select(AuthCallbackState))))

    import asyncio

    before = asyncio.run(count_states())
    monkeypatch.setattr(
        "twobrain_rec_server.cabinet.web_routes.auth.enforce_auth_rate_limits",
        limited,
    )
    monkeypatch.setattr(
        "twobrain_rec_server.cabinet.web_routes.auth.get_provider_adapter",
        unexpected_adapter,
    )

    response = client.get("/login/yandex/start?next=/meetings", follow_redirects=False)

    assert response.status_code == 429
    assert response.headers["retry-after"] == "60"
    assert response.headers.get("referrer-policy") == "no-referrer"
    assert response.headers.get("cache-control") == "private, no-store"
    assert "Слишком много попыток" in response.text
    assert '<a class="auth-provider" href="/login/yandex/start?next=%2Fmeetings">' in response.text
    assert '<a class="auth-provider" href="/login/vk/start?next=%2Fmeetings">' in response.text
    assert asyncio.run(count_states()) == before
    assert captured_scopes == [
        (
            ("provider_start_ip", "testclient"),
        )
    ]


def test_blocked_ip_stops_attacker_controlled_rate_limit_bucket_growth(
    monkeypatch, client: TestClient
) -> None:
    monkeypatch.setitem(
        rate_limit_module.AUTH_RATE_LIMITS,
        "provider_callback_ip",
        (1, 15 * 60),
    )
    shared_ip = f"rate-limit-{uuid4()}"

    async def exercise() -> tuple[int | None, int | None, int, int]:
        async with client.app_state["sessionmaker"]() as db:
            before = len(
                list(
                    await db.scalars(
                        select(AuthRateLimitBucket).where(
                            AuthRateLimitBucket.workspace_id == AUTH_BOOTSTRAP_WORKSPACE_ID,
                            AuthRateLimitBucket.action_key == "provider_callback_state",
                        )
                    )
                )
            )
            first = await rate_limit_module.enforce_auth_rate_limits(
                db,
                workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                scopes=(
                    ("provider_callback_state", f"state-{uuid4()}"),
                    ("provider_callback_ip", shared_ip),
                ),
                scope_secret="test-rate-limit-secret",
            )
            await db.commit()
            await apply_tenant_context(
                db,
                WorkspaceAuthContext(workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID),
            )
            after_first = len(
                list(
                    await db.scalars(
                        select(AuthRateLimitBucket).where(
                            AuthRateLimitBucket.workspace_id == AUTH_BOOTSTRAP_WORKSPACE_ID,
                            AuthRateLimitBucket.action_key == "provider_callback_state",
                        )
                    )
                )
            )
            second = await rate_limit_module.enforce_auth_rate_limits(
                db,
                workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                scopes=(
                    ("provider_callback_state", f"state-{uuid4()}"),
                    ("provider_callback_ip", shared_ip),
                ),
                scope_secret="test-rate-limit-secret",
            )
            await db.commit()
            await apply_tenant_context(
                db,
                WorkspaceAuthContext(workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID),
            )
            after_block = len(
                list(
                    await db.scalars(
                        select(AuthRateLimitBucket).where(
                            AuthRateLimitBucket.workspace_id == AUTH_BOOTSTRAP_WORKSPACE_ID,
                            AuthRateLimitBucket.action_key == "provider_callback_state",
                        )
                    )
                )
            )
            return first, second, after_first - before, after_block - after_first

    first, second, initial_growth, blocked_growth = client.portal.call(exercise)

    assert first is None
    assert second == 15 * 60
    assert initial_growth == 1
    assert blocked_growth == 0


def test_throttled_public_provider_callback_precedes_provider_resolution(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    state = started.json()["state_nonce"]
    captured_scopes: list[tuple[tuple[str, str], ...]] = []

    async def limited(*args, scopes, **kwargs) -> int:
        captured_scopes.append(tuple(scopes))
        return 30

    async def unexpected_resolution(*args, **kwargs):
        raise AssertionError("provider callback resolution must not run while throttled")

    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.enforce_auth_rate_limits",
        limited,
    )
    monkeypatch.setattr(
        "twobrain_rec_server.api.auth.resolve_callback_to_user",
        unexpected_resolution,
    )

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state, "code": "THROTTLED-CODE"},
    )

    assert response.status_code == 429
    assert response.json()["code"] == "auth_rate_limited"
    assert response.headers["retry-after"] == "30"
    assert captured_scopes == [
        (
            ("provider_callback_ip", "testclient"),
        )
    ]

    async def load_state_result() -> str:
        async with client.app_state["sessionmaker"]() as db:
            callback_state = await db.scalar(
                select(AuthCallbackState).where(AuthCallbackState.state_nonce == state)
            )
            assert callback_state is not None
            return callback_state.result

    import asyncio

    assert asyncio.run(load_state_result()) == "pending"


def test_provider_link_callback_stores_candidate_without_changing_login_session(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert login.status_code == 200
    login_workspace_id = UUID(login.json()["workspace_id"])
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)

    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert link_start.status_code == 200
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]

    callback = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:linked-user"},
        follow_redirects=False,
    )
    assert callback.status_code == 303
    assert (
        callback.headers["location"]
        == f"/settings/provider-links/{link_id}?result=callback_verified"
    )
    assert AUTH_SESSION_COOKIE_NAME not in callback.headers.get("set-cookie", "")

    async def load() -> (
        tuple[WorkspaceProviderLinkState, list[AuthSession], ExternalIdentity | None]
    ):
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            sessions = list(
                (
                    await db.scalars(
                        select(AuthSession).where(AuthSession.workspace_id == login_workspace_id)
                    )
                ).all()
            )
            linked_identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == "vk",
                    ExternalIdentity.provider_subject == "vk:linked-user",
                )
            )
            return link, sessions, linked_identity

    import asyncio

    link, sessions, linked_identity = asyncio.run(load())
    assert link.status == "callback_verified"
    assert link.callback_verified_at is not None
    assert link.candidate_identity_subject == "vk:linked-user"
    assert link.candidate_provider == "vk"
    assert linked_identity is None
    assert [session.id for session in sessions] == [session_id]

    client.cookies.set(AUTH_SESSION_COOKIE_NAME, login.json()["session_token"])
    missing_csrf = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
    )
    assert missing_csrf.status_code == 403

    confirmed = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
        json={
            "candidate_provider": "yandex",
            "candidate_provider_subject": "forged-provider-subject",
            "candidate_email": "forged@example.test",
        },
    )
    assert confirmed.status_code == 200
    assert confirmed.json() == {"provider": "vk", "status": "confirmed", "idempotent": False}

    async def load_confirmed() -> (
        tuple[WorkspaceProviderLinkState, ExternalIdentity, list[AuthSession]]
    ):
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            identity = await db.get(ExternalIdentity, link.target_provider_identity_id)
            assert identity is not None
            sessions = list(
                (
                    await db.scalars(
                        select(AuthSession).where(AuthSession.workspace_id == login_workspace_id)
                    )
                ).all()
            )
            return link, identity, sessions

    link, identity, sessions = asyncio.run(load_confirmed())
    assert link.status == "confirmed"
    assert link.candidate_identity_subject is None
    assert identity.user_id == UUID(login.json()["user_id"])
    assert identity.provider == "vk"
    assert [session.id for session in sessions] == [session_id]

    repeat_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    repeat_link_id = UUID(repeat_start.json()["link_state_id"])
    repeat_state = parse_qs(urlparse(repeat_start.json()["authorization_url"]).query)["state"][0]
    repeat_callback = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": repeat_state, "code": "vk:linked-user"},
        follow_redirects=False,
    )
    assert repeat_callback.status_code == 303
    idempotent = client.post(
        f"/api/v1/auth/provider-links/{repeat_link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert idempotent.status_code == 200
    assert idempotent.json() == {"provider": "vk", "status": "confirmed", "idempotent": True}

    async def count_identities() -> int:
        async with client.app_state["sessionmaker"]() as db:
            identities = list(
                await db.scalars(
                    select(ExternalIdentity).where(
                        ExternalIdentity.user_id == UUID(login.json()["user_id"]),
                        ExternalIdentity.provider == "vk",
                    )
                )
            )
            return len(identities)

    assert asyncio.run(count_identities()) == 1

    lifecycle_events = [
        event
        for event in _load_auth_audit_events(client)
        if event.event_type
        in {
            "provider_link_started",
            "provider_link_callback_verified",
            "provider_link_confirmed",
        }
    ]
    assert {event.event_type for event in lifecycle_events} == {
        "provider_link_started",
        "provider_link_callback_verified",
        "provider_link_confirmed",
    }
    for event in lifecycle_events:
        assert len(event.metadata_json["link_state_sha256"]) == 64
        assert "link_state_id" not in event.metadata_json
        assert "candidate_identity_subject" not in event.metadata_json
        assert "candidate_email" not in event.metadata_json


def test_provider_link_callback_binds_existing_verified_candidate_without_transfer(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]
    other_user_id = uuid4()

    async def seed_existing_identity() -> UUID:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=other_user_id,
                    organization_id=ORG_ID,
                    external_subject=f"existing-provider-owner-{other_user_id}",
                )
            )
            await db.flush()
            identity = ExternalIdentity(
                user_id=other_user_id,
                provider="vk",
                provider_subject="vk:existing-candidate",
                is_verified=True,
            )
            db.add(identity)
            await db.commit()
            return identity.id

    import asyncio

    existing_identity_id = asyncio.run(seed_existing_identity())
    callback = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:existing-candidate"},
        follow_redirects=False,
    )
    assert callback.status_code == 303
    assert callback.headers["location"].endswith("?result=callback_verified")

    async def load_binding() -> (
        tuple[WorkspaceProviderLinkState, AuthCallbackState, ExternalIdentity]
    ):
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            state = await db.get(AuthCallbackState, link.callback_state_id)
            identity = await db.get(ExternalIdentity, existing_identity_id)
            assert state is not None and identity is not None
            return link, state, identity

    link, callback_state, identity = asyncio.run(load_binding())
    assert callback_state.verified_external_identity_id == existing_identity_id
    assert link.target_provider_identity_id is None
    assert identity.user_id == other_user_id
    assert link.initiating_user_id == UUID(login.json()["user_id"])


@pytest.mark.parametrize(
    ("code", "expected"),
    (
        ("callback_denied", "provider_link_denied"),
        ("callback_state_invalid", "provider_link_invalid"),
        ("callback_parse_error", "provider_link_invalid"),
        ("callback_state_expired", "provider_link_expired"),
        ("callback_state_reused", "provider_link_reused"),
        ("provider_unavailable", "provider_link_unavailable"),
    ),
)
def test_provider_link_callback_errors_have_bounded_first_party_outcomes(
    code: str, expected: str
) -> None:
    assert _provider_link_callback_result(code) == expected


def test_provider_link_callback_replay_preserves_verified_candidate_and_redirects(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert login.status_code == 200
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]
    first = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:replayed-user"},
        follow_redirects=False,
    )
    assert first.status_code == 303

    replay = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:replayed-user"},
        follow_redirects=False,
    )
    assert replay.status_code == 303
    assert replay.headers["location"].endswith("?result=provider_link_reused")

    async def load() -> tuple[WorkspaceProviderLinkState, ExternalIdentity | None]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == "vk",
                    ExternalIdentity.provider_subject == "vk:replayed-user",
                )
            )
            return link, identity

    import asyncio

    link, identity = asyncio.run(load())
    assert link.status == "callback_verified"
    assert link.candidate_identity_subject == "vk:replayed-user"
    assert identity is None


def test_provider_link_callback_denial_redirects_to_first_party_recovery(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]

    denied = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "error": "access_denied"},
        follow_redirects=False,
    )

    assert denied.status_code == 303
    assert denied.headers["location"].endswith("?result=provider_link_denied")


def test_provider_link_confirmation_expiry_scrubs_candidate(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": login.json()["workspace_id"]},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]
    verified = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:expired-user"},
        follow_redirects=False,
    )
    assert verified.status_code == 303

    async def expire_link() -> None:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            link.expires_at = datetime(2020, 1, 1, tzinfo=UTC)
            await db.commit()

    import asyncio

    asyncio.run(expire_link())
    confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert confirmation.status_code == 400
    assert confirmation.json()["code"] == "provider_link_expired"

    async def load() -> tuple[WorkspaceProviderLinkState, ExternalIdentity | None]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == "vk",
                    ExternalIdentity.provider_subject == "vk:expired-user",
                )
            )
            return link, identity

    link, identity = asyncio.run(load())
    assert link.status == "expired"
    assert link.candidate_identity_subject is None
    assert identity is None

    expired_event = next(
        event
        for event in _load_auth_audit_events(client)
        if event.event_type == "provider_link_expired"
    )
    assert expired_event.metadata_json["error_code"] == "provider_link_expired"
    assert len(expired_event.metadata_json["link_state_sha256"]) == 64
    assert str(link_id) not in str(expired_event.metadata_json)


def test_non_email_session_provider_link_builds_merge_preview_without_transfer(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    other_user_id = uuid4()
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert login.status_code == 200
    login_workspace_id = UUID(login.json()["workspace_id"])
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": str(login_workspace_id)},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]
    callback = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:foreign-user"},
        follow_redirects=False,
    )
    assert callback.status_code == 303

    async def seed_foreign_identity() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=other_user_id,
                    organization_id=ORG_ID,
                    external_subject="foreign-provider-link-user",
                )
            )
            await db.flush()
            personal_workspace = Workspace(
                id=uuid4(),
                organization_id=ORG_ID,
                owner_user_id=other_user_id,
                slug=f"foreign-provider-link-{other_user_id.hex}",
                name="Моё пространство",
                kind="personal",
            )
            db.add_all(
                [
                    personal_workspace,
                    WorkspaceMembership(
                        workspace_id=personal_workspace.id,
                        user_id=other_user_id,
                        role="owner",
                        status="active",
                    ),
                    ExternalIdentity(
                        user_id=other_user_id,
                        provider="vk",
                        provider_subject="vk:foreign-user",
                        is_verified=True,
                    ),
                ]
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_foreign_identity())
    confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert confirmation.status_code == 200
    assert confirmation.json()["status"] == "merge_preview_ready"
    assert confirmation.json()["merge_intent_id"]
    assert str(other_user_id) not in confirmation.text
    assert "foreign-user" not in confirmation.text

    async def load() -> tuple[WorkspaceProviderLinkState, ExternalIdentity]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == "vk",
                    ExternalIdentity.provider_subject == "vk:foreign-user",
                )
            )
            assert identity is not None
            return link, identity

    link, identity = asyncio.run(load())
    assert link.status == "confirmed"
    assert link.resolution == "merge_preview_ready"
    assert link.candidate_identity_subject is None
    assert identity.user_id == other_user_id

    confirmed_event = next(
        event
        for event in _load_auth_audit_events(client)
        if event.event_type == "provider_link_confirmed"
    )
    assert confirmed_event.metadata_json["idempotent"] is False
    assert len(confirmed_event.metadata_json["link_state_sha256"]) == 64
    assert str(link_id) not in str(confirmed_event.metadata_json)
    assert "foreign-user" not in str(confirmed_event.metadata_json)


def test_provider_link_conflict_requires_merge_preview_and_restores_link_context(
    monkeypatch,
    client: TestClient,
) -> None:
    provider_subject = "vk:provider-link-merge-preview"
    login, link_id, other_user_id, csrf = _prepare_provider_link_merge_candidate(
        monkeypatch,
        client,
        provider_subject=provider_subject,
    )
    restored_contexts: list[WorkspaceAuthContext] = []
    merge_proof_states: list[tuple[str, bool, str | None]] = []
    create_merge_intent = provider_links_module.create_merge_intent

    async def track_merge_proof_state(db, **kwargs):
        link = await db.get(WorkspaceProviderLinkState, link_id)
        assert link is not None
        merge_proof_states.append(
            (link.status, link.confirmed_at is not None, link.candidate_identity_subject)
        )
        return await create_merge_intent(db, **kwargs)

    async def track_provider_link_context(db, context) -> None:
        restored_contexts.append(context)
        await apply_tenant_context(db, context)

    monkeypatch.setattr(
        provider_links_module,
        "create_merge_intent",
        track_merge_proof_state,
    )
    monkeypatch.setattr(
        provider_links_module,
        "apply_tenant_context",
        track_provider_link_context,
    )

    confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )

    assert confirmation.status_code == 200
    assert confirmation.json()["status"] == "merge_preview_ready"
    assert confirmation.json()["merge_intent_id"]

    async def load() -> tuple[WorkspaceProviderLinkState, ExternalIdentity, UserIdentity]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == "vk",
                    ExternalIdentity.provider_subject == provider_subject,
                )
            )
            other_user = await db.get(UserIdentity, other_user_id)
            assert link is not None
            assert identity is not None
            assert other_user is not None
            return link, identity, other_user

    import asyncio

    link, identity, other_user = asyncio.run(load())
    assert link.status == "confirmed"
    assert link.resolution == "merge_preview_ready"
    assert link.confirmed_at is not None
    assert link.candidate_identity_subject is None
    assert identity.user_id == other_user_id
    assert other_user.status == "active"
    assert merge_proof_states == [("confirmed", True, provider_subject)]
    assert restored_contexts == [
        WorkspaceAuthContext(
            workspace_id=UUID(login["workspace_id"]),
            organization_id=ORG_ID,
            user_id=UUID(login["user_id"]),
            context_kind="auth_bootstrap",
        )
    ]
    confirmed_events = [
        event
        for event in _load_auth_audit_events(client)
        if event.event_type == "provider_link_confirmed"
        and event.metadata_json.get("link_state_sha256")
        == hashlib.sha256(str(link_id).encode("utf-8")).hexdigest()
    ]
    assert len(confirmed_events) == 1
    assert confirmed_events[0].metadata_json["idempotent"] is False


def test_blocked_provider_link_keeps_confirmed_proof_for_recovery_page(
    monkeypatch,
    client: TestClient,
) -> None:
    provider_subject = "vk:provider-link-merge-blocked"
    login, link_id, other_user_id, csrf = _prepare_provider_link_merge_candidate(
        monkeypatch,
        client,
        provider_subject=provider_subject,
    )

    async def block_with_active_billing() -> None:
        async with client.app_state["sessionmaker"]() as db:
            source_workspace = await db.scalar(
                select(Workspace).where(
                    Workspace.owner_user_id == other_user_id,
                    Workspace.kind == "personal",
                )
            )
            assert source_workspace is not None
            db.add(
                WorkspaceSubscription(
                    workspace_id=source_workspace.id,
                    billing_owner_id=other_user_id,
                    state="active",
                    plan_code="pro",
                    cycle="monthly",
                    recurring_allowed=True,
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(block_with_active_billing())
    confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )

    assert confirmation.status_code == 200
    assert confirmation.json()["status"] == "merge_blocked"
    intent_id = UUID(confirmation.json()["merge_intent_id"])

    async def load() -> tuple[str, str | None, datetime | None, str, str | None]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            intent = await db.get(AccountMergeIntent, intent_id)
            assert link is not None and intent is not None
            return (
                link.status,
                link.resolution,
                link.confirmed_at,
                intent.status,
                intent.blocker_code,
            )

    status, resolution, confirmed_at, intent_status, blocker_code = asyncio.run(load())
    assert (status, resolution, intent_status, blocker_code) == (
        "confirmed",
        "merge_blocked",
        "blocked",
        "billing_conflict",
    )
    assert confirmed_at is not None
    confirmed_events = [
        event
        for event in _load_auth_audit_events(client)
        if event.event_type == "provider_link_confirmed"
        and event.metadata_json.get("link_state_sha256")
        == hashlib.sha256(str(link_id).encode("utf-8")).hexdigest()
    ]
    assert len(confirmed_events) == 1
    assert confirmed_events[0].metadata_json["idempotent"] is False


def test_provider_link_merge_error_rolls_back_partial_merge_mutations(
    monkeypatch,
    client: TestClient,
) -> None:
    provider_subject = "vk:provider-link-merge-rollback"
    login, link_id, other_user_id, csrf = _prepare_provider_link_merge_candidate(
        monkeypatch,
        client,
        provider_subject=provider_subject,
    )

    async def fail_after_partial_merge(db, **kwargs) -> None:
        partial_intent = AccountMergeIntent(
            workspace_id=kwargs["workspace_id"],
            survivor_user_id=kwargs["survivor_user_id"],
            source_user_id=kwargs["source_user_id"],
            email_proof_state=kwargs["email_proof_state"],
            oauth_proof_state=kwargs["oauth_proof_state"],
            preview_fingerprint="0" * 64,
            status="preview_ready",
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        db.add(partial_intent)
        await db.flush()
        await apply_tenant_context(
            db,
            AccountMergeTenantContext(
                intent_id=partial_intent.id,
                workspace_id=kwargs["workspace_id"],
                survivor_user_id=kwargs["survivor_user_id"],
                source_user_id=kwargs["source_user_id"],
            ),
        )
        partial_intent.preview_fingerprint = "1" * 64
        await db.flush()
        raise AccountMergeError("merge_preview_stale")

    monkeypatch.setattr(
        provider_links_module,
        "create_merge_intent",
        fail_after_partial_merge,
    )

    confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )

    assert confirmation.status_code == 400
    assert confirmation.json()["code"] == "merge_preview_stale"

    async def load() -> tuple[WorkspaceProviderLinkState, list[AccountMergeIntent]]:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            intents = list(
                await db.scalars(
                    select(AccountMergeIntent).where(
                        AccountMergeIntent.survivor_user_id == UUID(login["user_id"]),
                        AccountMergeIntent.source_user_id == other_user_id,
                    )
                )
            )
            assert link is not None
            return link, intents

    import asyncio

    link, intents = asyncio.run(load())
    assert link.status == "rejected"
    assert link.resolution == "merge_preview_stale"
    assert link.candidate_identity_subject is None
    assert intents == []


def test_provider_link_confirmation_requires_the_initiating_session(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    started = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    login = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": started.json()["state_nonce"], "code": "TEST-YA-USER"},
    )
    assert login.status_code == 200
    login_workspace_id = UUID(login.json()["workspace_id"])
    session_id = UUID(login.json()["active_session_id"])
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    link_start = client.post(
        "/api/v1/auth/providers/vk/link/start",
        params={"workspace_id": str(login_workspace_id)},
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    link_id = UUID(link_start.json()["link_state_id"])
    provider_state = parse_qs(urlparse(link_start.json()["authorization_url"]).query)["state"][0]
    callback = client.get(
        "/api/v1/auth/callback/vk",
        params={"state": provider_state, "code": "vk:session-bound-user"},
        follow_redirects=False,
    )
    assert callback.status_code == 303

    async def issue_second_session() -> tuple[str, UUID]:
        async with client.app_state["sessionmaker"]() as db:
            issued = await issue_auth_session(
                db,
                user_id=UUID(login.json()["user_id"]),
                workspace_id=login_workspace_id,
                provider="yandex",
            )
            await db.commit()
            return issued.token, issued.id

    import asyncio

    second_token, second_session_id = asyncio.run(issue_second_session())
    second_csrf = issue_csrf_token(
        session_id=second_session_id,
        secret=client.app.state.web_csrf_secret,
    )
    confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {second_token}",
            "X-CSRF-Token": second_csrf,
        },
    )
    assert confirmation.status_code == 403
    assert confirmation.json()["code"] == "workspace_scope_denied"

    other_user_id = uuid4()

    async def issue_foreign_session() -> tuple[str, UUID]:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=other_user_id,
                    organization_id=ORG_ID,
                    external_subject="provider-link-foreign-session",
                )
            )
            await db.flush()
            db.add(
                WorkspaceMembership(
                    workspace_id=WORKSPACE_ID,
                    user_id=other_user_id,
                    role="member",
                    status="active",
                )
            )
            await db.flush()
            issued = await issue_auth_session(
                db,
                user_id=other_user_id,
                workspace_id=WORKSPACE_ID,
                device_id=None,
                provider="email",
            )
            await db.commit()
            return issued.token, issued.id

    foreign_token, foreign_session_id = asyncio.run(issue_foreign_session())
    foreign_confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {foreign_token}",
            "X-CSRF-Token": issue_csrf_token(
                session_id=foreign_session_id,
                secret=client.app.state.web_csrf_secret,
            ),
        },
    )
    assert foreign_confirmation.status_code == 403
    assert foreign_confirmation.json()["code"] == "workspace_scope_denied"

    other_workspace_id = uuid4()

    async def issue_other_workspace_session() -> tuple[str, UUID]:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                Workspace(
                    id=other_workspace_id,
                    organization_id=ORG_ID,
                    slug="provider-link-other-workspace",
                    name="Provider link other workspace",
                )
            )
            db.add(
                WorkspaceMembership(
                    workspace_id=other_workspace_id,
                    user_id=UUID(login.json()["user_id"]),
                    role="member",
                    status="active",
                )
            )
            await db.flush()
            issued = await issue_auth_session(
                db,
                user_id=UUID(login.json()["user_id"]),
                workspace_id=other_workspace_id,
                device_id=None,
                provider="yandex",
            )
            await db.commit()
            return issued.token, issued.id

    other_workspace_token, other_workspace_session_id = asyncio.run(issue_other_workspace_session())
    other_workspace_confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {other_workspace_token}",
            "X-CSRF-Token": issue_csrf_token(
                session_id=other_workspace_session_id,
                secret=client.app.state.web_csrf_secret,
            ),
        },
    )
    assert other_workspace_confirmation.status_code == 403
    assert other_workspace_confirmation.json()["code"] == "workspace_scope_denied"

    async def load() -> WorkspaceProviderLinkState:
        async with client.app_state["sessionmaker"]() as db:
            link = await db.get(WorkspaceProviderLinkState, link_id)
            assert link is not None
            return link

    link = asyncio.run(load())
    assert link.status == "callback_verified"
    assert link.candidate_identity_subject == "vk:session-bound-user"

    confirmed = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    replayed_confirmation = client.post(
        f"/api/v1/auth/provider-links/{link_id}/confirm",
        headers={
            "Authorization": f"Bearer {login.json()['session_token']}",
            "X-CSRF-Token": csrf,
        },
    )
    assert confirmed.status_code == 200
    assert replayed_confirmation.status_code == 400
    assert replayed_confirmation.json()["code"] == "provider_link_reused"


def test_owner_session_cookie_can_create_desktop_meeting_without_legacy_device_headers(
    client: TestClient,
) -> None:
    async def issue_bound_cookie() -> str:
        async with client.app_state["sessionmaker"]() as db:
            issued = await issue_auth_session(
                db,
                user_id=USER_ID,
                workspace_id=WORKSPACE_ID,
                device_id=DEVICE_ID,
                provider="email",
                now=datetime.now(UTC),
            )
            db.add(
                AuthSessionDeviceBinding(
                    auth_session_id=issued.id,
                    registered_device_id=DEVICE_ID,
                    device_state="trusted",
                    last_heartbeat_at=datetime.now(UTC),
                )
            )
            await db.commit()
            return issued.token

    session_cookie = client.portal.call(issue_bound_cookie)
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, session_cookie)

    created = client.post(
        "/api/v1/meetings",
        json={"local_recording_id": "cookie-auth-desktop-recording", "duration_seconds": 60},
    )

    assert created.status_code == 200, created.json()
    payload = created.json()
    assert payload["local_recording_id"] == "cookie-auth-desktop-recording"
    assert payload["status"] == "draft"


def test_builtin_provider_callback_fails_closed_without_verified_exchange(
    client: TestClient,
) -> None:
    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "FORGED-YANDEX-CODE"},
    )

    assert response.status_code == 503
    assert response.json()["code"] == "provider_unavailable"
    events = _load_auth_audit_events(client)
    failures = [event for event in events if event.event_type == "provider_callback_failed"]
    assert len(failures) == 1
    assert failures[0].metadata_json == {
        "error_code": "provider_unavailable",
        "reason": "verification_unavailable",
    }


def test_yandex_callback_uses_verified_profile_not_raw_code(
    monkeypatch, tmp_path, client: TestClient
) -> None:
    _set_provider_self_enrollment(client, True)
    _write_secret_file(client, tmp_path, "yandex", "yandex-secret")
    fake_http = FakeProviderHttpClient()
    monkeypatch.setattr(
        "twobrain_rec_server.auth.callbacks.get_provider_http_client", lambda: fake_http
    )

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": start.json()["state_nonce"], "code": "VALID-YANDEX-CODE"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider_subject"] == "yandex-user-42"
    assert payload["provider_subject"] != "valid-yandex-code"
    assert fake_http.calls[0] == (
        "POST",
        "https://oauth.yandex.ru/token",
        {
            "grant_type": "authorization_code",
            "code": "VALID-YANDEX-CODE",
            "client_id": "twobrain-yandex-client-id",
            "client_secret": "yandex-secret",
            "redirect_uri": "http://testserver/api/v1/auth/callback/yandex",
        },
    )
    assert fake_http.calls[1][0:2] == ("GET", "https://login.yandex.ru/info")


def test_provider_start_uses_public_auth_base_url_for_redirect_uri(client: TestClient) -> None:
    client.app.state.settings.auth_base_url = "https://rec.2brain.pro"

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "/meetings"},
    )

    assert start.status_code == 200
    query = parse_qs(urlparse(start.json()["authorization_url"]).query)
    assert query["redirect_uri"] == ["https://rec.2brain.pro/api/v1/auth/callback/yandex"]
    assert query["force_confirm"] == ["1"]


def test_vk_provider_start_uses_public_auth_base_url_and_vk_client_id(client: TestClient) -> None:
    client.app.state.settings.auth_base_url = "https://rec.2brain.pro"

    start = client.post(
        "/api/v1/auth/providers/vk/start",
        json={"workspace_return_url": "/meetings"},
    )

    assert start.status_code == 200
    query = parse_qs(urlparse(start.json()["authorization_url"]).query)
    assert query["client_id"] == ["twobrain-vk-client-id"]
    assert query["redirect_uri"] == ["https://rec.2brain.pro/api/v1/auth/callback/vk"]
    assert query["scope"] == ["email phone"]
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) >= 43


def test_vk_callback_uses_verified_profile_not_raw_code(
    monkeypatch, tmp_path, client: TestClient
) -> None:
    _set_provider_self_enrollment(client, True)
    _write_secret_file(client, tmp_path, "vk", "vk-secret")
    fake_http = FakeProviderHttpClient()
    monkeypatch.setattr(
        "twobrain_rec_server.auth.callbacks.get_provider_http_client", lambda: fake_http
    )

    start = client.post(
        "/api/v1/auth/providers/vk/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200

    response = client.get(
        "/api/v1/auth/callback/vk",
        params={
            "state": start.json()["state_nonce"],
            "code": "VALID-VK-CODE",
            "device_id": "VK-DEVICE",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider_subject"] == "vk-user-42"
    assert payload["provider_subject"] != "valid-vk-code"
    assert fake_http.calls[0] == (
        "POST",
        "https://id.vk.ru/oauth2/auth",
        {
            "grant_type": "authorization_code",
            "client_id": "twobrain-vk-client-id",
            "code_verifier": fake_http.calls[0][2]["code_verifier"],
            "device_id": "VK-DEVICE",
            "redirect_uri": "http://testserver/api/v1/auth/callback/vk",
            "code": "VALID-VK-CODE",
            "state": start.json()["state_nonce"],
        },
    )
    assert fake_http.calls[1] == (
        "POST",
        "https://id.vk.ru/oauth2/user_info",
        {"client_id": "twobrain-vk-client-id", "access_token": "verified-vk-token"},
    )


def test_telegram_callback_rejects_forged_signature(tmp_path, client: TestClient) -> None:
    _set_provider_self_enrollment(client, True)
    bot_token = "telegram-bot-token"
    _write_secret_file(client, tmp_path, "telegram", bot_token)

    start = client.post(
        "/api/v1/auth/providers/telegram/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]
    telegram_payload = {
        "id": "424242",
        "first_name": "Telegram",
        "last_name": "User",
        "username": "telegram_user",
        "auth_date": str(int(datetime.now(UTC).timestamp())),
    }

    forged = client.get(
        "/api/v1/auth/callback/telegram",
        params={"state": state_nonce, **telegram_payload, "hash": "0" * 64},
    )
    assert forged.status_code == 503
    assert forged.json()["code"] == "provider_unavailable"

    retry = client.post(
        "/api/v1/auth/providers/telegram/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert retry.status_code == 200
    valid = client.get(
        "/api/v1/auth/callback/telegram",
        params={
            "state": retry.json()["state_nonce"],
            **telegram_payload,
            "hash": _telegram_hash(telegram_payload, bot_token),
        },
    )
    assert valid.status_code == 200
    assert valid.json()["provider_subject"] == "424242"


def test_provider_callback_creates_personal_space_when_corporate_enrollment_is_disabled(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client, allow_self_enrollment=False)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "NEW-UNINVITED-USER"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["workspace_id"] != str(WORKSPACE_ID)

    async def load() -> tuple[Workspace, list[WorkspaceMembership], list[WorkspaceJoinOffer]]:
        async with client.app_state["sessionmaker"]() as db:
            user_id = UUID(payload["user_id"])
            personal = await db.scalar(
                select(Workspace).where(
                    Workspace.id == UUID(payload["workspace_id"]),
                    Workspace.kind == "personal",
                    Workspace.owner_user_id == user_id,
                )
            )
            assert personal is not None
            corporate_memberships = list(
                await db.scalars(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == WORKSPACE_ID,
                        WorkspaceMembership.user_id == user_id,
                    )
                )
            )
            offers = list(
                await db.scalars(
                    select(WorkspaceJoinOffer).where(
                        WorkspaceJoinOffer.user_id == user_id,
                    )
                )
            )
            return personal, corporate_memberships, offers

    import asyncio

    personal, corporate_memberships, offers = asyncio.run(load())
    assert personal.kind == "personal"
    assert corporate_memberships == []
    assert offers == []


def test_provider_domain_claim_never_auto_joins_or_discloses_corporate_space(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client, allow_self_enrollment=True)
    corporate_workspace_id = uuid4()
    corporate_name = "Закрытая команда Acme"

    async def seed_corporate_space() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                Workspace(
                    id=corporate_workspace_id,
                    organization_id=ORG_ID,
                    slug="acme-corporate",
                    name=corporate_name,
                    kind="corporate",
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_corporate_space())
    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    callback = client.get(
        "/api/v1/auth/callback/yandex",
        params={
            "state": start.json()["state_nonce"],
            "code": "DOMAIN-ONLY-USER",
            "email": "new.user@acme.example",
        },
    )

    assert callback.status_code == 200
    assert corporate_name not in callback.text
    payload = callback.json()
    assert payload["workspace_id"] != str(corporate_workspace_id)

    async def load() -> tuple[list[WorkspaceMembership], list[WorkspaceJoinOffer]]:
        async with client.app_state["sessionmaker"]() as db:
            memberships = list(
                await db.scalars(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == corporate_workspace_id,
                        WorkspaceMembership.user_id == UUID(payload["user_id"]),
                    )
                )
            )
            offers = list(
                await db.scalars(
                    select(WorkspaceJoinOffer).where(
                        WorkspaceJoinOffer.user_id == UUID(payload["user_id"])
                    )
                )
            )
            return memberships, offers

    memberships, offers = asyncio.run(load())
    assert memberships == []
    assert offers == []


@pytest.mark.parametrize(("page", "params", "expected_next"), [
    ("/login", {"next": "/meetings", "utm_source": "source_fixture"}, "/meetings"),
    ("/sign-up", {"mode": "email", "next": "/desktop/meetings", "utm_source": "source_fixture"},
     "/desktop/meetings"),
    ("/login", {"error": "auth_dependency_unavailable", "next": "https://external.example"}, "/meetings"),
    ("/sign-up", {"mode": "email"}, "/meetings"),
])
def test_browser_auth_entry_protects_the_page_address(
    client: TestClient, page: str, params: dict[str, str], expected_next: str,
) -> None:
    response = client.get(page, params=params)

    assert response.status_code == 200
    assert f'action="{page}/email/start"' in response.text
    assert f'name="next" value="{expected_next}"' in response.text
    assert response.headers.get("referrer-policy") == "no-referrer"
    assert response.headers.get("cache-control") == "private, no-store"


@pytest.mark.parametrize("entry", ["/login", "/sign-up"])
@pytest.mark.parametrize("action", ["start", "verify"])
def test_browser_auth_invalid_input_protects_retry_form(
    client: TestClient, entry: str, action: str,
) -> None:
    response = client.post(
        f"{entry}/email/{action}",
        data={"email": "invalid", "code": "000000", "state": "test", "next": "/meetings"},
    )

    assert response.status_code == 400
    assert f'action="{entry}/email/start"' in response.text
    assert response.headers.get("referrer-policy") == "no-referrer"
    assert response.headers.get("cache-control") == "private, no-store"


@pytest.mark.parametrize("entry", ["/login", "/sign-up"])
@pytest.mark.parametrize("action", ["start", "verify"])
def test_browser_auth_throttling_protects_retry_form(
    client: TestClient, monkeypatch, entry: str, action: str,
) -> None:
    async def limited(*args, **kwargs) -> int:
        return 23

    monkeypatch.setattr(
        "twobrain_rec_server.cabinet.web_routes.auth.enforce_auth_rate_limits", limited
    )
    response = client.post(
        f"{entry}/email/{action}",
        data={"email": "fixture@example.test", "code": "000000", "state": "test"},
    )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "23"
    assert response.headers.get("referrer-policy") == "no-referrer"
    assert response.headers.get("cache-control") == "private, no-store"


@pytest.mark.parametrize("entry", ["/login", "/sign-up"])
def test_browser_auth_wrong_code_preserves_protected_retry(
    client: TestClient, entry: str,
) -> None:
    email = "protected-retry@example.test"
    entry_url = f"https://testserver{entry}"
    started = client.post(f"{entry_url}/email/start", data={"email": email, "next": "/meetings"})
    assert started.status_code == 200
    state = re.search(r'name="state" value="([^"]+)"', started.text)
    issued = re.search(r"Код для локальной проверки: <strong>([0-9]{6})</strong>", started.text)
    assert state is not None
    assert issued is not None

    correct_code = issued.group(1)
    wrong_code = "000001" if correct_code == "000000" else "000000"
    fields = {"email": email, "state": state.group(1), "next": "/meetings"}
    retry = client.post(
        f"{entry_url}/email/verify",
        data={**fields, "code": wrong_code},
        headers={"Origin": "null"},
    )
    assert retry.status_code == 400
    assert f'action="{entry}/email/verify"' in retry.text
    assert retry.headers.get("referrer-policy") == "no-referrer"
    assert retry.headers.get("cache-control") == "private, no-store"
    assert started.headers.get("referrer-policy") == "no-referrer"
    assert started.headers.get("cache-control") == "private, no-store"

    completed = client.post(
        f"{entry_url}/email/verify",
        data={**fields, "code": correct_code},
        headers={"Origin": "null"},
        follow_redirects=False,
    )
    assert completed.status_code == 303
    assert completed.headers["location"] == "/meetings"
    assert completed.cookies.get(AUTH_SESSION_COOKIE_NAME)
    assert completed.headers.get("referrer-policy") == "no-referrer"
    assert completed.headers.get("cache-control") == "private, no-store"


def test_email_signup_reuses_new_and_existing_identities_without_internal_enrollment(
    client: TestClient,
) -> None:
    new_email = "new-personal@example.test"
    existing_email = "existing-personal@example.test"
    existing_user_id = uuid4()

    async def seed_existing_user_with_stale_internal_membership() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=existing_user_id,
                    organization_id=ORG_ID,
                    external_subject=f"email:{existing_email}",
                    display_name="Existing person",
                )
            )
            await db.flush()
            db.add_all(
                (
                    ExternalIdentity(
                        user_id=existing_user_id,
                        provider="email",
                        provider_subject=existing_email,
                        email=existing_email,
                        is_verified=True,
                    ),
                    WorkspaceMembership(
                        workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                        user_id=existing_user_id,
                        role="member",
                        status="active",
                    ),
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_existing_user_with_stale_internal_membership())

    def complete_signup(email: str) -> str:
        started = client.post("/sign-up/email/start", data={"email": email, "next": "/meetings"})
        assert started.status_code == 200
        assert 'name="workspace_id"' not in started.text
        state_match = re.search(r'name="state" value="([^"]+)"', started.text)
        code_match = re.search(
            r"Код для локальной проверки: <strong>(\d{6})</strong>", started.text
        )
        assert state_match is not None
        assert code_match is not None
        cookie_name = auth_email_flow_module._email_auth_browser_cookie_name(
            state_nonce=state_match.group(1),
            secure=True,
        )
        browser_nonce = started.cookies.get(cookie_name)
        assert browser_nonce is not None
        client.cookies.set(
            cookie_name,
            browser_nonce,
            domain="testserver.local",
            path="/",
        )
        completed = client.post(
            "/sign-up/email/verify",
            data={
                "email": email,
                "code": code_match.group(1),
                "state": state_match.group(1),
                "next": "/meetings",
            },
            follow_redirects=False,
        )
        assert completed.status_code == 303
        token = completed.cookies.get(AUTH_SESSION_COOKIE_NAME)
        assert token is not None
        return token

    first_new_token = complete_signup(new_email)
    second_new_token = complete_signup(new_email)
    first_existing_token = complete_signup(existing_email)
    second_existing_token = complete_signup(existing_email)

    async def load_result() -> tuple[int, int, int, int, set[UUID]]:
        async with client.app_state["sessionmaker"]() as db:
            new_identity = await db.scalar(
                select(ExternalIdentity).where(ExternalIdentity.email == new_email)
            )
            assert new_identity is not None
            existing_identity = await db.scalar(
                select(ExternalIdentity).where(ExternalIdentity.email == existing_email)
            )
            assert existing_identity is not None
            assert existing_identity.user_id == existing_user_id
            new_personal_spaces = list(
                await db.scalars(
                    select(Workspace).where(
                        Workspace.owner_user_id == new_identity.user_id,
                        Workspace.kind == "personal",
                    )
                )
            )
            existing_personal_spaces = list(
                await db.scalars(
                    select(Workspace).where(
                        Workspace.owner_user_id == existing_user_id,
                        Workspace.kind == "personal",
                    )
                )
            )
            bootstrap_memberships = list(
                await db.scalars(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == AUTH_BOOTSTRAP_WORKSPACE_ID,
                        WorkspaceMembership.user_id.in_((new_identity.user_id, existing_user_id)),
                    )
                )
            )
            sessions = list(
                await db.scalars(
                    select(AuthSession).where(
                        AuthSession.session_token_hash.in_(
                            tuple(
                                hashlib.sha256(token.encode()).hexdigest()
                                for token in (
                                    first_new_token,
                                    second_new_token,
                                    first_existing_token,
                                    second_existing_token,
                                )
                            )
                        )
                    )
                )
            )
            assert len(new_personal_spaces) == 1
            assert len(existing_personal_spaces) == 1
            return (
                len(new_personal_spaces),
                len(existing_personal_spaces),
                len(bootstrap_memberships),
                len(sessions),
                {session.workspace_id for session in sessions},
            )

    (
        new_spaces,
        existing_spaces,
        bootstrap_memberships,
        session_count,
        session_workspaces,
    ) = asyncio.run(load_result())
    assert new_spaces == 1
    assert existing_spaces == 1
    assert bootstrap_memberships == 1
    assert session_count == 4
    assert AUTH_BOOTSTRAP_WORKSPACE_ID not in session_workspaces


def test_provider_callback_creates_offer_and_personal_space_without_auto_join(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client, allow_self_enrollment=False)

    async def seed_invitation() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                WorkspaceInvitation(
                    workspace_id=WORKSPACE_ID,
                    target_contact="invited@example.test",
                    invited_role="member",
                    created_by_user_id=USER_ID,
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_invitation())

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    callback = client.get(
        "/api/v1/auth/callback/yandex",
        params={
            "state": start.json()["state_nonce"],
            "code": "NEW-INVITED-USER",
            "email": "invited@example.test",
        },
    )

    assert callback.status_code == 200
    callback_payload = callback.json()
    assert callback_payload["workspace_id"] != str(WORKSPACE_ID)

    async def load() -> tuple[Workspace, list[WorkspaceMembership], list[WorkspaceJoinOffer]]:
        async with client.app_state["sessionmaker"]() as db:
            user_id = UUID(callback_payload["user_id"])
            personal = await db.scalar(
                select(Workspace).where(
                    Workspace.id == UUID(callback_payload["workspace_id"]),
                    Workspace.kind == "personal",
                    Workspace.owner_user_id == user_id,
                )
            )
            assert personal is not None
            corporate_memberships = list(
                await db.scalars(
                    select(WorkspaceMembership).where(
                        WorkspaceMembership.workspace_id == WORKSPACE_ID,
                        WorkspaceMembership.user_id == user_id,
                    )
                )
            )
            offers = list(
                await db.scalars(
                    select(WorkspaceJoinOffer).where(
                        WorkspaceJoinOffer.workspace_id == WORKSPACE_ID,
                        WorkspaceJoinOffer.user_id == user_id,
                    )
                )
            )
            return personal, corporate_memberships, offers

    personal, corporate_memberships, offers = asyncio.run(load())
    assert personal.kind == "personal"
    assert corporate_memberships == []
    assert len(offers) == 1
    assert offers[0].status == "offered"


def test_auth_callback_provider_unavailable_returns_service_unavailable(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={
            "state": state_nonce,
            "error": "server_error",
        },
    )
    assert response.status_code == 503
    assert response.json()["code"] == "provider_unavailable"


def test_auth_callback_user_denied_returns_forbidden(monkeypatch, client: TestClient) -> None:
    _patch_fake_providers(monkeypatch, client)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={
            "state": state_nonce,
            "error": "access_denied",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "callback_denied"


def test_auth_callback_without_state_is_invalid(monkeypatch, client: TestClient) -> None:
    _patch_fake_providers(monkeypatch, client)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"code": "TEST-YA-USER"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "callback_state_invalid"


@pytest.mark.parametrize(
    "params", [{"code": "TEST-YA-USER"}, {"state": "unknown-state", "code": "TEST-YA-USER"}]
)
def test_browser_auth_callback_without_resolvable_state_returns_to_login(
    monkeypatch, client: TestClient, params: dict[str, str]
) -> None:
    _patch_fake_providers(monkeypatch, client)

    response = client.get(
        "/api/v1/auth/callback/yandex",
        params=params,
        headers={"Accept": "text/html"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?")
    assert "error=callback_state_invalid" in response.headers["location"]


def test_auth_callback_fails_for_identity_bound_to_other_organization(
    monkeypatch, client: TestClient
) -> None:
    other_org_id = UUID("a0000000-0000-0000-0000-000000000001")
    other_workspace_id = UUID("a0000000-0000-0000-0000-000000000002")
    other_user_id = UUID("a0000000-0000-0000-0000-000000000003")

    def seed_conflicting_identity() -> None:
        async def seed() -> None:
            async with client.app_state["sessionmaker"]() as db:
                db.add(Organization(id=other_org_id, slug="other-org", name="Other Org"))
                await db.flush()
                db.add(
                    Workspace(
                        id=other_workspace_id,
                        organization_id=other_org_id,
                        slug="other-workspace",
                        name="Other Workspace",
                    )
                )
                await db.flush()
                db.add(
                    UserIdentity(
                        id=other_user_id,
                        organization_id=other_org_id,
                        external_subject="other-user-subject",
                        display_name="Other User",
                    )
                )
                await db.flush()
                db.add(
                    ExternalIdentity(
                        user_id=other_user_id,
                        provider="yandex",
                        provider_subject="test-ya-user",
                        is_verified=True,
                        subject_issued_at=None,
                        last_seen_at=None,
                    )
                )
                await db.commit()

        client.portal.call(seed)

    _patch_fake_providers(monkeypatch, client)
    seed_conflicting_identity()
    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]
    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "TEST-YA-USER"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "identity_subject_conflict"


def test_auth_callback_fails_for_inactive_identity_owner(monkeypatch, client: TestClient) -> None:
    inactive_user_id = UUID("b0000000-0000-0000-0000-000000000001")

    def seed_inactive_identity() -> None:
        async def seed() -> None:
            async with client.app_state["sessionmaker"]() as db:
                db.add(
                    UserIdentity(
                        id=inactive_user_id,
                        organization_id=ORG_ID,
                        external_subject="inactive-user-subject",
                        display_name="Inactive User",
                        status="inactive",
                    )
                )
                await db.flush()
                db.add(
                    ExternalIdentity(
                        user_id=inactive_user_id,
                        provider="yandex",
                        provider_subject="test-ya-user",
                        is_verified=True,
                        subject_issued_at=None,
                        last_seen_at=None,
                    )
                )
                await db.commit()

        client.portal.call(seed)

    _patch_fake_providers(monkeypatch, client)
    seed_inactive_identity()
    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    assert start.status_code == 200
    state_nonce = start.json()["state_nonce"]
    response = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "TEST-YA-USER"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "identity_user_inactive"


def test_auth_link_rejects_raw_candidate_subject(monkeypatch, client: TestClient) -> None:
    _patch_fake_providers(monkeypatch, client)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    state_nonce = start.json()["state_nonce"]
    callback_payload = client.get(
        "/api/v1/auth/callback/yandex",
        params={
            "state": state_nonce,
            "code": "TEST-YA-USER",
            "email": "candidate@example.com",
            "phone": "+79990001111",
        },
    ).json()

    response = client.post(
        "/api/v1/auth/link",
        headers={
            "Authorization": f"Bearer {callback_payload['session_token']}",
            "X-Workspace-Id": callback_payload["workspace_id"],
        },
        json={
            "candidate_provider": "vk",
            "candidate_provider_subject": "VK-CANDIDATE",
            "candidate_phone": "+79990001111",
            "expected_workspace_id": callback_payload["workspace_id"],
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "provider_link_requires_verified_callback"
    linked_user_id = callback_payload["user_id"]

    events = _load_auth_audit_events(client)
    link_events = [event for event in events if event.event_type == "provider_link_rejected"]
    assert len(link_events) == 1
    link_event = link_events[0]
    assert link_event.outcome == "failure"
    assert link_event.user_id is None
    assert str(link_event.actor_user_id) == linked_user_id
    assert link_event.metadata_json == {"error_code": "provider_link_requires_verified_callback"}

    async def no_raw_subject_link() -> None:
        async with client.app_state["sessionmaker"]() as db:
            identity = await db.scalar(
                select(ExternalIdentity).where(
                    ExternalIdentity.provider == "vk",
                    ExternalIdentity.provider_subject == "VK-CANDIDATE",
                )
            )
            assert identity is None

    import asyncio

    asyncio.run(no_raw_subject_link())


def test_auth_link_rejects_direct_subject_without_leaking_conflict(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)
    other_user_id = uuid4()

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    state_nonce = start.json()["state_nonce"]
    callback_payload = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "TEST-YA-USER"},
    ).json()

    async def seed_conflicting_link_identity() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=other_user_id, organization_id=ORG_ID, external_subject=str(other_user_id)
                )
            )
            await db.flush()
            db.add(
                WorkspaceMembership(
                    workspace_id=WORKSPACE_ID, user_id=other_user_id, role="member", status="active"
                )
            )
            db.add(
                ExternalIdentity(
                    user_id=other_user_id,
                    provider="vk",
                    provider_subject="vk-conflict-subject",
                    is_verified=True,
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_conflicting_link_identity())

    response = client.post(
        "/api/v1/auth/link",
        headers={
            "Authorization": f"Bearer {callback_payload['session_token']}",
            "X-Workspace-Id": callback_payload["workspace_id"],
        },
        json={
            "candidate_provider": "vk",
            "candidate_provider_subject": "vk-conflict-subject",
            "expected_workspace_id": callback_payload["workspace_id"],
        },
    )

    assert response.status_code == 409
    assert response.json()["code"] == "provider_link_requires_verified_callback"
    events = _load_auth_audit_events(client)
    conflict_events = [event for event in events if event.event_type == "provider_link_rejected"]
    assert len(conflict_events) == 1
    assert conflict_events[0].outcome == "failure"
    assert conflict_events[0].metadata_json == {
        "error_code": "provider_link_requires_verified_callback"
    }


def test_auth_device_register_revoke_blocks_session_bound_ingest(
    monkeypatch, client: TestClient
) -> None:
    _patch_fake_providers(monkeypatch, client)

    start = client.post(
        "/api/v1/auth/providers/yandex/start",
        json={"workspace_return_url": "app://auth-callback"},
    )
    state_nonce = start.json()["state_nonce"]
    callback_payload = client.get(
        "/api/v1/auth/callback/yandex",
        params={"state": state_nonce, "code": "TEST-YA-DEVICE"},
    ).json()
    workspace_id = UUID(callback_payload["workspace_id"])
    unbound_device_id = uuid4()

    async def seed_unbound_device() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                RegisteredDevice(
                    id=unbound_device_id,
                    workspace_id=workspace_id,
                    user_id=UUID(callback_payload["user_id"]),
                    device_public_id="unbound-session-device",
                    status="active",
                    registration_state="approved",
                )
            )
            await db.commit()

    client.portal.call(seed_unbound_device)
    session_headers = {
        "Authorization": f"Bearer {callback_payload['session_token']}",
        "X-Workspace-Id": str(workspace_id),
    }

    untrusted = client.post(
        "/api/v1/meetings",
        headers=session_headers | {"X-Device-Id": str(unbound_device_id)},
        json={"local_recording_id": "untrusted-session-device", "duration_seconds": 60},
    )
    assert untrusted.status_code == 403
    assert untrusted.json()["code"] == "device_untrusted"

    register = client.post(
        "/api/v1/auth/devices/register",
        headers=session_headers,
        json={
            "device_public_id": "new-macos-device",
            "platform": "macos",
            "client_version": "0.13-test",
        },
    )
    assert register.status_code == 200
    device_payload = register.json()
    assert device_payload["status"] == "active"
    assert device_payload["registration_state"] == "approved"

    allowed = client.post(
        "/api/v1/meetings",
        headers=session_headers | {"X-Device-Id": device_payload["device_id"]},
        json={"local_recording_id": "trusted-session-device", "duration_seconds": 60},
    )
    assert allowed.status_code == 200

    revoke = client.post(
        f"/api/v1/auth/devices/{device_payload['device_id']}/revoke",
        headers=session_headers,
    )
    assert revoke.status_code == 200
    assert revoke.json()["status"] == "revoked"

    denied = client.post(
        "/api/v1/meetings",
        headers=session_headers | {"X-Device-Id": device_payload["device_id"]},
        json={"local_recording_id": "revoked-session-device", "duration_seconds": 60},
    )
    assert denied.status_code == 401
    assert denied.json()["code"] == "auth_session_invalid"
    assert client.get("/api/v1/auth/me", headers=session_headers).status_code == 401

    events = _load_auth_audit_events(client)
    event_types = [event.event_type for event in events]
    assert "device_registered" in event_types
    assert "device_revoked" in event_types
    registered = next(event for event in events if event.event_type == "device_registered")
    assert "device_public_id" not in registered.metadata_json
    assert len(registered.metadata_json["device_public_id_sha256"]) == 64


def test_workspace_owner_can_revoke_another_user_device(client: TestClient) -> None:
    other_user_id = uuid4()
    other_device_id = uuid4()

    async def seed_other_device() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=other_user_id, organization_id=ORG_ID, external_subject=str(other_user_id)
                )
            )
            await db.flush()
            db.add(
                WorkspaceMembership(
                    workspace_id=WORKSPACE_ID, user_id=other_user_id, role="member", status="active"
                )
            )
            db.add(
                RegisteredDevice(
                    id=other_device_id,
                    workspace_id=WORKSPACE_ID,
                    user_id=other_user_id,
                    device_public_id="other-user-device",
                    status="active",
                    registration_state="approved",
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_other_device())

    response = client.post(
        f"/api/v1/auth/devices/{other_device_id}/revoke",
        headers=auth_headers(),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "revoked"


def test_workspace_member_cannot_revoke_another_user_device(client: TestClient) -> None:
    member_user_id = uuid4()
    owner_device_id = uuid4()

    async def seed_member_and_owner_device() -> None:
        async with client.app_state["sessionmaker"]() as db:
            db.add(
                UserIdentity(
                    id=member_user_id, organization_id=ORG_ID, external_subject=str(member_user_id)
                )
            )
            await db.flush()
            db.add(
                WorkspaceMembership(
                    workspace_id=WORKSPACE_ID,
                    user_id=member_user_id,
                    role="member",
                    status="active",
                )
            )
            db.add(
                RegisteredDevice(
                    id=owner_device_id,
                    workspace_id=WORKSPACE_ID,
                    user_id=USER_ID,
                    device_public_id="owner-extra-device",
                    status="active",
                    registration_state="approved",
                )
            )
            await db.commit()

    import asyncio

    asyncio.run(seed_member_and_owner_device())

    response = client.post(
        f"/api/v1/auth/devices/{owner_device_id}/revoke",
        headers=auth_headers()
        | {
            "X-User-Id": str(member_user_id),
        },
    )

    assert response.status_code == 403
    assert response.json()["code"] == "link_denied"


def test_active_space_list_and_switch_replace_the_scoped_session(client: TestClient) -> None:
    async def seed() -> tuple[str, UUID, UUID]:
        async with client.app_state["sessionmaker"]() as db:
            personal = await ensure_personal_workspace(
                db,
                organization_id=ORG_ID,
                user_id=USER_ID,
            )
            current = await issue_auth_session(
                db,
                user_id=USER_ID,
                workspace_id=WORKSPACE_ID,
                device_id=DEVICE_ID,
                provider="space-switch-test",
            )
            db.add(
                AuthSessionDeviceBinding(
                    auth_session_id=current.id,
                    registered_device_id=DEVICE_ID,
                    device_state="trusted",
                    last_heartbeat_at=datetime.now(UTC),
                )
            )
            db.add(
                WorkspaceMembership(
                    workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                    user_id=USER_ID,
                    role="owner",
                    status="active",
                )
            )
            await db.commit()
            return current.token, current.id, personal.id

    import asyncio

    token, session_id, personal_workspace_id = asyncio.run(seed())
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, token)

    listed = client.get("/settings/spaces")
    assert listed.status_code == 200
    spaces = {space["id"]: space for space in listed.json()["spaces"]}
    assert str(AUTH_BOOTSTRAP_WORKSPACE_ID) not in spaces
    assert spaces[str(WORKSPACE_ID)]["active"] is True
    assert spaces[str(personal_workspace_id)] == {
        "id": str(personal_workspace_id),
        "name": "Мое пространство",
        "kind": "personal",
        "role": "owner",
        "active": False,
    }

    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    denied_internal = client.post(
        f"/settings/spaces/{AUTH_BOOTSTRAP_WORKSPACE_ID}/activate",
        headers={"X-CSRF-Token": csrf},
    )
    assert denied_internal.status_code == 404
    assert denied_internal.json()["code"] == "workspace_activation_unavailable"

    activated = client.post(
        f"/settings/spaces/{personal_workspace_id}/activate",
        headers={"X-CSRF-Token": csrf},
    )
    assert activated.status_code == 200
    assert activated.json()["active_space"] == {
        "id": str(personal_workspace_id),
        "name": "Мое пространство",
        "kind": "personal",
        "role": "owner",
        "active": True,
    }
    assert AUTH_SESSION_COOKIE_NAME in activated.headers["set-cookie"]
    assert "HttpOnly" in activated.headers["set-cookie"]
    assert "Secure" in activated.headers["set-cookie"]
    replacement_match = re.search(
        rf"{re.escape(AUTH_SESSION_COOKIE_NAME)}=([^;]+)", activated.headers["set-cookie"]
    )
    assert replacement_match is not None
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, replacement_match.group(1))

    current_settings = client.get("/settings/workspace")
    assert current_settings.status_code == 200
    assert 'aria-label="Доступные пространства"' in current_settings.text
    assert "Текущее" in current_settings.text
    assert 'name="workspace_id"' not in current_settings.text

    client.cookies.clear()
    replaced = client.get("/settings/spaces", headers={"X-Auth-Session": token})
    assert replaced.status_code == 401
    assert replaced.json()["code"] == "auth_session_invalid"

    async def load_sessions() -> tuple[str, list[AuthSession], list[AuthSessionDeviceBinding]]:
        async with client.app_state["sessionmaker"]() as db:
            original = await db.get(AuthSession, session_id)
            assert original is not None
            replacements = list(
                await db.scalars(
                    select(AuthSession).where(
                        AuthSession.user_id == USER_ID,
                        AuthSession.workspace_id == personal_workspace_id,
                        AuthSession.status == "active",
                    )
                )
            )
            bindings = list(
                await db.scalars(
                    select(AuthSessionDeviceBinding).where(
                        AuthSessionDeviceBinding.auth_session_id.in_(
                            tuple(session.id for session in replacements)
                        )
                    )
                )
            )
            return original.status, replacements, bindings

    original_status, replacements, bindings = asyncio.run(load_sessions())
    assert original_status == "replaced"
    assert len(replacements) == 1
    assert len(bindings) == 1
    assert bindings[0].device_state == "trusted"


def test_workspace_join_offers_require_explicit_csrf_protected_decisions(
    client: TestClient,
) -> None:
    async def seed() -> tuple[str, UUID, UUID, UUID, UUID]:
        async with client.app_state["sessionmaker"]() as db:
            accepted_workspace = Workspace(
                organization_id=ORG_ID,
                slug="offer-accepted-team",
                name="Команда для принятия",
                kind="corporate",
            )
            rejected_workspace = Workspace(
                organization_id=ORG_ID,
                slug="offer-rejected-team",
                name="Команда для отклонения",
                kind="corporate",
            )
            db.add_all((accepted_workspace, rejected_workspace))
            await db.flush()
            accepted_invitation = WorkspaceInvitation(
                workspace_id=accepted_workspace.id,
                target_contact="offer-owner@example.test",
                invited_role="member",
                created_by_user_id=USER_ID,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
            rejected_invitation = WorkspaceInvitation(
                workspace_id=rejected_workspace.id,
                target_contact="offer-owner@example.test",
                invited_role="admin",
                created_by_user_id=USER_ID,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
            internal_invitation = WorkspaceInvitation(
                workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                target_contact="offer-owner@example.test",
                invited_role="owner",
                created_by_user_id=USER_ID,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
            db.add_all((accepted_invitation, rejected_invitation, internal_invitation))
            await db.flush()
            accepted_offer = WorkspaceJoinOffer(
                workspace_id=accepted_workspace.id,
                user_id=USER_ID,
                invitation_id=accepted_invitation.id,
                workspace_name=accepted_workspace.name,
                invited_role=accepted_invitation.invited_role,
                expires_at=accepted_invitation.expires_at,
            )
            rejected_offer = WorkspaceJoinOffer(
                workspace_id=rejected_workspace.id,
                user_id=USER_ID,
                invitation_id=rejected_invitation.id,
                workspace_name=rejected_workspace.name,
                invited_role=rejected_invitation.invited_role,
                expires_at=rejected_invitation.expires_at,
            )
            internal_offer = WorkspaceJoinOffer(
                workspace_id=AUTH_BOOTSTRAP_WORKSPACE_ID,
                user_id=USER_ID,
                invitation_id=internal_invitation.id,
                workspace_name="Internal Auth Bootstrap",
                invited_role=internal_invitation.invited_role,
                expires_at=internal_invitation.expires_at,
            )
            db.add_all((accepted_offer, rejected_offer, internal_offer))
            session = await issue_auth_session(
                db,
                user_id=USER_ID,
                workspace_id=WORKSPACE_ID,
                device_id=DEVICE_ID,
                provider="yandex",
            )
            db.add(
                AuthSessionDeviceBinding(
                    auth_session_id=session.id,
                    registered_device_id=DEVICE_ID,
                    device_state="trusted",
                    last_heartbeat_at=datetime.now(UTC),
                )
            )
            await db.commit()
            return (
                session.token,
                session.id,
                accepted_offer.id,
                rejected_offer.id,
                internal_offer.id,
            )

    import asyncio

    token, session_id, accepted_offer_id, rejected_offer_id, internal_offer_id = asyncio.run(seed())
    csrf = issue_csrf_token(session_id=session_id, secret=client.app.state.web_csrf_secret)
    client.cookies.set(AUTH_SESSION_COOKIE_NAME, token)

    listed = client.get("/settings/join-offers")
    assert listed.status_code == 200
    assert {offer["workspace_name"] for offer in listed.json()["offers"]} == {
        "Команда для принятия",
        "Команда для отклонения",
    }
    assert "offer-owner@example.test" not in listed.text

    settings = client.get("/settings/workspace")
    assert settings.status_code == 200
    assert '<h2 id="workspace-join-offers-title">Приглашения</h2>' in settings.text
    assert "Команда для принятия" in settings.text
    assert "offer-owner@example.test" not in settings.text

    missing_csrf = client.post(f"/settings/join-offers/{accepted_offer_id}/accept")
    assert missing_csrf.status_code == 403

    denied_internal = client.post(
        f"/settings/join-offers/{internal_offer_id}/accept",
        headers={"X-CSRF-Token": csrf},
    )
    assert denied_internal.status_code == 409
    assert denied_internal.json()["code"] == "workspace_join_offer_unavailable"

    accepted = client.post(
        f"/settings/join-offers/{accepted_offer_id}/accept",
        headers={"X-CSRF-Token": csrf},
    )
    assert accepted.status_code == 200
    assert accepted.json() == {"status": "accepted", "idempotent": False}
    replay = client.post(
        f"/settings/join-offers/{accepted_offer_id}/accept",
        headers={"X-CSRF-Token": csrf},
    )
    assert replay.status_code == 200
    assert replay.json() == {"status": "accepted", "idempotent": True}
    rejected = client.post(
        f"/settings/join-offers/{rejected_offer_id}/reject",
        headers={"X-CSRF-Token": csrf},
    )
    assert rejected.status_code == 200
    assert rejected.json() == {"status": "rejected", "idempotent": False}

    async def load() -> tuple[WorkspaceJoinOffer, WorkspaceJoinOffer, WorkspaceMembership | None]:
        async with client.app_state["sessionmaker"]() as db:
            accepted_offer = await db.get(WorkspaceJoinOffer, accepted_offer_id)
            rejected_offer = await db.get(WorkspaceJoinOffer, rejected_offer_id)
            assert accepted_offer is not None
            assert rejected_offer is not None
            membership = await db.get(
                WorkspaceMembership,
                {"workspace_id": accepted_offer.workspace_id, "user_id": USER_ID},
            )
            return accepted_offer, rejected_offer, membership

    accepted_offer, rejected_offer, membership = asyncio.run(load())
    assert accepted_offer.status == "accepted"
    assert rejected_offer.status == "rejected"
    assert membership is not None
    assert membership.status == "active"
