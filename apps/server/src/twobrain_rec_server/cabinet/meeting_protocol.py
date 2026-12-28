"""Presentation of the saved protocol; never infer or rewrite its content."""

import re
from html import escape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TASK_HEADING = "Задачи (Action Items)"
TASK_HEADING_EN = "Action Items"

EMPTY = {
    "Принятые решения": "Принятые решения в расшифровке не зафиксированы.",
    "Открытые вопросы и следующие шаги": "Открытые вопросы не зафиксированы.",
}

_PROTOCOL_STRINGS = {
    "ru": {
        "title": "Название встречи/проекта",
        "date_and_time": "Дата и время",
        "date_empty": "Не указано",
        "input_type": "Тип входных данных",
        "meeting_type": "Тип встречи",
        "participants": "Участники",
        "participants_empty": "Не определено",
        "executive_summary": "Executive Summary (Ключевые итоги)",
        "objectives": "Цели встречи",
        "topics": "Ключевые обсуждения",
        "context": "Контекст",
        "discussion": "Обсуждение",
        "proposals": "Предложения",
        "outcome": "Итог",
        "decisions": "Принятые решения",
        "action_items": TASK_HEADING,
        "open_questions": "Открытые вопросы и следующие шаги",
        "notes": "Примечания",
        "task_col": "Задача",
        "owner_col": "Ответственный",
        "due_col": "Срок",
        "no_tasks": "Задачи не зафиксированы",
        "unassigned": "Не назначен",
        "unspecified": "Не указан",
        "empty_decisions": "Принятые решения в расшифровке не зафиксированы.",
        "empty_open_questions": "Открытые вопросы не зафиксированы.",
    },
    "en": {
        "title": "Meeting / Project Title",
        "date_and_time": "Date & Time",
        "date_empty": "Not specified",
        "input_type": "Input Type",
        "meeting_type": "Meeting Type",
        "participants": "Participants",
        "participants_empty": "Not identified",
        "executive_summary": "Executive Summary",
        "objectives": "Meeting Objectives",
        "topics": "Key Discussions",
        "context": "Context",
        "discussion": "Discussion",
        "proposals": "Proposals",
        "outcome": "Outcome",
        "decisions": "Decisions",
        "action_items": TASK_HEADING_EN,
        "open_questions": "Open Questions & Next Steps",
        "notes": "Notes",
        "task_col": "Task",
        "owner_col": "Owner",
        "due_col": "Due Date",
        "no_tasks": "No action items recorded",
        "unassigned": "Unassigned",
        "unspecified": "Not specified",
        "empty_decisions": "No decisions were recorded in the transcript.",
        "empty_open_questions": "No open questions were recorded.",
    },
}


def _protocol_lang(language: str | None) -> str:
    if isinstance(language, str) and language.strip().lower().startswith("en"):
        return "en"
    return "ru"


def protocol_strings(language: str | None = None) -> dict[str, str]:
    return _PROTOCOL_STRINGS[_protocol_lang(language)]


def protocol_blocks_with_keys(document, *, language: str | None = None):
    s = protocol_strings(language)
    for section_key, heading, text in (
        ("title", s["title"], document["title"]),
        ("date_and_time", s["date_and_time"], document["date_and_time"] or s["date_empty"]),
        ("input_type", s["input_type"], document["input_type"]),
        ("meeting_type", s["meeting_type"], document["meeting_type"]),
        (
            "participants",
            s["participants"],
            ", ".join(document["participants"]) or s["participants_empty"],
        ),
    ):
        yield 1, section_key, heading, [{"text": text, "source_refs": []}]
    yield 2, "executive_summary", s["executive_summary"], document["executive_summary"]
    yield 2, "objectives", s["objectives"], document["objectives"]
    yield 2, "topics", s["topics"], []
    for topic in document["topics"]:
        yield 3, "topic_title", topic["title"], []
        for part_key in ("context", "discussion", "proposals", "outcome"):
            yield 4, f"topic_{part_key}", s[part_key], topic[part_key]
    yield 2, "decisions", s["decisions"], document["decisions"]
    yield 2, "action_items", s["action_items"], document["action_items"]
    yield (
        2,
        "open_questions",
        s["open_questions"],
        document["open_questions"] + document["next_steps"],
    )
    yield 2, "notes", s["notes"], document["notes"]


def protocol_blocks(document, *, language: str | None = None):
    for level, _section_key, heading, rows in protocol_blocks_with_keys(document, language=language):
        yield level, heading, rows


def protocol_markdown_text(text):
    # Escape only Markdown/HTML syntax, not ordinary commas, dots or colons.
    text = escape(text, quote=False)
    text = re.sub(r"([\\`*_{}\[\]|])", r"\\\1", text)
    return re.sub(r"(?m)^(\s*)([#>+\-]|\d+[.)])(?=\s)", r"\1\\\2", text)


def protocol_timecode(seconds):
    seconds = int(seconds)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


def protocol_source_url(meeting_url, ref):
    parts = urlsplit(meeting_url)
    query = dict(parse_qsl(parts.query))
    query["source_result_id"] = ref["processing_result_id"]
    return urlunsplit(parts._replace(query=urlencode(query),
                                    fragment="graf-source=" + ref["transcript_segment_id"]))


def protocol_lines(document, *, markdown, include_evidence, meeting_url, language: str | None = None):
    s = protocol_strings(language)
    empty_by_key = {
        "decisions": s["empty_decisions"],
        "open_questions": s["empty_open_questions"],
    }

    def literal(text):
        return protocol_markdown_text(text) if markdown else text

    def refs(row):
        if not include_evidence:
            return ""
        values = []
        for ref in row.get("source_refs", []):
            time = protocol_timecode(ref["start_seconds"])
            url = protocol_source_url(meeting_url, ref)
            values.append(f"[{time}]({url})" if markdown else f"{time} ({url})")
        return (" " + " ".join(values)) if values else ""

    for level, section_key, heading, rows in protocol_blocks_with_keys(document, language=language):
        yield ("#" * level + " " if markdown else "") + literal(heading)
        yield ""
        if section_key == "action_items" and level == 2:
            header = f"{s['task_col']} | {s['owner_col']} | {s['due_col']}"
            yield f"| {header} |" if markdown else header
            if markdown:
                yield "| --- | --- | --- |"
            if not rows:
                yield f"| {s['no_tasks']} | {s['unassigned']} | {s['unspecified']} |"
            for row in rows:
                cells = [
                    literal(row["task"]) + refs(row),
                    literal(row["owner_text"] or s["unassigned"]),
                    literal(row["due_date_text"] or s["unspecified"]),
                ]
                if markdown:
                    cells = [cell.replace("\n", "<br>") for cell in cells]
                yield "| " + " | ".join(cells) + " |"
        else:
            for row in rows:
                yield literal(row["text"]) + refs(row)
                yield ""
            if not rows and section_key in empty_by_key and level == 2:
                yield empty_by_key[section_key]
        yield ""


def without_protocol_evidence(value):
    if isinstance(value, dict):
        return {key: without_protocol_evidence(child) for key, child in value.items()
                if key not in {"source_refs", "quote"}}
    if isinstance(value, list):
        return [without_protocol_evidence(child) for child in value]
    return value
