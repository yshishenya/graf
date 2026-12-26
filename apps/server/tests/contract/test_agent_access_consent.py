"""The consent screen and the list of agents, through a real browser session."""

from __future__ import annotations

import re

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


def _consent_url(graf, client_id: str) -> str:
    return authorize(graf, client_id).headers["location"].removeprefix(BASE)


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
    assert page.headers["x-frame-options"] == "DENY"

    answer = _decide(graf, page.text, "allow")
    assert answer.status_code == 303
    tokens = exchange(graf, client_id, query(answer.headers["location"])["code"]).json()
    assert mcp_status(graf, tokens["access_token"]) == 200
    # The same form cannot connect a second program.
    assert _decide(graf, page.text, "allow").status_code == 410

    listed = graf.client.get("/settings/agents", headers=HTML)
    for client_name in ("Claude Code", "Claude (приложение и сайт)", "Codex", "Gemini CLI", "ChatGPT", "Другая программа"):
        assert f"<summary>{client_name}" in listed.text
    assert 'id="ai-agents"' in graf.client.get("/help").text
    assert "Test agent" in listed.text and f"{BASE}/mcp" in listed.text
    revoke = re.search(r'action="(/settings/agents/[^"]+/revoke)"', listed.text).group(1)
    token = {"csrf_token": _field(listed.text, "csrf_token")}
    assert graf.client.post(revoke).status_code == 403
    assert graf.client.post(revoke, data=token).status_code == 303
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert graf.client.post(revoke, data=token).status_code == 404
    assert "Test agent" not in graf.client.get("/settings/agents", headers=HTML).text


def test_the_app_window_lists_and_revokes_on_the_account_address(graf) -> None:
    """Released apps let only known settings addresses through, so no new path here."""
    _, tokens = connect(graf)
    _sign_in(graf)
    href = "/desktop/settings/account?section=agents"
    assert f'href="{href}"' in graf.client.get("/desktop/settings/account", headers=HTML).text

    listed = graf.client.get(href, headers=HTML)
    assert listed.status_code == 200
    assert "Test agent" in listed.text and f"{BASE}/mcp" in listed.text
    assert 'href="/desktop/meetings"' in listed.text
    assert f'action="{href}"' in listed.text
    data = {"connection_id": _field(listed.text, "connection_id")}
    assert graf.client.post(href, data=data).status_code == 403
    data["csrf_token"] = _field(listed.text, "csrf_token")
    revoked = graf.client.post(href, data=data)
    assert revoked.status_code == 303
    assert revoked.headers["location"] == f"{href}&result=revoked"
    assert mcp_status(graf, tokens["access_token"]) == 401
    assert "Доступ отключен." in graf.client.get(revoked.headers["location"], headers=HTML).text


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
