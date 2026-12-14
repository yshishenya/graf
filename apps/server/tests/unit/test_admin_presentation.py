from __future__ import annotations

import re
import typing
from pathlib import Path

import pytest

from twobrain_rec_server.admin import presentation
from twobrain_rec_server.admin.files import AdminFileAccessOutcome
from twobrain_rec_server.admin.presentation import (
    LABELS,
    admin_label,
    error_code_for_problem,
    format_bytes,
    format_duration,
    format_minutes,
    name_or_id,
    outcome_counts_text,
    reason_label,
)
from twobrain_rec_server.api.schemas import ArtifactAction, ArtifactEgressStateValue
from twobrain_rec_server.domain.statuses import (
    DeletionReasonCode,
    DeletionState,
    ProcessingStatus,
    RetentionPolicyState,
)

ADMIN_ROOT = Path(presentation.__file__).parent


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (3721, "1 ч 02 мин"),
        (3600, "1 ч 00 мин"),
        (125, "2 мин 05 сек"),
        (120, "2 мин"),
        (45, "45 сек"),
        (0, "0 сек"),
        (None, "—"),
        ("bad", "—"),
        (-5, "0 сек"),
    ],
)
def test_format_duration(seconds: object, expected: str) -> None:
    assert format_duration(seconds) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (100_000_000, "100 МБ"),
        (104_857_600, "104,9 МБ"),
        (1_500, "1,5 КБ"),
        (999, "999 Б"),
        (999_949, "999,9 КБ"),
        (999_950, "1 МБ"),
        (999_950_000, "1 ГБ"),
        (0, "0 Б"),
        (2_500_000_000, "2,5 ГБ"),
        (None, "—"),
    ],
)
def test_format_bytes_uses_decimal_units(value: object, expected: str) -> None:
    assert format_bytes(value) == expected


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [(45, "45 мин"), (125, "2 ч 05 мин"), (0, "0 мин"), (None, "—")],
)
def test_format_minutes(minutes: object, expected: str) -> None:
    assert format_minutes(minutes) == expected


def test_labels_cover_every_known_status_and_never_use_the_letter_yo() -> None:
    assert {status.value for status in ProcessingStatus} <= set(LABELS["processing"])
    assert {state.value for state in DeletionState} <= set(LABELS["deletion"])
    assert {state.value for state in RetentionPolicyState} <= set(LABELS["retention"])
    assert {outcome.value for outcome in AdminFileAccessOutcome} <= set(LABELS["access"])
    assert set(typing.get_args(ArtifactEgressStateValue)) <= set(LABELS["egress_state"])
    assert set(typing.get_args(ArtifactAction)) <= set(LABELS["egress_action"])
    assert {reason.value for reason in DeletionReasonCode} <= set(LABELS["reason"])
    for group in LABELS.values():
        for text in group.values():
            assert "ё" not in text.lower()
    for text in (*presentation.NOTICE_TEXT.values(), *presentation.ERROR_TEXT.values()):
        assert "ё" not in text.lower()
        assert not re.search(r"[A-Za-z]{4,}", text)


def test_labels_fall_back_to_the_raw_value_and_dash() -> None:
    assert admin_label("processing", "failed_terminal") == "Ошибка, повтора не будет"
    assert admin_label("processing", "brand_new_state") == "brand_new_state"
    assert admin_label("processing", None) == "—"
    assert reason_label("unavailable_missing_artifact") == "Нет файлов"
    assert reason_label("policy_violation") == "Нарушение правил"
    assert outcome_counts_text({"observed": 2}) == "замечено: 2"
    assert outcome_counts_text({}) == "—"


def test_name_or_id_falls_back_to_identifier() -> None:
    assert name_or_id({"u1": "Анна"}, "u1") == "Анна"
    assert name_or_id({}, "u2") == "u2"
    assert name_or_id(None, None) == "—"


def test_problem_codes_become_short_safe_error_codes() -> None:
    assert error_code_for_problem(409, "last_owner_protection") == "last_owner_protection"
    assert error_code_for_problem(409, "something_unknown") == "status_409"
    assert error_code_for_problem(500, "boom") == "action_failed"


def test_admin_css_has_no_hard_coded_colors() -> None:
    css = (ADMIN_ROOT / "static" / "admin" / "admin.css").read_text(encoding="utf-8")

    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", css) == []
    assert "var(--accent)" in css and "var(--focus-ring)" in css


def test_admin_templates_have_no_leftover_english_terms() -> None:
    forbidden = (
        "Health rows",
        "Registry versions",
        "Registry drafts",
        "usage rows",
        ">Bundle<",
        ">Score<",
        ">Outcomes<",
        ">Target<",
        '"Unknown"',
        '"n/a"',
        "Открыть review",
        "Создать export",
        "Скачать audio",
    )
    for template in (ADMIN_ROOT / "templates" / "admin").glob("*.html"):
        text = template.read_text(encoding="utf-8")
        for term in forbidden:
            assert term not in text, f"{template.name}: {term}"
