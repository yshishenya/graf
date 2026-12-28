"""Тексты приложения Windows пишутся без буквы «ё» (решение владельца, ревью интерфейса 2026-12-12).

В приложениях macOS и Windows и в кабинете везде «е»: «Идет запись», «еще», «ее». Эта проверка
читает исходники Windows-приложения как текст, поэтому работает и на macOS, и на Linux, где само
приложение не собирается. Комментарии для разработчиков не проверяются: их пользователь не видит.
"""

import re
from pathlib import Path

WINDOWS_APP = Path(__file__).resolve().parents[4] / "apps" / "windows" / "RecApp"
STRING_LITERAL = re.compile(r'(?:L|u8|u|U)?"(?:[^"\\\n]|\\.)*"')
YO = re.compile("[ёЁ]")


def _sources() -> list[Path]:
    return sorted(
        path for suffix in ("*.cpp", "*.h", "*.inc") for path in WINDOWS_APP.rglob(suffix)
    )


def test_windows_sources_are_found() -> None:
    # Без этого проверка ниже молча прошла бы на пустом списке, если папку переименуют.
    names = {path.name for path in _sources()}
    assert {"AppMain.cpp", "RecordingIndicator.cpp", "WindowsAppUpdateController.cpp"} <= names


def test_user_visible_windows_strings_do_not_use_yo() -> None:
    offenders: list[str] = []
    for path in _sources():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("//"):
                continue
            for literal in STRING_LITERAL.findall(line):
                if YO.search(literal):
                    offenders.append(f"{path.relative_to(WINDOWS_APP.parent)}:{number}: {literal}")
    assert not offenders, "Строки Windows пишутся без «ё»:\n" + "\n".join(offenders)


def test_recording_indicator_names_the_microphone_state_honestly() -> None:
    indicator = (WINDOWS_APP / "Shell" / "RecordingIndicator.cpp").read_text(encoding="utf-8")
    catalog = (WINDOWS_APP / "Support" / "AppStrings.cpp").read_text(encoding="utf-8")
    assert "StringId::IndicatorRecording" in indicator
    assert "StringId::IndicatorPaused" in indicator
    assert '"Идет запись"' in catalog
    assert '"Идет запись · микрофон выключен"' in catalog
    assert "Запись на паузе" not in indicator
    assert "Запись на паузе" not in catalog


def test_update_window_texts_do_not_speak_the_language_of_release_approval() -> None:
    source = (WINDOWS_APP / "Shell" / "WindowsAppUpdateController.cpp").read_text(encoding="utf-8")
    for jargon in ("утвержд", "поставщик", "зарегистрированн"):
        assert jargon not in source, jargon


def test_claim_confirmation_does_not_show_raw_identifiers() -> None:
    source = (WINDOWS_APP / "AppMain.cpp").read_text(encoding="utf-8")
    start = source.index("confirmLocalAction(trH(StringId::LocalClaimDialogTitle)")
    dialog = source[start : source.index("std::move(send)", start)]
    assert "userId" not in dialog and "workspaceId" not in dialog
