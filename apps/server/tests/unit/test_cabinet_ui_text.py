"""Внутренние английские состояния не должны доходить до пользователя кабинета."""

import re
from enum import Enum

import pytest

from twobrain_rec_server.cabinet.rendering_shared import (
    UI_UNKNOWN_STATE,
    _ui_state_text,
    _ui_text,
)
from twobrain_rec_server.deletion.report import STATE_LABELS
from twobrain_rec_server.domain.statuses import (
    DeletionArtifactState,
    DeletionState,
    LifecycleAuditOutcome,
    LocalPurgeTaskState,
    LocalPurgeTaskType,
)

CYRILLIC = re.compile("[а-яА-Я]")


def _values(enum_type: type[Enum]) -> list[str]:
    return [str(member.value) for member in enum_type]


@pytest.mark.parametrize(
    "enum_type",
    [
        DeletionState,
        DeletionArtifactState,
        LocalPurgeTaskState,
        LocalPurgeTaskType,
        LifecycleAuditOutcome,
    ],
)
def test_every_rendered_state_value_has_a_russian_label(enum_type: type[Enum]) -> None:
    for value in _values(enum_type):
        label = _ui_state_text(value)
        assert CYRILLIC.search(label), f"{enum_type.__name__}.{value} is shown as {label!r}"
        assert label != UI_UNKNOWN_STATE, f"{enum_type.__name__}.{value} has no label"
        assert "ё" not in label


def test_deletion_state_labels_from_the_domain_are_translated() -> None:
    for label in STATE_LABELS.values():
        assert CYRILLIC.search(_ui_text(label)), label


def test_unknown_english_state_falls_back_to_a_neutral_russian_label() -> None:
    assert _ui_state_text("brand_new_internal_state") == UI_UNKNOWN_STATE
    assert _ui_state_text("Brand New State") == UI_UNKNOWN_STATE
    assert _ui_state_text("") == UI_UNKNOWN_STATE
    assert _ui_state_text(None) == UI_UNKNOWN_STATE
    # Уже русский текст не трогаем.
    assert _ui_state_text("Готово") == "Готово"
