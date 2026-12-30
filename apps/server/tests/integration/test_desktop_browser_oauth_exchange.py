"""Сквозная проверка входа из настольного приложения через системный браузер (Яндекс и VK)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from tests.fixtures.agent_access import BASE, run_sql
from tests.integration.test_rls_postgres_policies import (
    _create_probe_role,
    _drop_probe_role,
    _seed_probe_rows,
)
from tests.integration.test_web_owner_session_context import (
    _bind_browser_callback_cookie,
    _patch_browser_provider_callbacks,
    _set_workspace_self_enrollment_policy,
)
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.auth.desktop_browser_auth import compute_pkce_s256_challenge
from twobrain_rec_server.auth.sessions import hash_token
from twobrain_rec_server.config import Settings
from twobrain_rec_server.main import create_app


@pytest.mark.parametrize(
    ("provider", "exchange_mode", "desktop_ua", "expected_device_label"),
    [
        (
            "yandex",
            "deep_link",
            "GRAF/2026.12.29.2 CFNetwork/1568.300.101 Darwin/24.2.0",
            "GRAF для macOS",
        ),
        (
            "yandex",
            "manual_code",
            "GRAF/2026.12.29.2 CFNetwork/1568.300.101 Darwin/24.2.0",
            "GRAF для macOS",
        ),
        (
            "vk",
            "deep_link",
            "GRAF/Feature200",
            "GRAF для Windows",
        ),
    ],
)
def test_desktop_browser_oauth_exchange_issues_device_bound_session_for_cabinet_and_api(
    monkeypatch,
    client,
    tmp_path: Path,
    provider: str,
    exchange_mode: str,
    desktop_ua: str,
    expected_device_label: str,
) -> None:
    key_file = tmp_path / "desktop_auth.key"
    key_file.write_text(Fernet.generate_key().decode("ascii"), encoding="utf-8")
    monkeypatch.setattr(client.app.state.settings, "credential_encryption_key_file", key_file)

    _patch_browser_provider_callbacks(monkeypatch)
    client.portal.call(_set_workspace_self_enrollment_policy, client, True)

    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    challenge = compute_pkce_s256_challenge(verifier)

    # 1. Приложение открывает системный браузер на /desktop/auth/start.
    desktop_start = client.get(
        "/desktop/auth/start",
        params={
            "provider": provider,
            "challenge": challenge,
            "scheme": "grafrec",
            "next": "/desktop/meetings",
        },
        follow_redirects=False,
    )
    assert desktop_start.status_code == 303, desktop_start.text
    provider_start_url = desktop_start.headers["location"]
    assert provider_start_url.startswith(f"/login/{provider}/start?")
    bind_cookie = desktop_start.cookies.get("graf_desktop_auth_bind")
    assert bind_cookie

    # 2. Системный браузер уходит к провайдеру и возвращается в callback.
    provider_start = client.get(provider_start_url, follow_redirects=False)
    assert provider_start.status_code == 303, provider_start.text
    state = parse_qs(urlsplit(provider_start.headers["location"]).query)["state"][0]
    _bind_browser_callback_cookie(client, provider_start)

    callback_resp = client.get(
        f"/api/v1/auth/callback/{provider}",
        params={"state": state, "code": f"desktop-oauth-{provider}-{exchange_mode}-user"},
        follow_redirects=False,
    )
    assert callback_resp.status_code == 303, callback_resp.text
    complete_url = callback_resp.headers["location"]
    assert complete_url.startswith("/desktop/auth/complete?")
    browser_session_cookies = {
        name: value for name, value in callback_resp.cookies.items() if "session" in name
    }
    assert browser_session_cookies

    # 3. Страница завершения в браузере отдаёт deep-link, а запасной код спрятан в свёрнутый <details>.
    # TestClient работает по HTTP, поэтому переносим Secure-куки явно.
    client.cookies.clear()
    client.cookies.set("graf_desktop_auth_bind", bind_cookie)
    for name, value in browser_session_cookies.items():
        client.cookies.set(name, value)
    complete_resp = client.get(complete_url, follow_redirects=False)
    assert complete_resp.status_code == 200, complete_resp.text
    assert '<details class="desktop-browser-auth-manual-disclosure desktop-auth-fallback-disclosure">' in complete_resp.text
    match = re.search(r'href="(grafrec://auth\?code=[^"]+)"', complete_resp.text)
    assert match is not None, complete_resp.text
    exchange_code = parse_qs(urlsplit(match.group(1)).query)["code"][0]
    manual_match = re.search(r'data-desktop-auth-copy="(\d{6})"', complete_resp.text)
    assert manual_match is not None, complete_resp.text
    manual_code = manual_match.group(1)

    # 4. Нативный клиент без браузерных кук обменивает одноразовый код + PKCE на сессию.
    client.cookies.clear()
    exchange_body = (
        {"code": exchange_code, "code_verifier": verifier}
        if exchange_mode == "deep_link"
        else {"manual_code": manual_code, "code_verifier": verifier}
    )
    exchange_resp = client.post(
        "/desktop/auth/exchange",
        json=exchange_body,
        headers={"User-Agent": desktop_ua},
    )
    assert exchange_resp.status_code == 200, exchange_resp.text
    payload = exchange_resp.json()
    assert payload["ok"] is True
    cookie_name = payload["cookie_name"]
    session_token = payload["session_token"]
    assert session_token

    # 5. Выданная сессия обязана сразу открывать /desktop/meetings и десктопный API без auth_session_mismatched.
    client.cookies.clear()
    client.cookies.set(cookie_name, session_token)
    meetings_resp = client.get("/desktop/meetings", follow_redirects=False)
    assert meetings_resp.status_code == 200, (
        f"Expected 200 on /desktop/meetings, got {meetings_resp.status_code} "
        f"(location={meetings_resp.headers.get('location')})"
    )

    api_resp = client.get("/api/v1/desktop/notification-context", follow_redirects=False)
    assert api_resp.status_code == 200, api_resp.text

    # 6. Устройство корректно привязано и отображается в настройках аккаунта.
    settings_resp = client.get("/desktop/settings/account", follow_redirects=False)
    assert settings_resp.status_code == 200, settings_resp.text
    assert expected_device_label in settings_resp.text


def test_desktop_browser_oauth_exchange_passes_forced_rls_under_non_superuser_role(
    postgres_schema_database_url: str,
    tmp_path: Path,
) -> None:
    """Проверяет /desktop/auth/complete -> /desktop/auth/exchange -> /desktop/meetings
    под реальной непривилегированной ролью PostgreSQL (NOSUPERUSER NOBYPASSRLS, FORCE RLS).
    """
    parsed = make_url(postgres_schema_database_url)
    owner_url = (
        parsed.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
        if parsed.drivername == "postgresql"
        else postgres_schema_database_url
    )
    probe_url = owner_url
    key_file = tmp_path / "desktop_auth_rls.key"
    key_file.write_text(Fernet.generate_key().decode("ascii"), encoding="utf-8")

    async def seed() -> dict:
        engine = create_async_engine(probe_url)
        try:
            return await _seed_probe_rows(engine)
        finally:
            await engine.dispose()

    ids = asyncio.run(seed())
    internal_ws = uuid4()
    web_token = f"browser-rls-{uuid4().hex}"
    run_sql(
        probe_url,
        "insert into workspaces (id, organization_id, slug, name) "
        "values (:id, :org, :slug, 'Sign-in')",
        {"id": internal_ws, "org": ids["org_a"], "slug": internal_ws.hex},
    )
    run_sql(
        probe_url,
        "insert into external_identities (id, user_id, provider, provider_subject, email, "
        "is_verified, is_active, meta) values (:id, :user, 'yandex', :sub, 'rls@yandex.test', "
        "true, true, '{}'::jsonb)",
        {"id": uuid4(), "user": ids["user_a"], "sub": f"yandex-rls-{uuid4().hex}"},
    )
    run_sql(
        probe_url,
        "insert into auth_sessions (id, user_id, workspace_id, device_id, provider, "
        "session_token_hash, expires_at) values (:id, :user, :ws, :device, 'yandex', :hash, "
        "now() + interval '1 hour')",
        {
            "id": uuid4(),
            "user": ids["user_a"],
            "ws": ids["workspace_a"],
            "device": ids["device_a"],
            "hash": hash_token(web_token),
        },
    )
    run_sql(
        probe_url,
        "insert into auth_session_device_bindings (id, auth_session_id, registered_device_id, "
        "device_state) select :id, id, device_id, 'trusted' from auth_sessions "
        "where session_token_hash = :hash",
        {"id": uuid4(), "hash": hash_token(web_token)},
    )

    role_name = f"graf_desktop_auth_rls_{uuid4().hex[:8]}"
    asyncio.run(_drop_probe_role(owner_url, role_name))
    role, password = asyncio.run(_create_probe_role(owner_url, role_name=role_name))
    app_url = (
        make_url(owner_url)
        .set(username=role, password=password)
        .render_as_string(hide_password=False)
    )
    settings = Settings(
        database_url=app_url,
        minio_endpoint="localhost:9000",
        minio_access_key="test",
        minio_secret_key="test",
        minio_bucket="test-bucket",
        public_base_url=BASE,
        web_login_workspace_id=internal_ws,
        credential_encryption_key_file=key_file,
    )
    app = create_app(settings)
    try:
        with TestClient(app, base_url=BASE, follow_redirects=False) as rls_client:
            # Явно доказываем, что приложение работает под NOSUPERUSER NOBYPASSRLS и row_security=on.
            async def verify_role() -> tuple[bool, bool, str]:
                async with app.state.db_sessionmaker() as db:
                    row = (
                        await db.execute(
                            text(
                                "SELECT rolsuper, rolbypassrls, current_setting('row_security') "
                                "FROM pg_roles WHERE rolname = current_user"
                            )
                        )
                    ).one()
                    return bool(row[0]), bool(row[1]), str(row[2])

            rolsuper, rolbypassrls, row_security = rls_client.portal.call(verify_role)
            assert (rolsuper, rolbypassrls, row_security) == (False, False, "on")

            verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
            challenge = compute_pkce_s256_challenge(verifier)

            start_resp = rls_client.get(
                "/desktop/auth/start",
                params={
                    "provider": "yandex",
                    "challenge": challenge,
                    "scheme": "grafrec",
                    "next": "/desktop/meetings",
                },
            )
            assert start_resp.status_code == 303, start_resp.text

            rls_client.cookies.set(AUTH_SESSION_COOKIE_NAME, web_token)
            complete_resp = rls_client.get(
                "/desktop/auth/complete",
                params={"challenge": challenge, "scheme": "grafrec", "next": "/desktop/meetings"},
            )
            assert complete_resp.status_code == 200, complete_resp.text
            manual_match = re.search(r'data-desktop-auth-copy="(\d{6})"', complete_resp.text)
            assert manual_match is not None, complete_resp.text
            manual_code = manual_match.group(1)

            # Отдельный нативный клиент без браузерных кук обменивает 6-значный код под FORCE RLS.
            rls_client.cookies.clear()
            exchange_resp = rls_client.post(
                "/desktop/auth/exchange",
                json={"manual_code": manual_code, "code_verifier": verifier},
                headers={"User-Agent": f"GRAF/1{'0' * 90}.0 CFNetwork/1568 Darwin/24.2.0"},
            )
            assert exchange_resp.status_code == 200, exchange_resp.text
            payload = exchange_resp.json()
            assert payload["ok"] is True

            # Проверяем, что созданная под FORCE RLS сессия сразу открывает кабинет и десктопный API.
            rls_client.cookies.clear()
            rls_client.cookies.set(payload["cookie_name"], payload["session_token"])
            assert rls_client.get("/desktop/meetings").status_code == 200
            assert rls_client.get("/api/v1/desktop/notification-context").status_code == 200
            settings_resp = rls_client.get("/desktop/settings/account")
            assert settings_resp.status_code == 200, settings_resp.text
            assert "GRAF для macOS" in settings_resp.text
    finally:
        asyncio.run(_drop_probe_role(owner_url, role))

