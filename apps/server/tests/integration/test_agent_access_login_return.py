"""Every way of signing in brings the user back to the consent screen they came from."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from tests.integration.test_web_owner_session_context import (
    _bind_browser_callback_cookie,
    _bind_email_auth_attempt_cookie,
    _patch_browser_provider_callbacks,
    _set_workspace_self_enrollment_policy,
)


def _consent_path() -> str:
    return f"/connect-agent?request={uuid4()}"


@pytest.mark.parametrize("flow", ["login", "sign-up"])
def test_email_code_returns_to_consent(client, flow: str) -> None:
    target = _consent_path()
    email = f"agent-{flow}@example.test"
    start = client.post(f"/{flow}/email/start", data={"email": email, "next": target})
    state = re.search(r'name="state" value="([^"]+)"', start.text).group(1)
    code = re.search(r"Код для локальной проверки: <strong>(\d{6})</strong>", start.text).group(1)
    _bind_email_auth_attempt_cookie(client, start, state_nonce=state)

    done = client.post(
        f"/{flow}/email/verify",
        data={"email": email, "code": code, "state": state, "next": target},
        follow_redirects=False,
    )

    assert done.status_code == 303, done.text
    assert done.headers["location"] == target


@pytest.mark.parametrize("provider", ["yandex", "vk"])
def test_provider_sign_in_returns_to_consent(monkeypatch, client, provider: str) -> None:
    target = _consent_path()
    _patch_browser_provider_callbacks(monkeypatch)
    client.portal.call(_set_workspace_self_enrollment_policy, client, True)
    start = client.get(
        f"/login/{provider}/start", params={"next": target}, follow_redirects=False
    )
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    _bind_browser_callback_cookie(client, start)

    done = client.get(
        f"/api/v1/auth/callback/{provider}",
        params={"state": state, "code": f"browser-{provider}-new-user"},
        follow_redirects=False,
    )

    assert done.status_code == 303, done.text
    assert done.headers["location"] == target


def test_review_demo_code_signs_in_only_for_isolated_email_before_expiry(
    monkeypatch, client
) -> None:
    from twobrain_rec_server.cabinet.web_routes import auth as auth_routes

    target = _consent_path()
    demo_email = f"mcp-review-{uuid4().hex[:8]}@example.test"
    demo_code = "482916"
    demo_hash = hashlib.sha256(demo_code.encode("utf-8")).hexdigest()

    # Создаём изолированного демо-пользователя обычной регистрацией, чтобы он существовал в БД.
    signup = client.post("/sign-up/email/start", data={"email": demo_email, "next": "/meetings"})
    signup_state = re.search(r'name="state" value="([^"]+)"', signup.text).group(1)
    signup_code = re.search(r"Код для локальной проверки: <strong>(\d{6})</strong>", signup.text).group(1)
    _bind_email_auth_attempt_cookie(client, signup, state_nonce=signup_state)
    done_signup = client.post(
        "/sign-up/email/verify",
        data={"email": demo_email, "code": signup_code, "state": signup_state, "next": "/meetings"},
        follow_redirects=False,
    )
    assert done_signup.status_code == 303
    client.cookies.clear()

    sent_emails: list[str] = []

    async def fail_if_sent(**kwargs):
        sent_emails.append(kwargs["recipient_email"])

    monkeypatch.setattr(auth_routes.email_delivery, "send_email_login_code", fail_if_sent)
    settings = client.app.state.settings
    monkeypatch.setattr(settings, "review_demo_email", demo_email)
    monkeypatch.setattr(settings, "review_demo_code_hash", demo_hash)
    monkeypatch.setattr(settings, "review_demo_expires_at", datetime.now(UTC) + timedelta(days=2))

    start = client.post("/login/email/start", data={"email": demo_email, "next": target})
    assert start.status_code == 200
    assert sent_emails == []
    assert "Код для локальной проверки" not in start.text
    state = re.search(r'name="state" value="([^"]+)"', start.text).group(1)
    _bind_email_auth_attempt_cookie(client, start, state_nonce=state)

    wrong = client.post(
        "/login/email/verify",
        data={"email": demo_email, "code": "000000", "state": state, "next": target},
        follow_redirects=False,
    )
    assert wrong.status_code == 400

    ok = client.post(
        "/login/email/verify",
        data={"email": demo_email, "code": demo_code, "state": state, "next": target},
        follow_redirects=False,
    )
    assert ok.status_code == 303, ok.text
    assert ok.headers["location"] == target

    # После истечения срока демо-код перестаёт приниматься.
    client.cookies.clear()
    monkeypatch.setattr(settings, "review_demo_expires_at", datetime.now(UTC) - timedelta(seconds=1))
    expired_start = client.post("/login/email/start", data={"email": demo_email, "next": target})
    expired_state = re.search(r'name="state" value="([^"]+)"', expired_start.text).group(1)
    _bind_email_auth_attempt_cookie(client, expired_start, state_nonce=expired_state)
    expired_verify = client.post(
        "/login/email/verify",
        data={"email": demo_email, "code": demo_code, "state": expired_state, "next": target},
        follow_redirects=False,
    )
    assert expired_verify.status_code == 400
