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
        "graf_list_upcoming_meetings",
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


def test_list_upcoming_meetings_respects_preferences_strips_links_and_isolates_owner(graf) -> None:
    import asyncio
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace
    from uuid import uuid4

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from tests.fixtures.agent_access import MAINTENANCE
    from twobrain_rec_server.calendar.owner_content import (
        OWNER_CONTENT_ENVELOPE_KEY,
        seal_owner_event_content,
    )
    from twobrain_rec_server.db.models import (
        CalendarEventSnapshot,
        CalendarSettingsPreference,
        CalendarSource,
        ExternalCalendar,
    )
    from twobrain_rec_server.db.tenant_context import apply_tenant_context

    token = connect(graf)[1]["access_token"]

    # Без подключенного календаря возвращаем пустой список.
    ok, empty = call(graf, token, "graf_list_upcoming_meetings")
    assert ok and empty == {"calendar_connected": False, "events": []}

    # Неверные аргументы отклоняются.
    ok_bad_days, err_days = call(graf, token, "graf_list_upcoming_meetings", days=30)
    assert not ok_bad_days and "INVALID_ARGUMENT" in err_days
    ok_bad_limit, err_limit = call(graf, token, "graf_list_upcoming_meetings", limit=0)
    assert not ok_bad_limit and "INVALID_ARGUMENT" in err_limit

    now = datetime.now(UTC)
    key = graf.client.app.state.settings.credential_encryption_key_file
    from twobrain_rec_server.calendar.credentials import generate_credential_key
    from twobrain_rec_server.calendar.owner_content import owner_content_key_from_settings

    if owner_content_key_from_settings(graf.client.app.state.settings) is None and key is not None:
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_bytes(generate_credential_key())
    enc_key = owner_content_key_from_settings(graf.client.app.state.settings)

    async def seed_calendars() -> None:
        engine = create_async_engine(graf.maintenance_url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                await apply_tenant_context(db, MAINTENANCE)
                src_a = CalendarSource(
                    id=uuid4(),
                    workspace_id=graf.ids["workspace_a"],
                    owner_user_id=graf.ids["user_a"],
                    provider_family="google",
                    provider_label="Google",
                    auth_mode="oauth",
                    connection_state="active",
                    selected_calendar_count=1,
                )
                cal_a = ExternalCalendar(
                    id=uuid4(),
                    calendar_source_id=src_a.id,
                    workspace_id=graf.ids["workspace_a"],
                    provider_calendar_id="primary",
                    display_label="Work",
                    visibility="available",
                    selected=True,
                )
                src_b = CalendarSource(
                    id=uuid4(),
                    workspace_id=graf.ids["workspace_b"],
                    owner_user_id=graf.ids["user_b"],
                    provider_family="google",
                    provider_label="Google",
                    auth_mode="oauth",
                    connection_state="active",
                    selected_calendar_count=1,
                )
                cal_b = ExternalCalendar(
                    id=uuid4(),
                    calendar_source_id=src_b.id,
                    workspace_id=graf.ids["workspace_b"],
                    provider_calendar_id="primary",
                    display_label="Other",
                    visibility="available",
                    selected=True,
                )
                db.add_all([src_a, cal_a, src_b, cal_b])
                await db.flush()

                extras_a = {"participant_count": 2}
                if enc_key is not None:
                    fake_event = SimpleNamespace(
                        title="Синхронизация по продукту",
                        description="Секретный пароль: 12345 https://zoom.us/j/secret",
                        location="https://zoom.us/j/secret",
                        participants=[
                            {"display_name": "Анна", "email": "anna@example.test"},
                            {"display_name": "Иван", "email": "ivan@example.test"},
                        ],
                        attachments_metadata=[],
                        provider_extras={},
                        conference_links=[{"url": "https://zoom.us/j/secret"}],
                    )
                    extras_a[OWNER_CONTENT_ENVELOPE_KEY] = seal_owner_event_content(
                        fake_event, enc_key
                    )
                ev_a = CalendarEventSnapshot(
                    id=uuid4(),
                    workspace_id=graf.ids["workspace_a"],
                    calendar_source_id=src_a.id,
                    external_calendar_id=cal_a.id,
                    starts_at=now + timedelta(hours=2),
                    ends_at=now + timedelta(hours=3),
                    title="Синхронизация по продукту",
                    description="Секретный пароль: 12345",
                    privacy_class="default",
                    safe_to_show_in_list=True,
                    safe_to_use_as_title=True,
                    conference_summary_json={"meeting_link_present": True, "participant_count": 2},
                    provider_extras_json=extras_a,
                )
                ev_b = CalendarEventSnapshot(
                    id=uuid4(),
                    workspace_id=graf.ids["workspace_b"],
                    calendar_source_id=src_b.id,
                    external_calendar_id=cal_b.id,
                    starts_at=now + timedelta(hours=1),
                    ends_at=now + timedelta(hours=2),
                    title="Чужая встреча B",
                    privacy_class="default",
                    safe_to_show_in_list=True,
                    safe_to_use_as_title=True,
                    conference_summary_json={"meeting_link_present": True, "participant_count": 2},
                )
                db.add_all([ev_a, ev_b])
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(seed_calendars())

    ok, payload = call(graf, token, "graf_list_upcoming_meetings", days=7, limit=10)
    assert ok
    assert payload["calendar_connected"] is True
    assert len(payload["events"]) == 1
    ev = payload["events"][0]
    assert ev["title"] == "Синхронизация по продукту"
    assert ev["meeting_link_present"] is True
    assert ev["attendee_count"] == 2
    # Никаких ссылок, описаний, паролей и адресов почты в ответе инструмента нет.
    serialized = str(ev)
    assert "zoom.us" not in serialized
    assert "12345" not in serialized
    assert "example.test" not in serialized
    assert "@" not in serialized
    assert "Чужая встреча B" not in serialized

    # При отключении показа названий и времени в настройках календаря они скрываются и в MCP.
    async def hide_details() -> None:
        engine = create_async_engine(graf.maintenance_url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                await apply_tenant_context(db, MAINTENANCE)
                db.add(
                    CalendarSettingsPreference(
                        id=uuid4(),
                        workspace_id=graf.ids["workspace_a"],
                        owner_user_id=graf.ids["user_a"],
                        show_upcoming_title=False,
                        show_upcoming_time=False,
                    )
                )
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(hide_details())
    ok, hidden = call(graf, token, "graf_list_upcoming_meetings", days=7, limit=10)
    assert ok and len(hidden["events"]) == 1
    assert hidden["events"][0]["title"] is None
    assert hidden["events"][0]["starts_at"] is None
    assert hidden["events"][0]["ends_at"] is None
    assert hidden["events"][0]["attendees"] == []
