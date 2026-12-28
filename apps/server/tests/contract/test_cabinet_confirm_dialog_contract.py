"""Единое окно подтверждения, поиск по расшифровке и загрузка списка: подключение и поведение в браузере."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CABINET = ROOT / "src" / "twobrain_rec_server" / "cabinet"
STATIC = CABINET / "static" / "cabinet"

# Скрипты и части cabinet.js, где раньше стоял системный window.confirm.
CONFIRM_CALLERS = (
    STATIC / "summary-sharing.js",
    STATIC / "settings-autosave.js",
    CABINET / "js" / "60-summary-formats.js",
    CABINET / "js" / "90-settings.js",
)


@pytest.mark.parametrize("source", CONFIRM_CALLERS, ids=lambda path: path.name)
def test_risky_actions_no_longer_call_the_native_prompt_directly(source: Path) -> None:
    text = source.read_text(encoding="utf-8")
    # Допустим только запасной путь на случай, если confirm-dialog.js не загрузился.
    for line in (line for line in text.splitlines() if "window.confirm(" in line):
        assert "Promise.resolve(window.confirm(" in line, (
            f"{source.name}: прямой window.confirm: {line.strip()}"
        )
    assert "GRAFConfirm" in text or "askToConfirm" in text
    assert not re.search(r"if\s*\(\s*!?\s*window\.confirm\(", text)


def test_cabinet_page_loads_the_dialog_before_its_callers_and_the_transcript_search() -> None:
    base = (CABINET / "templates" / "cabinet" / "base.html").read_text(encoding="utf-8")
    order = [
        base.index("confirm-dialog.js"),
        base.index("settings-autosave.js"),
        base.index("cabinet.js"),
        base.index("summary-sharing.js"),
    ]
    assert order == sorted(order)
    assert "transcript-search.js" in base


def test_confirm_dialog_uses_a_native_labelled_alert_dialog_and_plain_text() -> None:
    source = (STATIC / "confirm-dialog.js").read_text(encoding="utf-8")
    assert "createElement('dialog')" in source
    assert "showModal()" in source
    assert "role', 'alertdialog'" in source
    assert "aria-labelledby" in source and "aria-describedby" in source
    # Тексты вставляются как текст, а не как разметка.
    assert "innerHTML" not in source


def test_unlinking_a_sign_in_method_asks_in_the_shared_dialog() -> None:
    template = (
        CABINET / "templates" / "cabinet" / "pages" / "settings_account_content.html"
    ).read_text(encoding="utf-8")
    assert (
        'data-confirm="{{ _(\'Отключить этот способ входа?\') }}" data-confirm-label="{{ _(\'Отключить\') }}" data-confirm-tone="danger"'
        in template
    )


@pytest.mark.browser
@pytest.mark.parametrize(
    ("script", "expected"),
    [
        (
            "confirm-dialog",
            "confirm dialog: labels, focus trap, Escape, backdrop, queue, data-confirm passed",
        ),
        (
            "transcript-search",
            "transcript search: case, yo-folding, navigation, no markup change, refresh passed",
        ),
        (
            "speaker-inline-rename",
            "speaker inline rename: keyboard, cancel, errors, save, all turns, search passed",
        ),
        (
            "meeting-list-search-loading",
            "meeting list search loading: rows stay, dimmed, no skeleton, no height jump passed",
        ),
    ],
)
def test_confirm_dialog_search_and_list_loading_in_a_real_browser(
    script: str, expected: str
) -> None:
    result = subprocess.run(
        ["node", str(ROOT / f"tests/browser/{script}.test.cjs")],
        cwd=ROOT,
        env={
            **os.environ,
            "NODE_PATH": os.environ.get(
                "GRAF_NODE_MODULES", str(ROOT / "tests/browser/node_modules")
            ),
        },
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert expected in result.stdout
