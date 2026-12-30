"""The consent screen and the list of agents, through a real browser session."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from tests.fixtures.agent_access import (
    BASE,
    authorize,
    connect,
    exchange,
    mcp_status,
    query,
    register,
)
from twobrain_rec_server.agent_access.cimd import CIMDMetadata
from twobrain_rec_server.api.schemas import ArtifactDeletionState
from twobrain_rec_server.auth.dependencies import AUTH_SESSION_COOKIE_NAME
from twobrain_rec_server.cabinet.deletion_rendering import _render_report_artifact_row
from twobrain_rec_server.domain.statuses import DeletionArtifactState, DeletionControlScope

pytest_plugins = (
    "tests.integration.test_rls_postgres_policies",
    "tests.fixtures.agent_access",
)
pytestmark = pytest.mark.strict_rls

HTML = {"accept": "text/html"}


def _sign_in(graf) -> None:
    graf.client.cookies.set(AUTH_SESSION_COOKIE_NAME, graf.ids["web_token"])


def _consent_url(graf, client_id: str, **params) -> str:
    return authorize(graf, client_id, **params).headers["location"].removeprefix(BASE)


def _field(html: str, name: str) -> str:
    return re.search(rf'name="{name}" value="([^"]+)"', html).group(1)


def _decide(graf, html: str, decision: str, **override):
    data = {
        "csrf_token": _field(html, "csrf_token"),
        "request": _field(html, "request"),
        "workspace_id": str(graf.ids["workspace_a"]),
        "decision": decision,
        **override,
    }
    return graf.client.post("/connect-agent", data=data)


def test_without_a_session_the_browser_goes_to_sign_in_and_back(graf) -> None:
    client_id = register(graf).json()["client_id"]
    url = _consent_url(graf, client_id)
    answer = graf.client.get(url, headers=HTML)
    assert answer.status_code == 303
    target = answer.headers["location"]
    assert target.startswith("/login?")
    assert query(target)["next"] == url


def test_allow_connects_and_the_list_revokes(graf) -> None:
    client_id = register(graf).json()["client_id"]
    _sign_in(graf)
    page = graf.client.get(_consent_url(graf, client_id), headers=HTML)
    assert page.status_code == 200, page.headers.get("location", page.text)
    assert "Test agent" in page.text and "этот компьютер" in page.text
    assert "чужие встречи" in page.text
    notice = "GRAF не контролирует, где и как долго этот сервис хранит полученные тексты."
    assert notice in page.text.split('action="/connect-agent"')[0]
    # Для одного пространства выпадающий список не показываем.
    assert '<select id="agent-workspace"' not in page.text
    assert "эту вкладку можно просто закрыть" in page.text
    assert page.headers["x-frame-options"] == "DENY"

    answer = _decide(graf, page.text, "allow")
    assert answer.status_code == 303
    tokens = exchange(graf, client_id, query(answer.headers["location"])["code"]).json()
    assert mcp_status(graf, tokens["access_token"]) == 200
    # The same form cannot connect a second program.
    assert _decide(graf, page.text, "allow").status_code == 410

    listed = graf.client.get("/settings/agents", headers=HTML)
    assert listed.status_code == 200
    for provider_id in (
        "claude_web",
        "chatgpt_web",
        "claude_code",
        "codex",
        "cursor",
        "vscode",
        "gemini_cli",
        "antigravity",
    ):
        assert f'data-agent-provider="{provider_id}"' in listed.text
    assert "cursor://anysphere.cursor-deeplink/mcp/install?name=graf&amp;config=" in listed.text
    assert "vscode:mcp/install?" in listed.text
    assert 'data-copy-target="agent-server-url"' in listed.text
    assert 'id="ai-agents"' in graf.client.get("/help").text
    assert graf.client.get("/help/mcp").status_code == 200
    assert 'id="privacy-ai-agents"' in graf.client.get("/privacy").text
    assert "Test agent" in listed.text and f"{BASE}/mcp" in listed.text
    assert 'href="/settings/agents"' in graf.client.get("/settings/account", headers=HTML).text

    status = graf.client.get("/settings/agents/status")
    assert status.status_code == 200
    assert len(status.json()["connections"]) == 1
    assert status.json()["connections"][0]["name"] == "Test agent"

    revoke = re.search(r'action="(/settings/agents/[^"]+/revoke)"', listed.text).group(1)
    token = {"csrf_token": _field(listed.text, "csrf_token")}
    assert graf.client.post(revoke).status_code == 403
    assert graf.client.post(revoke, data=token).status_code == 303
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert graf.client.post(revoke, data=token).status_code == 404
    assert "Test agent" not in graf.client.get("/settings/agents", headers=HTML).text


def test_desktop_agents_route_is_first_class_and_legacy_workaround_is_removed(graf) -> None:
    _, tokens = connect(graf)
    _sign_in(graf)
    account = graf.client.get("/desktop/settings/account", headers=HTML)
    assert account.status_code == 200
    assert 'href="/desktop/settings/agents"' in account.text
    assert "section=agents" not in account.text

    # Старый обходной путь больше не рендерит экран ИИ-агентов и не принимает POST.
    legacy = graf.client.get("/desktop/settings/account?section=agents", headers=HTML)
    assert legacy.status_code == 200
    assert "data-agent-connectors-root" not in legacy.text
    assert graf.client.post("/desktop/settings/account").status_code == 405

    listed = graf.client.get("/desktop/settings/agents", headers=HTML)
    assert listed.status_code == 200
    assert "data-agent-connectors-root" in listed.text
    assert 'data-embedded="true"' in listed.text
    assert 'data-agent-connect-btn="claude_code"' in listed.text
    assert "Test agent" in listed.text and f"{BASE}/mcp" in listed.text
    assert 'href="/desktop/meetings"' in listed.text

    status = graf.client.get("/desktop/settings/agents/status")
    assert status.status_code == 200
    assert status.json()["connections"][0]["revoke_action"].startswith("/desktop/settings/agents/")

    revoke = re.search(r'action="(/desktop/settings/agents/[^"]+/revoke)"', listed.text).group(1)
    assert graf.client.post(revoke).status_code == 403
    revoked = graf.client.post(revoke, data={"csrf_token": _field(listed.text, "csrf_token")})
    assert revoked.status_code == 303
    assert revoked.headers["location"] == "/desktop/settings/agents?result=revoked"
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert "Доступ отключен." in graf.client.get(revoked.headers["location"], headers=HTML).text


def test_cimd_consent_shows_verified_domain_and_saves_snapshot(graf) -> None:
    cimd_url = "https://claude.ai/oauth/client-metadata.json"

    async def fake_fetch(parsed):
        return CIMDMetadata(
            client_id=parsed.url,
            client_name="Claude",
            verified_host=parsed.ascii_host,
            redirect_uris=("https://claude.ai/api/mcp/auth_callback",),
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )

    graf.client.app.state.agent_oauth.cimd_fetcher = fake_fetch
    _sign_in(graf)
    consent = graf.client.get(
        _consent_url(graf, cimd_url, redirect_uri="https://claude.ai/api/mcp/auth_callback"),
        headers=HTML,
    )
    assert consent.status_code == 200
    assert "Проверен домен Claude (claude.ai)" in consent.text
    assert "(название не проверено)" not in consent.text
    assert "эту вкладку можно просто закрыть" not in consent.text

    answer = _decide(graf, consent.text, "allow")
    assert answer.status_code == 303
    listed = graf.client.get("/settings/agents", headers=HTML)
    assert "Проверен · Claude" in listed.text


def test_consent_needs_csrf_an_own_workspace_and_the_cookie(graf) -> None:
    client_id = register(graf).json()["client_id"]
    _sign_in(graf)
    page = graf.client.get(_consent_url(graf, client_id), headers=HTML).text
    assert _decide(graf, page, "allow", csrf_token="forged").status_code == 403
    foreign = str(graf.ids["workspace_b"])
    assert _decide(graf, page, "allow", workspace_id=foreign).status_code == 403
    graf.client.cookies.clear()
    header = graf.client.post(
        "/connect-agent",
        data={"request": _field(page, "request"), "decision": "allow"},
        headers={"x-auth-session": graf.ids["web_token"]},
    )
    assert header.status_code == 403
    assert graf.sql(
        "select count(*) from agent_connections where user_id = :user",
        {"user": graf.ids["user_a"]},
    )[0][0] == 0

    _sign_in(graf)
    refused = _decide(graf, page, "deny")
    assert query(refused.headers["location"])["error"] == "access_denied"


def test_deletion_report_names_texts_read_by_agents() -> None:
    row = ArtifactDeletionState(
        artifact_class="post_egress_copy",
        control_scope=DeletionControlScope.POST_EGRESS,
        label="Downloaded files",
        state=DeletionArtifactState.METADATA_RETAINED,
        safe_reason="post_egress_events:share_granted,agent_content_delivered",
    )
    assert "прочитанные ИИ-агентами" in _render_report_artifact_row(row)


def test_duplicate_connections_for_same_provider_group_and_revoke_together(graf) -> None:
    _, tokens_1 = connect(graf, client_name="Codex")
    _, tokens_2 = connect(graf, client_name="Codex")
    _sign_in(graf)

    status = graf.client.get("/settings/agents/status")
    assert status.status_code == 200
    items = status.json()["connections"]
    assert len(items) == 1
    assert items[0]["name"] == "Codex"
    assert items[0]["provider_id"] == "codex"
    assert items[0]["device_count"] == 2

    listed = graf.client.get("/settings/agents", headers=HTML)
    assert listed.status_code == 200
    assert "2 устр." in listed.text
    # Подключенная карточка скрыта из нижней витрины «Добавить еще».
    assert re.search(r'data-agent-provider="codex"[^>]*\bhidden\b', listed.text)

    revoke = re.search(r'action="(/settings/agents/[^"]+/revoke)"', listed.text).group(1)
    token = {"csrf_token": _field(listed.text, "csrf_token")}
    assert graf.client.post(revoke, data=token).status_code == 303
    assert mcp_status(graf, tokens_1["access_token"]) == 401
    assert mcp_status(graf, tokens_2["access_token"]) == 401


def test_stale_session_requires_reauth_before_granting_agent_access(graf) -> None:
    client_id = register(graf).json()["client_id"]
    _sign_in(graf)
    consent_url = _consent_url(graf, client_id)
    fresh_page = graf.client.get(consent_url, headers=HTML)
    assert fresh_page.status_code == 200
    csrf_token = _field(fresh_page.text, "csrf_token")
    pending_request = _field(fresh_page.text, "request")

    graf.sql(
        "update auth_sessions set issued_at = now() - interval '20 minutes' "
        "where user_id = :user",
        {"user": graf.ids["user_a"]},
    )

    stale_get = graf.client.get(consent_url, headers=HTML)
    assert stale_get.status_code == 303
    assert stale_get.headers["location"].startswith("/login?next=")

    stale_allow = _decide(
        graf,
        fresh_page.text,
        "allow",
        csrf_token=csrf_token,
        request=pending_request,
    )
    assert stale_allow.status_code == 403
    assert stale_allow.json()["code"] == "reauth_required"
    assert graf.sql(
        "select count(*) from agent_connections where user_id = :user",
        {"user": graf.ids["user_a"]},
    )[0][0] == 0

    stale_deny = _decide(
        graf,
        fresh_page.text,
        "deny",
        csrf_token=csrf_token,
        request=pending_request,
    )
    assert stale_deny.status_code == 303
    assert query(stale_deny.headers["location"])["error"] == "access_denied"
