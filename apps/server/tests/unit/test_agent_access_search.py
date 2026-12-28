"""A found segment is shown as the speaker turns that hold the words."""

from __future__ import annotations

import asyncio

from twobrain_rec_server.agent_access.search import Match, _at_turns


def test_people_talking_over_each_other_are_all_found() -> None:
    turns = [
        {"start_ms": 10_000, "end_ms": 15_000, "text": "бюджет согласен"},
        {"start_ms": 12_000, "end_ms": 18_000, "text": "бюджет мал"},
    ]

    class Database:
        async def execute(self, statement, values):
            return [(turn["text"], 0.1, number) for number, turn in enumerate(turns, 1)]

    matches = [
        Match(None, "transcript", None, start, "кусок", 0.1, end)
        for start, end in ((10_000, 15_000), (12_000, 18_000))
    ]

    found = asyncio.run(_at_turns(Database(), matches, turns, "бюджет"))

    assert [(hit.start_ms, hit.snippet) for hit in found] == [
        (10_000, "бюджет согласен"),
        (12_000, "бюджет мал"),
    ]
