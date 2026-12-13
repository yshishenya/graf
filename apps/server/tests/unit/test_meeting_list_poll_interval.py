"""Интервал опроса списка встреч: сначала часто, потом реже (находка Д13 ревью интерфейса)."""

from __future__ import annotations

import pytest

from twobrain_rec_server.cabinet.rendering import (
    MEETING_LIST_POLL_FAST_STEPS,
    MEETING_LIST_POLL_MEDIUM_STEPS,
    meeting_list_poll_interval_seconds,
)


@pytest.mark.parametrize(
    ("step", "seconds"),
    [
        (0, 1),
        (MEETING_LIST_POLL_FAST_STEPS - 1, 1),
        (MEETING_LIST_POLL_FAST_STEPS, 3),
        (MEETING_LIST_POLL_MEDIUM_STEPS - 1, 3),
        (MEETING_LIST_POLL_MEDIUM_STEPS, 10),
        (10_000, 10),
    ],
)
def test_poll_interval_grows_with_the_number_of_polls(step: int, seconds: int) -> None:
    assert meeting_list_poll_interval_seconds(step) == seconds


def test_poll_interval_never_gets_shorter_as_polling_continues() -> None:
    intervals = [meeting_list_poll_interval_seconds(step) for step in range(0, 400)]
    assert intervals == sorted(intervals)
    assert intervals[0] == 1 and intervals[-1] == 10
