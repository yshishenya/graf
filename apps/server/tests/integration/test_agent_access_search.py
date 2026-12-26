"""Content search finds word forms and only what the reading tools would show."""

from __future__ import annotations

import json

import pytest

from tests.fixtures.agent_access import call, connect, seed_meeting, share

pytest_plugins = (
    "tests.integration.test_rls_postgres_policies",
    "tests.fixtures.agent_access",
)
pytestmark = pytest.mark.strict_rls


def _search(graf, token: str, query: str, **arguments) -> list[dict]:
    ok, answer = call(graf, token, "graf_search", query=query, **arguments)
    assert ok, answer
    return answer["hits"]


def test_finds_word_forms_in_transcripts_and_summaries(graf) -> None:
    meeting = seed_meeting(
        graf,
        title="Склад",
        turns=["Добрый день.", "Обсудили поставку кабачков на склад."],
        summary="Заказать холодильники.",
    )
    token = connect(graf)[1]["access_token"]

    [said] = _search(graf, token, "кабачки")
    assert said["meeting_id"] == str(meeting) and said["kind"] == "transcript"
    assert said["start_ms"] == 10_000 and "кабачков" in said["snippet"]
    assert said["url"].endswith(f"/meetings/{meeting}")
    [written] = _search(graf, token, "холодильник")
    assert written["kind"] == "summary" and "start_ms" not in written
    assert _search(graf, token, "самолёт") == []
    assert _search(graf, token, "кабачки", date_to="2000-01-01") == []
    for bad in ({"query": "  "}, {"query": "а" * 201}, {"query": "а", "limit": 11}):
        ok, error = call(graf, token, "graf_search", **bad)
        assert not ok and "INVALID_ARGUMENT" in error


def test_searches_the_saved_protocol(graf) -> None:
    meeting = seed_meeting(graf, title="Протокол", turns=["Начнём."])
    graf.sql(
        "update meeting_outcome_sets set protocol_json = :protocol where meeting_id = :id",
        {
            "id": meeting,
            "protocol": json.dumps({"decisions": [{"text": "Утвердить смету ремонта."}]}),
        },
    )
    token = connect(graf)[1]["access_token"]
    assert [hit["kind"] for hit in _search(graf, token, "смета")] == ["summary"]


def test_never_finds_what_cannot_be_read(graf) -> None:
    foreign = seed_meeting(
        graf,
        title="Чужая",
        turns=["Секретный дирижабль."],
        summary="Дирижабль одобрен.",
        workspace="b",
    )
    deleted = seed_meeting(graf, title="Удалённая", turns=["Старый дирижабль."], summary=None)
    graf.sql("update meetings set deleted_at = now() where id = :id", {"id": deleted})
    token = connect(graf)[1]["access_token"]
    assert _search(graf, token, "дирижабль") == []

    grant = share(graf, foreign, content_scope="summary_only")
    hits = _search(graf, token, "дирижабль")
    assert [hit["kind"] for hit in hits] == ["summary"]
    assert "Секретный" not in str(hits)

    graf.sql(
        "update meeting_share_grants set content_scope = 'full_meeting' where id = :id",
        {"id": grant},
    )
    assert {hit["kind"] for hit in _search(graf, token, "дирижабль")} == {"summary", "transcript"}


def test_replaced_processing_is_not_searched(graf) -> None:
    meeting = seed_meeting(graf, title="Повтор", turns=["Старое слово аквариум."], summary=None)
    token = connect(graf)[1]["access_token"]
    assert _search(graf, token, "аквариум")
    # The result is no longer the confirmed one, so its lines are no longer shown.
    graf.sql(
        "update processing_results set diarization_status = 'unavailable' "
        "where meeting_id = :id",
        {"id": meeting},
    )
    assert _search(graf, token, "аквариум") == []


def test_points_at_the_turn_that_was_found(graf) -> None:
    """One recognized segment with two speakers is two turns, each with its own time."""
    meeting = seed_meeting(graf, title="Двое", turns=["Добрый день обсудим кабачки"])
    graf.sql(
        "insert into diarization_segments (id, workspace_id, meeting_id, processing_result_id, "
        "sequence, start_seconds, end_seconds, text, source_role, speaker_label) "
        "select gen_random_uuid(), workspace_id, meeting_id, processing_result_id, 1, 5, 10, "
        "'обсудим кабачки', source_role, 'Speaker 2' from diarization_segments "
        "where meeting_id = :id",
        {"id": meeting},
    )
    graf.sql(
        "update diarization_segments set end_seconds = 5, text = 'Добрый день' "
        "where meeting_id = :id and sequence = 0",
        {"id": meeting},
    )
    graf.sql(
        "update processing_results set diarization_segment_count = 2 where meeting_id = :id",
        {"id": meeting},
    )
    token = connect(graf)[1]["access_token"]
    ok, transcript = call(graf, token, "graf_get_transcript", meeting_id=str(meeting))
    assert ok, transcript
    assert [turn["start_ms"] for turn in transcript["turns"]] == [0, 5_000]

    [hit] = _search(graf, token, "кабачки")
    assert hit["start_ms"] == 5_000
    assert "кабачки" in hit["snippet"] and "Добрый" not in hit["snippet"]
