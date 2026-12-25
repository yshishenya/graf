"""The reading tools show what the cabinet shows the user, under the runtime database role."""

from __future__ import annotations

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.fixtures.agent_access import (
    MAINTENANCE,
    call,
    connect,
    mcp_status,
    refresh,
    seed_meeting,
    share,
)
from twobrain_rec_server.agent_access import tools
from twobrain_rec_server.cabinet.access import hash_invitation_address
from twobrain_rec_server.db.models import Meeting
from twobrain_rec_server.db.tenant_context import apply_tenant_context
from twobrain_rec_server.deletion.service import _post_egress_safe_reason

pytest_plugins = (
    "tests.integration.test_rls_postgres_policies",
    "tests.fixtures.agent_access",
)
pytestmark = pytest.mark.strict_rls

SECRET_LINE = "Синтетическая реплика про бюджет кабачка."
CONTENT_TOOLS = ("graf_get_meeting", "graf_get_summary", "graf_get_transcript")


def _listed(graf, token: str, **arguments) -> list[str]:
    ok, answer = call(graf, token, "graf_list_meetings", **arguments)
    assert ok, answer
    return [row["title"] for row in answer["meetings"]]


def _ok(graf, token: str, tool: str, **arguments) -> dict:
    ok, answer = call(graf, token, tool, **arguments)
    assert ok, answer
    return answer


def _hidden(graf, token: str, meeting_id) -> None:
    for tool in CONTENT_TOOLS:
        ok, error = call(graf, token, tool, meeting_id=str(meeting_id))
        assert not ok and "NOT_FOUND" in error, (tool, error)


def test_own_meeting_is_readable_and_delivery_is_recorded(graf, caplog) -> None:
    meeting = seed_meeting(graf, title="Планёрка", turns=[SECRET_LINE, "Согласны."])
    token = connect(graf)[1]["access_token"]
    caplog.set_level(logging.DEBUG)

    assert _ok(graf, token, "graf_status")["access"] == "read_only"
    assert _listed(graf, token, query="планёр") == ["Планёрка"]
    assert _listed(graf, token, query="нет такой") == []
    assert _listed(graf, token, date_to="2000-01-01") == []
    card = _ok(graf, token, "graf_get_meeting", meeting_id=str(meeting))
    assert card["access"] == "full" and not card["shared"]
    assert card["materials"] == {"summary": "ready", "transcript": "ready"}
    assert card["speakers"] == ["SPEAKER_00", "SPEAKER_01"]  # as on the page
    summary = _ok(graf, token, "graf_get_summary", meeting_id=str(meeting))
    assert "Решили выпустить релиз." in summary["text"] and summary["complete"]
    assert summary["url"].endswith(f"/meetings/{meeting}")
    transcript = _ok(graf, token, "graf_get_transcript", meeting_id=str(meeting))
    assert [turn["text"] for turn in transcript["turns"]] == [SECRET_LINE, "Согласны."]
    assert transcript["complete"] and transcript["next_cursor"] is None
    part = _ok(graf, token, "graf_get_transcript", meeting_id=str(meeting), from_ms=10_000)
    assert [turn["text"] for turn in part["turns"]] == ["Согласны."]

    events = graf.sql(
        "select metadata_json->>'content_scope', metadata_json->>'connection_id' "
        "from meeting_egress_audit_events where meeting_id = :id "
        "and event_type = 'agent_content_delivered'",
        {"id": meeting},
    )
    assert {row[0] for row in events} == {"speakers", "summary", "transcript"}
    assert all(row[1] for row in events)
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert SECRET_LINE not in logged and "нет такой" not in logged


def test_other_users_meetings_stay_invisible_until_shared(graf) -> None:
    foreign = seed_meeting(graf, title="Чужая", turns=["Чужой текст."], workspace="b")
    token = connect(graf)[1]["access_token"]
    assert "Чужая" not in _listed(graf, token)
    _hidden(graf, token, foreign)

    grant = share(graf, foreign)
    assert "Чужая" in _listed(graf, token)
    card = _ok(graf, token, "graf_get_meeting", meeting_id=str(foreign))
    assert card["shared"] and card["access"] == "full"
    assert "/shared-meetings/" in card["url"]
    transcript = _ok(graf, token, "graf_get_transcript", meeting_id=str(foreign))
    assert transcript["turns"][0]["text"] == "Чужой текст."

    graf.sql("update meeting_share_grants set status = 'revoked' where id = :id", {"id": grant})
    assert "Чужая" not in _listed(graf, token)
    _hidden(graf, token, foreign)


def test_summary_only_share_gives_no_transcript_or_speakers(graf) -> None:
    meeting = seed_meeting(graf, title="Только итоги", turns=[SECRET_LINE], workspace="b")
    share(graf, meeting, content_scope="summary_only")
    token = connect(graf)[1]["access_token"]

    assert "Только итоги" in _listed(graf, token)
    card = _ok(graf, token, "graf_get_meeting", meeting_id=str(meeting))
    assert card["access"] == "summary_only" and card["speakers"] == []
    assert card["materials"] == {"summary": "ready", "transcript": "not_available"}
    transcript = _ok(graf, token, "graf_get_transcript", meeting_id=str(meeting))
    assert transcript["state"] == "not_available" and "turns" not in transcript
    summary = _ok(graf, token, "graf_get_summary", meeting_id=str(meeting))
    assert "Решили выпустить релиз." in summary["text"] and SECRET_LINE not in str(summary)
    ok, error = call(
        graf, token, "graf_get_summary", meeting_id=str(meeting), summary_id=str(meeting)
    )
    assert not ok and "NOT_FOUND" in error


def test_lost_membership_and_deletion_close_meetings(graf) -> None:
    kept = seed_meeting(graf, title="Удаляемая", turns=["Раз."])
    token = connect(graf)[1]["access_token"]
    assert "Удаляемая" in _listed(graf, token)
    graf.sql("update meetings set deleted_at = now() where id = :id", {"id": kept})
    assert "Удаляемая" not in _listed(graf, token)
    _hidden(graf, token, kept)

    graf.sql(
        "update workspace_memberships set status = 'inactive' "
        "where workspace_id = :ws and user_id = :user",
        {"ws": graf.ids["workspace_a"], "user": graf.ids["user_a"]},
    )
    # Leaving the chosen workspace ends the connection itself; sign-in picks another one.
    assert mcp_status(graf, token) == 401


def test_long_transcript_comes_in_parts_and_notices_a_change(graf) -> None:
    lines = [f"Реплика {number}. " + "а" * 150 for number in range(450)]
    meeting = seed_meeting(graf, title="Длинная", turns=lines)
    token = connect(graf)[1]["access_token"]

    received, cursor, parts, first_cursor = [], None, 0, None
    while True:
        arguments = {"meeting_id": str(meeting)} | ({"cursor": cursor} if cursor else {})
        answer = _ok(graf, token, "graf_get_transcript", **arguments)
        assert len(answer["turns"]) <= 200
        assert sum(len(turn["text"]) for turn in answer["turns"]) <= 24_000
        received += [turn["text"] for turn in answer["turns"]]
        parts += 1
        cursor = answer["next_cursor"]
        first_cursor = first_cursor or cursor
        if answer["complete"]:
            break
    assert parts > 2 and "".join(received) == "".join(lines)

    second = connect(graf)[1]["access_token"]
    for bad_token, bad_cursor in ((second, first_cursor), (token, "not-a-cursor")):
        ok, error = call(
            graf, bad_token, "graf_get_transcript", meeting_id=str(meeting), cursor=bad_cursor
        )
        assert not ok and "INVALID_ARGUMENT" in error
    graf.sql(
        "update transcript_segments set text = 'Исправлено.' "
        "where meeting_id = :id and sequence = 0",
        {"id": meeting},
    )
    graf.sql(
        "update diarization_segments set text = 'Исправлено.' "
        "where meeting_id = :id and sequence = 0",
        {"id": meeting},
    )
    ok, error = call(
        graf, token, "graf_get_transcript", meeting_id=str(meeting), cursor=first_cursor
    )
    assert not ok and "REVISION_CHANGED" in error


def test_bad_arguments_and_call_limit(graf) -> None:
    token = connect(graf)[1]["access_token"]
    for tool, arguments in (
        ("graf_list_meetings", {"limit": 101}),
        ("graf_list_meetings", {"date_from": "вчера"}),
        ("graf_get_meeting", {"meeting_id": "../etc"}),
    ):
        ok, error = call(graf, token, tool, **arguments)
        assert not ok and "INVALID_ARGUMENT" in error, error
    answers = [call(graf, token, "graf_status") for _ in range(60)]
    assert answers[0][0]
    assert not answers[-1][0] and "RATE_LIMITED: retry_after_seconds=" in answers[-1][1]


def test_sent_snapshot_stays_frozen_for_an_invited_recipient(graf) -> None:
    """A share accepted from an email invitation: no membership, the summary as it was sent."""
    meeting = seed_meeting(
        graf, title="Новое название", turns=[SECRET_LINE], summary="Новые итоги.", workspace="b"
    )
    grant = share(graf, meeting, content_scope="summary_only")
    email = "invited@example.test"
    graf.sql(
        "insert into external_identities (id, user_id, provider, provider_subject, email, "
        "is_verified, is_active) values (:id, :user, 'email', :email, :email, true, true)",
        {"id": uuid4(), "user": graf.ids["user_a"], "email": email},
    )
    graf.sql(
        "delete from workspace_memberships where workspace_id = :ws and user_id = :user",
        {"ws": graf.ids["workspace_b"], "user": graf.ids["user_a"]},
    )
    snapshot = uuid4()
    projection = {
        "meeting_label": "Отправленное название",
        "occurred_at": "2026-01-02T10:00:00+00:00",
        "duration_seconds": 600,
        "summary_sections": [{"category": "summary", "text": "Отправленные итоги."}],
        "protocol": None,
    }
    graf.sql(
        "insert into published_meeting_summaries (id, workspace_id, meeting_id, owner_user_id, "
        "source_outcome_id, template_key, projection_json, schema_version, published_at) "
        "select :id, workspace_id, meeting_id, :owner, id, template_key, :projection, 1, now() "
        "from meeting_outcome_sets where meeting_id = :meeting",
        {
            "id": snapshot,
            "owner": graf.ids["user_b"],
            "meeting": meeting,
            "projection": json.dumps(projection),
        },
    )
    graf.sql(
        "update meeting_share_grants set published_summary_id = :snapshot, "
        "metadata_json = :metadata where id = :id",
        {
            "id": grant,
            "snapshot": snapshot,
            "metadata": json.dumps(
                {
                    "source": "accepted_external_invitation",
                    "recipient_address_hash": hash_invitation_address(email),
                }
            ),
        },
    )
    token = connect(graf)[1]["access_token"]

    assert "Отправленное название" in _listed(graf, token)
    assert "Новое название" not in _listed(graf, token)
    card = _ok(graf, token, "graf_get_meeting", meeting_id=str(meeting))
    assert card["title"] == "Отправленное название" and card["duration_seconds"] == 600
    summary = _ok(graf, token, "graf_get_summary", meeting_id=str(meeting))
    assert "Отправленные итоги." in summary["text"] and "Новые итоги." not in summary["text"]
    assert summary["summary_id"] == str(snapshot)

    # The address is no longer theirs: the invitation no longer opens anything.
    graf.sql(
        "update external_identities set is_active = false where user_id = :user",
        {"user": graf.ids["user_a"]},
    )
    assert "Отправленное название" not in _listed(graf, token)
    _hidden(graf, token, meeting)


def test_an_idle_connection_keeps_working(graf) -> None:
    client_id, tokens = connect(graf)
    graf.sql(
        "update agent_connections set created_at = now() - interval '400 days', "
        "last_used_at = now() - interval '400 days'"
    )
    graf.sql("update agent_secrets set expires_at = now() - interval '1 day' where kind = 'access'")
    assert mcp_status(graf, tokens["access_token"]) == 401
    renewed = refresh(graf, client_id, tokens["refresh_token"]).json()
    assert _ok(graf, renewed["access_token"], "graf_status")


def test_a_slow_call_is_cut_off(graf, monkeypatch) -> None:
    token = connect(graf)[1]["access_token"]
    monkeypatch.setattr(tools, "TIMEOUT_SECONDS", 0)
    ok, error = call(graf, token, "graf_status")
    assert not ok and "TIMEOUT" in error


def test_deletion_report_names_the_delivery_to_the_agent(graf) -> None:
    meeting = seed_meeting(graf, title="Отданная", turns=["Текст."])
    token = connect(graf)[1]["access_token"]
    _ok(graf, token, "graf_get_transcript", meeting_id=str(meeting))

    async def reason() -> str:
        engine = create_async_engine(graf.maintenance_url)
        try:
            async with async_sessionmaker(engine)() as db:
                await apply_tenant_context(db, MAINTENANCE)
                row = await db.get(Meeting, meeting)
                return await _post_egress_safe_reason(db, meeting=row)
        finally:
            await engine.dispose()

    assert "agent_content_delivered" in asyncio.run(reason())


def test_parallel_calls_wait_their_turn_instead_of_stalling(graf) -> None:
    # A shared meeting needs a second database context inside every read.
    share(graf, seed_meeting(graf, title="Общая", turns=["Раз."], workspace="b"))
    token = connect(graf)[1]["access_token"]
    with ThreadPoolExecutor(30) as pool:
        answers = list(pool.map(lambda _: call(graf, token, "graf_list_meetings"), range(30)))
    assert [answer for ok, answer in answers if not ok] == []


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ("queued", "pending"),
        ("generating", "pending"),
        ("blocked_dependency", "pending"),
        ("failed", "failed"),
    ],
)
def test_summary_state_follows_summary_generation(graf, status: str, state: str) -> None:
    """A ready transcript says nothing about the summary still being written."""
    meeting = seed_meeting(graf, title="Без итогов", turns=["Начнём."], summary=None)
    graf.sql(
        "insert into meeting_summary_slots (id, workspace_id, meeting_id, template_key, "
        "is_meeting_default, default_resolution_source, default_resolution_version, "
        "default_resolved_at, state_version) select gen_random_uuid(), workspace_id, id, "
        "'graf-auto-v1', true, 'explicit_meeting', 'test', now(), 1 from meetings where id = :id",
        {"id": meeting},
    )
    graf.sql(
        "insert into meeting_outcome_generation_attempts (id, workspace_id, meeting_id, "
        "media_revision_id, processing_result_id, status, provider_kind, generator_version, "
        "metadata_json, request_intent, template_key, source_result_hash, state_version, "
        "created_at, updated_at) select gen_random_uuid(), workspace_id, meeting_id, "
        "media_revision_id, id, :status, 'test', 'test', '{}', 'automatic_baseline', "
        "'graf-auto-v1', source_result_hash, 1, now(), now() from processing_results "
        "where meeting_id = :id",
        {"id": meeting, "status": status},
    )
    token = connect(graf)[1]["access_token"]

    ok, summary = call(graf, token, "graf_get_summary", meeting_id=str(meeting))
    assert ok, summary
    assert summary["state"] == state
    ok, detail = call(graf, token, "graf_get_meeting", meeting_id=str(meeting))
    assert ok, detail
    assert detail["materials"] == {"summary": state, "transcript": "ready"}
