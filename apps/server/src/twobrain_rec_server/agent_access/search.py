"""Content search: find matches first, then keep only what the reading tools would show."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from twobrain_rec_server.agent_access.access import AgentReader, Card, Readable, group_by_workspace

# shortcut: matches from replaced results also take these places; raise or filter in SQL if
# reprocessed archives start losing hits.
CANDIDATES = 200
HEADLINE = "MaxWords=35, MinWords=15, StartSel=\"\", StopSel=\"\""


def _matches_sql(source: str, line: str, columns: str, where: str):
    """Rank every matching line, then cut snippets for the best ones only: `ts_headline`
    and a second `to_tsvector` over every match cost seconds on a large archive."""
    return text(
        f"""
        select {columns},
               ts_headline('russian', line, websearch_to_tsquery('russian', :query),
                           :headline) as snippet, rank
        from (
            select {columns}, {line} as line,
                   ts_rank(words.vector, websearch_to_tsquery('russian', :query)) as rank
            from {source}
            cross join lateral (select to_tsvector('russian', {line}) as vector offset 0) words
            where meeting_id in :ids and {where}
              and words.vector @@ websearch_to_tsquery('russian', :query)
            order by rank desc
            limit :candidates
        ) best
        """
    ).bindparams(bindparam("ids", expanding=True))


SPOKEN = _matches_sql(
    "transcript_segments", "text", "meeting_id, processing_result_id, start_seconds", "true"
)
ITEMS = _matches_sql(
    "meeting_outcome_items", "text", "meeting_id, outcome_set_id", "state = 'available'"
)
# Every text value of the saved protocol, which is what newer summaries show.
PROTOCOL = _matches_sql(
    "meeting_outcome_sets cross join lateral jsonb_path_query("
    "protocol_json::jsonb, 'strict $.** ? (@.type() == \"string\")') value",
    "value #>> '{}'",
    "meeting_id, id",
    "protocol_json is not null and lifecycle_state = 'active'",
)

# Summary-only access: the text is the one already narrowed for this recipient.
TEXT_MATCHES = text(
    """
    select ts_headline('russian', line, websearch_to_tsquery('russian', :query), :headline),
           ts_rank(to_tsvector('russian', line), websearch_to_tsquery('russian', :query))
    from unnest(cast(:lines as text[])) line
    where to_tsvector('russian', line) @@ websearch_to_tsquery('russian', :query)
    """
)


@dataclass(frozen=True, slots=True)
class Match:
    card: Card
    kind: str
    source_id: UUID | None  # processing result or summary; None is already authorized
    start_ms: int | None
    snippet: str
    rank: float


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [line for child in value for line in _strings(child)] if isinstance(value, list) else []


async def _database_matches(db: AsyncSession, cards: dict[UUID, Card], query: str) -> list[Match]:
    values = {"ids": list(cards), "query": query, "headline": HEADLINE, "candidates": CANDIDATES}
    matches = [
        Match(
            cards[row.meeting_id],
            "transcript",
            row.processing_result_id,
            int(row.start_seconds * 1000),
            row.snippet,
            row.rank,
        )
        for row in await db.execute(SPOKEN, values)
    ]
    for statement in (ITEMS, PROTOCOL):
        for meeting_id, source_id, snippet, rank in await db.execute(statement, values):
            matches.append(Match(cards[meeting_id], "summary", source_id, None, snippet, rank))
    return matches


async def candidates(agent: AgentReader, cards: list[Card], query: str) -> list[Match]:
    """Best first. A match in a full meeting still has to be confirmed by `confirmed`."""
    matches: list[Match] = []
    for workspace_id, group in group_by_workspace(cards).items():
        full = {card.meeting_id: card for card in group if card.full}
        if full:
            async with agent.session(workspace_id) as db:
                matches += await _database_matches(db, full, query)
        for card in group:
            if card.full:
                continue
            async with agent.open(card.meeting_id) as item:
                if item is None or item.full:
                    continue
                lines = [
                    line
                    for summary in await agent.summaries(item)
                    for line in [
                        *(section["text"] for section in summary.sections),
                        *_strings(summary.protocol),
                    ]
                ]
                rows = await item.db.execute(
                    TEXT_MATCHES, {"lines": lines, "query": query, "headline": HEADLINE}
                )
                matches += [Match(card, "summary", None, None, row[0], row[1]) for row in rows]
    return sorted(matches, key=lambda match: match.rank, reverse=True)


async def confirmed(agent: AgentReader, item: Readable, matches: list[Match]) -> list[Match]:
    """Drop matches from replaced processing results and replaced summaries."""
    shown: set[UUID] = set()
    if any(match.kind == "transcript" for match in matches):
        result = await agent.effective_result(item) if await agent.has_transcript(item) else None
        if result is not None:
            shown.add(result.id)
    if any(match.kind == "summary" and match.source_id for match in matches):
        shown |= {row.summary_id for row in await agent.summaries(item)}
    return [match for match in matches if match.source_id is None or match.source_id in shown]
