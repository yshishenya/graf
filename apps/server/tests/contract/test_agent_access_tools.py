"""contracts/mcp-tools.md: what a connected program is offered."""

from __future__ import annotations

import pytest

from tests.fixtures.agent_access import call, connect
from twobrain_rec_server.observability.langfuse import _BLOCKED_INSTRUMENTATION_SCOPES

pytest_plugins = (
    "tests.integration.test_rls_postgres_policies",
    "tests.fixtures.agent_access",
)
pytestmark = pytest.mark.strict_rls


def test_only_read_tools_are_offered(graf) -> None:
    token = connect(graf)[1]["access_token"]
    response = graf.client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "accept": "application/json, text/event-stream",
            "authorization": f"Bearer {token}",
        },
    )
    tools = {tool["name"]: tool for tool in response.json()["result"]["tools"]}
    assert set(tools) == {
        "graf_status",
        "graf_list_meetings",
        "graf_get_meeting",
        "graf_get_summary",
        "graf_get_transcript",
        "graf_search",
    }
    for tool in tools.values():
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
        assert tool["annotations"]["idempotentHint"] is True
        assert tool["annotations"]["openWorldHint"] is False
        assert tool.get("title")
        assert "workspace_id" not in tool["inputSchema"].get("properties", {})
        assert "user_id" not in tool["inputSchema"].get("properties", {})


def test_unknown_meeting_is_simply_not_found(graf) -> None:
    token = connect(graf)[1]["access_token"]
    ok, error = call(
        graf, token, "graf_get_summary", meeting_id="00000000-0000-0000-0000-000000000000"
    )
    assert not ok and error.endswith("NOT_FOUND")


def test_library_spans_with_call_arguments_are_never_exported() -> None:
    assert "mcp-python-sdk" in _BLOCKED_INSTRUMENTATION_SCOPES
