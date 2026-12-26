"""Every way of signing in brings the user back to the consent screen they came from."""

from __future__ import annotations

import re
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
